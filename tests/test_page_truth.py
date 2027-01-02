"""Page truth: what the printed book says, checked against the page's own text.

Round 12 of the audit was spent comparing rendered pages with the markdown the
converter emits, and it found two ways the converter destroys a table by
_deciding_ that printed ink is not content. Both were proved from the page's own
extracted words — no fixture invents the geometry, and no test here asserts a
row count, because a row count is what looked right while the values were gone:

* The folio knockout looked for bare page numbers in the bottom tenth of the
  page. The PHB runs Table 3-2 down close to the footer, and its last
  "Class Skill Max Ranks" values (21, 22, 23) fall in that band, so the
  knockout deleted them: ``| 18th | 153,000 |  | 10-1/2 | 7th | — |``.
* The small-type table pass splits a line wherever two words are further apart
  than 0.45 of the line's own size. In 8-point text that is 3.6 points, which is
  exactly what a word space measures, so an ordinary justified sentence is six
  segments and several such lines stack into a grid: the paragraph about ship
  capacity on p20 became ``| capacity | three-quarters | full loaded |``.

Each test is written so it can fail. Where a guard is what makes the assertion
pass, the guard is also disabled and the old, wrong output asserted to be
reachable — otherwise the test would pass on a converter that never had the
problem, which is decoration.
"""

import os
import re
from pathlib import Path

import pytest

from pdf2md import Options, convert_pdf
from pdf2md.convert import _in_digit_column, _margin_number_sets, _page_words
from pdf2md.layout import detect_gutter, group_columns
from pdf2md.tables import MIN_TIGHT_GUTTER, TIGHT_GUTTER_FACTOR, _segments, find_aligned_tables
from pdf2md.text import Line, Word

ROOT = Path(__file__).resolve().parent.parent
PHB = ROOT / "Player's Handbook.pdf"

needs_phb = pytest.mark.skipif(
    not PHB.exists() or not os.environ.get("PDF2MD_GOLDEN"),
    reason="needs the real book; run with PDF2MD_GOLDEN=1 pytest",
)


def _phb_page(number):
    """(height, words) of one real PHB page, as the converter sees them."""
    import pdfplumber

    with pdfplumber.open(str(PHB)) as pdf:
        opts = Options()
        return _page_words(pdf.pages[number - 1], opts)[:2]


def _w(text, x0, x1, top, size=9.5):
    return Word(text, x0, x1, top, top + size * 0.72, size)


# --------------------------------------------------------------------------
# The folio knockout.


def test_stacked_digits_are_a_column_not_a_folio():
    """A bare digit with a bare digit above it is a cell."""
    top, above = round(703.1 / 2), round(712.9 / 2)
    rows = {top: [_w("20", 320, 331, 703.1)], above: [_w("21", 320, 331, 712.9)]}
    assert _in_digit_column(rows[top][0], rows)
    assert _in_digit_column(rows[above][0], rows)
    # The same number alone in the band, with nothing above or below: a folio.
    alone = [_w("30", 36, 45, 812.0)]
    assert not _in_digit_column(alone[0], {round(812.0 / 2): alone})


def test_digit_column_guard_needs_horizontal_overlap_and_line_pitch():
    """The guard cannot rescue a digit that is not in a column."""
    far = {
        round(703.1 / 2): [_w("20", 320, 331, 703.1)],
        round(712.9 / 2): [_w("21", 470, 481, 712.9)],  # different x slot
    }
    assert not _in_digit_column(_w("20", 320, 331, 703.1), far)
    # A 22pt pitch is a paragraph gap, not a table row.
    wide = {
        round(703.1 / 2): [_w("20", 320, 331, 703.1)],
        round(725.1 / 2): [_w("21", 320, 331, 725.1)],
    }
    assert not _in_digit_column(_w("20", 320, 331, 703.1), wide, reach=18.0)


