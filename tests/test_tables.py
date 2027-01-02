"""Unit tests for table detection, guards and rendering (pdf2md.tables)."""

import logging

import pytest

from pdf2md.tables import (
    AlignedResult,
    Cell,
    TableBlock,
    _build,
    _is_continuation,
    _segments,
    find_aligned_tables,
    find_ruled_tables,
    render_table,
    stitch_straddle_halves,
)
from pdf2md.text import Line, Word


def _w(text, x0, x1, top, size=9.0):
    return Word(text=text, x0=x0, x1=x1, top=top, bottom=top + size, size=size)


def _row_line(cells, top, side=0):
    """One line of a table row: ``cells`` is a list of (text, x0, x1)."""
    return Line([_w(text, x0, x1, top) for text, x0, x1 in cells], side=side)


# ---------------------------------------------------------------- _segments

def test_segments_split_at_wide_gaps():
    ln = Line([_w("A", 0, 20, 0), _w("B", 24, 44, 0), _w("C", 100, 120, 0)])
    assert _segments(ln, gutter=10.8) == [(0, 44), (100, 120)]


def test_segments_keep_narrow_gaps_together():
    ln = Line([_w("A", 0, 20, 0), _w("B", 24, 44, 0)])
    assert _segments(ln, gutter=10.8) == [(0, 44)]


# ------------------------------------------------------- find_aligned_tables

def _aligned_table_lines():
    return [
        _row_line([("Level", 10, 40), ("Gold", 100, 130)], 100.0),
        _row_line([("1st", 10, 40), ("10", 100, 130)], 114.0),
        _row_line([("2nd", 10, 40), ("20", 100, 130)], 128.0),
    ]


def test_aligned_table_detected_and_rendered():
    lines = _aligned_table_lines()
    res = find_aligned_tables(lines, body=9.0)
    assert len(res) == 1
    tb = res[0].table
    assert (tb.nrows, tb.ncols) == (3, 2)
    assert res[0].line_ids == {id(ln) for ln in lines}
    md = render_table(tb, lambda marker: None)
    assert "| Level | Gold |" in md
    assert "| 1st | 10 |" in md
    assert "| 2nd | 20 |" in md


def test_ragged_columns_are_not_a_table():
    # Three two-segment lines whose second segments share no alignment:
    # every "column" is used by a single row, so nothing is a table.
    lines = [
        _row_line([("A", 10, 40), ("B", 100, 130)], 100.0),
        _row_line([("C", 12, 42), ("D", 300, 330)], 114.0),
        _row_line([("E", 10, 40), ("F", 500, 530)], 128.0),
    ]
    assert find_aligned_tables(lines, body=9.0) == []


def test_long_cells_are_not_a_table():
    sentence = "one two three four five six seven eight nine ten eleven twelve"
    lines = [
        _row_line([(sentence, 10, 190), ("x", 240, 250)], 100.0),
        _row_line([(sentence, 10, 190), ("y", 240, 250)], 114.0),
        _row_line([(sentence, 10, 190), ("z", 240, 250)], 128.0),
    ]
    assert find_aligned_tables(lines, body=9.0) == []


def test_bulleted_first_column_is_not_a_table():
    lines = [
        _row_line([("•", 10, 16), ("Satisfaction rose by four points", 100, 190)], 100.0),
        _row_line([("•", 10, 16), ("Response rates were higher overall", 100, 190)], 114.0),
    ]
    assert find_aligned_tables(lines, body=9.0) == []


# ------------------------------------------------------------- render_table

def _grid_with_colspan():
    wide = Cell(bbox=(0, 0, 100, 10), row=0, col=0, colspan=2)
    wide.lines = [Line([_w("Wide", 0, 90, 0)])]
    left = Cell(bbox=(0, 10, 50, 20), row=1, col=0)
    left.lines = [Line([_w("L", 0, 10, 10)])]
    right = Cell(bbox=(50, 10, 100, 20), row=1, col=1)
    right.lines = [Line([_w("R", 50, 60, 10)])]
    return TableBlock(bbox=(0, 0, 100, 20), detector="text", grid=[[wide, wide], [left, right]])


def test_render_table_uses_html_for_spans():
    md = render_table(_grid_with_colspan(), lambda marker: None)
    assert md.startswith("<table>")
    assert '<th colspan="2">Wide</th>' in md
    assert "<td>L</td>" in md and "<td>R</td>" in md
    assert md.rstrip().endswith("</table>")


