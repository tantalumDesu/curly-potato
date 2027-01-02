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
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

from .footnotes import normalize_label
from .text import Line, Word, layout_words, render_line

logger = logging.getLogger(__name__)

LINES_SETTINGS = {"vertical_strategy": "lines", "horizontal_strategy": "lines"}
GUTTER_FACTOR = 1.2  # horizontal gap, in body font sizes, that separates two cells
TIGHT_GUTTER_FACTOR = 0.45  # small-type tables: gap, in the line's own font size, between cells
MIN_TIGHT_GUTTER = 5.0  # ...but never so tight that a word space becomes a cell break
STRADDLE_PULL = 2.5  # how far back from a repeated start a wrapped label's span ends
MAX_COLUMNS = 12
MAX_CELL_WORDS = 6  # average words per non-empty cell allowed in a borderless table

# Ink this close across a seam is one phrase, not two values: a printed column
# gap in these books measures 10pt or more, a word space 2-6pt.
JOIN_GUTTER = 5.0

# A row trailing a truncated table, printed below the grid: "etc. . . .".
TRAILING_NOTE_RE = re.compile(r"^(?:etc|etc\.|continued|cont\.?)[\s.\u2026]*$", re.I)

# A first column made only of bullets or list numbers means a list, not a table.
# A numbered table note ("1 If the wearer...") starts with a capital letter; a cell
# value such as "1 minute" does not. Notes end a table rather than join it.
NOTE_RE = re.compile(r"^\d{1,2} [A-Z]")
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
    has_header: bool = True  # False: the first grid row is a data row, not a header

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
    caption: str = ""  # header bands the table's halves left on the page


# ------------------------------------------------------------------ indexed tables

IDX_DIGIT_RE = re.compile(r"\d{1,3}")
IDX_MIN_ROWS = 3  # fewest numbered rows that make an indexed table
IDX_HEADER_GAP = 3.0  # how far above the first row a header line may sit, in line sizes


def find_indexed_tables(
    lines: list[Line], body: float, ruled=(), refs=frozenset()
) -> list[AlignedResult]:
    """Numbered roll and lore tables: a digit index column beside prose cells.

    The layout this reads fills whole sidebars and appendix pages (monster
    lore tables, d20 hook tables, reputation tables):

        Knowledge (the Planes) DC  Result      <- header line, two cells
        18  This strange, rocky creature is…  <- row: index + wrapped prose
            elemental. This result reveals…   <- wrapped cells continue
        28  This creature is a black rock…

    The general borderless reader passes these by twice over: its blocks
    flush at a "18 This …" line (a digit and a capital look like a numbered
    note), and its cells would average well over six words. Both are right
    for prose protection and wrong for an indexed table, whose index column
    is made of bare digits, runs non-decreasing, and sits at one x position
    while the prose column starts at another. That shape — three or more
    digit-led rows on one baseline grid, prose continuing at a fixed x
    beside them — is what this reader claims. A two-cell header above the
    run becomes the table's header row when it is there; without one the
    table renders as an all-data-row HTML table (GFM has no headerless
    form).

    Two shapes must never be claimed, and the caller supplies the evidence
    for both: ``ruled`` holds the bboxes of tables already read on the page
    (ruled, matrix, strip, aligned) — the numbered notes below or beside
    them share this run shape — and ``refs`` the labels referenced by
    superscripts inside those tables. A run sitting in a table's x range
    just above or below it, or carrying a referenced label, is a note chain.
    """
    results: list[AlignedResult] = []
    claimed: set[int] = set()
    runs = _indexed_runs(lines, body)
    for rows, conts, header in runs:
        # A run of single-line entries with no wrapped cell is a roll table
        # of the kind the strip reader gates by length and anchoring (and
        # deliberately leaves as text when short); a numbered list looks the
        # same. Only prose cells that wrap make an indexed table.
        if not conts:
            continue
        first = rows[0]
        # A numbered note below a detected table is not a table of its own:
        # any table close above in the same x range claims these. Entries
        # are (x0, y0, x1, y1) bboxes.
        if any(
            tb[0] - 6 <= first.words[0].x0 <= tb[2] + 6
            and 0 <= first.top - tb[3] <= 12 * first.size
            for tb in ruled or ()
        ):
            continue
        # Notes beside a table (their own column) share the table's page: a
        # label referenced by a superscript inside that table marks the run
        # as a note chain, wherever it sits.
        if any(normalize_label(ln.words[0].text) in refs for ln in rows):
            continue
        # Below the full row count only a lore-table fragment passes: the
        # caption above it (or a bare DC label where the Result column has
        # no caption) is a shape a note chain never has.
        short = len(rows) < IDX_MIN_ROWS
        if short and not (
            (header is not None and _caption_header(header, first))
            or _dc_label(lines, first)
        ):
            continue
        tb = _indexed_table(lines, rows, conts, header, body,
                            2 if short else IDX_MIN_ROWS)
        if tb is None:
            continue
        ids = {id(ln) for ln in rows + conts}
        if header is not None:
            ids.add(id(header))
        results.append(AlignedResult(table=tb, line_ids=ids))
        claimed.update(ids)
    return results


def _indexed_runs(lines: list[Line], body: float):
    """Digit-led rows with their wrapped continuations and the header above.

    Returns ``[(rows, conts, header), …]``. Rows are lines that open with a
    bare 1–3 digit number at a steady x and non-decreasing value; conts are
    the wrapped lines that follow each row at the prose column's x; header
    is the two-cell line above the first row, or None when there is none.
    Two-row runs are returned as well; whether a short run may be claimed
    (only lore-table fragments) is decided by the caller.
    """
    runs: list[tuple[list, list, Optional[Line]]] = []
    rows: list[Line] = []
    conts: list[Line] = []
    idx_x = text_x = 0.0
    last_value = -1
    # x starts that recur across rows are the table's columns (a three-column
    # table "d8 | Color | Effect" wraps its last column's cells at the Effect
    # column's x, not at the leftmost prose x). Conts may hang from any of
    # them; one-off word positions do not qualify.
    col_xs: list[tuple[float, int]] = []

    def _note_cols(ln: Line) -> None:
        for w in ln.words[1:]:
            if w.sup and w.text.isdigit():
                continue
            for k, (x, n) in enumerate(col_xs):
                if abs(w.x0 - x) <= 3.0:
                    col_xs[k] = (x, n + 1)
                    break
            else:
                col_xs.append((w.x0, 1))

    def _at_col(x: float) -> bool:
        return any(abs(x - cx) <= 4.0 for cx, n in col_xs if n >= 2)

    def close():
        nonlocal rows, conts, idx_x, text_x, last_value
        if len(rows) >= 2:
            header = _indexed_header(lines, rows[0], body)
            runs.append((rows, conts, header))
        rows, conts, idx_x, text_x, last_value = [], [], 0.0, 0.0, -1
        col_xs.clear()

    for ln in lines:
        first = ln.words[0] if ln.words else None
        if first is not None and IDX_DIGIT_RE.fullmatch(first.text) and len(ln.words) >= 2:
            value = int(first.text)
            if (
                rows
                and (abs(first.x0 - idx_x) > 3.0 or value < last_value)
            ):
                close()
            if not rows:
                rest = [w for w in ln.words[1:] if not (w.sup and w.text.isdigit())]
                if not rest:
                    continue
                idx_x = first.x0
                text_x = min(w.x0 for w in rest)
            else:
                rest = [w for w in ln.words[1:] if not (w.sup and w.text.isdigit())]
                text_x = min([text_x, *(w.x0 for w in rest)])
            _note_cols(ln)
            rows.append(ln)
            last_value = value
            continue
        if (
            rows
            and ln.words
            and (
                abs(ln.words[0].x0 - text_x) <= 4.0 or _at_col(ln.words[0].x0)
            )
            # The chain hangs from the previous line (row or cont), so a cell
            # that wraps three or more times still holds together; measuring
            # from the row would break the run on every extra wrap.
            and ln.top - (conts[-1] if conts and conts[-1].top > rows[-1].top else rows[-1]).bottom
            < 2.2 * max(ln.size, rows[-1].size)
        ):
            conts.append(ln)
            continue
        if rows:
            close()
    close()
    return runs


def _dc_label(lines: list[Line], first_row: Line) -> bool:
    """True when a bare DC label sits directly above the run's first row."""
    idx = next((i for i, ln in enumerate(lines) if ln is first_row), None)
    if idx is None or idx == 0:
        return False
    label = lines[idx - 1]
    if (
        label.words
        and first_row.top - label.bottom > IDX_HEADER_GAP * max(label.size, first_row.size)
    ):
        return False
    return render_line(label).strip().upper() == "DC"


