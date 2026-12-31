"""Measured dead ends, kept as tests so they are not silently retried.

`HANDOFF.md` has a "Dead ends - measured, do not retry" list. Prose is not a
safeguard: a refactor that revives one of these hypotheses fails nothing, and
the next person re-measures it the expensive way. Each dead end is written here
as an executable claim:

* the input the rejected heuristic was tried on,
* what the *shipped* code does with it (the assertion that must keep passing),
* and, where the rejected guard can be revived with a monkeypatch, the wrong
  output it produced - which is the evidence it was rejected for.

The assertions are about the converter's own functions, so they cost nothing and
run in every matrix leg. They do not re-litigate the measurements: the numbers
in the docstrings are the ones `HANDOFF.md` records, and the tests pin the rule
that came out of them.
"""

from pdf2md.tables import (
    STRADDLE_PULL,
    AlignedResult,
    Cell,
    TableBlock,
    _aligned_table,
    _segments,
    stitch_straddle_halves,
)
from pdf2md.text import Line, Word

GUTTER = (330.0, 346.0)


def _w(text, x0, x1, top, size=9.0, hidden=False):
    return Word(text, x0, x1, top, top + size * 0.72, size, hidden=hidden)


def _line(texts, xs, top, size=9.0):
    """A line of words at the given x positions."""
    return Line(
        [
            _w(t, float(x0), x0 + max(6.0, len(t) * size * 0.5), top, size)
            for t, x0 in zip(texts, xs)
        ]
    )


def _tb(rows, top0=80.0, pitch=10.0):
    """A text-detected table from per-row cells: [(text, x0, x1), ...]."""
    grid = []
    for r, cells in enumerate(rows):
        top = top0 + r * pitch
        row = []
        for c, (text, x0, x1) in enumerate(cells):
            lines = [Line([_w(text, x0, x1, top)], side=0)] if text else []
            row.append(
                Cell(bbox=(x0, top, x1, top + pitch), row=r, col=c, lines=lines)
            )
        grid.append(row)
    origins = [c for row in grid for c in row]
    bbox = (
        min(c.bbox[0] for c in origins),
        min(c.bbox[1] for c in origins),
        max(c.bbox[2] for c in origins),
        max(c.bbox[3] for c in origins),
    )
    return TableBlock(bbox=bbox, detector="text", grid=grid)


def _cells(row):
    """The text of each cell of a grid row, or None for a blank."""
    return [
        " ".join(w.text for ln in c.lines for w in ln.words) if c is not None else None
        for c in row
    ]


def _aligned_from_lines(lines, body=9.0, band=None, frames=None):
    segs = [_segments(ln, 1.2 * body) for ln in lines]
    return _aligned_table(lines, segs, list(range(len(lines))), body, frames, band)


# ---------------------------------------------------------------------------
# Dead end 1: vertical-extent overlap >= 0.6 as a pairing gate.
#
# The gate would refuse the very case the stitcher exists for: a half whose rows
# were swallowed by a merged cell starts lower on the page, so its extent
# overlaps its twin by less than 0.6. It broke
# `test_stitch_pairs_rows_by_baseline_not_by_index`.


def test_dead_end_vertical_overlap_gate_would_refuse_a_real_merge():
    """A half that starts partway down the page is still its twin's other half."""
    left = TableBlock(
        bbox=(70, 80, 330, 140),
        detector="text",
        grid=_tb([[(str(r), 70, 90)] for r in range(6)]).grid,
    )
    right = TableBlock(
        bbox=(340, 110, 380, 145),
        detector="text",
        grid=_tb(
            [[(f"r{r}", 340, 380)] for r in (3, 4, 5, 6)], top0=110.0
        ).grid,
    )
    # The gate as it was written: the shared vertical extent over the longer one.
    shared = min(left.bbox[3], right.bbox[3]) - max(left.bbox[1], right.bbox[1])
    longer = max(left.bbox[3] - left.bbox[1], right.bbox[3] - right.bbox[1])
    assert shared / longer < 0.6, "this fixture no longer models the rejected gate"

    out, _moved = stitch_straddle_halves(
        [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))],
        GUTTER,
    )
    assert len(out) == 1 and out[0][1].table.ncols == 2
    # The rows pair by printed baseline, not by index: 'r3' lands on row '3'.
    texts = [
        " ".join(w.text for ln in c.lines for w in ln.words) if c else None
        for row in out[0][1].table.grid
        for c in row
    ]
    assert texts[:8] == ["0", None, "1", None, "2", None, "3", "r3"]


