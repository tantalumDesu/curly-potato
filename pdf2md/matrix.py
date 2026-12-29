"""Stat-style matrix tables: one label column, several value columns under bold headers.

The layout this reads (the stat tables of monster books):

    Animated Object, Tiny     Animated Object, Small   <- bold headers, one or two lines
    Tiny Construct            Small Construct
    Hit Dice:      1/2 d10 (2 hp)     1d10+10 (15 hp)   <- bold "Label:" then values
    Speed:         40 ft. (8 squares); 50 ft. legs,     <- wrapped cells continue below
                   60 ft. multiple legs, 80 ft. wheels

A single table is often split across columns of a page and across pages: a
later chunk carries more value columns and the same row labels. Chunks with the
same row labels and the same header prefix ("Animated Object") are merged into
one table with all their columns, in reading order.

The reader works on raw words, before column layout, because these tables are
usually full width and would otherwise be cut by the column gutter. Words that
belong to a table are returned as consumed, so the layout never sees them.

A cell is cut at a large horizontal gap, so text from a neighbouring column
that sits on the same line is not pulled into the cell.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from .text import Word

LABEL_GAP = 30.0  # vertical gap (pt) that separates two tables with labels in the same column
HEADER_WINDOW = 40.0  # how far above the first label a header may sit (pt)
LAST_ROW_HEIGHT = 16.0  # height of the last row band (pt)
CELL_GAP = 18.0  # horizontal gap (pt) within one column that ends a cell
HEADER_CELL_GAP = 10.0  # horizontal gap (pt) between two header cells on one line
# How far right of the family's first chunk a same-page chunk must start to
# count as a new column block of the same table rather than a second table.
COLUMN_MERGE_GAP = 20.0


@dataclass
class MPage:
    number: int
    words: list[Word]
    body: float
    height: float


@dataclass
class _Chunk:
    page: int
    x0: float
    x1: float
    top: float
    bottom: float
    columns: list[tuple[str, float]]  # (header text, column start x)
    rows: list[tuple[str, list[str]]]  # (label, cell text per column)
    consumed: list[Word]
    family: str
    labels: tuple


@dataclass
class MatrixResult:
    consumed: dict[int, set] = field(default_factory=dict)  # page -> ids of consumed words
    # page -> (bbox, markdown)
    blocks: dict[int, list[tuple[tuple, str]]] = field(default_factory=dict)


def read_matrix(pages: list[MPage]) -> MatrixResult:
    chunks: list[_Chunk] = []
    for p in pages:
        chunks.extend(_find_chunks(p))
    chunks.sort(key=lambda c: (c.page, c.top))

    by_key: dict[tuple, list[_Chunk]] = {}
    for c in chunks:
        by_key.setdefault((c.family, c.labels), []).append(c)
    # The same family and row-label set also occurs for two *different* tables
    # (repeated stat blocks are common in monster books), so chunks merge into
    # one table only while they are geometrically adjacent: beside the previous
    # chunk on the same page (more value columns, overlapping vertically), or
    # directly below it on the next page (a continuation whose columns overlap
    # what was read so far). Anything further away starts a separate table.
    families = [run for fam in by_key.values() for run in _adjacent_runs(fam)]

    res = MatrixResult()
    for fam in sorted(families, key=lambda f: (f[0].page, f[0].top)):
        first = fam[0]
        for c in fam:
            res.consumed.setdefault(c.page, set()).update(id(w) for w in c.consumed)
        res.blocks.setdefault(first.page, []).append(
            ((first.x0, first.x1, first.top, first.bottom), _render(fam))
        )
    return res


def _adjacent_runs(chunks: list[_Chunk]) -> list[list[_Chunk]]:
    """Split a family's chunks (in page, top order) into runs of adjacent ones."""
    runs: list[list[_Chunk]] = []
    for c in chunks:
        if runs and _continues_run(runs[-1], c):
            runs[-1].append(c)
        else:
            runs.append([c])
    return runs


