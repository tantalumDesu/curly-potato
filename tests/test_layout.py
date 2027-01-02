"""Unit tests for column detection and reading order (pdf2md.layout)."""

from pdf2md.layout import FULL, LEFT, RIGHT, ReadingOrder, detect_gutter, group_columns
from pdf2md.text import Line, Word


def _col_words(x0, x1, rows, top0=100.0, pitch=14.0, size=9.0):
    return [
        Word(
            text=f"w{r}",
            x0=x0,
            x1=x1,
            top=top0 + r * pitch,
            bottom=top0 + r * pitch + size,
            size=size,
        )
        for r in range(rows)
    ]


# -------------------------------------------------------------- detect_gutter

def test_detect_gutter_finds_the_column_gap():
    words = _col_words(50, 250, 10) + _col_words(360, 560, 10)
    assert detect_gutter(words) == (251.0, 360.0)


def test_detect_gutter_needs_words_on_both_sides():
    words = _col_words(50, 250, 10) + _col_words(360, 560, 5)  # only 5 right-column words
    assert detect_gutter(words) is None


def test_detect_gutter_none_for_full_width_text():
    words = _col_words(50, 560, 10)
    assert detect_gutter(words) is None


def test_detect_gutter_none_for_too_few_words():
    words = _col_words(50, 250, 4) + _col_words(360, 560, 4)
    assert detect_gutter(words) is None


# ------------------------------------------------------------- group_columns

def test_group_columns_assigns_sides():
    words = _col_words(50, 250, 8) + _col_words(360, 560, 8)
    gutter = detect_gutter(words)
    lines = group_columns(words, gutter)
    sides = {ln.side for ln in lines}
    assert sides == {LEFT, RIGHT}
    # Words from the two columns never share a line, even on the same baseline.
    assert all(len(ln.words) == 1 for ln in lines)
    left_tops = {ln.top for ln in lines if ln.side == LEFT}
    right_tops = {ln.top for ln in lines if ln.side == RIGHT}
    assert left_tops == right_tops  # the same rows exist on both sides


def test_full_width_word_is_its_own_line():
    words = _col_words(50, 250, 8) + _col_words(360, 560, 8)
    span = Word(text="Heading", x0=100, x1=520, top=60, bottom=72, size=12.0)
    lines = group_columns([*words, span], detect_gutter(words))
    full = [ln for ln in lines if ln.side == FULL]
    assert len(full) == 1
    assert [w.text for w in full[0].words] == ["Heading"]


def test_group_columns_without_gutter_reads_as_one_column():
    words = _col_words(50, 250, 6)
    lines = group_columns(words, None)
    assert all(ln.side == LEFT for ln in lines)
    assert len(lines) == 6


def test_word_side_classification():
    from pdf2md.layout import _word_side

    lo, hi = 251.0, 360.0
    assert _word_side(Word("l", 50, 250, 0, 9, 9), lo, hi) == LEFT
    assert _word_side(Word("r", 361, 560, 0, 9, 9), lo, hi) == RIGHT
    # A word overhanging the gutter from the left stays in the left column.
    assert _word_side(Word("o", 230, 260, 0, 9, 9), lo, hi) == LEFT
    # ...and one overhanging from the right stays right.
    assert _word_side(Word("o", 350, 380, 0, 9, 9), lo, hi) == RIGHT
    # A word spanning both columns is full-width.
    assert _word_side(Word("s", 100, 520, 0, 9, 9), lo, hi) == FULL


# --------------------------------------------------------------- ReadingOrder

def test_reading_order_bands_and_columns():
    gutter = (251.0, 360.0)
    full = Line([Word("Full", 100, 520, 90, 102, 12.0)], side=FULL)
    left = Line(_col_words(50, 250, 1, top0=110.0), side=LEFT)
    right = Line(_col_words(360, 560, 1, top0=110.0), side=RIGHT)
    order = ReadingOrder([left, full, right], gutter)
    # The full-width line opens the band below itself...
    assert order.band(50) == 0
    assert order.band(90) == 1
    assert order.band(110) == 1
    # ...so the left/right lines below it share a band and a key order.
    assert order.key_line(left) == (1, LEFT, 110.0)
    assert order.key_line(right) == (1, RIGHT, 110.0)
    assert order.key_line(left) < order.key_line(right)
    assert order.group_line(left) == (1, LEFT)