def test_render_table_escapes_pipes_in_cells():
    lines = [
        _row_line([("A|B", 10, 40), ("C", 100, 130)], 100.0),
        _row_line([("1|2", 10, 40), ("3", 100, 130)], 114.0),
    ]
    (res,) = find_aligned_tables(lines, body=9.0)
    md = render_table(res.table, lambda marker: None)
    assert "| A\\|B | C |" in md
    assert "| 1\\|2 | 3 |" in md


def test_fill_ratio_counts_spans():
    tb = _grid_with_colspan()
    assert tb.fill_ratio() == 1.0
    # An extra empty spacer row adds nothing: its cell is empty and the other
    # grid position holds no cell at all.
    spacer = Cell(bbox=(0, 20, 50, 30), row=2, col=0)
    tb.grid = [*tb.grid, [spacer, None]]
    assert tb.fill_ratio() == pytest.approx(4 / 6)


# --------------------------------------------------------- find_ruled_tables

def test_ruled_table_detection_failure_degrades_and_logs(caplog):
    class BoomPage:
        page_number = 7

        def find_tables(self, settings):
            raise RuntimeError("malformed content stream")

    with caplog.at_level(logging.DEBUG, logger="pdf2md.tables"):
        assert find_ruled_tables(BoomPage(), [], body=9.0) == []
    assert any(
        r.levelno == logging.DEBUG and "ruled-table detection failed on page 7" in r.getMessage()
        for r in caplog.records
    )


def test_render_table_gives_a_single_row_no_header():
    """A lone row is data: GFM would print a bare header line, HTML a <th>."""
    left = Cell(bbox=(0, 0, 50, 10), row=0, col=0)
    left.lines = [Line([_w("Gather Information", 0, 45, 0)])]
    right = Cell(bbox=(50, 0, 100, 10), row=0, col=1)
    right.lines = [Line([_w("Handle Animal", 50, 95, 0)])]
    tb = TableBlock(bbox=(0, 0, 100, 10), detector="text", grid=[[left, right]])
    md = render_table(tb, lambda marker: None)
    assert md.startswith("<table>")
    assert "<th" not in md and "| --- |" not in md
    assert "<td>Gather Information</td>" in md and "<td>Handle Animal</td>" in md


def test_label_column_cell_reads_labels_not_column_names():
    """The label-column test looks at a cell's opening line only.

    A stat-block row can absorb the paragraph printed beneath it, leaving
    "Level Adjustment:" plus prose in one cell; the column is still a label
    column, so the table must not be handed a header row.
    """
    from pdf2md.tables import _label_column_cell

    label = Cell(bbox=(0, 0, 60, 10), row=0, col=0)
    label.lines = [Line([_w("Attack:", 0, 40, 0)])]
    absorbed = Cell(bbox=(0, 12, 60, 40), row=1, col=0)
    absorbed.lines = [
        Line([_w("Level Adjustment:", 0, 90, 12)]),
        Line([_w("of the Dungeon Master's Guide, once the creature has", 0, 250, 24)]),
    ]
    wrapped = Cell(bbox=(0, 44, 60, 56), row=2, col=0)
    wrapped.lines = []
    column_name = Cell(bbox=(0, 0, 60, 10), row=0, col=1)
    column_name.lines = [Line([_w("Speed", 0, 40, 0)])]
    assert _label_column_cell(label)
    assert _label_column_cell(absorbed)
    assert _label_column_cell(wrapped)  # empty cell under a label: a wrapped value
    assert not _label_column_cell(column_name)


# ------------------------------------------------- straddling table halves

GUTTER = (315.0, 337.0)  # the band a two-column page reads as its gutter


def _tb(rows, top0=80.0, step=10.0):
    """A text-detected grid: ``rows`` is a list of rows of (text, x0, x1)."""
    grid, origins = [], []
    for r, row in enumerate(rows):
        top = top0 + r * step
        cells = []
        for c, (text, x0, x1) in enumerate(row):
            words = [_w(text, x0, x1, top)] if text else []
            cell = Cell(bbox=(x0, top, x1, top + step), row=r, col=c,
                        lines=[Line(words, side=0)])
            cells.append(cell)
            origins.append(cell)
        grid.append(cells)
    bbox = (
        min(c.bbox[0] for c in origins),
        min(c.bbox[1] for c in origins),
        max(c.bbox[2] for c in origins),
        max(c.bbox[3] for c in origins),
    )
    return TableBlock(bbox=bbox, detector="text", grid=grid)