def _continues_run(run: list[_Chunk], c: _Chunk) -> bool:
    """True when chunk ``c`` belongs to the table built so far in ``run``."""
    x0 = min(ch.x0 for ch in run)
    x1 = max(ch.x1 for ch in run)
    top = min(ch.top for ch in run)
    bottom = max(ch.bottom for ch in run)
    if c.page == run[-1].page:
        # Side by side: a new block of value columns, overlapping vertically.
        overlap = min(bottom, c.bottom) - max(top, c.top)
        return c.x0 - x0 > COLUMN_MERGE_GAP and overlap > 0.0
    if c.page == run[-1].page + 1:
        # A continuation on the next page: its columns overlap what was read.
        return c.x0 < x1 and c.x1 > x0
    return False


# ---------------------------------------------------------------- detection

@dataclass
class _Anchor:
    """A row label: a run of bold words on one line that ends with a colon."""

    x0: float
    top: float
    text: str
    words: list = field(default_factory=list)


def _label_anchors(p: MPage) -> tuple[list[_Anchor], set]:
    bold = sorted(
        (w for w in p.words if w.bold and not w.sup and abs(w.size - p.body) <= 1.0),
        key=lambda w: (w.top, w.x0),
    )
    runs: list[list[Word]] = []
    for w in bold:
        if runs and abs(runs[-1][-1].top - w.top) <= 2.5 and 0 <= w.x0 - runs[-1][-1].x1 <= 5.0:
            runs[-1].append(w)
        else:
            runs.append([w])
    anchors = []
    label_ids: set = set()
    for r in runs:
        text = " ".join(w.text for w in r)
        if text.endswith(":"):
            anchors.append(_Anchor(x0=r[0].x0, top=r[0].top, text=text, words=r))
            label_ids.update(id(w) for w in r)
    return anchors, label_ids


def _find_chunks(p: MPage) -> list[_Chunk]:
    labels, label_ids = _label_anchors(p)
    labels.sort(key=lambda a: (a.x0, a.top))
    groups: list[list[_Anchor]] = []
    for a in labels:
        for g in groups:
            if abs(g[0].x0 - a.x0) <= 2.0:
                g.append(a)
                break
        else:
            groups.append([a])

    out: list[_Chunk] = []
    for g in groups:
        g.sort(key=lambda a: a.top)
        lx = g[0].x0
        run: list[_Anchor] = []
        for a in g:
            if (
                run
                and a.top - run[-1].top > LABEL_GAP
                # A big gap between consecutive labels can be a table
                # boundary (a second table stacked in the same label
                # column) or just the band of a tall wrapped row (a
                # variant stat block's Skills row spanning seven wrapped
                # lines). Only a run with its own header words right
                # above its first label is a new table; the reader
                # requires headers, so a headerless gap is the same
                # table continuing.
                and _has_header(p, a, lx, label_ids)
            ):
                _try(p, run, out, label_ids, labels)
                run = []
            run.append(a)
        _try(p, run, out, label_ids, labels)
    return out


def _has_header(p: MPage, first_label: _Anchor, lx: float, label_ids: set) -> bool:
    """Bold non-label words sit right above ``first_label``: a new table's header."""
    return any(
        w.bold
        and not w.sup
        and abs(w.size - p.body) <= 1.0
        and not w.text.endswith(":")
        and id(w) not in label_ids
        and first_label.top - HEADER_WINDOW <= w.top <= first_label.top - 2
        and w.x0 > lx + 10
        for w in p.words
    )


def _try(
    p: MPage, labels: list[_Anchor], out: list[_Chunk], label_ids: set, all_labels: list[_Anchor]
) -> None:
    if len(labels) < 3:
        return
    chunk = _chunk(p, labels, label_ids, all_labels)
    if chunk is not None:
        out.append(chunk)


def _line_groups(words: list[Word], tol: float = 2.5) -> list[list[Word]]:
    lines: list[list[Word]] = []
    for w in sorted(words, key=lambda w: (w.top, w.x0)):
        if lines and abs(lines[-1][0].top - w.top) <= tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    for ln in lines:
        ln.sort(key=lambda w: w.x0)
    return lines