@needs_phb
def test_real_page_22_keeps_its_skill_ranks():
    """The PHB's Table 3-2 prints 21, 22, 23, and the knockout wants them.

    Measured on the page's own text: the row ``18th 153,000 21 10-1/2 7th --``
    sits at top 712.9, and the page is 792 tall, so its "Class Skill Max Ranks"
    column (x 429) lies under the 0.85 threshold the folio band starts at. Only
    the guard, which reads the stack of digits above and below, tells a cell from
    a page number.
    """
    height, words = _phb_page(22)
    assert abs(height - 792.0) < 0.5
    ranks = sorted(
        (w for w in words if w.text.strip().isdigit() and 428 < w.x0 < 431 and w.size < 8.5),
        key=lambda w: w.top,
    )
    assert [w.text for w in ranks] == [str(n) for n in range(10, 24)], "the ranks column shifted"
    ids = _margin_number_sets(words, height)[0]
    struck = sorted(w.text for w in words if id(w) in ids)
    assert struck == [], f"table digits knocked out as page numbers: {struck}"

    # Falsifiable: with the guard off, the band alone decides, and it deletes them.
    import pdf2md.convert as C

    saved = C._in_digit_column
    C._in_digit_column = lambda w, rows, reach=None: False
    try:
        ids_off = _margin_number_sets(words, height)[0]
        lost = sorted(w.text for w in ranks if id(w) in ids_off)
    finally:
        C._in_digit_column = saved
    assert lost == ["21", "22", "23"], f"the guard changed nothing ({lost}), so this proves nothing"


def test_isolated_folio_is_not_rescued_by_the_column_guard():
    """The guard reads a stack, so a lone page number still goes.

    The other half of the fix: if a bare digit in the footer band were kept
    whenever any digit anywhere looked near it, running folios would leak into
    the text of every book in the corpus.
    """
    lone = _w("22", 36, 47, 780.2)
    beside = _w("of", 60, 71, 780.2, 9.5)
    rows = {round(lone.top / 2): [lone], round(beside.top / 2): [beside]}
    assert not _in_digit_column(lone, rows)


# --------------------------------------------------------------------------
# The tight gutter floor.


def test_tight_gutter_is_never_narrower_than_a_word_space():
    """A word space in the book's own small type must not read as a cell break."""
    assert MIN_TIGHT_GUTTER >= 4.5
    # 8pt text: the unfloored gutter was 3.6pt, which is what the PDF's own word
    # spacing measures for this face, so every space looked like a column.
    line = Line(
        [
            _w("capacity", 336, 372, 148, 8.0),
            _w("is", 375.6, 384, 148, 8.0),
            _w("three-quarters", 387.6, 445, 148, 8.0),
        ]
    )
    assert len(_segments(line, 3.6)) == 3  # the old behaviour
    floored = max(TIGHT_GUTTER_FACTOR * line.size, MIN_TIGHT_GUTTER)
    assert len(_segments(line, floored)) == 1


@needs_phb
def test_real_page_20_ship_paragraph_is_not_a_table():
    """The sentence about ship capacity on p20 must not emit a grid."""
    height, words = _phb_page(20)
    lines = group_columns(words, detect_gutter(words))
    assert detect_gutter(words) == (312.0, 337.0), "p20 is a two-column page"
    # The grid the unfloored pass invented, measured off the page: 3 rows of
    # 7 cells over the last three lines of a right-hand-column paragraph.
    zone = (336.3, 675.6, 574.1, 707.4)

    def in_zone(results):
        return [
            (r.table.nrows, r.table.ncols)
            for r in results
            if r.table.bbox[0] < zone[2] and r.table.bbox[2] > zone[0]
            and r.table.bbox[1] < zone[3] and r.table.bbox[3] > zone[1]
        ]

    assert in_zone(find_aligned_tables(lines, 9.0)) == [], "prose became a table"
    import pdf2md.tables as T

    saved = T.MIN_TIGHT_GUTTER
    T.MIN_TIGHT_GUTTER = 0.0
    try:
        again = in_zone(find_aligned_tables(lines, 9.0))
    finally:
        T.MIN_TIGHT_GUTTER = saved
    assert again == [(3, 7)], f"the floor changed nothing here ({again}), so this proves nothing"
    assert height > 0


# --------------------------------------------------------------------------
# The end-to-end shape, on a page built to the measured geometry.


