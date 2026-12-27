"""Table detection and rendering.

Two detectors feed one grid model:

* ``lines`` (ruled tables): pdfplumber finds tables bounded by drawn rules.
  Cell boxes come from the rules, so merged cells are preserved.
* ``text`` (borderless tables): lines are split into segments at wide gutters.
  A block of lines is accepted only when its segments form two or more columns
  that several rows share. Prose has one segment per line, so it is not
  mistaken for a table.

Each table is rebuilt as a grid of cells with row/column spans. Simple grids
become GFM pipe tables; tables with spans become HTML ``<table>`` elements,
which GitHub and most Markdown renderers display correctly.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from .text import Line, Word, layout_words, render_line

LINES_SETTINGS = {"vertical_strategy": "lines", "horizontal_strategy": "lines"}
GUTTER_FACTOR = 1.2  # horizontal gap, in body font sizes, that separates two cells
MAX_COLUMNS = 12
MAX_CELL_WORDS = 6  # average words per non-empty cell allowed in a borderless table
# A first column made only of bullets or list numbers means a list, not a table.
LIST_MARKER_RE = re.compile(r"^(?:[•●▪◦·\-–—*]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)])$")


@dataclass
class Cell:
    bbox: tuple
    row: int
    col: int
    rowspan: int = 1
    colspan: int = 1
    lines: list[Line] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not any(ln.words for ln in self.lines)


@dataclass
class TableBlock:
    bbox: tuple
    detector: str  # "lines" or "text"
    grid: list[list[Optional[Cell]]]  # every position points at the cell covering it

    @property
    def nrows(self) -> int:
        return len(self.grid)

    @property
    def ncols(self) -> int:
        return len(self.grid[0]) if self.grid else 0

    def origins(self) -> list[Cell]:
        seen, out = set(), []
        for row in self.grid:
            for cell in row:
                if cell is not None and id(cell) not in seen:
                    seen.add(id(cell))
                    out.append(cell)
        return out

    def fill_ratio(self) -> float:
        total = self.nrows * self.ncols
        filled = sum(c.rowspan * c.colspan for c in self.origins() if not c.empty)
        return filled / total if total else 0.0


@dataclass
class AlignedResult:
    table: TableBlock
    line_ids: set  # id() of every Line consumed by the table


# ---------------------------------------------------------------- ruled tables

def find_ruled_tables(page, words: list[Word], body: float) -> list[TableBlock]:
    """Tables bounded by ruling lines, found by pdfplumber."""
    try:
        found = page.find_tables(table_settings=LINES_SETTINGS)
    except Exception:  # pdfplumber can fail on malformed pages; degrade to plain text
        return []
    out = []
    for t in found:
        cells = [c for c in t.cells if c]
        if not cells:
            continue
        tb = _build(cells, words, body, "lines")
        if tb is not None and tb.ncols >= 2:
            out.append(tb)
    return out


# ------------------------------------------------------------ borderless tables

def find_aligned_tables(lines: list[Line], body: float) -> list[AlignedResult]:
    """Borderless tables: blocks of lines whose segments line up in columns."""
    gutter = GUTTER_FACTOR * body
    segs = [_segments(ln, gutter) for ln in lines]
    results: list[AlignedResult] = []
    for block in _blocks(lines, segs):
        res = _aligned_table(lines, segs, block, body)
        if res is not None:
            results.append(res)
    return results


def _segments(ln: Line, gutter: float) -> list[tuple[float, float]]:
    """Split a line into horizontal segments wherever the gap exceeds ``gutter``."""
    out: list[tuple[float, float]] = []
    for w in ln.words:
        if out and w.x0 - out[-1][1] <= gutter:
            out[-1] = (out[-1][0], max(out[-1][1], w.x1))
        else:
            out.append((w.x0, w.x1))
    return out


def _blocks(lines: list[Line], segs: list[list]) -> list[list[int]]:
    """Runs of line indices: rows (2+ segments), each optionally followed by one continuation line."""
    blocks: list[list[int]] = []
    cur: list[int] = []

    def is_row(i: int) -> bool:
        return len(segs[i]) >= 2

    def flush() -> None:
        while cur and not is_row(cur[-1]):
            cur.pop()
        if sum(1 for i in cur if is_row(i)) >= 2:
            blocks.append(list(cur))
        cur.clear()

    for i, ln in enumerate(lines):
        if cur:
            prev = lines[cur[-1]]
            if ln.top - prev.bottom > 2.2 * max(ln.size, prev.size):
                flush()
        if is_row(i):
            cur.append(i)
        elif cur and is_row(cur[-1]):
            cur.append(i)  # may be a multi-line cell continuation
        else:
            flush()
    flush()
    return blocks


def _is_continuation(text: str, prev_text: str, indented: bool) -> bool:
    """A line that continues the label above it: a wrapped phrase, not a new row."""
    if not text:
        return False
    if text[0].islower() or text[0] in ")(":
        return True
    unbalanced = prev_text.count("(") > prev_text.count(")")
    return indented and unbalanced


def _aligned_table(lines, segs, block, body) -> Optional[AlignedResult]:
    # Group lines into rows. A row starts at a new label; continuation lines
    # (wrapped labels) join the row above them.
    rows: list[list[int]] = []
    base = min(segs[i][0][0] for i in block if segs[i]) if block else 0.0
    texts = {i: render_line(lines[i]) for i in block}
    for k, i in enumerate(block):
        text = texts[i]
        if rows:
            prev_text = texts[rows[-1][-1]]
            indented = bool(segs[i]) and segs[i][0][0] > base + 4
            if _is_continuation(text, prev_text, indented):
                rows[-1].append(i)
                continue
        rows.append([i])  # a new label starts a new row

    # Columns come from the data rows (those with the most segments). Headers
    # and other rows are then attached to the column they overlap, or the
    # nearest one, so an offset header does not create a column of its own.
    seg_counts = [len(segs[members[0]]) for members in rows]
    most = max(seg_counts)
    data = [r for r, n in enumerate(seg_counts) if n == most]
    if len(data) < 2:
        data = list(range(len(rows)))

    data_segs = sorted((x0, x1) for r in data for x0, x1 in segs[rows[r][0]])
    cols: list[list[float]] = []  # [x0, x1]
    for x0, x1 in data_segs:
        if cols and x0 <= cols[-1][1] + 2.0:
            cols[-1][1] = max(cols[-1][1], x1)
        else:
            cols.append([x0, x1])
    if len(cols) < 2 or len(cols) > MAX_COLUMNS:
        return None

    # Each column must be used by at least two data rows, else it is a coincidence.
    if len(data) >= 2:
        for c0, c1 in cols:
            users = {r for r in data for x0, x1 in segs[rows[r][0]] if x0 <= c1 + 2 and x1 >= c0 - 2}
            if len(users) < 2:
                return None

    gutter = GUTTER_FACTOR * body
    for r, members in enumerate(rows):
        if r in data:
            continue
        for x0, x1 in segs[members[0]]:
            overlaps = [
                (min(x1, c1) - max(x0, c0), k)
                for k, (c0, c1) in enumerate(cols)
                if x0 <= c1 + 2 and x1 >= c0 - 2
            ]
            if overlaps:
                k = max(overlaps)[1]
            else:
                gaps = [(max(c0 - x1, x0 - c1, 0.0), k) for k, (c0, c1) in enumerate(cols)]
                gap, k = min(gaps)
                if gap > gutter:
                    return None  # stray segment far from any column: not a table
            cols[k][0] = min(cols[k][0], x0)
            cols[k][1] = max(cols[k][1], x1)

    # Row extents include their continuation lines.
    row_ext = []
    for members in rows:
        top = min(lines[i].top for i in members)
        bottom = max(lines[i].bottom for i in members)
        row_ext.append((top, bottom))

    col_edges = _midpoints([(c0, c1) for c0, c1 in cols])
    row_edges = _midpoints(row_ext)
    x_lo, x_hi = cols[0][0] - 2.0, cols[-1][1] + 2.0
    y_lo, y_hi = row_ext[0][0] - 2.0, row_ext[-1][1] + 2.0

    cells_bbox = []
    for r in range(len(rows)):
        y0 = y_lo if r == 0 else row_edges[r - 1]
        y1 = y_hi if r == len(rows) - 1 else row_edges[r]
        for c in range(len(cols)):
            x0 = x_lo if c == 0 else col_edges[c - 1]
            x1 = x_hi if c == len(cols) - 1 else col_edges[c]
            cells_bbox.append((x0, y0, x1, y1))

    words = [w for i in block for w in lines[i].words]
    tb = _build(cells_bbox, words, body, "text")
    if tb is None or tb.nrows < 2 or tb.ncols < 2 or tb.fill_ratio() < 0.5:
        return None
    # Real table cells are short. Long cells mean running text that happens to line up.
    filled = [c for c in tb.origins() if not c.empty]
    if filled and sum(len(_plain(c).split()) for c in filled) / len(filled) > MAX_CELL_WORDS:
        return None
    first_col = [row[0] for row in tb.grid]
    if tb.ncols <= 2 and all(c is not None and LIST_MARKER_RE.match(_plain(c)) for c in first_col):
        return None
    line_ids = {id(lines[i]) for i in block}
    return AlignedResult(table=tb, line_ids=line_ids)


def _plain(cell: Cell) -> str:
    return " ".join(render_line(ln) for ln in cell.lines if ln.words)


def _midpoints(extents: list[tuple[float, float]]) -> list[float]:
    """Boundaries between consecutive extents (midpoint of the gap)."""
    return [(extents[k][1] + extents[k + 1][0]) / 2 for k in range(len(extents) - 1)]


# ------------------------------------------------------------------ grid model

def _cluster(values: list[float], tol: float = 2.0) -> list[float]:
    groups: list[list[float]] = []
    for v in sorted(values):
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [sum(g) / len(g) for g in groups]


def _index(centers: list[float], v: float) -> int:
    return min(range(len(centers)), key=lambda i: abs(centers[i] - v))


def _contains(bbox, x, y) -> bool:
    return bbox[0] - 1 <= x <= bbox[2] + 1 and bbox[1] - 1 <= y <= bbox[3] + 1


def _distance(bbox, x, y) -> float:
    dx = max(bbox[0] - x, 0, x - bbox[2])
    dy = max(bbox[1] - y, 0, y - bbox[3])
    return (dx * dx + dy * dy) ** 0.5


def _build(cells_bbox, words, body, detector) -> Optional[TableBlock]:
    """Turn cell rectangles into a grid with spans; drop spacer rows and columns."""
    xs = _cluster([c[0] for c in cells_bbox] + [c[2] for c in cells_bbox])
    ys = _cluster([c[1] for c in cells_bbox] + [c[3] for c in cells_bbox])
    nc, nr = len(xs) - 1, len(ys) - 1
    if nc < 1 or nr < 1:
        return None

    origins: dict[tuple[int, int], Cell] = {}
    for bb in cells_bbox:
        c0, c1 = _index(xs, bb[0]), _index(xs, bb[2])
        r0, r1 = _index(ys, bb[1]), _index(ys, bb[3])
        c1, r1 = max(c1, c0 + 1), max(r1, r0 + 1)
        cell = Cell(bbox=tuple(bb), row=r0, col=c0, rowspan=r1 - r0, colspan=c1 - c0)
        key = (r0, c0)
        if key not in origins or cell.rowspan * cell.colspan > origins[key].rowspan * origins[key].colspan:
            origins[key] = cell
    cell_list = list(origins.values())

    table_bbox = (
        min(c[0] for c in cells_bbox),
        min(c[1] for c in cells_bbox),
        max(c[2] for c in cells_bbox),
        max(c[3] for c in cells_bbox),
    )

    # Words go to the cell containing their centre, else the nearest cell.
    buckets: dict[int, list[Word]] = {id(c): [] for c in cell_list}
    for w in words:
        cx, cy = (w.x0 + w.x1) / 2, (w.top + w.bottom) / 2
        if not _contains(table_bbox, cx, cy):
            continue
        target = next((c for c in cell_list if _contains(c.bbox, cx, cy)), None)
        if target is None:
            target = min(cell_list, key=lambda c: _distance(c.bbox, cx, cy))
        buckets[id(target)].append(w)
    for c in cell_list:
        c.lines = layout_words(buckets[id(c)])

    # Occupancy grid.
    occ: list[list[Optional[Cell]]] = [[None] * nc for _ in range(nr)]
    for cell in cell_list:
        for r in range(cell.row, min(cell.row + cell.rowspan, nr)):
            for c in range(cell.col, min(cell.col + cell.colspan, nc)):
                occ[r][c] = cell

    def spacer(owner: Optional[Cell], along_row: bool) -> bool:
        if owner is None:
            return True
        span = owner.rowspan if along_row else owner.colspan
        return owner.empty and span == 1

    drop_cols = {c for c in range(nc) if all(spacer(occ[r][c], False) for r in range(nr))}
    drop_rows = {r for r in range(nr) if all(spacer(occ[r][c], True) for c in range(nc))}
    keep_cols = [c for c in range(nc) if c not in drop_cols]
    keep_rows = [r for r in range(nr) if r not in drop_rows]
    if not keep_cols or not keep_rows:
        return None

    col_map = {c: i for i, c in enumerate(keep_cols)}
    row_map = {r: i for i, r in enumerate(keep_rows)}
    grid: list[list[Optional[Cell]]] = [[None] * len(keep_cols) for _ in keep_rows]
    for cell in cell_list:
        span_cols = [col_map[c] for c in range(cell.col, cell.col + cell.colspan) if c in col_map]
        span_rows = [row_map[r] for r in range(cell.row, cell.row + cell.rowspan) if r in row_map]
        if not span_cols or not span_rows:
            continue
        cell.row, cell.col = span_rows[0], span_cols[0]
        cell.rowspan, cell.colspan = len(span_rows), len(span_cols)
        for r in span_rows:
            for c in span_cols:
                grid[r][c] = cell
    return TableBlock(bbox=table_bbox, detector=detector, grid=grid)


# ------------------------------------------------------------------- rendering

def _cell_markdown(cell: Cell, resolve: Callable[[str], Optional[str]]) -> str:
    return "<br>".join(render_line(ln, resolve) for ln in cell.lines if ln.words)


def render_table(tb: TableBlock, resolve: Callable[[str], Optional[str]]) -> str:
    """Render as a GFM pipe table when the grid is plain, else as HTML."""
    plain = all(c.rowspan == 1 and c.colspan == 1 for c in tb.origins()) and all(
        cell is not None for row in tb.grid for cell in row
    )
    if plain and tb.ncols >= 2:
        rows = []
        for r, row in enumerate(tb.grid):
            cells = [_cell_markdown(cell, resolve).replace("|", "\\|") for cell in row]
            rows.append("| " + " | ".join(cells) + " |")
            if r == 0:
                rows.append("| " + " | ".join(["---"] * len(row)) + " |")
        return "\n".join(rows)

    out = ["<table>"]
    for r, row in enumerate(tb.grid):
        tag = "th" if r == 0 else "td"
        out.append("<tr>")
        for c, cell in enumerate(row):
            if cell is None or cell.row != r or cell.col != c:
                continue  # covered by a span from above/left, or an empty grid position
            attrs = ""
            if cell.rowspan > 1:
                attrs += f' rowspan="{cell.rowspan}"'
            if cell.colspan > 1:
                attrs += f' colspan="{cell.colspan}"'
            text = "<br>".join(html.escape(render_line(ln, resolve)) for ln in cell.lines if ln.words)
            out.append(f"<{tag}{attrs}>{text}</{tag}>")
        out.append("</tr>")
    out.append("</table>")
    return "\n".join(out)
