"""Snaking strip tables: roll tables whose entries snake across a page.

The layout this reads (random dungeon furnishings, random magic items):

    Table 7–27: Minor Wondrous Items
    d%  Item            Market Price
    01  Quaal's ...     50 gp          50  Bag of tricks  3,000 gp
    02  Universal ...   50 gp          51  Bead of force  3,000 gp

Entries run down one narrow strip and continue at the top of the next, like
newspaper columns. No conventional table reader accepts them: the strips
share no alignments across the page, and the two-column page layout cuts
them apart, so the entries come out interleaved and the last ones can be
mistaken for footnotes. The reader works on raw words, before column
layout, like the stat-matrix reader. Words that belong to a table are
returned as consumed, so the layout never sees them.

A strip is anchored on its roll column: bare numbers (``01``, ``14``,
``25+``) in one x-column, stepping up by one, each followed by a short
name and, when the table has one, a value in a right-aligned column of
its own. Strips become a table only when they chain: the first strip
starts at 0 or 1 and every next strip continues its sequence.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from .matrix import CELL_GAP, MatrixResult, MPage, _escape_cell, _line_groups
from .text import Word

NUM_RE = re.compile(r"^(\d{1,3})\+?$")
X_TOL = 4.0            # x tolerance for one strip's roll column (either edge)
MIN_STRIP_ENTRIES = 6  # entries a strip needs before it counts
MIN_TOTAL_ENTRIES = 16  # entries a whole snaking table needs
MAX_NAME_WORDS = 8     # an entry name is a phrase, not a sentence
MAX_STRIP_WIDTH = 280.0  # pt; a strip is narrow by definition
MAX_VALUE_WORDS = 4    # a value cell ("3,000 gp") is short


def _num(text: str) -> Optional[int]:
    m = NUM_RE.match(text)
    return int(m.group(1)) if m else None


@dataclass
class _Entry:
    num: Word
    value: int
    name: list[Word] = field(default_factory=list)
    rest: list[Word] = field(default_factory=list)  # line words after the name

    @property
    def words(self) -> list[Word]:
        return [self.num, *self.name]


@dataclass
class _Strip:
    numx: float    # left edge of the roll column
    rightx: float  # right edge of the roll column (numbers may align either way)
    entries: list[_Entry] = field(default_factory=list)
    size: float = 0.0
    namex: float = 0.0
    row_h: float = 12.0

    @property
    def first_top(self) -> float:
        return self.entries[0].num.top

    @property
    def last_bottom(self) -> float:
        return max(w.bottom for e in self.entries for w in e.words)


# ---------------------------------------------------------------- detection


def _cut(words: list[Word], first: Optional[Word] = None) -> list[Word]:
    """Words of one cell: the run up to the first wide horizontal gap."""
    out, prev = [], first
    for w in words:
        if prev is not None and w.x0 - prev.x1 > CELL_GAP:
            break
        out.append(w)
        prev = w
    return out


def _build_strip(words: list[Word], numx: float, rightx: float, x_end: float) -> Optional[_Strip]:
    """The longest run of consecutive numbered entries in one strip.

    A line whose first word (at the roll column) is the next integer opens
    an entry; a line just below an entry, starting at the name column, is
    its wrapped continuation. Stray numbered lines elsewhere on the page
    (footnotes, prose) form short runs, and only the longest counts.
    A word belongs to the strip when it starts before ``x_end``, the next
    strip's roll column: an entry's own words never reach that far.
    """
    in_range = [w for w in words if numx - X_TOL <= w.x0 < x_end]
    strip = _Strip(numx=numx, rightx=rightx)

    def is_number(w: Word) -> bool:
        return w.x0 >= numx - X_TOL and (
            abs(w.x0 - numx) <= X_TOL or abs(w.x1 - rightx) <= X_TOL
        )

    runs: list[list[_Entry]] = []
    run: list[_Entry] = []
    expected: Optional[int] = None
    conts = 0
    gaps: list[float] = []
    prev_top: Optional[float] = None
    for ln in _line_groups(in_range):
        if not ln:
            continue
        first = ln[0]
        top = min(w.top for w in ln)
        val = _num(first.text) if is_number(first) else None
        if val is not None:
            name = _cut(ln[1:], first)
            entry = _Entry(num=first, value=val, name=name, rest=ln[1 + len(name):])
            if run and val == expected:
                run.append(entry)
            else:
                if run:
                    runs.append(run)
                run = [entry]
                gaps = []
            expected = val + 1
            conts = 0
            if prev_top is not None and len(run) > 1:
                gaps.append(top - prev_top)
            prev_top = top
            continue
        # A wrapped continuation: just below the open entry, at its name column.
        if not run or conts >= 2 or not run[-1].name:
            continue
        cur = run[-1]
        row_h = sorted(gaps)[len(gaps) // 2] if gaps else 12.0
        if prev_top is not None and top - prev_top > 1.8 * row_h:
            continue
        namex = cur.name[0].x0
        if not (namex - 8.0 <= first.x0 <= namex + 20.0):
            continue
        extra = _cut(ln)
        if extra:
            cur.name.extend(extra)
            conts += 1
            prev_top = top
    if run:
        runs.append(run)
    runs = [r for r in runs if len(r) >= MIN_STRIP_ENTRIES]
    if not runs:
        return None
    entries = max(runs, key=len)
    if sum(1 for e in entries if e.name) < 0.5 * len(entries):
        return None
    strip.entries = entries
    sizes = Counter(round(w.size, 1) for e in entries for w in e.words)
    strip.size = sizes.most_common(1)[0][0]
    strip.namex = Counter(round(e.name[0].x0) for e in entries if e.name).most_common(1)[0][0]
    tops = [e.num.top for e in entries]
    steps = [b - a for a, b in zip(tops, tops[1:])]
    strip.row_h = sorted(steps)[len(steps) // 2] if steps else strip.size * 1.3
    return strip


def _chains(strips: list[_Strip]) -> list[list[_Strip]]:
    strips = sorted(strips, key=lambda s: s.numx)
    chains: list[list[_Strip]] = []
    cur: list[_Strip] = []
    for s in strips:
        if cur and s.entries[0].value == cur[-1].entries[-1].value + 1:
            cur.append(s)
        else:
            if cur:
                chains.append(cur)
            cur = [s]
    if cur:
        chains.append(cur)
    return chains


def _leftovers(chain: list[_Strip]) -> list[list[Word]]:
    """Per entry, line words after the name, minus neighbours' roll numbers."""
    numids = {id(e.num) for s in chain for e in s.entries}
    return [[w for w in e.rest if id(w) not in numids] for s in chain for e in s.entries]