def _cell_texts(tb):
    return [
        " / ".join(" ".join(w.text for w in ln.words) for ln in c.lines) if c else None
        for row in tb.grid
        for c in row
    ]


def test_stitch_joins_the_halves_of_one_wide_table():
    left = _tb([[("Score", 70, 90), ("Mod", 120, 150)],
                [("1", 70, 78), ("–5", 120, 138)],
                [("2–3", 70, 88), ("–4", 120, 138)],
                [("4–5", 70, 88), ("–3", 120, 138)]])
    # The left half's ink reaches 350, inside the band: the boundary that cut it
    # is a table column gap, not the page gutter.
    left = TableBlock(bbox=(70, 80, 350, 120), detector="text", grid=left.grid)
    right = _tb([[("4th", 340, 360), ("5th", 400, 420)],
                 [("", 340, 360), ("—", 400, 420)],
                 [("—", 340, 360), ("—", 400, 420)],
                 [("—", 340, 360), ("—", 400, 420)]])
    right = TableBlock(bbox=(340, 80, 420, 120), detector="text", grid=right.grid)
    found = [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))]
    out, moved = stitch_straddle_halves(found, GUTTER)
    assert len(out) == 1
    tb = out[0][1].table
    assert (tb.nrows, tb.ncols) == (4, 4)
    assert tb.bbox[0] == 70 and tb.bbox[2] == 420
    assert out[0][1].line_ids == {1, 2}
    assert moved == set()
    # the right half's columns were renumbered onto the merged grid
    assert [c.col for row in tb.grid for c in row if c] == [0, 1, 2, 3] * 4


def test_stitch_leaves_side_by_side_tables_alone():
    left = _tb([[("d6", 70, 90), ("dc", 120, 150)],
                [("1", 70, 78), ("2", 120, 138)],
                [("2", 70, 78), ("3", 120, 138)],
                [("3", 70, 78), ("5", 120, 138)]])
    left = TableBlock(bbox=(70, 80, 311, 120), detector="text", grid=left.grid)
    right = _tb([[("size", 338, 360), ("speed", 400, 420)],
                [("M", 338, 348), ("30", 400, 420)],
                [("M", 338, 348), ("20", 400, 420)],
                [("L", 338, 348), ("50", 400, 420)]])
    right = TableBlock(bbox=(338, 80, 578, 120), detector="text", grid=right.grid)
    found = [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))]
    out, _moved = stitch_straddle_halves(found, GUTTER)
    assert [r.table.ncols for _, r in out] == [2, 2]  # two tables, both kept


def test_stitch_pairs_rows_by_baseline_not_by_index():
    left = _tb([[(str(r), 70, 90)] for r in range(6)])
    left = TableBlock(bbox=(70, 80, 330, 140), detector="text", grid=left.grid)
    right = _tb([[(f"r{r}", 340, 380)] for r in (3, 4, 5, 6)], top0=110.0)
    right = TableBlock(bbox=(340, 110, 380, 145), detector="text", grid=right.grid)
    found = [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))]
    out, _moved = stitch_straddle_halves(found, GUTTER)
    tb = out[0][1].table
    assert tb.ncols == 2
    texts = _cell_texts(tb)
    # the half that starts at the fourth printed row fills that row, not the first
    assert texts[:8] == ["0", None, "1", None, "2", None, "3", "r3"]
    assert texts[8:14] == ["4", "r4", "5", "r5", None, "r6"]  # and a row only one half has is kept