def _caption_header(header: Line, first_row: Line) -> bool:
    """True when a short run's header is a short caption, not a stolen row.

    A two-row lore fragment keeps its caption above it, but a two-note chain
    below an ordinary table has that table's last row directly above its
    first note — wide as the table itself. A caption spans a fraction of the
    data rows' width; a stolen row spans all of it.
    """
    if not header.words or not first_row.words:
        return False
    hspan = max(w.x1 for w in header.words) - min(w.x0 for w in header.words)
    rspan = max(w.x1 for w in first_row.words) - min(w.x0 for w in first_row.words)
    return rspan > 0 and hspan <= 0.5 * rspan


def _indexed_header(lines: list[Line], first_row: Line, body: float) -> Optional[Line]:
    """The two-cell header line above an indexed run, if there is one."""
    idx = next((i for i, ln in enumerate(lines) if ln is first_row), None)
    if idx is None or idx == 0:
        return None
    header = lines[idx - 1]
    if (
        header.words
        and IDX_DIGIT_RE.fullmatch(header.words[0].text)
    ):
        return None
    if first_row.top - header.bottom > IDX_HEADER_GAP * max(header.size, first_row.size):
        return None
    if len(_segments(header, GUTTER_FACTOR * body)) < 2:
        return None
    return header


def _indexed_table(
    lines, rows, conts, header, body, min_rows: int = IDX_MIN_ROWS
) -> Optional[TableBlock]:
    """Grid for one indexed run: an index column and a prose column."""
    idx_x0 = min(ln.words[0].x0 for ln in rows)
    idx_x1 = max(ln.words[0].x1 for ln in rows)
    text_x0 = min(
        w.x0 for ln in rows for w in ln.words[1:] if not (w.sup and w.text.isdigit())
    )
    text_x1 = max(
        w.x1
        for ln in rows + conts
        for w in ln.words
        if not (IDX_DIGIT_RE.fullmatch(w.text) and w.x1 <= text_x0)
    )
    mid = (idx_x1 + text_x0) / 2.0
    if mid <= idx_x0 or mid >= text_x0:
        return None

    members = ([[header]] if header is not None else []) + [
        [ln]
        + [
            c
            for c in conts
            if c.top > ln.top and (nxt is None or c.top < nxt.top)
        ]
        for ln, nxt in zip(rows, [*rows[1:], None])
    ]
    ext = [
        (min(ln.top for ln in m) - 2.0, max(ln.bottom for ln in m) + 2.0)
        for m in members
    ]
    y_lo = ext[0][0]
    y_hi = ext[-1][1]
    row_edges = _midpoints(ext)
    x_lo, x_hi = idx_x0 - 3.0, text_x1 + 3.0
    cells_bbox = []
    for r in range(len(ext)):
        y0 = y_lo if r == 0 else row_edges[r - 1]
        y1 = y_hi if r == len(ext) - 1 else row_edges[r]
        cells_bbox.append((x_lo, y0, mid, y1))
        cells_bbox.append((mid, y0, x_hi, y1))

    claimed = ([header] if header is not None else []) + rows + conts
    words = [w for ln in claimed for w in ln.words]
    tb = _build(cells_bbox, words, body, "text")
    if tb is None or tb.nrows < min_rows + (0 if header else 1) or tb.ncols != 2:
        return None
    tb.has_header = header is not None
    if tb.fill_ratio() < 0.5:
        return None
    # Every data row's index cell must be a bare digit, and its text cell
    # must have content: anything else means the run was not an indexed
    # table after all.
    data = tb.grid[1:] if header is not None else tb.grid
    for row in data:
        idx_cell, text_cell = row[0], row[1]
        if idx_cell is None or text_cell is None:
            return None
        if not IDX_DIGIT_RE.fullmatch(_plain(idx_cell).strip()):
            return None
        if text_cell.empty:
            return None
    return tb


# ---------------------------------------------------------------- ruled tables

def find_ruled_tables(page, words: list[Word], body: float) -> list[TableBlock]:
    """Tables bounded by ruling lines, found by pdfplumber."""
    try:
        found = page.find_tables(table_settings=LINES_SETTINGS)
    # A broad catch on purpose: pdfplumber raises varied errors on malformed pages.
    except Exception:
        # Degrade to plain text, but leave a trace: silent table loss is
        # otherwise undiagnosable from the Markdown output alone.
        logger.debug(
            "ruled-table detection failed on page %s",
            getattr(page, "page_number", "?"),
            exc_info=True,
        )
        return []
    out = []
    for t in found:
        cells = [c for c in t.cells if c]
        if not cells:
            continue
        tb = _build(cells, words, body, "lines")
        if tb is not None and tb.ncols >= 2:
            out.append(tb)
    # Some books shade alternate table rows with filled rectangles and draw
    # no rules at all; the lines strategy then reports each shaded band as a
    # separate one-row table. A stack of three or more one-row tables sharing
    # the same horizontal extent, with unboxed text rows in the gaps between
    # bands, is row shading, not tables: drop those and let the borderless
    # detector read the whole grid from the text lines. (A genuine stack of
    # ruled boxes tiles its rows with no text in between and is kept.)
    by_extent: dict[tuple[int, int], list[TableBlock]] = {}
    for tb in out:
        if tb.nrows == 1:
            key = (round(tb.bbox[0] / 4), round(tb.bbox[2] / 4))
            by_extent.setdefault(key, []).append(tb)
    drop: set[int] = set()
    for group in by_extent.values():
        if len(group) < 3:
            continue
        group.sort(key=lambda tb: tb.bbox[1])
        x0 = min(tb.bbox[0] for tb in group) - 2
        x1 = max(tb.bbox[2] for tb in group) + 2
        shaded = False
        for upper, lower in zip(group, group[1:]):
            for w in words:
                cx, cy = (w.x0 + w.x1) / 2, (w.top + w.bottom) / 2
                if x0 <= cx <= x1 and upper.bbox[3] < cy < lower.bbox[1]:
                    shaded = True
                    break
            if shaded:
                break
        if shaded:
            drop.update(id(tb) for tb in group)
    return [tb for tb in out if id(tb) not in drop]


# ------------------------------------------------------------ borderless tables

def _split_at_new_tables(blocks: list[list[int]], segs) -> list[list[int]]:
    """Cut a block where a row's segments line up with none of the table above.

    A new table can start right under the last one, after a single-segment title
    line. Its header segments would otherwise widen a column of the table above.
    A title followed by a row with two or more segments starts a new table when one
    of its segments overlaps no segment of the rows above (within 4 pt).
    """
    out: list[list[int]] = []
    for block in blocks:
        cur: list[int] = []
        spans: list[tuple[float, float]] = []
        for i in block:
            sg = segs[i]
            title_before = bool(cur) and len(segs[cur[-1]]) == 1
            if len(sg) >= 2 and spans and title_before and any(
                not any(x0 <= b1 + 4.0 and x1 >= b0 - 4.0 for b0, b1 in spans) for x0, x1 in sg
            ):
                # The title line belongs to neither table: it is left out as text.
                cur.pop()
                if cur:
                    out.append(cur)
                cur, spans = [], []
            cur.append(i)
            if len(sg) >= 2:
                spans = list(sg) if not spans else spans + list(sg)
        if cur:
            out.append(cur)
    return out