def _has_value_column(chain: list[_Strip]) -> bool:
    """True when entries carry a short, right-aligned value after the name.

    The words after a name may also be the next strip's opening (or prose
    beside the table); a real value column is short, usually numeric, and
    right-aligned within each strip.
    """
    lefts = _leftovers(chain)
    have = [tail for tail in lefts if tail]
    if len(have) < 0.6 * len(lefts):
        return False
    if sum(1 for tail in have if len(tail) <= MAX_VALUE_WORDS) < 0.9 * len(have):
        return False
    if sum(1 for tail in have if any(c.isdigit() for c in tail[0].text)) < 0.7 * len(have):
        return False
    pos = 0
    for s in chain:
        own = [tail for tail in lefts[pos:pos + len(s.entries)] if tail]
        pos += len(s.entries)
        if not own:
            return False
        ends = Counter(round(tail[-1].x1 / 6.0) * 6 for tail in own)
        if ends.most_common(1)[0][1] < 0.8 * len(own):
            return False
    return True


def _plausible(chain: list[_Strip], body: float) -> bool:
    if len(chain) < 2 or chain[0].entries[0].value not in (0, 1):
        return False
    if sum(len(s.entries) for s in chain) < MIN_TOTAL_ENTRIES:
        return False
    names = [e.name for s in chain for e in s.entries]
    if sum(1 for n in names if len(n) <= MAX_NAME_WORDS) < 0.9 * len(names):
        return False
    if sum(1 for n in names if any(c.isalpha() for w in n for c in w.text)) < 0.9 * len(names):
        return False
    for s in chain:
        if max(w.x1 for e in s.entries for w in e.words) - s.numx > MAX_STRIP_WIDTH:
            return False
    if max(s.size for s in chain) - min(s.size for s in chain) > 1.0:
        return False
    if any(s.size > body + 0.5 for s in chain):
        return False
    # The strips stand side by side: neighbours overlap vertically.
    for a, b in zip(chain, chain[1:]):
        lo = max(a.first_top, b.first_top)
        hi = min(a.last_bottom, b.last_bottom)
        span = min(a.last_bottom - a.first_top, b.last_bottom - b.first_top)
        if hi - lo < 0.4 * span:
            return False
    return True