def test_reading_order_box_columns():
    order = ReadingOrder([], (251.0, 360.0))
    # A box spanning the gutter breaks the bands like a full-width line...
    assert order.box_col(100, 520) == FULL
    # ...while a one-column box sits in its column.
    assert order.box_col(50, 250) == LEFT
    assert order.box_col(360, 560) == RIGHT
    # Without a gutter everything is one column.
    order2 = ReadingOrder([], None)
    assert order2.box_col(100, 520) == LEFT
    assert order2.column(100, 520) == LEFT


# ------------------------------------------------- the edge-seam fallback
#
# detect_gutter normally trusts a wide band nothing crosses. These cover the
# fallback for pages where that band does not exist, and the guards that stop the
# fallback from cutting a page that is not two text columns.


def _justified_row(x0, x1, top, n, size=9.0, gap=3.0):
    """n words laid from x0 to x1: the row ends exactly at x1, gaps stay below gutter width."""
    step = (x1 - x0) / n
    return [
        Word(
            text=f"w{i}",
            x0=x0 + i * step,
            x1=x0 + (i + 1) * step - gap,
            top=top,
            bottom=top + size,
            size=size,
        )
        for i in range(n)
    ]


def _prose_page(rows=16, left=(60.0, 250.0), right=(268.0, 460.0), words_per_row=8):
    """Two justified prose columns: every row ends at the left edge, begins at the right."""
    out = []
    for r in range(rows):
        top = 100.0 + r * 13.0
        out += _justified_row(*left, top, words_per_row)
        out += _justified_row(*right, top, words_per_row)
    return out


def test_seam_fallback_finds_a_gutter_broken_by_overhanging_headings():
    """A gutter too narrow to trust is still found when the rows' edges align.

    Complete Divine page 27: an 18 pt gutter whose right flank is overhung by
    small-caps sidebar headings, leaving runs of 9 and 3 pt for the band search,
    so the page was never split and its two prose columns were read as one stream.
    """
    words = _prose_page()
    for r in (4, 9):  # headings that begin 6 pt inside the gutter
        words += _justified_row(256.0, 460.0, 100.0 + r * 13.0, 6)
    found = detect_gutter(words)
    assert found is not None, "the fallback should still see the columns"
    lo, hi = found
    assert 244 <= lo <= 251 and 264 <= hi <= 272, f"gutter {lo}-{hi} misses the column edges"


def test_seam_fallback_refuses_a_page_of_table_cells():
    """Aligned cell boundaries are not a column gutter.

    A wide table has a gap at every cell boundary, so its rows pile up edges just
    as two prose columns do, and its gutters can be narrower than min_gap. Cutting
    there would scatter each row's cells across two columns, so the fallback
    refuses a seam whose own sides are segmented.
    """
    words = []
    cells = ("1st", "+2", "0", "3", "10", "d8")
    for r in range(16):
        top = 100.0 + r * 13.0
        x = 60.0
        for cell in cells:
            n = len(cell)
            width = 6.0 * n
            words += _justified_row(x, x + width, top, 1)
            x += width + 6.0  # 9pt between columns: below min_gap, above the seam floor
    assert detect_gutter(words) is None


def test_seam_fallback_refuses_a_leader_strip():
    """A contents page's page-number strip is not a column.

    Dot leaders end at one x and the numbers begin at another, which is an edge
    pair; but the right side is a strip of numerals, not a column of text, and
    splitting the page there would interleave titles with numbers.
    """
    words = []
    for r in range(16):
        top = 100.0 + r * 13.0
        title = 60.0 + (r % 5) * 20.0
        words += _justified_row(60.0, title, top, 3)
        words.append(
            Word(text="dot", x0=title + 4, x1=420.0, top=top, bottom=top + 9.0, size=9.0)
        )
        words += _justified_row(430.0, 452.0, top, 1)
    assert detect_gutter(words) is None


def test_seam_fallback_still_needs_two_sides():
    """The fallback cannot invent a column out of a single justified block."""
    assert detect_gutter([w for w in _prose_page(rows=14) if w.x1 <= 252]) is None


# --------------------------------------------------- a full-width line cut in two
#
# A footnote or caption set across the full page width is read as two fragments
# when the band falls inside a word space: the left words go to the left column,
# the right words to the right column, and the sentence is torn in two. The
# halves meet at an ordinary word space, which is what tells them apart from two
# real columns.

def _cut_row(halves, top=100.0, size=9.0):
    """One printed line as the gutter cut left it: (text, x0, x1) per half."""
    return [
        [Word(t, x0, x1, top, top + size, size) for t, x0, x1 in words] for words in halves
    ]


