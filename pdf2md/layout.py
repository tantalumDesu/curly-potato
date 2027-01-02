"""Reading order for multi-column pages.

A page is split into *bands* by full-width lines (headings, banners, anything
that crosses the column gutter). Within a band, the left column is read before
the right column. Every line gets a sort key ``(band, column, top)``, so text
never runs from one column into the next.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from typing import Optional

from .tables import GUTTER_FACTOR, _segments
from .text import Line, Word, flag_superscripts, group_lines

FULL = -1  # column value for lines that cross the gutter
LEFT, RIGHT = 0, 1
MIN_COLUMN_WORDS = 8  # words needed on each side before a gutter is believed

# A fallback gutter search keyed on aligned row edges rather than on empty space.
SEAM_EDGE_SHARE = 0.30  # share of rows whose edges must align at a seam
SEAM_SIDE_SHARE = 0.25  # share of the page's words each side of a seam must hold
SEAM_INK_WIDTH = 60.0  # points of text a side must average to count as a column
SEAM_SPAN_SHARE = 0.40  # share of the page's height a seam must run down
SEAM_SEGMENT_SHARE = 0.30  # share of rows allowed to be segmented beside a seam
SEAM_MIN_WIDTH = 6.0  # narrowest gutter an edge pair can be; no 12pt floor
SEAM_MAX_WIDTH = 40.0  # widest
EDGE_JITTER = 1  # points two rows' same edge may differ by and still be one edge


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

    When both fail, the search retries without the rows that span the middle
    of the page. A boxed sidebar or banner set across the full page width
    crosses every middle run — Unearthed Arcana's "Behind the Curtain" pages
    carry such a callout at the foot — yet the body above it is plainly two
    columns, and the spanning rows are band-splitters anyway: the lines they
    form read as their own band after the body. The retry only fires for a
    contiguous block of several spanning rows: a lone wide row is as likely
    to be a heading or a table row on a single-column page, whose own column
    gaps must never be taken for a gutter.

    As a last resort ``_seam_gutter`` looks for a gutter in a different way, by
    where the rows' edges align rather than where ink is absent, because a real
    gutter can be broken into unbelievable fragments by a few overhanging lines.
    """
    if len(words) < 2 * MIN_COLUMN_WORDS:
        return None
    for strict in (True, False):
        found = _find_gutter(words, min_gap, strict)
        if found is not None:
            return found
    # A full-width banner defeats the search above, and a block of them defeats it
    # repeatedly: retry with those rows ignored, since they band-split anyway.
    spanning = _mid_spanning_rows(words)
    if spanning and len(spanning) * 2 <= len({_row_of(w) for w in words}):
        rows = sorted(spanning)
        block = widest = 1
        for a, b in zip(rows, rows[1:]):
            block = block + 1 if b - a <= 12 else 1
            widest = max(widest, block)
        if widest >= 4:
            rest = [w for w in words if _row_of(w) not in spanning]
            for strict in (True, False):
                found = _find_gutter(rest, min_gap, strict)
                if found is not None:
                    return found
    # Nothing crossed a believable band. Try the edges of the ink instead.
    return _seam_gutter(words)


def _row_intervals(words: list[Word]) -> dict[int, list[tuple[float, float]]]:
    """Merged x-intervals per text row, as ``_find_gutter`` groups them.

    Words in one row merge into a run when they are within a point of each other,
    so the runs are the pieces of a line that a gutter could fall between.
    """
    by_row: dict[int, list[Word]] = {}
    for w in words:
        by_row.setdefault(_row_of(w), []).append(w)
    out: dict[int, list[tuple[float, float]]] = {}
    for row, ws in by_row.items():
        ws.sort(key=lambda w: w.x0)
        merged: list[list[float]] = []
        for w in ws:
            if merged and w.x0 <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], w.x1)
            else:
                merged.append([w.x0, w.x1])
        out[row] = [(a, b) for a, b in merged]
    return out


def _edge_rows(intervals: dict[int, list[tuple[float, float]]], which: int) -> dict[int, set]:
    """Rows whose interior gaps end (``which`` 0) or begin (1) at each x.

    Only gaps of a plausible gutter width count, and each row is listed once per
    nearby position so an edge that lands a fraction of a point off in some line
    still piles up with the others.
    """
    out: dict[int, set] = {}
    for row, iv in intervals.items():
        for prev, nxt in zip(iv, iv[1:]):
            if not SEAM_MIN_WIDTH <= nxt[0] - prev[1] <= SEAM_MAX_WIDTH:
                continue
            x = prev[1] if which == 0 else nxt[0]
            bucket = round(x)
            for pos in range(bucket - EDGE_JITTER, bucket + EDGE_JITTER + 1):
                out.setdefault(pos, set()).add(row)
    return out