def find_aligned_tables(
    lines: list[Line], body: float, frames=None, band: Optional[tuple[float, float]] = None
) -> list[AlignedResult]:
    """Borderless tables: blocks of lines whose segments line up in columns.

    ``band`` is the page's elected vertical corridor, and is passed only when
    ``Options.table_seam`` is on. A table printed wider than one column crosses it, so
    its two halves arrive as two blocks of lines; when a block's cells reach into the
    band, the far edge of that block is read as the seam and its columns are merged
    with the ones the block ends with (see ``_merge_halves``). Without a band the
    reader sees one column of the page and reads the grid on that column alone.

    A second pass uses a tighter gutter on the lines the first pass did not claim.
    Small-type tables (9pt cells with 5-6pt between a label and its value) merge
    into one segment at the normal gutter; the first pass is unchanged.
    """
    results: list[AlignedResult] = []
    claimed: set[int] = set()
    segs = [_segments(ln, GUTTER_FACTOR * body) for ln in lines]
    for block in _split_at_new_tables(_blocks(lines, segs), segs):
        res = _aligned_table(lines, segs, block, body, frames, band)
        if res is not None:
            results.append(res)
            claimed.update(i for i, ln in enumerate(lines) if id(ln) in res.line_ids)

    # Second pass: small type only, with the gutter measured in each line's own size.
    small = [ln.size <= body - 0.5 for ln in lines]
    segs2 = [
        _segments(ln, max(TIGHT_GUTTER_FACTOR * ln.size, MIN_TIGHT_GUTTER))
        if small[i]
        else segs[i]
        for i, ln in enumerate(lines)
    ]
    for block in _split_at_new_tables(_blocks(lines, segs2), segs2):
        if any(i in claimed or not small[i] for i in block):
            continue
        res = _aligned_table(lines, segs2, block, body, frames, band)
        if res is not None:
            results.append(res)
            claimed.update(i for i, ln in enumerate(lines) if id(ln) in res.line_ids)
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
    """Runs of line indices: rows (2+ segments), each optionally followed by one
    continuation line."""
    blocks: list[list[int]] = []
    cur: list[int] = []
    # Segment-start xs of the block's rows, excluding their first (margin)
    # segment, with counts: a wrapped cell continues at its column's x.
    col_starts: dict = Counter()

    def is_row(i: int) -> bool:
        return len(segs[i]) >= 2

    def flush() -> None:
        # Trailing text ends the table, except a lowercase line: that
        # continues a wrapped label. A digit-led line at the rows' start x
        # is a row whose columns printed too tight to segment ("95-100
        # M282 +10 armor/shield" closing a d% list) - it stays in the block.
        margin = (
            min(segs[j][0][0] for j in cur if is_row(j))
            if any(is_row(j) for j in cur)
            else None
        )

        def row_shaped(k: int) -> bool:
            ln = lines[k]
            return (
                margin is not None
                and bool(ln.words)
                and ln.words[0].text[:1].isdigit()
                and abs(ln.words[0].x0 - margin) <= 3.0
            )

        while (
            cur
            and not is_row(cur[-1])
            and not _continues(lines[cur[-1]])
            and not row_shaped(cur[-1])
        ):
            cur.pop()
        if sum(1 for i in cur if is_row(i)) >= 2:
            blocks.append(list(cur))
        cur.clear()
        col_starts.clear()

    def counts_row(i: int) -> None:
        for s in segs[i][1:]:
            col_starts[round(s[0])] += 1

    def at_inner_col(ln: Line) -> bool:
        x = ln.words[0].x0 if ln.words else 0.0
        return any(abs(x - sx) <= 3.0 for sx, n in col_starts.items() if n >= 2)

    for i, ln in enumerate(lines):
        # A note's marker sits at the column margin and its text is one
        # prose run (a single segment at the block gutter): at the left edge
        # of the block being built, or anywhere when no block is open. A row
        # of a borderless table that starts with its index ("43 D247
        # Apparatus of Kwalish", "15 Above plus Captain deVorn") splits into
        # cell segments or sits inside the grid - that is a row, not a note.
        if (
            NOTE_RE.match(render_line(ln))
            and len(segs[i]) == 1
            and (
                not cur
                or ln.words[0].x0
                <= min(lines[j].words[0].x0 for j in cur if lines[j].words) + 2.0
            )
        ):
            flush()
            continue
        if cur:
            prev = lines[cur[-1]]
            if ln.top - prev.bottom > 2.2 * max(ln.size, prev.size):
                flush()
        if is_row(i):
            counts_row(i)
            cur.append(i)
        elif cur and (
            is_row(cur[-1])
            or (
                any(is_row(j) for j in cur)
                and (
                    _continues(ln)
                    or at_inner_col(ln)
                    # A d% row whose columns print too close to segment
                    # ("04-05 M154 Cognizance crystal, 17 points" is one
                    # segment at the block gutter) still starts at the rows'
                    # x; consecutive tight rows must not end the block.
                    or (
                        bool(ln.words)
                        and ln.words[0].text[:1].isdigit()
                        and abs(
                            ln.words[0].x0
                            - min(segs[j][0][0] for j in cur if is_row(j))
                        )
                        <= 3.0
                    )
                )
            )
        ):
            # A cell label may wrap over several lines, each one continuing
            # in lowercase - or, for list-valued cells (a column of sage
            # names, one per line), starting at the cell column's x.
            cur.append(i)
        else:
            flush()
    flush()
    return blocks


def _continues(ln: Line) -> bool:
    text = render_line(ln)
    return bool(text) and (text[0].islower() or text[0] in ")( ")


def _cell_shape(lines, members, c0: float, c1: float, body: float) -> bool:
    """Whether an off-pattern row's ink in a column reads as a cell of it.

    Only rows that are shaped like the table's own rows may vouch for a column
    without further evidence; a row with a different segment count is usually
    prose, a caption or a wrapped tail, and prose crosses every column it lies
    above. A short, punctuated-as-a-value run inside the column's width is a
    cell: `Turn or rebuke` on the cleric's 1st level row, `Special` in its
    header. A clause is not: `this profession. But for the few who do, the`
    beside it is a sidebar sentence, and taking it as a cell is how a 6-column
    table was invented on page 325.
    """
    for i in members:
        ln = lines[i]
        if ln.virtual:
            continue
        inside = [w for w in ln.words if w.x0 <= c1 + 2 and w.x1 >= c0 - 2]
        if not inside:
            continue
        text = " ".join(w.text for w in inside)
        if len(inside) > 3 or "," in text or text.rstrip().endswith("."):
            return False
        return not _continues(Line(inside))
    return False


CAPTION_ROW_RE = re.compile(
    r"^(?:table|figure|chart)\s+[0-9IVX][0-9A-Za-z.\u2013-]*\s*:", re.IGNORECASE
)


def _is_label_cell(cell) -> bool:
    """A cell opening with a colon-ended row label, not a column name.

    Only the cell's first line is tested: a stat-block row can absorb the
    paragraph that follows it on the page ("Level Adjustment:" and then prose),
    and its column is a label column all the same.
    """
    if cell is None:
        return False
    text = ""
    for ln in cell.lines:
        if ln.words:
            text = render_line(ln).strip()
            break
    return bool(text) and text.endswith(":") and len(text.split()) <= 3


def _label_column_cell(cell) -> bool:
    """A cell of a label column: a row label, or empty beside a wrapped value.

    "Abilities: | Str 12, Dex 13, Con 14," continues on the next grid row with
    an empty cell under the label column, which is still not a header row.
    """
    return cell is not None and (cell.empty or _is_label_cell(cell))


def _is_caption(lines: list[Line], members: list[int]) -> bool:
    """A numbered caption line ("Table 1-1: The Crusader ...").

    It opens a table's block and repeats the caption the page prints above
    the grid; it is prose, not a header row, and is left out of the table.
    """
    text = " ".join(render_line(lines[i]) for i in members).strip()
    return bool(CAPTION_ROW_RE.match(text))


def _framed_title(lines, members, frames, cols=()) -> bool:
    """A line the page rules *under*: a title over the grid, not a header row.

    ``_is_caption`` recognises the numbered case ("Table 1-1: The Crusader"),
    which is the caption style of most of these books. A caption set without a
    number -- and, worse, a multi-line title whose second line is the label of
    the block below it -- is invisible to a regex, and the grid then swallows it
    as the table's first column. The drawn structure says otherwise: the rules
    start below the ink, so the ink is not in the table. DMG page 96 is that
    case, and it is the last bogus header in the corpus.
    """
    if frames is None or not members:
        return False
    row = [lines[i] for i in members]
    x0 = min(ln.x0 for ln in row)
    x1 = max(ln.x1 for ln in row)
    top = min(ln.top for ln in row)
    bottom = max(ln.bottom for ln in row)
    span = (cols[0][0], cols[-1][1]) if cols else None
    return frames.title_above_box(x0, x1, top, bottom, *(span or ()))


def _bold_row(lines: list[Line], members: list[int]) -> bool:
    """A row whose words are predominantly bold: a header line, not data.

    Column names are set bold in these tables; a cell holding "(Good)" or a
    stray non-bold glyph still leaves the line's bold share above 0.7.
    """
    ws = [w for i in members for w in lines[i].words if not w.hidden]
    return bool(ws) and sum(1 for w in ws if w.bold) >= 0.7 * len(ws)


def _opens_with_label(ln: Line) -> bool:
    """True when a line opens with a bold run ending in a colon ("Attacks:")."""
    run: list[str] = []
    for w in ln.words:
        if not w.bold:
            break
        run.append(w.text)
    return bool(run) and run[-1].endswith(":")


def _is_continuation(
    text: str, prev_text: str, indented: bool, repeated: bool = False
) -> bool:
    """A line that continues the label above it: a wrapped phrase, not a new row."""
    if not text:
        return False
    # "etc. . . ." below a grid is the book's way of saying the table continues;
    # it is not the tail of the value above it, and gluing it produced
    # | 44-45<br>etc. . . . | on Player's Handbook Table 1-1.
    if TRAILING_NOTE_RE.match(text.strip()):
        return False
    # A line whose text the block prints more than once is a value repeated down
    # the rows, not the tail of the row above it. This is what the fold on
    # Table 1-1 got wrong: the page's column seam cuts that table's merged cell
    # "Can't cast spells tied to this ability" after "Can't", the right fragment
    # opens with lowercase "cast", and the phrase - printed once for each of five
    # ability scores - folded into the header line and turned five data rows into
    # a second header band (the tall header cell, the empty columns, the 19-row
    # half beside a 24-row one). Geometry cannot separate this from a legitimate
    # wrap: a cleric stat table on page 31 has a tail hanging 37.5pt left of the
    # header above it, and there the fold is right, so any threshold that rejects
    # one rejects the other. Repetition can.
    if repeated:
        return False
    if text[0].islower() or text[0] in ")(":
        return True
    unbalanced = prev_text.count("(") > prev_text.count(")")
    return indented and unbalanced


