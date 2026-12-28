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

    A strict search (no row may cross) is tried first. The lenient search,
    which tolerates a few crossing rows, can widen a gutter into a neighbouring
    line that is only just short of the gutter, so it is the fallback.
    """
    if len(words) < 2 * MIN_COLUMN_WORDS:
        return None
    for strict in (True, False):
        found = _find_gutter(words, min_gap, strict)
        if found is not None:
            return found
    return None


def _find_gutter(words: list[Word], min_gap: float, strict: bool) -> Optional[tuple[float, float]]:
    x0 = min(w.x0 for w in words)
    x1 = max(w.x1 for w in words)
    width = x1 - x0
    if width <= 0:
        return None

    row_of = {id(w): round(w.top / 2.0) for w in words}  # 2pt row buckets
    all_rows = len(set(row_of.values()))
    tolerance = 0 if strict else max(1, int(0.10 * all_rows))

    base = int(x0)
    nbins = int(x1) - base + 2
    # Distinct rows crossing each bin, counted with per-row merged intervals
    # and a +1/-1 difference array. The counts are exactly those of binning
    # every word into a per-bin row set, but the work is per word-piece run
    # rather than per covered bin, which is a large win on dense pages.
    row_words: dict[int, list] = {}
    for w in words:
        row_words.setdefault(row_of[id(w)], []).append(w)
    diff = [0] * (nbins + 1)
    for ws in row_words.values():
        ws.sort(key=lambda w: w.x0)
        lo: Optional[int] = None
        hi = 0
        for w in ws:
            a, b = int(w.x0), int(w.x1)
            if lo is None:
                lo, hi = a, b
            elif a <= hi + 1:  # overlapping or touching bins: one crossing run
                hi = max(hi, b)
            else:
                diff[lo - base if lo > base else 0] += 1
                diff[min(hi - base + 1, nbins)] -= 1
                lo, hi = a, b
        if lo is not None:
            diff[lo - base if lo > base else 0] += 1
            diff[min(hi - base + 1, nbins)] -= 1

    best: Optional[tuple[int, int]] = None
    run_start: Optional[int] = None
    lo_mid, hi_mid = x0 + 0.3 * width, x0 + 0.7 * width
    crossed = 0
    for i in range(nbins + 1):
        pos = base + i
        if i < nbins:
            crossed += diff[i]
        else:
            crossed = 10**9  # end the scan the way the binned version did
        if crossed <= tolerance and run_start is None:
            run_start = pos
        elif crossed > tolerance and run_start is not None:
            run = (run_start, pos)
            if (
                run[0] >= lo_mid and run[1] <= hi_mid and run[1] - run[0] >= min_gap
                and (best is None or run[1] - run[0] > best[1] - best[0])
            ):
                best = run
            run_start = None
    if best is None:
        return None

    left = sum(1 for w in words if w.x1 <= best[0] + 1)
    right = sum(1 for w in words if w.x0 >= best[1] - 1)
    if left < MIN_COLUMN_WORDS or right < MIN_COLUMN_WORDS:
        return None
    return (float(best[0]), float(best[1]))


def _word_side(w: Word, lo: float, hi: float) -> int:
    """Column of one word. A word that only overhangs the gutter belongs to the
    column it is mostly in; a word that spans from one column into the other is full-width."""
    if w.x1 <= lo + 1:
        return LEFT
    if w.x0 >= hi - 1:
        return RIGHT
    if w.x0 < lo and w.x1 <= hi + 1:
        return LEFT  # overhangs into the gutter from the left
    if w.x1 > hi and w.x0 >= lo - 1:
        return RIGHT  # overhangs into the gutter from the right
    if w.x0 >= lo - 1 and w.x1 <= hi + 1:
        # Wholly inside the gutter band: it belongs to the side its centre is on.
        return LEFT if (w.x0 + w.x1) / 2 < (lo + hi) / 2 else RIGHT
    return FULL  # spans both columns


def group_columns(words: list[Word], gutter: Optional[tuple[float, float]]) -> list[Line]:
    """Form lines column by column so that words from neighbouring columns never share a line.

    Every returned line records its column in ``side``.
    """
    if gutter is None:
        lines = group_lines(words)
        for ln in lines:
            ln.side = LEFT
        return lines
    lo, hi = gutter
    buckets: dict[int, list[Word]] = {LEFT: [], RIGHT: [], FULL: []}
    for w in words:
        buckets[_word_side(w, lo, hi)].append(w)
    out: list[Line] = []
    for side, bucket in buckets.items():
        for ln in group_lines(bucket):
            ln.side = side
            out.append(ln)
    return out


class ReadingOrder:
    """Classifies lines and boxes into bands and columns for one page."""

    def __init__(self, lines: list[Line], gutter: Optional[tuple[float, float]], boxes=()):
        """``boxes`` are (x0, x1, top) of tables read outside the line model; a box that
        spans the gutter breaks the bands just as a full-width line does."""
        self.gutter = gutter
        self._full_tops = sorted(
            [ln.top for ln in lines if self.line_col(ln) == FULL]
            + [top for x0, x1, top in boxes if self.box_col(x0, x1) == FULL]
        )

    def line_col(self, ln: Line) -> int:
        """Column of a line: the side it was grouped into, else from its extent."""
        if ln.side is not None:
            return ln.side
        return self.column(ln.x0, ln.x1)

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

    def box_col(self, x0: float, x1: float) -> int:
        """Column of a table box: its centre decides, unless it spans the gutter."""
        if self.gutter is None:
            return LEFT
        lo, hi = self.gutter
        if x0 < lo - 1 and x1 > hi + 1:
            return FULL
        return LEFT if (x0 + x1) / 2 < (lo + hi) / 2 else RIGHT

    def box_key(self, x0: float, x1: float, top: float) -> tuple:
        return (self.band(top), self.box_col(x0, x1), top)

    def key_line(self, ln: Line) -> tuple:
        return (self.band(ln.top), self.line_col(ln), ln.top)

    def group_line(self, ln: Line) -> tuple:
        return (self.band(ln.top), self.line_col(ln))