def _chunk(
    p: MPage, labels: list[_Anchor], label_ids: set, all_labels: list[_Anchor]
) -> Optional[_Chunk]:
    body = p.body
    lx = min(w.x0 for w in labels)
    first_top = labels[0].top
    last_top = labels[-1].top
    # Some rows carry a bold label without a colon ("Environment" in the
    # stat-block tables). They are row labels of the same table but not
    # anchors, so they get their own row band here; without one the row's
    # words fall into the band of the label above them and its cell.
    pseudo: list[_Anchor] = []
    runs: list[list[Word]] = []
    for w in sorted(
        (
            w
            for w in p.words
            if w.bold
            and not w.sup
            and abs(w.size - body) <= 1.0
            and not w.text.endswith(":")
            and id(w) not in label_ids
            and w.x0 <= lx + 2.0
            and first_top - 2 <= w.top <= last_top + LAST_ROW_HEIGHT
        ),
        key=lambda w: (w.top, w.x0),
    ):
        if runs and abs(runs[-1][-1].top - w.top) <= 2.5 and 0 <= w.x0 - runs[-1][-1].x1 <= 5.0:
            runs[-1].append(w)
        else:
            runs.append([w])
    for r in runs:
        if any(abs(a.top - r[0].top) <= 2.5 for a in labels):
            continue  # a bold fragment on a labelled row's line, not a new row
        pseudo.append(_Anchor(x0=r[0].x0, top=r[0].top, text=" ".join(w.text for w in r), words=r))
    rows_labels = sorted([*labels, *pseudo], key=lambda a: a.top)
    # A table's columns end at the next row-label column to its right on the same rows:
    # that column belongs to another table (for example a stat block beside it).
    own = {id(w) for a in labels for w in a.words}
    stops = [
        a.x0 for a in all_labels
        if id(a.words[0]) not in own and a.x0 > lx + 10
        and first_top - HEADER_WINDOW <= a.top <= last_top + LAST_ROW_HEIGHT
    ]
    limit = min(stops) - 3.0 if stops else math.inf

    # Header: bold words in a window above the first label, right of the label column.
    header = [
        w for w in p.words
        if w.bold and not w.sup and abs(w.size - body) <= 1.0 and not w.text.endswith(":")
        and id(w) not in label_ids
        and first_top - HEADER_WINDOW <= w.top <= first_top - 2 and lx + 10 < w.x0 < limit
    ]
    if not header:
        return None
    starts: list[float] = []
    for ln in _line_groups(header):
        # A header line holds one cell per column: split it where the gap is wide.
        prev = None
        for w in ln:
            if (prev is None or w.x0 - prev.x1 > HEADER_CELL_GAP) and (
                not starts or w.x0 - starts[-1] > 4.0
            ):
                starts.append(w.x0)
            prev = w
    starts.sort()
    if not starts or starts[0] < lx + 10:
        return None
    header_top = min(w.top for w in header)

    def col_of(x: float) -> Optional[int]:
        best = None
        for j, s in enumerate(starts):
            if s <= x + 4.0:
                best = j
        return best

    # Row bands, from the row tops (real labels and colon-less pseudo rows).
    bands: list[tuple[float, float]] = []
    for i, lab in enumerate(rows_labels):
        top = lab.top - 3.0
        bottom = (
            rows_labels[i + 1].top - 3.0
            if i + 1 < len(rows_labels)
            else last_top + LAST_ROW_HEIGHT
        )
        bands.append((top, bottom))
    end = bands[-1][1]

    def row_of(top: float) -> Optional[int]:
        for i, (a, b) in enumerate(bands):
            if a <= top < b:
                return i
        return None

    own_ids = {id(w) for a in rows_labels for w in a.words}
    label_cells: dict[int, list[Word]] = {}
    cells: dict[tuple[int, int], list[Word]] = {}
    consumed: list[Word] = []
    value_start = starts[0]
    for w in p.words:
        if w.sup or w.top < first_top - 3 or w.top >= end or w.x0 < lx - 2 or w.x0 >= limit:
            continue
        own = id(w) in own_ids
        if id(w) in label_ids and not own and w.x0 >= value_start - 3:
            continue  # another table's row label, not a value
        i = row_of(w.top)
        if i is None:
            continue
        if own or w.x0 < value_start - 3:
            label_cells.setdefault(i, []).append(w)
            consumed.append(w)
            continue
        j = col_of(w.x0)
        if j is None:
            continue
        cells.setdefault((i, j), []).append(w)

    # Cut each cell at a large gap, so a neighbouring column's text is not pulled in.
    kept_cells: dict[tuple[int, int], list[Word]] = {}
    for key, words in cells.items():
        kept: list[Word] = []
        for ln in _line_groups(words):
            prev = None
            for w in ln:
                if prev is not None and w.x0 - prev.x1 > CELL_GAP:
                    break
                kept.append(w)
                prev = w
        kept_cells[key] = kept
        consumed.extend(kept)

    nrows = len(rows_labels)
    # A column is a real value column only if most rows hold a value starting at its x.
    valid: list[int] = []
    for j, s in enumerate(starts):
        filled = sum(
            1 for i in range(nrows)
            if any(abs(w.x0 - s) <= 4.0 for w in kept_cells.get((i, j), []))
        )
        if filled >= max(2, 0.5 * nrows):
            valid.append(j)
    if not valid:
        return None

    # Column headers and consumed words only for the valid columns.
    columns: list[tuple[str, float]] = []
    for j in valid:
        s = starts[j]
        nxt = starts[j + 1] - 4.0 if j + 1 < len(starts) else float("inf")
        words = [w for w in header if s - 4.0 <= w.x0 < nxt]
        parts = [
            " ".join(w.text for w in ln if not w.hidden)
            for ln in _line_groups(words)
        ]
        columns.append(("<br>".join(parts), s))
        consumed.extend(words)
    for ws in label_cells.values():
        consumed.extend(ws)
    for j in valid:
        for i in range(nrows):
            consumed.extend(kept_cells.get((i, j), []))

    rows: list[tuple[str, list[str]]] = []
    for i, lab in enumerate(rows_labels):
        label = (
            " ".join(w.text for w in label_cells.get(i, []) if not w.hidden) or lab.text
        )
        values = [_cell_text(kept_cells.get((i, j), [])) for j in valid]
        rows.append((label, values))

    x1 = max([w.x1 for w in consumed] + [lx])
    head0 = columns[0][0].split("<br>")[0]
    family = head0.split(",")[0].strip()
    return _Chunk(
        page=p.number,
        x0=lx,
        x1=x1,
        top=min(header_top, first_top),
        bottom=end,
        columns=columns,
        rows=rows,
        consumed=consumed,
        family=family,
        labels=tuple(lab for lab, _ in rows),
    )