def _aligned_table(lines, segs, block, body, frames=None, band=None) -> Optional[AlignedResult]:
    # Group lines into rows. A row starts at a new label; continuation lines
    # (wrapped labels) join the row above them.
    rows: list[list[int]] = []
    base = min(segs[i][0][0] for i in block if segs[i]) if block else 0.0
    texts = {i: render_line(lines[i]) for i in block}
    # How many times the block prints each line's text, which is what tells a
    # repeated cell value from the tail of a wrapped one (see _is_continuation).
    repeats = Counter(t.strip() for t in texts.values() if t.strip())
    # How deep a row of this table is, measured before rows exist: the segment
    # count most of the block's lines print. A wrapped tail is what is left over
    # when one cell's text needs a second line, so it carries FEWER segments than
    # the line above it ("unarmed strike" under the monk's 1st-level row is one).
    # A line with a full row's worth of segments is a row whatever its first word
    # looks like - and the line the PHB's p31 gutter cut opens with lowercase
    # `undead 3 1+1 - -`, which the continuation rule folded into the spell-level
    # header, costing 1st level its values and misaligning the two halves of the
    # table by a row when they were stitched. Cells are short; a footnote is not,
    # so a long run of words is prose and stays foldable.
    # Which of these lines reach into the band the page's columns were split at.
    # A block that does has ink the corridor cut, so it is half of something wider
    # than a column, and the two rules below - splitting a wrapped header label at
    # a repeated start, and promoting a line deeper than the rows - are what put
    # that table back together. A block that does NOT is a table set inside one
    # column, where both rules only ever invent columns: measured on the
    # Player's Handbook, applying them there took the attitude table on p72 from 7
    # columns to 11, the armour check-penalty table from 9 to 10, the ship table
    # from 8 to 9, and turned the sidebar prose beside the half-orc monk's skill
    # list on p325 into two more columns of its table.
    # How many of the block's lines reach into the band. A table the corridor cut in
    # two has its rows crossing, consistently, because every row of it was printed
    # across the seam; a lone crossing line is just a wide line - a spanning header
    # label, or a wrapped tail - and its column pattern belongs to this block alone.
    crossings = sum(
        1 for i in block if lines[i].x1 > band[0] + 1.0 and lines[i].x0 < band[1] - 1.0
    ) if band is not None else 0
    seam = crossings >= 2
    if crossings == 1 and band is not None:
        # One crossing line can be a half's own row: a page-width table cut at
        # its seam leaves the label that ran over the column edge on the far
        # side (`undead 3 1+1 ...` of Table 3-6), and once the page's footnote
        # lines are rejoined and stop padding the count there is nothing else
        # in the block to cross. A lone crossing line that is one cell deeper
        # than every other row, and whose cells all sit on starts the block
        # repeats, is that row rather than a spanning header label or a wrapped
        # tail - both of which carry fewer, not more, segments than the rows.
        cross = [
            i for i in block
            if lines[i].x1 > band[0] + 1.0 and lines[i].x0 < band[1] - 1.0
        ]
        shape0 = Counter(len(segs[i]) for i in block if len(segs[i]) >= 2)
        fullest0 = max(shape0, key=lambda n: (shape0[n], -n)) if shape0 else 0
        if (
            len(cross) == 1
            and fullest0 >= 2
            and len(segs[cross[0]]) == fullest0 + 1
            and all(
                sum(
                    1
                    for w in lines[cross[0]].words
                    if not w.hidden and a - 0.5 <= w.x0 and w.x1 <= b + 0.5
                )
                <= 3
                for a, b in segs[cross[0]]
            )
        ):
            seam = True
    # ...and the block has to be one side of that cut, not something that already
    # saw the whole page. A block reaching from before the band to past it was never
    # split by the corridor: it is two tables printed side by side, or a block on a
    # page whose columns the reader failed to separate at all. Its neighbours' cells
    # are not its columns, and treating them as such widens the grid - the attitude
    # table on page 72 (6 columns) and the influencing-attitudes table beside it (3)
    # came out as one 11-column table, and the half-orc monk's skill list on page 325
    # gained its sidebar's prose as two of its columns.
    if seam:
        bx0 = min(lines[i].x0 for i in block)
        bx1 = max(lines[i].x1 for i in block)
        seam = not (bx0 < band[0] and bx1 > band[1])
    deep_lines: set[int] = set()
    shape = Counter(len(segs[i]) for i in block if len(segs[i]) >= 2)
    fullest = max(shape, key=lambda n: (shape[n], -n)) if shape else 0
    # The x positions the block's lines start cells at, however they are justified:
    # what makes a deep line a row of THIS table rather than a prose line that
    # happens to break into many segments (a footnote's leader gaps do that).
    probe: list[list[float]] = []
    # Sorted, or the grouping runs away: the first start of the next line down is
    # further left than the last start of the line before it, and a chained test
    # written against the previous element sees that as a match and puts every
    # start on the page in one group.
    for x0 in sorted(x for i in block for x, _ in segs[i]):
        if probe and x0 - probe[-1][-1] <= 2.5:
            probe[-1].append(x0)
        else:
            probe.append([x0])
    common = {sum(b) / len(b) for b in probe if len(b) >= 3}
    for i in block:
        text = texts[i]
        if rows:
            prev_text = texts[rows[-1][-1]]
            indented = bool(segs[i]) and segs[i][0][0] > base + 4
            deep = seam and len(segs[i]) == fullest + 1 >= 3 and all(
                sum(
                    1
                    for w in lines[i].words
                    if not w.hidden and a - 0.5 <= w.x0 and w.x1 <= b + 0.5
                )
                <= 3
                for a, b in segs[i]
            )
            aligned = sum(
                1 for a, _ in segs[i] if any(abs(a - c) <= 2.5 for c in common)
            )
            # One cell deeper than the table's own rows, and every one of those
            # cells but the overflow sits on a start the rows below repeat: that is
            # a row of this grid whose label ran wide, not a prose line. Requiring
            # exactly one extra let the p31 row through while a paragraph with two
            # leader gaps in it (which is what churned p325's skill tables into
            # three) does not.
            deep = deep and aligned >= len(segs[i]) - 1
            if not deep and _is_continuation(
                text, prev_text, indented, repeats[text.strip()] > 1
            ):
                rows[-1].append(i)
                continue
            if deep:
                deep_lines.add(i)
        rows.append([i])  # a new label starts a new row

    # Columns come from the data rows (those with the most segments). Headers
    # and other rows are then attached to the column they overlap, or the
    # nearest one, so an offset header does not create a column of its own.
    # The pattern is the largest segment count shared by several rows; a
    # lone wider row is an artifact ("43 D247 Apparatus of Kwalish" in a d%
    # list of 2-segment rows) and must not become the only data row - the
    # fallback that follows would fold every segment into one column.
    seg_counts = [len(segs[members[0]]) for members in rows]
    shared = {n: seg_counts.count(n) for n in set(seg_counts)}
    most = next(
        (n for n in sorted(shared, reverse=True) if n >= 2 and shared[n] >= 3),
        max(seg_counts),
    )
    data = [r for r, n in enumerate(seg_counts) if n == most]
    if len(data) < 2:
        data = list(range(len(rows)))

    # Column edges, from the rows shaped like the table's own rows.
    row_segs = [(lines[rows[r][0]], seg) for r in data for seg in segs[rows[r][0]]]
    data_segs = sorted((x0, x1) for _ln, (x0, x1) in row_segs)
    # A header label that wraps is printed as one segment across two columns: the
    # cleric's Table 3-6 puts `Level` at x35-52 and the wrapped `Attack Bonus` at
    # x62-106, 10.1 points apart, which the body gutter (11.4pt) does not call a
    # break. Left alone that wide segment also wins the clustering below - starts
    # join when they fall within 2pt of the previous span's end - so it swallows
    # the x62 the data rows repeat and emits `1st +0` as one cell: 15 columns
    # where the page prints 16. Cut such a segment at a start the block repeats,
    # but only where the words on its own line also break there. Dropping the
    # straddling segment instead - the obvious move - deletes the column it covers
    # and fragments the PHB's weapons table on p116 from 8 columns into 5 + 3,
    # because there the wide segment really is a single cell.
    starts = sorted(x0 for x0, _ in data_segs)
    grouped: list[list[float]] = []
    for x in starts:
        if grouped and x - grouped[-1][-1] <= 2.5:
            grouped[-1].append(x)
        else:
            grouped.append([x])
    supported = (
        [sum(b) / len(b) for b in grouped if len(b) >= 3] if seam else []
    )
    cut: list[tuple[float, float]] = []
    for ln, (x0, x1) in row_segs:
        edges = [
            s
            for s in supported
            if x0 + 3.0 < s < x1 - 3.0 and any(abs(w.x0 - s) <= 2.5 for w in ln.words)
        ]
        if edges:
            # End the span just short of the start the rows repeat, and leave the
            # part beyond it out: that column is already defined by the rows that
            # open on it, so all the wide span contributes is the weld. Pulling the
            # end back (rather than recording a barrier to merge around) is what
            # keeps the pieces from being re-joined by the very next start.
            cut.append((x0, min(edges) - STRADDLE_PULL))
        else:
            cut.append((x0, x1))
    data_segs = sorted((a, b) for a, b in cut if b - a > 0.4)
    cols: list[list[float]] = []  # [x0, x1]
    for x0, x1 in data_segs:
        if cols and x0 <= cols[-1][1] + 2.0:
            cols[-1][1] = max(cols[-1][1], x1)
        else:
            cols.append([x0, x1])
    if len(cols) < 2 or len(cols) > MAX_COLUMNS:
        return None

    # Each column must be used by at least two rows, else it is a coincidence.
    # Rows outside ``data`` count, because a column the table labels and then
    # leaves nearly blank has no full-shaped user at all: the cleric's Table 3-6
    # prints `Special / Turn or rebuke undead` on the 1st level row and nothing
    # for 2nd-20th, so `Special`'s only two users are the header and that one
    # row - and the guard used to reject the entire left half of a page-width
    # table over it, which also deprived the seam stitcher of the pair it needs.
    # An off-pattern row may only vouch for a column with a cell-shaped segment:
    # otherwise ordinary justified prose, which crosses anything, manufactures
    # columns (measured: a 6-column table invented on page 325 out of sidebar
    # sentences about the monk's path).
    if len(data) >= 2:
        for c0, c1 in cols:
            if seam:
                # See the note above: a column printed once is legitimate on the
                # half of a page-width table (`Special`), and only there.
                users = {
                    r
                    for r in range(len(rows))
                    if any(x0 <= c1 + 2 and x1 >= c0 - 2 for x0, x1 in segs[rows[r][0]])
                    and (r in data or _cell_shape(lines, rows[r], c0, c1, body))
                }
            else:
                users = {
                    r
                    for r in data
                    if any(x0 <= c1 + 2 and x1 >= c0 - 2 for x0, x1 in segs[rows[r][0]])
                }
            if len(users) < 2:
                return None

    # A stat block is not a table: if every row opens with a bold label
    # ("Attacks: ...", "Damage: ...") or with the lowercase continuation of
    # a wrapped value, only two rows share the fullest segment pattern, and
    # the block is ragged (a short value pulled in as a one-cell row) or
    # contains a wrapped value, the extra "columns" are justified gaps
    # inside wrapped values. Comparative stat tables fill their value
    # columns on nearly every row, so their fullest pattern is shared by
    # many rows; a two-row tail of such a table is full-width throughout.
    fullest = sum(1 for n in seg_counts if n == most)
    openers = [lines[members[0]] for members in rows]
    ragged = any(len(segs[members[0]]) < most for members in rows)
    if (
        fullest <= 2
        and all(_opens_with_label(ln) or _continues(ln) for ln in openers)
        and (ragged or any(_continues(ln) for ln in openers))
    ):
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
                if gap > gutter and members[0] not in deep_lines:
                    return None  # stray segment far from any column: not a table
                # A row promoted above for carrying a full row's worth of aligned
                # cells may also hold ink that overran its own column on the page:
                # `Turn or rebuke undead` is wider than the `Special` column that
                # prints it, so its last word is set past the column the table
                # numbers start in. It belongs to the neighbour it came from, which
                # the seam rule in _merge_halves then collects; rejecting the block
                # over it is what lost the right half of Table 3-6 entirely.
            # A header segment that spans two columns must not stretch one of them
            # over the other: the column grows right only up to its neighbour,
            # and a full-width row segment attached to a later column must not
            # pull that column's left edge across its neighbour ("95-100 M282
            # +10 armor/shield" would swing column 2 over the d% column).
            right_limit = cols[k + 1][0] - 2.0 if k + 1 < len(cols) else math.inf
            if k == 0 or x0 >= cols[k - 1][1]:
                cols[k][0] = min(cols[k][0], x0)
            cols[k][1] = max(cols[k][1], min(x1, right_limit))

    # Multi-line headers: a wide table's column names are often set over two
    # or three bold lines ("Base" / "Attack Bonus", "Maneuvers" / "Known"),
    # which would otherwise read as one header row plus body rows carrying
    # half a column name each. Fold the bold run above the first data row
    # into a single header band (its lines render as one cell per column,
    # joined with <br>), and leave a numbered caption line above that run out
    # of the table: "Table 1-1: The Crusader" repeats the caption the page
    # prints above the grid and is prose, whatever weight it is set in.
    first_data = min(data) if data else len(rows)
    dropped_caption = False
    header_rows = first_data
    if first_data >= 1:
        # Leading caption lines ("Table 1-1: The Crusader") sit above the
        # header and are prose; the header itself is the run of rows between
        # them and the first data row.
        lead = 0
        while lead < first_data and (
            _is_caption(lines, rows[lead])
            or _framed_title(lines, rows[lead], frames, cols)
        ):
            lead += 1
        if lead:
            caption_idx = {i for r in rows[:lead] for i in r}
            block = [i for i in block if i not in caption_idx]
            rows = rows[lead:]
            dropped_caption = True
        header_rows = first_data - lead
        if header_rows >= 2 and all(_bold_row(lines, r) for r in rows[:header_rows]):
            merged = [i for r in rows[:header_rows] for i in r]
            rows = [merged, *rows[header_rows:]]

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

    # A one-segment line that starts in the label column is wrapped label text, even
    # where a long word runs past the column edge: keep its words in that column.
    label_end = cols[1][0] - 4.0 if len(cols) > 1 else math.inf
    words = []
    forced: set[int] = set()
    seen_row = False
    for i in block:
        ln = lines[i]
        words.extend(ln.words)
        if len(segs[i]) >= 2:
            seen_row = True
        elif seen_row and _continues(ln) and segs[i][0][0] < label_end:
            forced.update(id(w) for w in ln.words)  # wrapped label continuation
    tb = _build(cells_bbox, words, body, "text", forced)
    if tb is None or tb.nrows < 2 or tb.ncols < 2 or tb.fill_ratio() < 0.5:
        return None
    if dropped_caption and header_rows == 0:
        # A caption was the only line above the grid, so the table prints no
        # header row at all: every row is data (GFM cannot say so).
        tb.has_header = False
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