def test_a_full_width_note_cut_at_a_word_space_is_one_line_again():
    # DMG p94: the note runs from the left margin to x=315.7 and the gutter
    # band is (313, 336), so its last word stops 2.2pt short of the next one.
    left, right = _cut_row([
        [("Temperate", 73.8, 133.0), ("includes", 135.5, 180.0), ("forest,", 182.5, 270.0),
         ("plains,", 272.5, 310.0), ("warm", 311.0, 315.7)],
        [("aquatic.", 317.9, 344.6)],
    ])
    lines = group_columns(left + right, (313.0, 336.0))
    joined = [ln for ln in lines if ln.x1 > 300]
    assert len(joined) == 1, [(ln.side, [w.text for w in ln.words]) for ln in lines]
    assert [w.text for w in joined[0].words] == [
        "Temperate", "includes", "forest,", "plains,", "warm", "aquatic."
    ]
    assert joined[0].side == LEFT, "a note must stay in its table's column group"


def test_two_real_columns_are_not_joined():
    """The guard can fail: two columns are separated by far more than a word space."""
    left, right = _cut_row([
        [("Climb", 73.8, 110.0), ("is", 112.5, 125.0), ("Strength-based:", 127.5, 245.0)],
        [("Knowledge", 420.0, 480.0), ("is", 482.5, 495.0), ("Intelligence-based.", 497.5, 580.0)],
    ])
    lines = group_columns(left + right, (313.0, 336.0))
    assert {ln.side for ln in lines} == {LEFT, RIGHT}
    assert all(ln.x1 <= 245.0 for ln in lines if ln.side == LEFT)


def test_a_table_row_is_not_joined():
    """Two cells of a row are not one line: the gap between them is a column gap."""
    left, right = _cut_row([
        [("01-70", 73.8, 120.0), ("Normal", 160.0, 210.0), ("weather", 212.5, 258.0)],
        [("Cold,", 360.0, 400.0), ("calm", 402.5, 440.0)],
    ])
    lines = group_columns(left + right, (313.0, 336.0))
    assert all(ln.x1 <= 258.0 for ln in lines if ln.side == LEFT)


def test_a_left_fragment_opening_with_a_note_marker_still_joins():
    """The note indent is wider than a word space, so a marker is not a column gap."""
    left, right = _cut_row([
        [("1", 73.8, 79.0), ("The", 86.5, 106.0), ("siege", 108.5, 150.0),
         ("weapon", 152.5, 200.0), ("category", 202.5, 260.0), ("includes", 262.5, 310.0)],
        [("ballista", 312.2, 360.0), ("and", 362.5, 380.0)],
    ])
    lines = group_columns(left + right, (313.0, 336.0))
    joined = [ln for ln in lines if ln.x1 > 300]
    assert len(joined) == 1, [(ln.side, [w.text for w in ln.words]) for ln in lines]
    assert [w.text for w in joined[0].words][:3] == ["1", "The", "siege"]


def test_a_right_fragment_that_starts_with_a_number_is_not_a_note_marker():
    """The DMG p39 guard: "50 granting..." is mid-sentence, not note 50."""
    left, right = _cut_row([
        [("level", 38.5, 70.0), ("per", 72.4, 92.0), ("character,", 94.4, 160.0),
         ("or", 162.4, 178.0), ("even", 180.4, 210.0), ("150", 212.4, 235.0),
         ("XP.", 237.4, 258.0), ("Award", 260.4, 270.1)],
        [("50", 272.5, 285.0), ("granting", 297.5, 340.0), ("them", 342.4, 370.0),
         ("based", 372.4, 405.0), ("on", 407.4, 425.0), ("specific", 427.4, 475.0),
         ("accomplishments.", 477.4, 535.7)],
    ], size=8.3)
    lines = group_columns(left + right, (234.0, 302.0))
    assert {ln.side for ln in lines} == {LEFT, RIGHT}
    assert all(ln.x1 <= 270.1 for ln in lines if ln.side == LEFT)


def test_a_mis_elected_gutter_does_not_weld_two_box_columns():
    """DMG p39: a narrow-gutter box's own column gap is not a word space."""
    left, right = _cut_row([
        [("Instead", 38.5, 80.0), ("of", 83.3, 95.0), ("calculating", 98.3, 160.0),
         ("experience", 163.3, 215.0), ("points,", 218.3, 268.2)],
        [("XP", 271.5, 285.0), ("sessions.", 297.4, 325.2)],
    ], size=8.3)
    lines = group_columns(left + right, (234.0, 302.0))
    assert {ln.side for ln in lines} == {LEFT, RIGHT}
    assert all(len(ln.words) <= 5 for ln in lines)
