"""Reading order for multi-column pages.

A page is split into *bands* by full-width lines (headings, banners, anything
that crosses the column gutter). Within a band, the left column is read before
the right column. Every line gets a sort key ``(band, column, top)``, so text
never runs from one column into the next.
"""

from __future__ import annotations

from bisect import bisect_right
from typing import Optional

from .text import Line, Word, group_lines

FULL = -1  # column value for lines that cross the gutter
LEFT, RIGHT = 0, 1
MIN_COLUMN_WORDS = 8  # words needed on each side before a gutter is believed


def detect_gutter(words: list[Word], min_gap: float = 12.0) -> Optional[tuple[float, float]]:
    """Return (left_edge, right_edge) of the page's column gutter, or None.

    Works on word boxes, before lines are formed, because words from the two
    columns share baselines and would otherwise be merged into one line. For
    each x-position we count the distinct text rows that cross it. Full-width
    headings cross the gutter in only a row or two, so the gutter is the
    widest run in the middle of the page that few rows cross.
    """
    if len(words) < 2 * MIN_COLUMN_WORDS:
        return None
    x0 = min(w.x0 for w in words)
    x1 = max(w.x1 for w in words)
    width = x1 - x0
    if width <= 0:
        return None

    row_of = {id(w): round(w.top / 2.0) for w in words}  # 2pt row buckets
    all_rows = len(set(row_of.values()))
    tolerance = max(1, int(0.10 * all_rows))

    base = int(x0)
    nbins = int(x1) - base + 2
    rows_at: list[set] = [set() for _ in range(nbins)]
    for w in words:
        r = row_of[id(w)]
        for b in range(int(w.x0), int(w.x1) + 1):
            rows_at[b - base].add(r)

    best: Optional[tuple[int, int]] = None
    run_start: Optional[int] = None
    lo_mid, hi_mid = x0 + 0.3 * width, x0 + 0.7 * width
    for i in range(nbins + 1):
        pos = base + i
        crossed = len(rows_at[i]) if i < nbins else 10**9
        if crossed <= tolerance and run_start is None:
            run_start = pos
        elif crossed > tolerance and run_start is not None:
            run = (run_start, pos)
            if run[0] >= lo_mid and run[1] <= hi_mid and run[1] - run[0] >= min_gap:
                if best is None or run[1] - run[0] > best[1] - best[0]:
                    best = run
            run_start = None
    if best is None:
        return None

    left = sum(1 for w in words if w.x1 <= best[0] + 1)
    right = sum(1 for w in words if w.x0 >= best[1] - 1)
    if left < MIN_COLUMN_WORDS or right < MIN_COLUMN_WORDS:
        return None
    return (float(best[0]), float(best[1]))


def group_columns(words: list[Word], gutter: Optional[tuple[float, float]]) -> list[Line]:
    """Form lines column by column so that words from neighbouring columns never share a line."""
    if gutter is None:
        return group_lines(words)
    lo, hi = gutter
    left = [w for w in words if w.x1 <= lo + 1]
    right = [w for w in words if w.x0 >= hi - 1]
    full = [w for w in words if not (w.x1 <= lo + 1 or w.x0 >= hi - 1)]
    return group_lines(left) + group_lines(right) + group_lines(full)


class ReadingOrder:
    """Classifies lines and boxes into bands and columns for one page."""

    def __init__(self, lines: list[Line], gutter: Optional[tuple[float, float]]):
        self.gutter = gutter
        self._full_tops = sorted(
            ln.top for ln in lines if self.column(ln.x0, ln.x1) == FULL
        )

    def column(self, x0: float, x1: float) -> int:
        if self.gutter is None:
            return LEFT
        lo, hi = self.gutter
        if x1 <= lo + 1:
            return LEFT
        if x0 >= hi - 1:
            return RIGHT
        return FULL

    def band(self, top: float) -> int:
        # A full-width line counts itself, so it opens the band below it.
        return bisect_right(self._full_tops, top)

    def key(self, x0: float, x1: float, top: float) -> tuple:
        return (self.band(top), self.column(x0, x1), top)

    def group(self, x0: float, x1: float, top: float) -> tuple:
        return (self.band(top), self.column(x0, x1))