def _build(
    cells_bbox, words, body, detector, forced: frozenset | set = frozenset()
) -> Optional[TableBlock]:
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
        if (
            key not in origins
            or cell.rowspan * cell.colspan > origins[key].rowspan * origins[key].colspan
        ):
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
        if id(w) in forced:
            cx = table_bbox[0] + 1.0  # a wrapped label line: its first column, whatever its extent
        if not _contains(table_bbox, cx, cy):
            # A ruled grid has drawn borders: a word outside them is not in it.
            # A text-detected grid ends where its columns' ink does, so a word
            # can belong to a row and still sit past the edge - a merged cell
            # whose sentence is wider than the columns it spans. The word's own
            # line was claimed as a table row, so keep it: clamp it into the box
            # and let it join the nearest cell instead of vanishing.
            if detector != "text":
                continue
            cx = min(max(cx, table_bbox[0] + 1.0), table_bbox[2] - 1.0)
            cy = min(max(cy, table_bbox[1] + 1.0), table_bbox[3] - 1.0)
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
    tb = TableBlock(bbox=table_bbox, detector=detector, grid=grid)
    if len(grid) >= 2 and all(row and _label_column_cell(row[0]) for row in grid):
        # Every row opens with a colon-ended label ("Hit Dice:", "Speed:"): the
        # first column is a label column, so no row is a header. GFM would
        # print the first stat line as the header and HTML would tag it <th>.
        # A wrapped value leaves an empty cell beside it, which is still the
        # label column: "Abilities: | Str 12, Dex 13, Con 14," / " | Int 13…".
        tb.has_header = False
    return tb


# ------------------------------------------------------------------- rendering

def _cell_markdown(cell: Cell, resolve: Callable[[str], Optional[str]]) -> str:
    return "<br>".join(
        render_line(ln, resolve, skip_hidden=True) for ln in cell.lines if ln.words
    )