def _seam_gutter(words: list[Word]) -> Optional[tuple[float, float]]:
    """Fallback column search: find where rows' edges align, not where ink is absent.

    ``_find_gutter`` asks a page *where is there a band, ``min_gap`` wide, that
    nothing crosses*, and a genuine gutter can fail that test. Complete Divine
    page 27 has a clean 18 pt gutter whose right flank is overhung by the
    small-caps sidebar headings REQUIREMENTS and CLASS SKILLS, beginning 10 pt
    into it: that breaks the band into runs of 9 and 3 pt, neither believable, so
    the page was never split. Its two prose columns were then read as one stream —
    and the borderless-table reader took the column gap for a table column and
    fabricated a header out of half a stat block and half a sidebar.

    This asks a different question: a column boundary is where many rows *stop*
    and many rows *begin* at the same place. Word spaces are interior gaps too,
    but they land at a different x in every line, so they never pile up — and
    because the evidence is alignment rather than width, the test does not care
    how narrow the gutter is.

    A pile-up alone is not enough: a contents page's dot leaders and a stat
    block's label column both align, and cutting such a page in two would
    interleave its rows. So both sides must also look like columns of text — a
    substantial share of the page's words, of its ink width per row, running down
    most of the page. Prose does; a page-number column, a label column or a
    leader run does not.
    """
    if len(words) < 4 * MIN_COLUMN_WORDS:
        return None
    intervals = _row_intervals(words)
    n_rows = len(intervals)
    if n_rows < 8:
        return None
    x0 = min(w.x0 for w in words)
    x1 = max(w.x1 for w in words)
    width = x1 - x0
    if width <= 0:
        return None
    lo_mid, hi_mid = x0 + 0.3 * width, x0 + 0.7 * width
    ends = _edge_rows(intervals, 0)
    starts = _edge_rows(intervals, 1)
    tops = {_row_of(w): w.top for w in words}

    need = max(4, int(SEAM_EDGE_SHARE * n_rows))
    best: Optional[tuple[int, float]] = None
    seam: Optional[tuple[float, float]] = None
    for a, left_rows in ends.items():
        if len(left_rows) < need or not lo_mid - 1 <= a <= hi_mid + 1:
            continue
        for b in range(a + int(SEAM_MIN_WIDTH), min(a + int(SEAM_MAX_WIDTH) + 1, int(hi_mid) + 1)):
            right_rows = starts.get(b)
            if right_rows is None or len(right_rows) < need:
                continue
            if not _columns_beside(words, a, b):
                continue
            if not _sides_are_columns(intervals, a, b):
                continue
            if not _seam_runs_down_page(left_rows | right_rows, tops):
                continue
            align = min(len(left_rows), len(right_rows))
            if best is None or (align, b - a) > best:
                best = (align, float(b - a))
                seam = (float(a), float(b))
    return seam


def _sides_are_columns(intervals: dict[int, list[tuple[float, float]]], a: float, b: float) -> bool:
    """Is each side of the seam one column of text, rather than a run of cells?

    A prose column carries almost no gap of gutter width inside itself: word spaces
    are a few points, and only a line that ends a paragraph leaves a wide one. A row
    of a table has a gap at every cell boundary, so on a page that is really one
    wide table most rows are segmented several times over — and cutting there would
    scatter each row's cells across two columns. Tome of Battle's class tables are
    exactly that shape, and this is what keeps them whole.
    """
    if not intervals:
        return False
    segmented = 0
    for iv in intervals.values():
        gaps = sum(
            1
            for (_x1, y1), (x2, _y2) in zip(iv, iv[1:])
            if x2 - y1 >= SEAM_MIN_WIDTH and (x2 <= a + 1 or y1 >= b - 1)
        )
        if gaps >= 2:
            segmented += 1
    return segmented <= SEAM_SEGMENT_SHARE * len(intervals)


def _columns_beside(words: list[Word], a: float, b: float) -> bool:
    """Do both sides of a candidate seam carry a column of text, not a strip?"""
    left = [w for w in words if w.x1 <= a + 1]
    right = [w for w in words if w.x0 >= b - 1]
    if len(left) < SEAM_SIDE_SHARE * len(words) or len(right) < SEAM_SIDE_SHARE * len(words):
        return False
    return min(_mean_row_width(left), _mean_row_width(right)) >= SEAM_INK_WIDTH


def _mean_row_width(words: list[Word]) -> float:
    """Average horizontal ink a set of words lays down in the rows it occupies."""
    spans: dict[int, list[float]] = {}
    for w in words:
        row = _row_of(w)
        lo, hi = spans.get(row, (w.x0, w.x1))
        spans[row] = (min(lo, w.x0), max(hi, w.x1))
    if not spans:
        return 0.0
    return sum(hi - lo for lo, hi in spans.values()) / len(spans)