# ---------------------------------------------------------------------------
# Dead end 2: row coverage >= 0.5 of the longer half as a pairing gate.
#
# It silences DMG 317 (where the 57-row left half pairs with a 14-row right
# half) but split 11 correct merges: DMG 287 -> 298 tables, the NPC tables back
# into two, Complete Divine's 48-row deity table -> 24x2 + 40x4, Savage Species
# 54x20 -> 46x11. Coverage cannot tell a continuation from a fragment.


def test_dead_end_coverage_gate_would_split_a_real_continuation():
    """A 57-row half pairing with a 14-row section half is still a merge."""
    left = TableBlock(
        bbox=(70, 80, 330, 700),
        detector="text",
        grid=_tb([[(str(r), 70, 90)] for r in range(57)], pitch=10.8).grid,
    )
    right = TableBlock(
        bbox=(340, 80, 380, 230),
        detector="text",
        grid=_tb(
            [[(f"r{r}", 340, 380)] for r in range(14)], pitch=10.8
        ).grid,
    )
    # The rejected gate: rows covered / rows of the longer half.
    coverage = min(left.nrows, right.nrows) / max(left.nrows, right.nrows)
    assert coverage < 0.5, "this fixture no longer models the rejected coverage gate"

    out, _moved = stitch_straddle_halves(
        [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))],
        GUTTER,
    )
    assert len(out) == 1
    tb = out[0][1].table
    assert tb.ncols == 2 and tb.nrows == 57
    # The right half fills its 14 printed rows and leaves the other 43 empty,
    # rather than shifting its rows onto the left half's numbering.
    filled = [r for r in range(tb.nrows) if tb.grid[r][1] is not None]
    assert filled == list(range(14))


# ---------------------------------------------------------------------------
# Dead end 3: promoting rows by segment count, or by `>= fullest`.
#
# Both promote footnotes: a note set under the grid breaks into as many
# segments as a row does (its leader gaps do that). The working rule is exactly
# one cell deeper than the table's own rows, every cell <= 3 words, and the
# starts on positions the rows repeat.


def test_dead_end_segment_count_promotes_a_footnote_as_a_row():
    """A footnote as deep as a row is still prose: promotion is not by count.

    The rejected promotion was "promote a line whose segment count is at least
    the fullest row's". A note set under the grid looks like that: lowercase
    prose whose leader gaps break it into as many cells as a row. The shipped
    rule promotes a line one cell DEEPER than the rows, with <=3 words per cell
    and its cell starts on positions the rows repeat. A note that is merely as
    deep fails the "one deeper" test, so it folds into the row above it.
    """
    rows = [
        _line(["d%", "01-25", "Trap", "CR"], [70, 120, 180, 300], 80.0),
        _line(["01-50", "1", "spear", "2"], [70, 120, 180, 300], 90.0),
        _line(["51-75", "2", "axe", "3"], [70, 120, 180, 300], 100.0),
        _line(["76-00", "3", "sword", "4"], [70, 120, 180, 300], 110.0),
    ]
    # Lowercase prose broken by the same gaps: four segments, like a row.
    note = Line(
        [
            _w("a", 70, 76, 120.0),
            _w("note", 120, 148, 120.0),
            _w("about", 180, 208, 120.0),
            _w("this", 300, 320, 120.0),
        ]
    )

    segs = [_segments(ln, 10.8) for ln in [*rows, note]]
    fullest = max(len(s) for s in segs)
    assert [len(s) for s in segs] == [4, 4, 4, 4, 4], (
        "fixture: the note is as deep as a row"
    )
    # `>= fullest` holds for the note, so the rejected rule promotes it to a row.
    assert len(segs[4]) >= fullest

    # The shipped rule does not: it is not one cell deeper, so it is a
    # continuation line and folds into the row above it - four rows, not five.
    result = _aligned_from_lines([*rows, note])
    assert result is not None
    assert result.table.nrows == 4, "the footnote folded instead of becoming a row"
    # The note's words ride into the cells of the row above: each cell of the
    # last row keeps its value and gains the note's word in the same column.
    assert _cells(result.table.grid[-1]) == ["76-00 a", "3 note", "sword about", "4 this"]