def test_merged_cell_overflow_is_spread_over_the_rows_it_was_set_over():
    left = _tb([[(str(r), 70, 90)] for r in range(6)])
    left = TableBlock(bbox=(70, 80, 330, 140), detector="text", grid=left.grid)
    right = _tb([[("4th", 340, 360)], [("—", 340, 360)], [("—", 340, 360)]])
    # one right-hand cell holding the header plus the merged cell's line, repeated
    head = right.grid[0][0]
    head.lines = [head.lines[0], Line([_w("can't cast", 340, 420, 90)], side=1),
                  Line([_w("can't cast", 340, 420, 100)], side=1),
                  Line([_w("can't cast", 340, 420, 110)], side=1)]
    right = TableBlock(bbox=(340, 80, 420, 150), detector="text", grid=right.grid)
    found = [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))]
    out, _moved = stitch_straddle_halves(found, GUTTER)
    texts = _cell_texts(out[0][1].table)
    # one copy per printed row it was set over; the header keeps its own label
    assert texts[1] == "4th / can't cast"
    assert [texts[i] for i in (3, 5)] == ["—"] * 2
    assert [texts[i] for i in (7, 9)] == ["can't cast"] * 2
    assert texts[11] is None


def test_header_band_follows_the_stitched_table(capsys):
    left = _tb([[("Score", 70, 90), ("Mod", 120, 150)],
                [("1", 70, 78), ("–5", 120, 138)],
                [("2–3", 70, 88), ("–4", 120, 138)],
                [("4–5", 70, 88), ("–3", 120, 138)]])
    left = TableBlock(bbox=(70, 80, 350, 120), detector="text", grid=left.grid)
    right = _tb([[("4th", 340, 360)], [("—", 340, 360)], [("—", 340, 360)],
                 [("—", 340, 360)]])
    right = TableBlock(bbox=(340, 80, 360, 120), detector="text", grid=right.grid)
    band = Line([_w("Bonus", 340, 380, 70), _w("Spells", 384, 420, 70)], side=1)
    prose = Line([_w("the rest of the sentence.", 340, 470, 60)], side=1)
    found = [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))]
    out, moved = stitch_straddle_halves(found, GUTTER, [band, prose], body=9.0)
    assert moved == {id(band)}  # the label travels with the table; prose stays
    assert out[0][1].caption.startswith("Bonus Spells")


def test_overrunning_word_stays_in_a_text_table():
    cells = [(70, 80, 110, 90), (110, 80, 150, 90), (70, 90, 110, 100), (110, 90, 150, 100)]
    words = [_w("Score", 72, 95, 82), _w("Mod", 112, 130, 82), _w("1", 72, 78, 92),
             _w("can't", 155, 185, 92)]  # past the grid's right edge
    tb = _build(cells, words, 9.0, "text")
    assert "can't" in " ".join(_cell_texts(tb))
    assert _build(cells, words, 9.0, "lines") is not None
    assert "can't" not in " ".join(_cell_texts(_build(cells, words, 9.0, "lines")))


def test_blank_grid_position_is_an_empty_gfm_cell():
    """A stitched table's rows are not all filled; GFM can say so, HTML cannot."""
    a = Cell(bbox=(0, 0, 40, 10), row=0, col=0, lines=[Line([_w("Score", 0, 40, 0)], side=0)])
    b = Cell(bbox=(40, 0, 90, 10), row=0, col=1, lines=[Line([_w("Mod", 40, 90, 0)], side=0)])
    c = Cell(bbox=(0, 10, 40, 20), row=1, col=0, lines=[Line([_w("1", 0, 40, 10)], side=0)])
    tb = TableBlock(bbox=(0, 0, 90, 20), detector="text", grid=[[a, b], [c, None]])
    assert render_table(tb, lambda marker: None) == "| Score | Mod |\n| --- | --- |\n| 1 |  |"


def test_html_cells_keep_apostrophes():
    tb = _grid_with_colspan()
    tb.grid[0][0].lines = [Line([_w("Bear's", 0, 40, 0), _w("Endurance", 44, 90, 0)], side=0)]
    md = render_table(tb, lambda marker: None)
    assert "Bear's Endurance" in md and "&#x27;" not in md


# ------------------------------------------- merged cells cut by the page seam
#
# Geometry measured from Player's Handbook page 8, Table 1-1: Ability Modifiers
# and Bonus Spells. Twelve columns run the full text width, so the page is read as
# two fragments; the print puts one merged cell - "Can't cast spells tied to this
# ability" - across the ten spell columns, with a leader rule drawn through it.

def _rule(x0, x1, top, char="\u2014", count=20):
    """A typographic leader rule: ink that shapes the cell and prints nothing."""
    return Word(text=char * count, x0=x0, x1=x1, top=top, bottom=top + 9.0,
                size=9.0, hidden=True)