def _seam_runs_down_page(rows: set, tops: dict[int, float]) -> bool:
    """Is the seam there across the page's height, rather than in one block?

    A table or a caption sitting in the middle of a page aligns its own rows and
    nothing else; a column boundary holds from the first line to the last.
    """
    ys = [tops[r] for r in rows if r in tops]
    if len(ys) < 4:
        return False
    all_y = sorted(tops.values())
    extent = all_y[-1] - all_y[0] if all_y else 0.0
    return extent <= 0 or (max(ys) - min(ys)) >= SEAM_SPAN_SHARE * extent


def _row_of(w: Word) -> int:
    return round(w.top / 2.0)


def _mid_spanning_rows(words: list[Word]) -> set[int]:
    """Rows (2pt buckets) whose words run across the middle of the page.

    A row counts when one unbroken run of its words covers everything from
    left of the 30% mark to right of the 70% mark. Prose beside a column
    gutter never does; a full-width sidebar line does.
    """
    if not words:
        return set()
    x0 = min(w.x0 for w in words)
    x1 = max(w.x1 for w in words)
    lo_mid, hi_mid = x0 + 0.3 * (x1 - x0), x0 + 0.7 * (x1 - x0)
    row_words: dict[int, list] = {}
    for w in words:
        row_words.setdefault(_row_of(w), []).append(w)
    spanning: set[int] = set()
    for row, ws in row_words.items():
        ws.sort(key=lambda w: w.x0)
        lo = hi = None
        for w in ws:
            if lo is None:
                lo, hi = w.x0, w.x1
            elif w.x0 - hi <= max(3.0 * w.size, 12.0):
                # Word gaps (a few points) stay inside one run; only a
                # genuine column gutter — dozens of points wide — splits it.
                hi = max(hi, w.x1)
            else:
                lo, hi = w.x0, w.x1
            if lo <= lo_mid and hi >= hi_mid:
                spanning.add(row)
                break
    return spanning


def _find_gutter(words: list[Word], min_gap: float, strict: bool) -> Optional[tuple[float, float]]:
    # A gutter needs two sides. Callers filter ornament and rule words out
    # before asking (`regroup_full_bands` does), and a band can hold nothing
    # else - a page whose column is ruled but whose ink is all leader dashes.
    if len(words) < 2:
        return None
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


_NOTE_MARK_RE = re.compile(r"^(?:\d{1,3}[.)]?|[*\u2020\u2021\u00a7\u00b6]{1,3})$")


def _word_gap_max(ln: Line) -> float:
    """Widest gap between neighbouring words in one line, or 0.0 for a single word.

    A footnote's marker is set off from its text by a wider space than a word
    space (the note indent), so the first gap is not counted when a line opens
    with a note marker: the rest of the line is ordinary prose spacing. Only a
    left-hand fragment can open with one - a right-hand fragment that happens
    to begin with a number is the middle of a sentence, not a note's start.
    """
    pairs = list(zip(ln.words, ln.words[1:]))
    if pairs and ln.side == LEFT and _NOTE_MARK_RE.match(pairs[0][0].text):
        pairs = pairs[1:]
    return max((b.x0 - a.x1 for a, b in pairs), default=0.0)