def render_table(tb: TableBlock, resolve: Callable[[str], Optional[str]]) -> str:
    """Render as a GFM pipe table when the grid is plain, else as HTML."""
    # A lone row has no body beneath it, so it is data whatever the detector
    # read: in GFM it would print as a bare header line with no rows (the
    # feat-swap lists in Cityscape emit one row per pair), and in HTML it
    # would promote a data row to <th>.
    if tb.nrows < 2:
        tb.has_header = False
    # GFM's first row is always the header, so a headerless table (e.g. an
    # indexed run with no caption line above it) must fall through to HTML,
    # where every row can stay a data row.
    plain = (
        tb.has_header
        and all(c.rowspan == 1 and c.colspan == 1 for c in tb.origins())
    )
    if plain and tb.ncols >= 2:
        rows = []
        for r, row in enumerate(tb.grid):
            # A position with no cell is a cell the page left blank: a stitched
            # table's rows, or a grid whose columns are not filled on every row.
            # GFM has room for that; HTML would shorten the row instead.
            cells = [
                _cell_markdown(cell, resolve).replace("|", "\\|") if cell else ""
                for cell in row
            ]
            rows.append("| " + " | ".join(cells) + " |")
            if r == 0:
                rows.append("| " + " | ".join(["---"] * len(row)) + " |")
        return "\n".join(rows)

    out = ["<table>"]
    for r, row in enumerate(tb.grid):
        tag = "th" if (r == 0 and tb.has_header) else "td"
        out.append("<tr>")
        for c, cell in enumerate(row):
            if cell is None or cell.row != r or cell.col != c:
                continue  # covered by a span from above/left, or an empty grid position
            attrs = ""
            if cell.rowspan > 1:
                attrs += f' rowspan="{cell.rowspan}"'
            if cell.colspan > 1:
                attrs += f' colspan="{cell.colspan}"'
            text = "<br>".join(
                html.escape(render_line(ln, resolve, skip_hidden=True), quote=False)
                for ln in cell.lines
                if ln.words
            )
            out.append(f"<{tag}{attrs}>{text}</{tag}>")
        out.append("</tr>")
    out.append("</table>")
    return "\n".join(out)


# ------------------------------------------------ straddling table halves

STITCH_MIN_ROWS = 3  # fewest rows for two fragments to be halves of one table
STITCH_ROW_TOL = 2.0  # how far a half's row baseline may sit from its twin's
STITCH_BAND_EPS = 1.0  # points by which a half's ink must intrude on the gutter
TOTAL_LABEL_RE = re.compile(r"^total\b", re.I)  # the `Total` set over `Pop.`