def _cell_text(words: list[Word]) -> str:
    """Wrapped cell text: lines in order, joined with spaces, verbatim."""
    return " ".join(
        " ".join(w.text for w in ln if not w.hidden) for ln in _line_groups(words)
    )


# ---------------------------------------------------------------- output

def _escape_cell(text: str) -> str:
    """Escape a cell for a GFM pipe table (header ``<br>`` joins pass through)."""
    return text.replace("|", "\\|")


def _render(family: list[_Chunk]) -> str:
    columns: list[str] = []
    for c in family:
        columns.extend(h for h, _ in c.columns)
    labels = list(family[0].labels)
    cells: list[list[str]] = [[""] * len(columns) for _ in labels]
    offset = 0
    for c in family:
        for i, (_, values) in enumerate(c.rows):
            for j, v in enumerate(values):
                cells[i][offset + j] = v
        offset += len(c.columns)
    head = "| " + " | ".join([""] + [_escape_cell(c) for c in columns]) + " |"
    sep = "| " + " | ".join(["---"] * (len(columns) + 1)) + " |"
    body = [
        "| " + " | ".join([_escape_cell(lab)] + [_escape_cell(v) for v in row]) + " |"
        for lab, row in zip(labels, cells)
    ]
    return "\n".join([head, sep, *body])