def _rejoin_cut_lines(lines: list[Line]) -> list[Line]:
    """Rejoin a full-width line that the gutter search happened to cut in two.

    A line running across the gutter stays whole when one of its words spans the
    band. When the band falls inside an ordinary word space instead, the words
    are grouped by side: the left ones form a left line, the right ones a right
    line, and the page reads a sentence's head in one column and its tail in the
    other. A footnote loses its ending and its tail leaks into the body prose;
    a caption loses its number.

    The rejoined line keeps the left fragment's column, so it stays in the same
    column group as the table it explains and the note collectors still see it.

    Two fragments are one line again when they share a baseline and the gap
    between them is no wider than a word space. The test is the fragments' own
    spacing, not the gutter's: two real columns are separated by far more than
    a word space, while a cut line's halves meet at the very space the
    typesetter used. Each half must also be internally contiguous, which a
    table row's cells and a fused sidebar line are not.
    """
    taken: set[int] = set()
    out: list[Line] = []
    for i, a in enumerate(lines):
        if a.side != LEFT:
            continue  # folded back in below, in their original order
        if i in taken or not a.words:
            out.append(a)
            continue
        chain = [i]
        for _ in range(3):  # a full-width word inside the band splits the line in three
            tail = lines[chain[-1]]
            best: Optional[int] = None
            for j, b in enumerate(lines):
                if j == i or j in taken or j in chain or not b.words:
                    continue
                if b.side == LEFT:
                    continue
                if abs(b.top - tail.top) > 1.5:
                    continue
                gap = b.x0 - tail.x1
                # Same type size and a word-space gap on both sides: a cut line's
                # halves are one sentence, so they share a face and the gap is a
                # space. A display heading beside a column's text is neither.
                if abs(b.size - tail.size) > 0.5:
                    continue
                # Two halves of one line meet at a word space, about 0.3 of the
                # type size; a column's edge is a gutter, several times wider.
                if gap < -0.5 * tail.size or gap > 0.6 * tail.size:
                    continue
                # A cut line's own word spaces measure about 0.3 of its type size
                # (justified prose at 9pt has 2-3pt spaces); a gap of a gutter's
                # width - a table cell, a second column under a mis-elected band
                # - is four or five times that, so the halves must be internally
                # tight as well as meeting tightly.
                if _word_gap_max(tail) > 0.8 * tail.size or _word_gap_max(b) > 0.8 * b.size:
                    continue
                if best is None or gap < lines[best].x0 - tail.x1:
                    best = j
            if best is None:
                break
            taken.add(best)
            chain.append(best)
        if len(chain) == 1:
            out.append(a)
            continue
        words = [w for idx in chain for w in lines[idx].words]
        words.sort(key=lambda w: w.x0)
        out.append(Line(words, side=a.side))
    out.extend(lines[j] for j in range(len(lines)) if j not in taken and lines[j].side != LEFT)
    return out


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
    return _rejoin_cut_lines(out)


def regroup_full_bands(
    lines: list[Line], words: list[Word], gutter: Optional[tuple[float, float]], body: float
) -> list[Line]:
    """Re-group the words of full-width blocks with their own gutter.

    A boxed sidebar set across the page's full width does not obey the page's
    column gutter: its text runs in columns of its own, set closer together
    than body columns, so the page gutter slices its lines mid-stream and
    scatters the words. The block's rows are the ones whose words run across
    the middle of the page (``_mid_spanning_rows``); when such rows are a
    minority of the page and form a run of several lines, they are treated as
    a little page of their own: a gutter is elected from the block's words
    alone — ornament frames excluded, and a tighter minimum gap than the page
    warrants, since box columns sit close together — and the block's words are
    re-grouped with it. The re-grouped lines read in order after the body.

    A block whose election lands on the page gutter (the block obeys the page
    layout after all) is left as grouped. So is a cluster of fewer than four
    rows: a lone wide heading or banner groups better under the page gutter,
    where its halves keep their neighbours' baselines.
    """
    spanning = _mid_spanning_rows(words)
    if not spanning or len(spanning) * 2 > len({_row_of(w) for w in words}):
        return lines
    rows = sorted(spanning)
    clusters: list[list[int]] = []
    current = [rows[0]]
    for row in rows[1:]:
        if row - current[-1] <= 12:
            current.append(row)
        else:
            clusters.append(current)
            current = [row]
    clusters.append(current)
    out = lines
    for cluster in clusters:
        if len(cluster) < 4:
            continue
        top = cluster[0] * 2.0 - 3.0
        bottom = cluster[-1] * 2.0 + 3.0
        region = [w for w in words if top <= w.top <= bottom]
        if len(region) < 2 * MIN_COLUMN_WORDS:
            continue
        elect = [w for w in region if not w.hidden]
        gutter2 = _find_gutter(elect, 8.0, True) or _find_gutter(elect, 8.0, False)
        if gutter2 is None or (
            gutter is not None
            and abs(gutter2[0] - gutter[0]) <= 4.0
            and abs(gutter2[1] - gutter[1]) <= 4.0
        ):
            continue
        fresh = group_columns(region, gutter2)
        flag_superscripts(fresh)
        # A re-group must actually un-fuse the page gutter's joined rows.
        # Ordinary multi-column body text re-grouped with an inner gap (the
        # Book of Exalted Deeds sets spell pages in three narrow columns)
        # fuses exactly as many lines as it separates, and reading order
        # then interleaves the halves mid-sentence; a boxed sidebar's sliced
        # rows come out whole instead. Count the lines the gap threshold
        # splits into two or more segments before and after, and keep the
        # re-group only when it strictly reduces them.
        fused_before = sum(
            1
            for ln in lines
            if top <= ln.top <= bottom and len(_segments(ln, GUTTER_FACTOR * body)) >= 2
        )
        fused_after = sum(
            1 for ln in fresh if len(_segments(ln, GUTTER_FACTOR * body)) >= 2
        )
        if fused_after >= fused_before:
            continue
        out = [ln for ln in out if not (top <= ln.top <= bottom)] + fresh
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
