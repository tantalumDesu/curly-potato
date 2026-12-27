"""Removal of material that does not belong in a digital Markdown document.

* Running headers and footers: short lines near the top or bottom edge whose
  words recur across pages (book titles, chapter names, alternating left and
  right page headers), and bare page numbers.
* Table of contents and index blocks: a contents or index heading followed by
  a run of short entry lines. Those entries only point at page numbers, which
  mean nothing once the document is digital.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable, Hashable

from .text import Line, group_lines, render_line

ALPHA_RE = re.compile(r"[a-z]+")
HEADER_MAX_WORDS = 8  # longer margin lines are treated as content (e.g. footnotes)
RECURRING_MIN_SHARE = 0.1  # a header word must appear near the edge on this share of pages
# (low on purpose: left and right page headers each appear on only half the pages)

CONTENTS_HEADING_RE = re.compile(r"^(table of )?contents$|^index( of .*)?$", re.IGNORECASE)
ENTRY_TAIL_RE = re.compile(r"(\.{3,}|\s)\s*(\d+|[ivxlc]+)(\s*,\s*\d+)*$", re.IGNORECASE)
MIN_ENTRIES = 3  # entry lines needed after a contents/index heading


def _tokens(text: str) -> set[str]:
    return set(ALPHA_RE.findall(text.lower()))


def strip_running_text(pages, margin: float, full_lines=None) -> None:
    """Remove running headers, footers and page numbers from ``pages`` in place.

    ``pages`` items need ``words``, ``height`` attributes, and ``words`` is
    replaced with the filtered list. ``full_lines`` may supply each page's
    lines pre-grouped (one list per page), sparing a second grouping pass.
    """
    page_margins: list[list[Line]] = []
    for i, p in enumerate(pages):
        edge = []
        for ln in full_lines[i] if full_lines is not None else group_lines(p.words):
            if ln.top < margin * p.height or ln.bottom > (1 - margin) * p.height:
                edge.append(ln)
        page_margins.append(edge)

    # Words that recur on short edge lines across pages are running-header words.
    pages_with_word: Counter = Counter()
    for edge in page_margins:
        seen: set[str] = set()
        for ln in edge:
            text = render_line(ln)
            if len(ln.words) <= HEADER_MAX_WORDS:
                seen |= _tokens(text)
        pages_with_word.update(seen)
    n = len(pages)
    threshold = max(2, math.ceil(RECURRING_MIN_SHARE * n)) if n >= 2 else None
    recurring = (
        {t for t, c in pages_with_word.items() if c >= threshold} if threshold else set()
    )

    for p, edge in zip(pages, page_margins):
        drop: set[int] = set()
        for ln in edge:
            if len(ln.words) > HEADER_MAX_WORDS:
                continue
            tokens = _tokens(render_line(ln))
            if not tokens or tokens <= recurring:  # bare numbers, or only recurring words
                drop.update(id(w) for w in ln.words)
        if drop:
            p.words = [w for w in p.words if id(w) not in drop]


# Leader dots are often separate glyphs, rendering as ". . . ." rather than "...".
LEADER_RE = re.compile(r"(?:\.\s*){3,}\d")
LEADER_TAIL_RE = re.compile(r"(?:\.\s*){3,}$")


def _is_entry(line: Line) -> bool:
    """A contents/index line: ends in a page reference, or is a short fragment that is not a sentence."""
    text = render_line(line).strip()
    # A dot leader is unmistakable, however long the line: on multi-column
    # contents pages two entries can share one line, and a page number can be
    # split off into the next column, leaving the leader trailing.
    if LEADER_RE.search(text) or LEADER_TAIL_RE.search(text):
        return True
    if len(line.words) > 12:
        return False
    if ENTRY_TAIL_RE.search(text):
        return True
    return len(line.words) <= 8 and not text.endswith((".", "?", "!"))


def strip_contents(lines: list[Line], group_of: Callable[[Line], Hashable], body: float) -> list[Line]:
    """Drop contents and index blocks from a page's lines (given in reading order).

    A block starts at a contents/index heading. Its entries are short lines in
    the heading's column, plus page-number fragments in other columns, since a
    contents table can split its entries and page numbers across columns.
    The block ends at the first long line or the first heading in the
    same column. Blocks are removed only if they hold at least ``MIN_ENTRIES``
    entries.
    """
    drop: set[int] = set()
    i = 0
    while i < len(lines):
        head = render_line(lines[i]).strip()
        if CONTENTS_HEADING_RE.match(head):
            end, members, entries = _block(lines, i, group_of, body)
            if entries >= MIN_ENTRIES:
                drop.update(members)
                drop.add(i)
                # Entries in other columns sort after this column's lines, so
                # the scan may never reach them; sweep entry-like lines and
                # short fragments across the block's whole vertical span.
                bottom = max((lines[m].bottom for m in members), default=lines[i].bottom)
                for k, ln in enumerate(lines):
                    if k not in drop and lines[i].top - 2.0 <= ln.top <= bottom + 2.0:
                        if _is_entry(ln) or len(ln.words) <= 3:
                            drop.add(k)
                i = end + 1
                continue
        i += 1
    return [ln for k, ln in enumerate(lines) if k not in drop]


def _block(lines, start, group_of, body) -> tuple[int, list[int], int]:
    """Scan a contents block from its heading. Returns (last index, indices to drop, entry count)."""
    group = group_of(lines[start])
    members: list[int] = []
    entries = 0
    last = start
    for j in range(start + 1, len(lines)):
        ln = lines[j]
        words = len(ln.words)
        if words > 12 and not _is_entry(ln):
            break
        if ln.size >= 1.25 * body:
            if group_of(ln) == group:
                break  # a new section heading in the same column
            continue  # headings in other columns are kept
        if group_of(ln) == group:
            if _is_entry(ln):
                entries += 1
                members.append(j)
                last = j
            else:
                nxt = lines[j + 1] if j + 1 < len(lines) else None
                if nxt is not None and group_of(nxt) == group and _is_entry(nxt):
                    members.append(j)  # wrapped entry
                else:
                    break
        elif words <= 3 or _is_entry(ln):
            members.append(j)  # page-number or wrapped fragments in another column
    # Lines are sorted column by column, so page-number fragments from another
    # column sort after every entry of this one; keep the fragments that fall
    # within the block's vertical span instead of only those before ``last``.
    block_bottom = lines[last].bottom
    members = [
        m for m in members
        if (group_of(lines[m]) == group and m <= last)
        or (group_of(lines[m]) != group and lines[m].top <= block_bottom + 2.0)
    ]
    return last, members, entries