# ---------------------------------------------------------------------------
# Dead end 4: gating the `deep` row promotion alone.
#
# Gating `deep` changed the damaged pages not at all: the collateral came from
# the straddle truncation and the relaxed column-use guard, both gated on the
# same `seam` flag. `seam` is set from the page's band, so the band is what
# toggles them - not the `deep` flag.


def test_dead_end_the_band_gates_the_rules_not_the_deep_flag():
    """The same block is refused without a band and accepted under one."""
    # Four columns, but `Special` is printed on the 1st-level row only. Without a
    # band the column-use guard demands two users per column and rejects the
    # block; under a band (`seam`) the relaxed guard admits it.
    lines = [
        _line(["Level", "Base", "Fort", "Special"], [35, 62, 110, 200], 80.0),
        _line(["1st", "+0", "+2", "Turn undead"], [35, 62, 110, 200], 90.0),
        _line(["2nd", "+1", "+3"], [35, 62, 110], 100.0),
        _line(["3rd", "+2", "+3"], [35, 62, 110], 110.0),
        _line(["4th", "+3", "+3"], [35, 62, 110], 120.0),
    ]
    band = (35.0, 190.0)  # every line crosses it at least twice; the block spans it
    assert sum(1 for ln in lines if ln.x1 > band[0] + 1.0 and ln.x0 < band[1] - 1.0) >= 2

    without = _aligned_from_lines(lines)
    assert without is None, "without a band the single-user column rejects the block"
    with_band = _aligned_from_lines(lines, band=band)
    assert with_band is not None, "with a band the same block is a table"
    assert with_band.table.ncols == 4


# ---------------------------------------------------------------------------
# Dead end 5: grouping column starts in line order.
#
# The starts must be sorted before chaining a distance test. In line order the
# first start of the next line down (35) is further left than the last start of
# the line before it (110), so the chained test sees `35 - 110 <= 2.5` and welds
# the two columns' starts together. The `common` starts that the deep-row
# promotion needs then collapse, so a real row stops being promoted and folds
# into the row above it. (Measured on the real tables: 330 starts -> 1 group.)


def test_dead_end_line_order_chain_collapses_column_starts():
    """Sorted, the starts group into columns; in line order they collapse."""
    lines = [
        _line(["Level", "Base", "Fort"], [35, 62, 110], 80.0),
        _line(["1st", "+0", "+2"], [35, 62, 110], 90.0),
        _line(["2nd", "+1", "+3"], [35, 62, 110], 100.0),
        _line(["3rd", "+2", "+3"], [35, 62, 110], 110.0),
        # Lowercase opener, one cell deeper than the rows, aligned on their starts:
        # the shipped promotion admits it as a row of its own.
        _line(["and", "+3", "+3", "extra"], [35, 62, 110, 180], 120.0),
    ]
    starts = [x for ln in lines for x, _ in _segments(ln, 10.8)]

    def group(values):
        groups = []
        for x in values:
            if groups and x - groups[-1][-1] <= 2.5:
                groups[-1].append(x)
            else:
                groups.append([x])
        return groups

    assert len(group(sorted(starts))) == 4, "sorted: the page's own column starts"
    # In line order the chained test welds the next line's first start (35) onto
    # the previous line's last start (110): 35 - 110 <= 2.5. The groups are not
    # the columns - one holds two different columns' starts, so no start repeats
    # three times in one group and `common` is empty.
    chained = group(starts)
    assert len(chained) != 4
    assert [110.0, 35.0] in chained
    assert not any(len(g) >= 3 for g in chained), "no start is confirmed by 3 lines"
    assert any(len(g) >= 3 for g in group(sorted(starts)))

    # Shipped: the deep row is promoted, so the grid has five rows.
    result = _aligned_from_lines(lines, band=(35.0, 190.0))
    assert result is not None
    assert result.table.nrows == 5
    assert _cells(result.table.grid[-1]) == ["and", "+3", "+3 extra"]


# ---------------------------------------------------------------------------
# Dead end 6: cutting a straddling span into touching pieces.
#
# A header label that wraps across two columns is printed as one wide segment.
# Ending it exactly at the repeated start (STRADDLE_PULL = 0) leaves the pieces
# touching, and the column clustering - which welds spans within 2.0pt - re-joins
# them on the very next start: the grid comes out one column short, with the wide
# label welded to its neighbour. Pulling the end back by STRADDLE_PULL keeps the
# gap open.