def _section_starts(tb: TableBlock) -> list[tuple[int, int, str]]:
    """Rows where a table starts over, as ``(start, header_row, title)`` triples.

    The DMG's Table 1-1 prints one grid in four sections, each headed by the
    section's name and the column labels again, with the total row under the
    population column. The reader gets one 57-row grid for the left half and
    one 10-column grid per section for the right half, so the stitcher has to
    pair four sections, not one table.

    A section starts where the first row's cells repeat. The single-label rows
    printed between two sections (the section's name, and the `Total` set over
    the population column) belong to the section below them, not to the one
    that ended, so they are taken as that section's title rows and never left
    as orphan rows of the grid above.

    The label rows and the `Total` row have the same shape - one filled cell -
    so a section's own last row must not look like a label to fold.
    """
    texts = [tuple(_plain(c).strip() if c is not None else "" for c in row) for row in tb.grid]
    if not texts or not any(texts[0]):
        return [(0, 0, "")]
    header = texts[0]
    # A row only counts as a repeated header if it could be one: a run of short
    # labels filling most of the columns. A data row that happens to repeat
    # (two identical entries in the same table) has long cells or empty ones and
    # must not cut the table in two - measured on the Rules Compendium and the
    # 3.5 Update Booklet, where splitting on a repeated data row emitted one
    # row twice and invented a one-row HTML table.
    def is_header_like(row) -> bool:
        filled = [t for t in row if t]
        if len(filled) < max(2, len(row) // 2):
            return False
        return all(len(t.split()) <= 2 for t in filled)

    if not is_header_like(header):
        return [(0, 0, "")]
    repeats = [r for r in range(len(texts)) if texts[r] == header]
    # A section must hold at least one row of its own; two adjacent repeats are
    # one header printed twice, not two sections.
    repeats = [
        r for i, r in enumerate(repeats) if i == 0 or r - repeats[i - 1] > 1
    ]
    if len(repeats) < 2:
        return [(0, 0, "")]
    out: list[tuple[int, int, str]] = []
    prev_end = 0
    for k, hdr in enumerate(repeats):
        start = hdr
        title = ""
        if k > 0:
            while start > prev_end:
                filled = [t for t in texts[start - 1] if t]
                if len(filled) == 1:
                    start -= 1
                else:
                    break
            title = " ".join(
                t
                for r in range(start, hdr)
                for t in texts[r]
                if t and not TOTAL_LABEL_RE.match(t)
            ).strip()
        out.append((start, hdr, title))
        prev_end = start + 1
    return out


def _fold_over_header(
    tb: TableBlock, over: list[tuple[tuple, list]]
) -> tuple[TableBlock, set[int]]:
    """Fold the labels printed above a header row into the columns they name.

    The DMG sets `Total` over `Pop.`, so that column's label is "Total Pop.".
    A label is folded into the header cell it sits inside, its printed lines
    kept whole so `Total<br>Pop.` renders as the two lines the page shows.

    A label over the row-label column is the section's title, not a column
    name: a table's first column is headed by its own name, and the section
    title is the caption above the grid. Those labels are left alone and their
    lines returned so the caller can use them as the caption.

    ``over`` holds ``(bbox, lines)`` for each label: the grid's label rows, or a
    stray line above the block that the detector never claimed.
    """
    if not over or not tb.grid:
        return tb, set()
    head = tb.grid[0]
    left = set()
    for bbox, lines in over:
        text = " ".join(w.text for ln in lines for w in ln.words).strip()
        if not text or len(text.split()) > 2:
            continue
        for c, hcell in enumerate(head):
            if hcell is None or hcell.empty:
                continue
            if not (bbox[0] >= hcell.bbox[0] - 2 and bbox[2] <= hcell.bbox[2] + 2):
                continue
            if c == 0:
                # Over the row-label column: the section's title, which is the
                # caption above the grid rather than a column name.
                left.update(id(ln) for ln in lines)
            else:
                hcell.lines = [*lines, *[ln for ln in hcell.lines if ln.words]]
            break
    return tb, left


def _stray_labels(lines, tb: TableBlock, body: float) -> list[tuple[tuple, list]]:
    """One- or two-word lines left above a block: its caption and super-header.

    The DMG prints the first section's name and `Total` above its grid, and the
    block detector - which keeps only runs of two-segment rows - leaves them
    out. They are the section's caption and the label over the population
    column, so they are read back from the page rather than emitted as stray
    paragraphs above the table.
    """
    if not lines:
        return []
    top = tb.bbox[1]
    out = []
    for ln in lines:
        if not ln.words or ln.top >= top:
            continue
        if top - ln.bottom > 2.6 * body:
            continue
        if ln.x0 < tb.bbox[0] - 4.0 or ln.x1 > tb.bbox[2] + 4.0:
            continue
        if len(ln.words) > 2:
            continue  # the table's numbered caption, a heading of its own
        if BAND_PUNCT_RE.search(" ".join(w.text for w in ln.words)):
            continue
        out.append(((ln.x0, ln.top, ln.x1, ln.bottom), [ln]))
    out.sort(key=lambda item: item[0][1])
    return out


def _section_block(
    tb: TableBlock, start: int, header: int, extra: list[tuple[tuple, list]] = ()
) -> tuple[TableBlock, str, set[int]]:
    """A section of ``tb`` as a table of its own, with the header on top.

    The section's label rows (its name, and the `Total` over the population
    column) sit above the repeated header in the grid. They are not rows of the
    grid: a table's first row is its header, and leaving a label there would
    make the section's first line a one-cell row where the header belongs.

    Returns the section, the title found among its labels (if any), and the
    ids of the stray lines the section took in.
    """
    hi = header - start
    over = [
        (c.bbox, c.lines)
        for row in tb.grid[start:header]
        for c in row
        if c is not None and not c.empty
    ]
    over = [*list(extra), *over]
    rows = tb.grid[start + hi :]
    grid = [
        [replace(c, row=i) if c is not None else None for c in row]
        for i, row in enumerate(rows)
    ]
    cells = [c for row in grid for c in row if c is not None]
    bbox = tb.bbox
    if cells:
        bbox = (
            tb.bbox[0],
            min(c.bbox[1] for c in cells),
            tb.bbox[2],
            max(c.bbox[3] for c in cells),
        )
    section = TableBlock(
        bbox=bbox, detector=tb.detector, grid=grid, has_header=tb.has_header
    )
    folded, left = _fold_over_header(section, over)
    title = " ".join(
        " ".join(w.text for w in ln.words)
        for _bbox, lines in over
        for ln in lines
        if id(ln) in left
    ).strip()
    taken = {
        id(ln)
        for _bbox, lines in extra
        for ln in lines
    }
    return folded, title, taken


def _split_sections(
    tb: TableBlock, lines=(), body: float = 9.0
) -> list[tuple[str, TableBlock, set[int]]]:
    """``tb`` split at its repeated header rows, each piece with its own title.

    The first section's name and super-header are printed above the block, so
    they arrive as lines the detector never claimed; they are taken in here and
    the title is returned for the caller to use as the section's caption. The
    third element of each entry is the ids of those stray lines, so the caller
    can mark them consumed instead of emitting them again.
    """
    starts = _section_starts(tb)
    if len(starts) < 2:
        return [("", tb, set())]
    stray = _stray_labels(lines, tb, body)
    out: list[tuple[str, TableBlock, set[int]]] = []
    for k, (start, header, title) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(tb.grid)
        piece = tb
        if end < len(tb.grid):
            piece = TableBlock(
                bbox=tb.bbox,
                detector=tb.detector,
                grid=tb.grid[:end],
                has_header=tb.has_header,
            )
        extra = stray if k == 0 else []
        section, found, taken = _section_block(piece, start, header, extra)
        out.append((title or found, section, taken))
    return out


def _row_tops(tb: TableBlock) -> list[float]:
    """The top of each grid row, from the cells that start it."""
    tops = []
    for row in tb.grid:
        cells = [c for c in row if c is not None]
        tops.append(min(c.bbox[1] for c in cells) if cells else float("inf"))
    return tops


def _straddles(ga, tb_a, gb, tb_b, lo, hi) -> bool:
    """Is the left fragment the left half of the right fragment's table?"""
    if ga[1] == gb[1]:  # the same column: two tables, not two halves
        return False
    left, right = (tb_a, tb_b) if tb_b.bbox[0] >= tb_a.bbox[0] else (tb_b, tb_a)
    if min(left.nrows, right.nrows) < STITCH_MIN_ROWS:
        return False
    # Halves of one table are cut by a vertical line, so they overlap vertically;
    # two tables stacked in one column do not (and belong in one group anyway).
    if min(left.bbox[3], right.bbox[3]) - max(left.bbox[1], right.bbox[1]) <= 0:
        return False
    # The page gutter is the band the body's rows avoid. Two tables set side by
    # side in the two columns respect it: the left one stops short of `lo` and
    # the right one begins after `hi`. Halves of one page-width table do not -
    # the boundary that cut them is inside the band.
    if left.bbox[2] <= lo + STITCH_BAND_EPS and right.bbox[0] >= hi - STITCH_BAND_EPS:
        return False  # both halves respect the band: two tables, not one
    # Rows are paired by baseline, not by index: a half whose merged cell ran
    # over into its header row has fewer rows than its twin, and the columns
    # still belong to the same printed rows.
    ta, tb = _row_tops(left), _row_tops(right)
    paired = sum(1 for x in ta if any(abs(x - y) <= STITCH_ROW_TOL for y in tb))
    return paired >= STITCH_MIN_ROWS and paired >= 0.6 * min(len(ta), len(tb))


MAX_BAND_WORDS = 8  # a header band is a label, not a sentence
RIGHT_SIDE = 1  # layout.RIGHT: the words of this line went to the right column
BAND_PUNCT_RE = re.compile(r"[.!?,;:]")  # prose punctuation: not a column label


def _shared_baselines(tb_a: TableBlock, tb_b: TableBlock) -> int:
    """How many of one table's row baselines the other table also has."""
    tb = _row_tops(tb_b)
    return sum(1 for x in _row_tops(tb_a) if any(abs(x - y) <= STITCH_ROW_TOL for y in tb))


def _header_bands(lines, top, other_side, mid, body):
    """Header bands a table's other half left stranded in its own column.

    A page-width table's column labels are printed above its columns, so the
    cut leaves one label stranded in the right-hand column, above the table's
    right half. Left where it is, it is read as prose and lands wherever the
    right column flows - inside a bullet list, breaking its sentence - so it is
    moved to the table's own side of the gutter and read with the caption.
    """
    out = []
    for ln in lines:
        if ln.side != other_side or not ln.words or len(ln.words) > MAX_BAND_WORDS:
            continue
        if ln.bottom > top + 0.5 * body or top - ln.bottom > 4.0 * body:
            continue
        if (ln.x0 + ln.x1) / 2.0 < mid:
            continue  # the band belongs to the other column
        if BAND_PUNCT_RE.search(" ".join(w.text for w in ln.words)):
            continue
        out.append(ln)
    return out


def stitch_straddle_halves(found, gutter, lines=(), body=9.0):
    """Reunite the halves of a table that a page's column gutter cut in two.

    A page is read column by column, so a table wider than one column - the
    Player's Handbook's Table 1-1, whose twelve columns run the full text width -
    is found as two fragments, one per column. Each is rendered as its own
    table, and because the fragments sit in different columns they are emitted
    wherever their halves happened to fall: the left half after the caption, the
    right half in the middle of a bullet list, with the paragraph it was set
    inside broken around it.

    Two fragments are stitched when they sit in different columns, overlap
    vertically, and share row baselines, and when at least one of them carries
    ink inside the band that supposedly separates the page's columns - the sign
    that the boundary between them is a table column gap and not a gutter. Two
    tables set side by side in the two columns keep their distance from the band
    and are left alone.

    Returns the stitched fragment list and the identities of the header bands
    that must follow the table back to its own column.
    """
    out: list[tuple] = []
    taken: set[int] = set()
    moved: set[int] = set()
    for i, (ga, a) in enumerate(found):
        if i in taken:
            continue
        # A table printed in sections (the DMG's Table 1-1: one grid per
        # district population band, each headed again) arrives as a left block
        # holding every section and one right block per section. Split before
        # pairing: without the split only the tallest right fragment pairs, and
        # the others are emitted a second time beside the merged grid.
        #
        # Only a block that has a right half to pair with is split. A table that
        # repeats its header down a page and has no twin beside it - the DMG's
        # trap and scroll tables, the playing-card grid - is one table, and
        # splitting it would emit a caption per page-quire of rows for nothing.
        sections = _split_sections(a.table, lines, body)
        if len(sections) > 1 and _sections_pair_distinctly(
            ga, sections, found, gutter, taken, skip=i
        ):
            pieces = []
            for title, piece, taken_ids in sections:
                ids = a.line_ids | taken_ids
                res = _stitch_one(ga, AlignedResult(piece, ids), found, gutter,
                                  lines, body, taken, moved, skip=i)
                if res is None:
                    # No right half pairs with this section: keep the section on
                    # its own rather than dropping it from the page.
                    res = AlignedResult(piece, ids)
                if title:
                    res = AlignedResult(res.table, res.line_ids,
                                        caption=_join_caption(title, res.caption))
                pieces.append((ga, res))
            out.extend(pieces)
            continue
        merged = _stitch_one(ga, a, found, gutter, lines, body, taken, moved, skip=i)
        if merged is None:
            out.append((ga, a))
            continue
        out.append((ga, merged))
    return out, moved


def _join_caption(title: str, caption: str) -> str:
    """The section's title above any header band the halves already carried."""
    return "\n\n".join(t for t in (title, caption) if t)


def _sections_pair_distinctly(ga, sections, found, gutter, taken, skip=None) -> bool:
    """Does each section pair with a right half of its own?

    A table printed in sections across the gutter (DMG Table 1-1) has one right
    fragment per section, and each section shares baselines with its own. A
    table that merely repeats its header on a continued page has at most one
    right neighbour, and every section competes for it - the DMG's scroll tables
    on page 239, where splitting sent two sections after the same fragment.
    Split only when the sections map one-to-one onto right halves.
    """
    if gutter is None:
        return False
    owners: list[int] = []
    for _title, piece, _ids in sections:
        best = None
        for j, (gb, b) in enumerate(found):
            if j == skip or j in taken:
                continue
            if not _straddles(ga, piece, gb, b.table, *gutter):
                continue
            shared = _shared_baselines(piece, b.table)
            if best is None or shared > best[0]:
                best = (shared, j)
        if best is not None:
            owners.append(best[1])
    return len(owners) >= 2 and len(set(owners)) == len(owners)


def _stitch_one(ga, a, found, gutter, lines, body, taken, moved, skip=None):
    """Pair one left fragment (or section) with its right half, or None."""
    cands = []
    for j, (gb, b) in enumerate(found):
        if j == skip or j in taken:
            continue
        if gutter is None or not _straddles(ga, a.table, gb, b.table, *gutter):
            continue
        cands.append((-_shared_baselines(a.table, b.table), j))
    # Candidates in order of how many row baselines they share: the best match
    # that is actually a half of this table wins, so a fragment that is merely
    # tall enough to reach the band does not consume the real continuation.
    if not cands:
        return None
    mid = (gutter[0] + gutter[1]) / 2.0
    for _shared, j in sorted(cands):
        gb, b = found[j]
        left, right = (a, b) if b.table.bbox[0] >= a.table.bbox[0] else (b, a)
        bands = _header_bands(lines, right.table.bbox[1], RIGHT_SIDE, mid, body)
        merged = _merge_halves(ga, left, right, bands)
        if merged is None:
            continue
        for ln in bands:
            moved.add(id(ln))
        taken.update({skip, j})
        return merged
    return None


VALUEISH_RE = re.compile(r"^[\d\u2014\u2013+\-/.,]+$")


def _seam_tail(cl, cr) -> tuple[list, list]:
    """Split the right cell into the words that finish the cut phrase, and the rest.

    ``(take, keep)``. A merged cell the seam cut usually reads as prose on both
    sides - *Player's Handbook* Table 1-1's `Can't cast spells tied to this
    ability`, where the whole right cell is the remainder, so `keep` is empty. But
    when a cell's own text overran its column on the page, the right cell also
    holds the rest of the printed row: p31's `Turn or rebuke undead` continues past
    the seam as `undead`, and immediately after it come that row's spell counts
    `3 1+1 - -`. Those values belong to their own columns. So stop at the first
    token shaped like a value, and only treat the cell as one phrase when nothing
    value-shaped follows the prose at all.
    """
    words = [w for ln in cr.lines for w in ln.words]
    if not words:
        return [], []
    base = max((w.mid for ln in cl.lines for w in ln.words), default=None)
    if base is None:
        return words, []
    line = min(
        (ln for ln in cr.lines if ln.words),
        key=lambda ln: min(abs(w.mid - base) for w in ln.words),
        default=None,
    )
    if line is None:
        return words, []
    run: list = []
    for w in line.words:
        if w.hidden or VALUEISH_RE.match(w.text.strip() or "x"):
            break
        run.append(w)
    if not run:
        return [], words
    if all(not VALUEISH_RE.match(w.text.strip() or "x") for w in words if not w.hidden):
        return words, []  # the cell is nothing but the phrase: move all of it
    rest = [w for w in words if w not in run]
    return run, rest


def _merge_halves(ga, a, b, bands=()):
    """One table from two halves: columns concatenated, rows paired by baseline.

    Row counts can differ. A half whose merged cell overran its rows lost those
    rows to that cell, so its remaining rows start further down the page; the
    pairing follows the printed baselines and leaves the missing columns empty
    rather than shifting a half onto the wrong rows. A row the other half does
    not have keeps its own place in the page and gains empty columns beside it.

    Every cell is copied with its origin rewritten to the merged grid: the
    renderer prints a cell at its origin only, so cells left pointing at their
    half's row and column numbers would be skipped as span continuations.
    """
    left, right = (a, b) if b.table.bbox[0] >= a.table.bbox[0] else (b, a)
    lt, rt = left.table, right.table

    lt_tops, rt_tops = _row_tops(lt), _row_tops(rt)

    # One printed row of the left half per row of the right half, nearest first.
    pair, taken_rows = {}, set()
    for k, y in enumerate(rt_tops):
        cand = [m for m, x in enumerate(lt_tops)
                if m not in taken_rows and abs(x - y) <= STITCH_ROW_TOL]
        if cand:
            m = min(cand, key=lambda m: abs(lt_tops[m] - y))
            pair[k] = m
            taken_rows.add(m)

    # Merged rows run down the page: the left half's, with any row only the
    # right half has inserted at its own baseline.
    merged = [(t, 0, m) for m, t in enumerate(lt_tops)]
    merged += [(t, 1, k) for k, t in enumerate(rt_tops) if k not in pair]
    merged.sort()
    lpos = {m: i for i, (_t, side, m) in enumerate(merged) if side == 0}
    rpos = {k: i for i, (_t, side, k) in enumerate(merged) if side == 1}
    for k, m in pair.items():
        rpos[k] = lpos[m]

    grid: list[list] = [[None] * (lt.ncols + rt.ncols) for _ in merged]
    copies: dict[int, Cell] = {}

    def place(cell: Cell, at: tuple[int, int], origin: tuple[int, int]) -> None:
        cp = copies.get(id(cell))
        if cp is None:
            cp = replace(cell, row=origin[0], col=origin[1])
            copies[id(cell)] = cp
        grid[at[0]][at[1]] = cp

    for r, row in enumerate(lt.grid):
        for c, cell in enumerate(row):
            if cell is not None:
                place(cell, (lpos[r], c), (lpos[cell.row], cell.col))
    for r, row in enumerate(rt.grid):
        for c, cell in enumerate(row):
            if cell is not None:
                place(cell, (rpos[r], lt.ncols + c), (rpos[cell.row], lt.ncols + cell.col))

    # A merged cell that the page's column seam cut in two. The printed span runs
    # across the seam, so its words sit one to a side with no more between them
    # than a word space, and the print marks the cell's own left border with a
    # leader rule. Rejoin the ink and place it in the first column that border
    # stands in; the columns it spans stay empty, which is as near to a colspan as
    # GFM gets. *Player's Handbook* Table 1-1's "Can't cast spells tied to this
    # ability" spans the ten spell columns and was emitting as | Can't | cast
    # spells tied to this ability |.
    seam = lt.ncols
    for r in range(len(grid)):
        if seam >= len(grid[r]):
            continue
        cl, cr = grid[r][seam - 1], grid[r][seam]
        if cl is None or cr is None or cl is cr or cl.empty or cr.empty:
            continue
        if cl.rowspan > 1 or cl.colspan > 1 or cr.rowspan > 1 or cr.colspan > 1:
            continue
        ends = max((w.x1 for ln in cl.lines for w in ln.words), default=0.0)
        starts = min((w.x0 for ln in cr.lines for w in ln.words), default=math.inf)
        if starts - ends > JOIN_GUTTER:
            continue  # a real column gap: two cells, not one cut phrase
        border = min(
            (
                w.x0
                for c in range(seam)
                if grid[r][c] is not None
                for ln in grid[r][c].lines
                for w in ln.words
                if w.hidden
            ),
            default=None,
        )
        right_text = render_line(cr.lines[0], skip_hidden=True).strip() if cr.lines else ""
        if border is None and not (right_text[:1].islower() or right_text[:1] in ")("):
            continue  # nothing says the print joined them: leave two cells alone
        # The seam cut a phrase in two; it did not cut the row in two. The right
        # cell of a merged table usually holds the rest of the printed row as well
        # as the remainder of the phrase, because the phrase overran its own column
        # on the page: *Player's Handbook* p31 prints `Turn or rebuke undead` in the
        # `Special` column, which is too narrow for it, so `undead` is set on the far
        # side of the seam and the spell counts follow it on the same line. Move the
        # leading lowercase words of the line that shares this cell's baseline, and
        # stop at the first token that reads as a value - `undead` belongs to the
        # phrase, `3` belongs to the spell-level column.
        take, rest = _seam_tail(cl, cr)
        words = [w for ln in cl.lines for w in ln.words] + take
        target = cl
        if border is not None:
            for c in range(seam):
                cell = grid[r][c]
                if cell is None or cell is cl or cell.rowspan > 1 or cell.colspan > 1:
                    continue
                if cell.bbox[0] - 1.0 <= border <= cell.bbox[2] + 1.0:
                    target = cell
                    break
        target.lines = layout_words(words)
        if target is not cl:
            cl.lines = []
        if rest:
            cr.lines = layout_words(rest)
        else:
            cr.lines = []

    grid = _spread_overflow(grid, lt.ncols, len(grid))
    tb = TableBlock(
        # (left, top, right, bottom)
        bbox=(
            min(lt.bbox[0], rt.bbox[0]),
            min(lt.bbox[1], rt.bbox[1]),
            max(lt.bbox[2], rt.bbox[2]),
            max(lt.bbox[3], rt.bbox[3]),
        ),
        detector=lt.detector,
        grid=grid,
        has_header=lt.has_header and rt.has_header,
    )
    caption = "\n\n".join(
        render_line(ln, skip_hidden=True).strip()
        for ln in sorted(bands, key=lambda ln: ln.top)
        if ln.words
    )
    return AlignedResult(
        table=tb,
        line_ids=left.line_ids | right.line_ids | {id(ln) for ln in bands},
        caption=caption,
    )


def _spread_overflow(rows, offset, nrows):
    """Move duplicated cell lines down into the empty rows they were set over."""
    out = [list(r) for r in rows]

    def free(r, c):
        cell = out[r][c]
        return cell is None or (cell.empty and cell.row == r and cell.colspan == 1)

    for r in range(min(nrows, len(out))):
        for c in range(offset, len(out[r])):
            if any(len(row) <= c for row in out):
                break
            cell = out[r][c]
            if cell is None or cell.row != r or cell.col != c or len(cell.lines) < 2:
                continue
            texts = [" ".join(w.text for w in ln.words) for ln in cell.lines]
            seen, extras = set(), []
            for k, tx in enumerate(texts):
                if tx in seen:
                    extras.append(k)
                else:
                    seen.add(tx)
            if not extras:
                continue
            keep = [ln for k, ln in enumerate(cell.lines) if k not in set(extras)]
            for k in extras:
                slot = next((m for m in range(r + 1, nrows) if free(m, c)), None)
                if slot is None:
                    keep.append(cell.lines[k])  # nowhere left: leave it in the cell
                    continue
                out[slot][c] = Cell(
                    bbox=cell.bbox,
                    row=slot, col=c, lines=[cell.lines[k]],
                )
            out[r][c] = replace(cell, lines=keep)
    return out