def test_footer_table_fixture_keeps_every_digit(tmp_path):
    """A table that runs into the footer band keeps its cells; the folio goes."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from make_fixture import build_footer_table_fixture

    path = tmp_path / "footer.pdf"
    build_footer_table_fixture(path)
    md = convert_pdf(path, Options())
    assert "| 18th | 153,000 | 21 |" in md, md
    assert "| 20th | 190,000 | 23 |" in md, md
    assert not any(
        line.strip() in ("| 30 |", "| | 30 |") for line in md.splitlines()
    ), "the folio leaked into the table"


def test_footer_table_fixture_fails_without_the_guard(tmp_path, monkeypatch):
    """Same page, guard disabled: the numbers are struck out again."""
    import sys

    import pdf2md.convert as C

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from make_fixture import build_footer_table_fixture

    path = tmp_path / "footer2.pdf"
    build_footer_table_fixture(path)
    monkeypatch.setattr(C, "_in_digit_column", lambda w, rows, reach=None: False)
    md = convert_pdf(path, Options())
    # The band alone decides, and it takes the two rows that sit lowest.
    assert "| 19th | 171,000 |  |" in md, md
    assert "| 20th | 190,000 |  |" in md, md


# The page-truth defects this round found but did not fix, recorded so a future
# change can be checked against them rather than rediscovered from scratch.
@needs_phb
def test_real_page_31_table_3_6_is_one_sixteen_column_table():
    """The cleric's Table 3-6 prints 20 rows x 16 columns across the gutter.

    The page's elected gutter (226-295) is right for its prose and wrong for
    this table, which is printed full width over both columns. The halves are
    reunited by the existing seam stitcher, which needed three things from this
    round, each of which was the whole obstacle in turn:

    * the left half survived the column-usage guard (`Special` is labelled and
      then printed exactly once), so there were two halves to stitch at all;
    * the wrapped header label `Base Attack Bonus`, printed as one segment
      10.1pt wide past `Level`, no longer welds those two columns together;
    * the row the seam cut in two, which begins with the lowercase word
      `undead`, is read as a row instead of a wrapped tail of the label line.
    """
    md = convert_pdf(str(PHB), Options(page_markers=True, workers=1, table_seam=True))
    seg = re.search(r"<!-- page 31 -->\n(.*?)<!-- page 32 -->", md, re.S).group(1)
    rows = [
        [c.strip() for c in line.strip().strip("|").split("|")]
        for line in seg.splitlines()
        if line.startswith("|") and set(line) - set("|-: ")
    ]
    header = next(r for r in rows if "Level" in r)
    assert len(header) == 16, f"{len(header)} columns, page prints 16: {header}"
    assert header[:6] == ["Level", "Attack Bonus", "Save", "Save", "Save", "Special"]
    assert header[6:] == ["0", "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th"]
    data = [r for r in rows[rows.index(header) + 1 :] if r[0].endswith(("st", "nd", "rd", "th"))]
    expected = [f"{n}{s}" for n, s in [(1, "st"), (2, "nd"), (3, "rd")]]
    expected += [f"{n}th" for n in range(4, 21)]
    assert [r[0] for r in data][:20] == expected
    assert len(data) == 20, f"{len(data)} rows, page prints 20"
    special = [r[5] for r in data]
    assert special[0] == "Turn or rebuke undead", special[0]
    assert special[1:] == [""] * 19, f"Special printed on more rows than the 1st: {special}"
    # 1st level's spell values, which the fold into the header used to delete.
    assert data[0][6:9] == ["3", "1+1", "\u2014"], data[0][6:9]



@needs_phb
def test_real_page_31_widening_is_opt_in():
    """With ``table_seam`` off - the default - page 31 is still the broken grid.

    This test exists to be deleted. It pins the behaviour the shipped corpus was
    built on, so that turning the merge into a default is a deliberate act with a
    failing test to prove someone thought about it, not a side effect.

    The merge is off because it is not uniformly better. Table 1-1 in the *Dungeon
    Master's Guide* (page 317) prints full width, 18 columns by 57 rows across three
    sections, and merging does recover the `District Type` names that the half-tables
    throw away - but its header row keeps only the eight labels from the left half, so
    `Pal`, `Rgr`, `Sor`, `War` and the rest vanish, and the `Low / Average / High
    Population` sections weld into one grid with nowhere to say which is which. A
    better output on that page and a worse header on every table like it: the merge has
    to keep both halves' header rows before it can be a default. Until then this page
    keeps folding its header (`Level`, `Attack Bonus`, the spell levels) into a
    fragment, which is what is asserted here.
    """
    md = convert_pdf(str(PHB), Options(page_markers=True, workers=1))
    seg = re.search(r"<!-- page 31 -->\n(.*?)<!-- page 32 -->", md, re.S).group(1)
    rows = [
        [c.strip() for c in line.strip().strip("|").split("|")]
        for line in seg.splitlines()
        if line.startswith("|") and set(line) - set("|-: ")
    ]
    assert rows, "page 31 still emits grids"
    widest = max(len(r) for r in rows)
    assert not any("Level" in r for r in rows), "the header row is back; make the merge default"
    assert widest == 10, f"{widest} columns, not the half-grid the corpus was built on"
    assert rows[0][0].startswith("0<br>"), f"folded header fragment expected, got {rows[0][:3]}"


# Slice 5: a table printed in sections across the page's gutter. The DMG's
# Table 1-1 prints one grid in four population sections, each with its own
# title, its own header row and its own `Total` over `Pop.`. The left half
# arrives as one 57-row grid and each right half arrives on its own, so the
# stitcher has to split the left half at the repeated header rows and pair each
# section with its own right half - not pair the whole block with whichever
# right fragment shares the most baselines.
DMG = ROOT / "Dungeon Master's Guide.pdf"

needs_dmg = pytest.mark.skipif(
    not DMG.exists() or not os.environ.get("PDF2MD_GOLDEN"),
    reason="needs the real book; run with PDF2MD_GOLDEN=1 pytest",
)


@needs_dmg
def test_real_page_317_district_types_are_four_stacked_eighteen_column_tables():
    """Every section of Table 1-1 keeps its own caption, header and right half."""
    md = convert_pdf(str(DMG), Options(page_markers=True, workers=1, table_seam=True))
    seg = re.search(r"<!-- page 317 -->\n(.*?)<!-- page 318 -->", md, re.S).group(1)
    blocks, cur = [], []
    for line in seg.splitlines():
        if line.startswith("|"):
            cur.append(line)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)

    grids = []
    for block in blocks:
        rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in block]
        if rows and set(rows[1][0]) <= set("-: "):
            data = [r for r in rows[2:] if any(r)]
            grids.append((rows[0], data))

    assert len(grids) == 4, f"page prints four sections, got {len(grids)}"
    assert [len(h) for h, _ in grids] == [18, 18, 18, 18]
    assert [len(d) for _, d in grids] == [13, 11, 17, 6], (
        "row counts must match the printed sections: Low 13, Average 11, "
        "High 17, Special 6"
    )
    for header, _ in grids:
        assert header[0] == "District Type"
        assert header[1] == "Total<br>Pop."
        assert header[-10:] == ["Pal", "Rgr", "Rog", "Sor", "Wiz",
                                "Adp", "Ari", "Com", "Exp", "War"]
    # The four captions are above the tables, each naming its own section.
    for title in ("Low Population", "Average Population", "High Population", "Special"):
        assert title in seg, f"section caption {title!r} lost"
    # The printed district names are kept (the default build loses them).
    assert "Civic district" in seg and "Civic district, ruined" in seg


@needs_dmg
def test_real_page_94_full_width_footnotes_are_not_cut_at_the_gutter():
    """A note printed across the page's gutter keeps its tail.

    DMG p94 sets two notes as single lines running from the left margin past
    the page gutter (313-336pt). The band falls inside an ordinary word space,
    so the left words were read as the note and the right words drifted into
    the body prose - the note ended mid-sentence at "and warm", and "aquatic."
    turned up welded into the weather table's last row.
    """
    md = convert_pdf(str(DMG), Options(page_markers=True, workers=1))
    assert (
        "[^p94-1]: Temperate includes forest, hills, marsh, mountains, plains, and warm aquatic."
        in md
    )
    assert (
        "[^p94-2]: Winter is cold, summer is warm, spring and autumn are temperate. "
        "Marsh regions are slightly warmer in winter."
    ) in md
    # The tails no longer leak into the printed table row above them.
    assert "tornado Downpour aquatic." not in md
    assert "tornado Downpour regions are slightly warmer" not in md