def _said(tb, r, c):
    """Rendered text of one merged-grid cell, rules skipped as output would be."""
    cell = tb.grid[r][c]
    if cell is None:
        return None
    return " ".join(w.text for ln in cell.lines for w in ln.words if not w.hidden)


def test_stitch_rejoins_a_phrase_the_seam_cut_in_two():
    """One printed merged cell, cut by the page column, comes back as one cell."""
    def row(top, score, mod, can, cast):
        def cell(col, x0, x1, *ws):
            return Cell(bbox=(x0, top, x1, top + 10), row=0, col=col,
                        lines=[Line(list(ws))] if ws else [])
        left = [
            cell(0, 75, 106, _w(score, 75, 79, top)),
            cell(1, 106, 161, _w(mod, 131, 139, top)),
            cell(2, 161, 198),                     # inside the merged span: no ink
            cell(3, 198, 240),
            # the leader rule is the merged cell's left border: it starts at x170
            cell(4, 240, 305, _rule(170, 315, top)),
            cell(5, 305, 319, _w(can, 317, 334, top)),
        ]
        right = [
            cell(0, 354, 383, _w("cast", 336, 350, top), _w("spells", 352, 371, top)),
            cell(1, 383, 425, _rule(433, 578, top)),
        ]
        return left, right

    lrows, rrows = [], []
    for k, top in enumerate((84.0, 94.0, 104.0)):
        lf, rf = row(top, str(k + 1), "\u20135", "Can\u2019t", "cast")
        for c in lf + rf:
            c.row = k
        lrows.append(lf)
        rrows.append(rf)
    lt = TableBlock(bbox=(75, 84.0, 319, 114.0), detector="text", grid=lrows)
    rt = TableBlock(bbox=(354, 84.0, 425, 114.0), detector="text", grid=rrows)
    found = [((0, 0), AlignedResult(lt, {1})), ((0, 1), AlignedResult(rt, {2}))]
    out, _moved = stitch_straddle_halves(found, GUTTER)
    assert len(out) == 1
    tb = out[0][1].table
    assert (tb.nrows, tb.ncols) == (3, 8)
    for r in range(3):
        # one phrase in one cell, at the column the leader rule stands in - the
        # print's merged cell starts at x170, inside the "0" column.
        assert _said(tb, r, 2) == "Can\u2019t cast spells"
        assert _said(tb, r, 5) == ""   # the seam's left fragment: emptied
        assert _said(tb, r, 6) == ""   # the seam's right fragment: emptied


def test_stitch_keeps_two_values_the_seam_divides():
    """A number either side of the gutter is two cells, not a cut phrase."""
    lt = _tb([[(str(k), 70, 90), (str(k + 1), 300, 336)] for k in range(3)])
    rt = _tb([[("7", 320, 330), ("8", 380, 390)] for _ in range(3)])
    out, _moved = stitch_straddle_halves([((0, 0), AlignedResult(lt, {1})),
                                          ((0, 1), AlignedResult(rt, {2}))], GUTTER)
    tb = out[0][1].table
    assert [(_said(tb, 0, c) or "") for c in range(4)] == ["0", "1", "7", "8"]


def test_continuation_uses_repetition_to_spread_a_merged_value():
    prev = "Score Modifier 0 1st 2nd 3rd"
    # Table 1-1 prints its merged cell's text once for every row it spans, so
    # `repeated` is what reaches this predicate: each copy is a row of its own.
    assert not _is_continuation("cast spells tied to this ability", prev, True, True)
    # A tail the block prints once folds even when it hangs left of the line above
    # it: the cleric table on Player's Handbook p31 hangs 37.5pt and loses its rows
    # if the fold is refused, so the predicate must not consult x0 at all.
    assert _is_continuation("undead 3 1+1", prev, True, False)
    # A paragraph's hanging indent inside a cell: Unearthed Arcana p6 sets "The
    # following cultural" at x126 and its wrap "attributes are common" at x117.
    assert _is_continuation("attributes are common", "The following cultural", True)
    # A stat block's wrapped value: indented to the right of the line above.
    assert _is_continuation("dex 13, con 14", "Abilities: Str 12,", True)
    # "etc. . . ." under a grid is the book saying the table continues.
    assert not _is_continuation("etc. . . .", "44–45 +17", True)


# ------------------------------------------------- sectioned table halves