def _find_chains(words: list[Word], body: float) -> list[list[_Strip]]:
    cands = [w for w in words if NUM_RE.match(w.text)]
    if len(cands) < MIN_STRIP_ENTRIES:
        return []
    cands.sort(key=lambda w: w.x0)
    clusters: list[list[Word]] = [[cands[0]]]
    for w in cands[1:]:
        if w.x0 - clusters[-1][-1].x0 <= X_TOL:
            clusters[-1].append(w)
        else:
            clusters.append([w])
    cols = sorted(
        (min(w.x0 for w in c), max(w.x1 for w in c))
        for c in clusters if len(c) >= MIN_STRIP_ENTRIES
    )
    if len(cols) < 2:
        return []
    bounds = [
        cols[i + 1][0] - 6.0 if i + 1 < len(cols) else numx + MAX_STRIP_WIDTH + 60.0
        for i, (numx, _) in enumerate(cols)
    ]
    built = [_build_strip(words, numx, rightx, bounds[i]) for i, (numx, rightx) in enumerate(cols)]
    # A candidate column that built nothing (a table's own value column can
    # cluster like a roll column) must not clip the strip to its left: give
    # that strip the next real strip's boundary instead, so its values,
    # which end before the next roll column, are still read.
    for i, s in enumerate(built):
        if s is None:
            continue
        nxt = next(
            (cols[j][0] - 6.0 for j in range(i + 1, len(cols)) if built[j] is not None),
            cols[i][0] + MAX_STRIP_WIDTH + 60.0,
        )
        if nxt > bounds[i]:
            built[i] = _build_strip(words, cols[i][0], cols[i][1], nxt) or s
    strips = [s for s in built if s is not None]
    if len(strips) < 2:
        return []
    return [c for c in _chains(strips) if _plausible(c, body)]


# ---------------------------------------------------------------- rendering


def _header_line(strip: _Strip, words: list[Word], x_end: float) -> tuple[list[Word], list[Word]]:
    """The bold column-header line just above a strip, and the line's words.

    Every strip is checked, because strips after the first have headers of
    their own; only the first strip's header is rendered.
    """
    zone = [
        w for w in words
        if strip.numx - X_TOL <= w.x0 and w.x1 <= x_end
        and strip.first_top - 1.8 * strip.row_h <= w.top < strip.first_top - 2.0
        and w.bold and abs(w.size - strip.size) <= 0.6
    ]
    if not zone:
        return [], []
    lines = _line_groups(zone)
    best = max(lines, key=lambda ln: min(w.top for w in ln))
    return best, zone


def _render(chain: list[_Strip], valued: bool, words: list[Word]) -> tuple[str, list[Word]]:
    first = chain[0]
    x_end = chain[1].numx - 6.0 if len(chain) > 1 else first.numx + MAX_STRIP_WIDTH
    header_words, zone = _header_line(first, words, x_end)
    consumed: list[Word] = []

    lefts = _leftovers(chain)
    # Header words belong to the column anchor (roll, name, value) whose
    # midpoint boundary they pass; headers sit roughly over their column.
    anchors = [first.numx, first.namex]
    if valued:
        starts = sorted(tail[0].x0 for tail in lefts[:len(first.entries)] if tail)
        anchors.append(starts[len(starts) // 2])
    bounds = [(a + b) / 2.0 for a, b in zip(anchors, anchors[1:])]
    cells = ["", "", ""]
    for w in header_words:
        j = sum(1 for b in bounds if w.x0 >= b)
        cells[j] = (cells[j] + " " + w.text).strip()
    ncols = 3 if valued else 2
    defaults = ["d%", "Result", "Value"]
    cells = [(cells[j] or defaults[j]) for j in range(ncols)]
    consumed.extend(zone)
    # Later strips repeat the header; consume theirs too (unrendered).
    for i, s in enumerate(chain[1:], start=1):
        nxt = chain[i + 1].numx - 6.0 if i + 1 < len(chain) else s.numx + MAX_STRIP_WIDTH
        _, z = _header_line(s, words, nxt)
        consumed.extend(z)

    rows = []
    k = 0
    for s in chain:
        for e in s.entries:
            row = [
                _escape_cell(e.num.text),
                _escape_cell(" ".join(w.text for w in e.name if not w.hidden)),
            ]
            if valued:
                row.append(
                    _escape_cell(" ".join(w.text for w in lefts[k] if not w.hidden))
                )
                consumed.extend(lefts[k])
            k += 1
            rows.append(row)
            consumed.extend(e.words)
    head = "| " + " | ".join(_escape_cell(c) for c in cells) + " |"
    sep = "| " + " | ".join(["---"] * ncols) + " |"
    body = ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join([head, sep, *body]), consumed


# ---------------------------------------------------------------- reader


def read_strips(pages: list[MPage]) -> MatrixResult:
    res = MatrixResult()
    for p in pages:
        for chain in _find_chains(p.words, p.body):
            valued = _has_value_column(chain)
            text, consumed = _render(chain, valued, p.words)
            for w in consumed:
                res.consumed.setdefault(p.number, set()).add(id(w))
            x0 = min(w.x0 for w in consumed)
            x1 = max(w.x1 for w in consumed)
            top = min(w.top for w in consumed)
            bottom = max(w.bottom for w in consumed)
            res.blocks.setdefault(p.number, []).append(((x0, x1, top, bottom), text))
    return res