def test_dead_end_touching_pieces_are_rejoined_but_pull_is_not(monkeypatch):
    """STRADDLE_PULL must stay positive: at 0 the cut pieces weld back together."""
    lines = [
        _line(["Level", "Base", "Fort", "Special"], [35, 62, 110, 200], 80.0),
        _line(["1st", "+0", "+2", "Turn undead"], [35, 62, 110, 200], 90.0),
        _line(["2nd", "+1", "+3"], [35, 62, 110], 100.0),
        _line(["3rd", "+2", "+3"], [35, 62, 110], 110.0),
        _line(["4th", "+3", "+3"], [35, 62, 110], 120.0),
    ]
    assert STRADDLE_PULL > 2.0, "the pull must clear the 2.0pt clustering weld"

    # Shipped: the wide header segment is cut and pulled back, four columns.
    shipped = _aligned_from_lines(lines, band=(35.0, 190.0))
    assert shipped is not None
    assert shipped.table.ncols == 4
    assert _cells(shipped.table.grid[0]) == ["Level", "Base", "Fort", "Special"]

    # The dead end, revived: pull the end back to the repeated start instead.
    monkeypatch.setattr("pdf2md.tables.STRADDLE_PULL", 0.0)
    revived = _aligned_from_lines(lines, band=(35.0, 190.0))
    assert revived is not None
    assert revived.table.ncols == 3
    assert _cells(revived.table.grid[0]) == ["Level Base", "Fort", "Special"], (
        "with pull 0 the cut header welds to the column it was cut from"
    )


# ---------------------------------------------------------------------------
# Dead end 7: detecting leader rules via w.hidden.
#
# PHB 72's leader dashes are ordinary glyphs, not hidden rules, so a check on
# `w.hidden` never fires. The rule that decides what a leader is lives in
# `is_ornament`: a run of six or more dash-like characters. A row of single
# dashes set one cell apart is not that run, so each stays an ordinary visible
# glyph and no `w.hidden` test can find the leader.


def test_dead_end_leader_rules_are_ordinary_glyphs_not_hidden():
    """The dashes in `---- New Attitude ----` are visible glyphs, not a hidden rule."""
    from pdf2md.text import is_ornament

    # Extracted one word per printed dash: the book prints a leader, but the
    # extractor gives single em-dashes, none of which is a run of six.
    dashes = [_w("-", 200 + i * 8, 208 + i * 8, 80.0, hidden=False) for i in range(8)]
    assert not any(w.hidden for w in dashes), "no single dash is a hidden rule"
    assert not any(is_ornament(w.text) for w in dashes), (
        "a single dash is an ordinary glyph, not an ornament run"
    )
    # The same leader, set as one run of text, DOES become a hidden rule - which
    # is why a `w.hidden` check cannot separate the two readings.
    run = _w("-" * 20, 170, 315, 84.0, hidden=True)
    assert is_ornament(run.text)
    assert run.hidden


# ---------------------------------------------------------------------------
# A note on the one dead end that is a code comment, not a behaviour:
# the frames-as-header-veto rejection is pinned by `test_frames.py`; see its
# docstring for the measurement. Nothing to re-assert here.


def test_dead_end_list_is_complete_and_names_each_rule():
    """Guard against a dead end being dropped from HANDOFF.md without a test."""
    from pathlib import Path

    handoff = (Path(__file__).resolve().parent.parent / "HANDOFF.md").read_text(
        encoding="utf-8"
    )
    dead = handoff.split("## Dead ends", 1)[1].split("## Environment", 1)[0]
    phrases = {
        "Vertical-extent overlap": "vertical_overlap",
        "Row coverage": "coverage_gate",
        "segment count": "segment_count_promotes",
        "Gating the `deep` row promotion alone": "the_band_gates",
        "line** order": "line_order_chain",
        "touching pieces": "touching_pieces",
        "`w.hidden`": "leader_rules_are_ordinary",
    }
    tests = {
        name
        for name in globals()
        if name.startswith("test_dead_end_") and callable(globals()[name])
    }
    for phrase, marker in phrases.items():
        assert phrase in dead, f"dead-end entry missing from HANDOFF.md: {phrase!r}"
        assert any(marker in name for name in tests), (
            f"no dead-end test covers the HANDOFF entry {phrase!r} (expected {marker!r})"
        )
    # No two entries may be pinned by the same test, or one rule would be lost
    # when the other's test was rewritten.
    owners = [
        next(name for name in tests if marker in name) for marker in phrases.values()
    ]
    assert len(set(owners)) == len(phrases), owners