def _sectioned_fixture():
    """The DMG's Table 1-1 shape: one left half, four right halves.

    Each section is headed again: its title, the `Total` set over the
    population column, then the column labels. The left half arrives as one
    grid with all four sections in it; each right half arrives on its own. The
    two halves of a section share their printed row baselines.
    """
    cols_left = [75, 200, 236, 251, 270, 289, 308, 328]
    cols_right = [352, 371, 391, 412, 431, 454, 475, 493, 516, 537]
    titles = ["Low Population", "Average Population", "High Population", "Special"]
    rows_per = [13, 11, 17, 6]

    def cells(texts, xs):
        return [(t, x, x + 10.0) for t, x in zip(texts, xs)]

    left_rows = []
    for k, (title, n) in enumerate(zip(titles, rows_per)):
        if k:
            left_rows.append([(title, 75, 180)] + [("", x, x) for x in cols_left[1:]])
            left_rows.append([("", 75, 200), ("Total", 200, 236)]
                             + [("", x, x) for x in cols_left[2:]])
        left_rows.append(cells(
            ["District Type", "Pop.", "Bbn", "Brd", "Clr", "Drd", "Ftr", "Mnk"], cols_left))
        for i in range(n):
            left_rows.append(cells(
                [f"kind {k}-{i}", "350", "—", "2", "3", "—", "8", "—"], cols_left))

    left = _tb(left_rows, top0=80.0, step=10.0)
    left = TableBlock(bbox=(75, 80, 344, 80 + 57 * 10), detector="text", grid=left.grid)

    # The header row of each section, in the left grid, sets the right half's
    # printed top: the two halves of a section sit on the same baselines.
    header_rows = [0, 16, 30, 50]
    rights = []
    for n, hdr in zip(rows_per, header_rows):
        rrows = [cells(["Pal", "Rgr", "Rog", "Sor", "Wiz", "Adp", "Ari", "Com", "Exp", "War"],
                       cols_right)]
        for _i in range(n):
            rrows.append(cells(["1", "—", "8", "2", "3", "2", "10", "232", "30", "48"],
                               cols_right))
        rights.append(_tb(rrows, top0=80.0 + hdr * 10.0, step=10.0))
    return left, rights


def test_sections_are_split_and_paired_with_their_own_halves():
    """A table printed in sections pairs each section with its own right half."""
    left, rights = _sectioned_fixture()
    assert (left.ncols, left.nrows) == (8, 57)
    assert [r.nrows for r in rights] == [14, 12, 18, 7]

    found = [((0, 0), AlignedResult(left, {1}))]
    found += [((0, 1), AlignedResult(r, {10 + i})) for i, r in enumerate(rights)]
    out, _moved = stitch_straddle_halves(found, GUTTER)

    assert len(out) == 4, f"expected four stitched sections, got {len(out)}"
    shapes = [(r.table.ncols, r.table.nrows) for _, r in out]
    assert shapes == [(18, 14), (18, 12), (18, 18), (18, 7)]
    # Every section keeps its own caption and its own header row, and the
    # right-hand labels are no longer lost.
    assert [r.caption for _, r in out] == [
        "", "Average Population", "High Population", "Special"]
    for _g, r in out:
        header = _cell_texts(r.table)[:18]
        assert header[0] == "District Type"
        assert header[-10:] == ["Pal", "Rgr", "Rog", "Sor", "Wiz",
                                "Adp", "Ari", "Com", "Exp", "War"]


def test_section_halves_are_not_emitted_twice():
    """The right halves are consumed by the stitch, not emitted beside it."""
    left, rights = _sectioned_fixture()
    found = [((0, 0), AlignedResult(left, {1}))]
    found += [((0, 1), AlignedResult(r, {10 + i})) for i, r in enumerate(rights)]
    out, _moved = stitch_straddle_halves(found, GUTTER)
    assert all(r.table.ncols == 18 for _, r in out)
    assert not any(r.table.ncols == 10 for _, r in out)


