"""Unit tests for table detection, guards and rendering (pdf2md.tables)."""

import logging

import pytest

from pdf2md.tables import (
    Cell,
    TableBlock,
    _segments,
    find_aligned_tables,
    find_ruled_tables,
    render_table,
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