def test_a_table_without_repeated_headers_is_not_split():
    """A plain stitched table still pairs as one, not as sections."""
    left = _tb([[("Score", 70, 90), ("Mod", 120, 150)],
                [("1", 70, 78), ("–5", 120, 138)],
                [("2–3", 70, 88), ("–4", 120, 138)],
                [("4–5", 70, 88), ("–3", 120, 138)]])
    left = TableBlock(bbox=(70, 80, 350, 120), detector="text", grid=left.grid)
    right = _tb([[("4th", 340, 360), ("5th", 400, 420)],
                 [("", 340, 360), ("—", 400, 420)],
                 [("—", 340, 360), ("—", 400, 420)],
                 [("—", 340, 360), ("—", 400, 420)]])
    right = TableBlock(bbox=(340, 80, 420, 120), detector="text", grid=right.grid)
    found = [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))]
    out, _moved = stitch_straddle_halves(found, GUTTER)
    assert len(out) == 1
    assert (out[0][1].table.nrows, out[0][1].table.ncols) == (4, 4)


def test_a_repeated_header_with_one_right_half_is_not_split():
    """A table that repeats its header on a continued page is one table.

    Page 239 of the DMG prints two scroll tables side by side; the left one
    repeats its header in the second half of the page. It has a right
    neighbour, but only one, and both of its halves would compete for it. The
    split is for a table printed in sections across the gutter, where each
    section has a right half of its own.
    """
    left_rows = [
        [("d%", 44, 60), ("Spell", 70, 120), ("Market Price", 130, 188)],
    ]
    for i in range(15):
        left_rows.append([(f"{i:02d}", 44, 60), (f"spell {i}", 70, 120), ("25 gp", 130, 188)])
    left_rows.append([("d%", 44, 60), ("Spell", 70, 120), ("Market Price", 130, 188)])
    for i in range(15, 31):
        left_rows.append([(f"{i:02d}", 44, 60), (f"spell {i}", 70, 120), ("25 gp", 130, 188)])
    left = _tb(left_rows, top0=400.0, step=10.0)

    right_rows = [[("d%", 210, 226), ("Spell", 240, 300), ("Market Price", 310, 380)]]
    for i in range(32):
        right_rows.append([(f"{i:02d}", 210, 226), (f"other {i}", 240, 300), ("25 gp", 310, 380)])
    right = _tb(right_rows, top0=379.0, step=10.0)

    found = [((0, 0), AlignedResult(left, {1})), ((0, 1), AlignedResult(right, {2}))]
    out, _moved = stitch_straddle_halves(found, (187.0, 212.0))

    # One stitched table - not two sections chasing the same right half.
    assert len(out) == 1, f"expected one table, got {len(out)}"
    assert out[0][1].table.ncols == 6


def test_a_half_table_keeps_its_overrunning_row_with_one_crossing_line():
    """PHB p31: the seam's lone crossing row is a row, not a spanning label.

    The cleric's Table 3-6 is printed across the page gutter, so its right half
    arrives as a block whose first data row is `undead 3 1+1 - - ...`: the tail
    of `Turn or rebuke undead`, set past the column edge and one cell deeper
    than every other row. The block used to reach the seam rule by accident -
    the page's two footnote lines, which the rejoin now reads as notes, also
    crossed the band, so the crossing count was 3. With the footnotes gone the
    count is 1, and without the lone-crossing rule the `undead` row is folded
    into the spell-level header and lost.
    """
    band = (226.0, 295.0)
    body = 8.0
    cols = [(295.6 + 20.0 * i, 302.6 + 20.0 * i) for i in range(10)]
    lines = [_row_line([(t, *cols[i]) for i, t in enumerate(
        ("0", "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th"))], 499.6)]
    over = [_w("undead", 258.1, 282.0, 509.9, body)]
    over += [_w(t, *cols[i], 509.9, body) for i, t in enumerate(
        ("3", "1+1", "\u2014", "\u2014", "\u2014", "\u2014", "\u2014",
         "\u2014", "\u2014", "\u2014"))]
    lines.append(Line(over))
    for k, top in enumerate((519.7, 529.7, 539.7, 549.7), start=1):
        lines.append(_row_line([(t, *cols[i]) for i, t in enumerate(
            (str(k + 4), "2+1", "\u2014", "\u2014", "\u2014", "\u2014",
             "\u2014", "\u2014", "\u2014", "\u2014"))], top))
    res = find_aligned_tables(lines, body=body, band=band)
    assert res, "the half-table must still be detected"
    tb = res[0].table
    assert tb.nrows == 6, f"{tb.nrows} rows: the overrunning row was folded into the header"
    md = render_table(tb, lambda marker: None)
    assert "undead 3" in md.splitlines()[2], f"the overrunning label must open its own row:\n{md}"
