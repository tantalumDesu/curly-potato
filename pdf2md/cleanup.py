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
from collections.abc import Hashable
from typing import Callable

from .text import BULLET_RE, Line, group_lines, render_line

ALPHA_RE = re.compile(r"[a-z]+")
HEADER_MAX_WORDS = 8  # longer margin lines are treated as content (e.g. footnotes)
FOLIO_ZONE = 0.13  # bottom band where a lone page number is a folio
RECURRING_MIN_SHARE = 0.1  # a header word must appear near the edge on this share of pages
# (low on purpose: left and right page headers each appear on only half the pages)

CONTENTS_HEADING_RE = re.compile(r"^(table of )?contents$|^index( of .*)?$", re.IGNORECASE)
ENTRY_TAIL_RE = re.compile(
    r"(\.{3,}|\s)\s*(\d+|[ivxlc]+)(\s*[-–,]\s*(\d+|[ivxlc]+))*\s*,?$", re.IGNORECASE
)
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
        # A folio can sit above the bottom edge band, on the last body
        # line's own baseline, where the edge test never sees it. A bare
        # number that spells the page's own number is a folio wherever it
        # sits in the bottom band - as a lone line, or as the trailing word
        # of the last body line when the two share a baseline; overprinted
        # folios print each digit (or the whole number) twice to fake bold.
        number = getattr(p, "number", None)
        if isinstance(number, int):
            plain = str(number)
            folios = {plain, plain * 2, "".join(d * 2 for d in plain)}
            zone = (1 - FOLIO_ZONE) * p.height
            for ln in group_lines(p.words):
                w = ln.words[-1] if ln.words else None
                if (
                    w is not None
                    and w.text in folios
                    and w.bottom > zone
                    and ln.bottom > zone
                ):
                    drop.update(id(w) for w in ln.words if w.text in folios)
        if drop:
            p.words = [w for w in p.words if id(w) not in drop]


# Leader dots are often separate glyphs, rendering as ". . . ." rather than "...".
LEADER_RE = re.compile(r"(?:\.\s*){3,}\d")
LEADER_TAIL_RE = re.compile(r"(?:\.\s*){3,}$")


def _is_entry(line: Line) -> bool:
    """A contents/index line: ends in a page reference, or is a short
    fragment that is not a sentence."""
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


def _is_contents_heading(line: Line) -> bool:
    """A contents/index heading, possibly merged into a line with an entry.

    On pages with three or more columns no single gutter is found, so the
    heading word can end up sharing a line with the first entry beside it
    ("Contents Intelligent Adversaries . . . 109"). The line still counts as
    the heading when what follows the heading word is entry-like.
    """
    text = render_line(line).strip()
    if CONTENTS_HEADING_RE.match(text):
        return True
    # Word level, because rendering can glue the heading to the next word
    # ("ContentsAlpha") when the two share an x position.
    words = [w.text for w in line.words]
    lowered = [w.lower() for w in words]
    idx = None
    if lowered[:3] == ["table", "of", "contents"]:
        idx = 2
    elif lowered and lowered[0] in ("contents", "index"):
        idx = 0
    elif len(lowered) > 1 and lowered[1] in ("contents", "index"):
        idx = 1
    if idx is None:
        return False
    rest = words[idx + 1:]
    if not rest:
        return True
    # A column-scale gap after the heading words means what follows is a
    # different column's text (the Update Booklet's contents page shares
    # its top line with the article heading beside it), not the merged
    # first entry the checks below are about: the heading stands alone.
    head_word, next_word = line.words[idx], line.words[idx + 1]
    if next_word.x0 - head_word.x1 > max(3.0 * line.size, 24.0):
        return True
    rest_text = " ".join(rest)
    return len(rest) <= 3 or bool(
        LEADER_RE.search(rest_text) or ENTRY_TAIL_RE.search(rest_text)
    ) or _is_entry(line)


def _is_continuation_entry(line: Line, body: float) -> bool:
    """An entry line at the top of a page that continues a contents block.

    Stricter than ``_is_entry``: the line must carry a dot leader or a page
    number (or be a tiny fragment), and must not be heading-sized, so real
    content at the top of the next page is never eaten.
    """
    if line.size >= 1.25 * body:
        return False
    text = render_line(line).strip()
    # A merged multi-column row holds several entries, so it need not *end*
    # with a page reference — two or more references anywhere mark it.
    refs = len(re.findall(r"(?:[\s,a-zA-Z–—-])(\d{1,3})(?=[\s,–—-]|$)", text))
    return bool(
        LEADER_RE.search(text)
        or LEADER_TAIL_RE.search(text)
        or ENTRY_TAIL_RE.search(text)
        or refs >= 2
        or len(line.words) <= 3
    )


def _strong_entry(line: Line) -> bool:
    """A line that points at a page: a dot leader, a trailing page reference,
    or a bare page number.

    Entry-shaped prose fragments (``_is_entry``'s short-line arm) are not
    evidence that a block is a contents/index block: a wrapped sentence can
    begin with the word "contents" ("contents to empty into a nearby body"),
    and every short line around it then reads as an entry. A block is only
    condemned when at least one member actually references a page — the one
    thing entries exist for.
    """
    text = render_line(line).strip()
    if not text:
        return False
    if LEADER_RE.search(text) or LEADER_TAIL_RE.search(text) or ENTRY_TAIL_RE.search(text):
        return True
    return bool(re.fullmatch(r"\d+|[ivxlc]+", text, re.IGNORECASE))


def strip_contents(
    lines: list[Line], group_of: Callable[[Line], Hashable], body: float, continuing: bool = False,
    page_number: int = 0,
) -> tuple[list[Line], bool]:
    """Drop contents and index blocks from a page's lines (given in reading order).

    A block starts at a contents/index heading. Its entries are short lines in
    the heading's column, plus page-number fragments in other columns, since a
    contents table can split its entries and page numbers across columns.
    The block ends at the first long line or the first heading in the
    same column. Blocks are removed only if they hold at least ``MIN_ENTRIES``
    entries.

    Returns ``(kept_lines, still_continuing)``: when a block runs off the end
    of the page, the caller passes ``continuing=True`` for the next page, whose
    leading entry lines are then dropped too (contents and index blocks in
    books routinely span several pages whose later pages carry no heading).
    """
    drop: set[int] = set()
    accepted = False
    i = 0
    if continuing:
        # A following page of a contents/index block: drop its entry lines
        # until real content resumes (a heading-sized line, a long prose
        # line, or a list). Wrapped entries and other fragments in between
        # do not end the block.
        while i < len(lines):
            ln = lines[i]
            text = render_line(ln)
            if (
                (
                    ln.size >= 1.25 * body
                    and not (LEADER_RE.search(text) or LEADER_TAIL_RE.search(text))
                )
                or (len(ln.words) > 12 and not _is_entry(ln))
                or BULLET_RE.match(text)
            ):
                break
            if not (_is_entry(ln) or _is_continuation_entry(ln, body)):
                break
            drop.add(i)
            i += 1
        accepted = bool(drop)
        if i == len(lines):
            return [], True
    while i < len(lines):
        if _is_contents_heading(lines[i]):
            end, members, entries = _block(lines, i, group_of, body)
            if entries >= MIN_ENTRIES and any(_strong_entry(lines[m]) for m in members):
                accepted = True
                drop.update(members)
                drop.add(i)
                # Entry rows can sort just above the heading when the
                # columns of a multi-column contents page are staggered.
                k = i - 1
                while k >= 0 and _is_entry(lines[k]):
                    drop.add(k)
                    k -= 1
                # Entries in other columns sort after this column's lines, so
                # the scan may never reach them; sweep entry-like lines and
                # short fragments across the block's whole vertical span. On a
                # front page the span is not enough — staggered multi-column
                # contents set the last entries well below the block ("Demons
                # by CR . . . 157" hung alone on the page after the block) —
                # so there every leftover entry-like line belongs to the
                # block.
                bottom = max((lines[m].bottom for m in members), default=lines[i].bottom)
                front = 0 < page_number <= FRONT_MATTER_PAGES
                for k, ln in enumerate(lines):
                    within = front or lines[i].top - 2.0 <= ln.top <= bottom + 2.0
                    if front:
                        # Page-wide: the staggering can put trailing entries
                        # anywhere. But prose on a mixed front page (a
                        # contents block above, a chapter opener below — the
                        # Magic Item Compendium's page 3) is not entries:
                        # _is_entry's "short non-sentence" arm reads plain
                        # prose lines as entries, so the page-wide sweep
                        # demands a dot leader or a page-reference tail.
                        text_k = render_line(ln).strip()
                        # A short leftover line is a page reference only when
                        # it carries one: "30" or "(12)" yes, "No." or
                        # "popular product." (a narrow column's real sentence
                        # fragment) no.
                        entry_like = (
                            bool(LEADER_RE.search(text_k) or LEADER_TAIL_RE.search(text_k))
                            or bool(ENTRY_TAIL_RE.search(text_k))
                            or (len(ln.words) <= 3 and any(ch.isdigit() for ch in text_k))
                        )
                    else:
                        entry_like = _is_entry(ln) or len(ln.words) <= 3
                    if k not in drop and within and entry_like:
                        drop.add(k)
                i = end + 1
                continue
        i += 1
    kept = [ln for k, ln in enumerate(lines) if k not in drop]
    # The block is still open when it consumed the page's last line.
    still = accepted and bool(drop) and (len(lines) - 1) in drop
    return kept, still


def _block(lines, start, group_of, body) -> tuple[int, list[int], int]:
    """Scan a contents block from its heading.

    Returns (last index, indices to drop, entry count).
    """
    group = group_of(lines[start])
    members: list[int] = []
    entries = 0
    last = start
    for j in range(start + 1, len(lines)):
        ln = lines[j]
        words = len(ln.words)
        entry = _is_entry(ln)
        if words > 12 and not entry:
            break
        if group_of(ln) == group:
            if entry:
                # Entry-like lines count even when set large: chapter entries
                # in a contents block are often bold or a size up.
                entries += 1
                members.append(j)
                last = j
            elif ln.size >= 1.25 * body:
                break  # a new section heading in the same column
            else:
                nxt = lines[j + 1] if j + 1 < len(lines) else None
                if nxt is not None and group_of(nxt) == group and _is_entry(nxt):
                    members.append(j)  # wrapped entry
                else:
                    break
        elif words <= 3 or entry:
            # A cross-column line joins the block only as a *fragment* of an
            # entry: short and digit/leader-bearing (a split page number like
            # "3" or "Hells . . . 157"). Without the digit requirement this
            # sweep eats neighbouring-column prose whose lines happen to read
            # entry-like ("No.", or a seven-word section title that ends in a
            # capitalised word), which is content, not a page reference.
            text_j = render_line(ln)
            strong = bool(
                LEADER_RE.search(text_j)
                or LEADER_TAIL_RE.search(text_j)
                or ENTRY_TAIL_RE.search(text_j)
            )
            if strong or (words <= 3 and any(ch.isdigit() for ch in text_j)):
                members.append(j)
        # Other lines in other columns (headings, prose) are kept and the
        # scan continues past them.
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


# --------------------------------------------------------------- front matter
# Print front matter carries no game content: the designer-credit page, the
# legal/licensing and publisher-address page, and the web-banner cover. The
# reader asked for exactly these to be gone.
#
# Role labels are only counted on lines that *look* like credit labels — set
# letter-spaced in small caps ("E D I T O R S") or opening a line as
# "Designers:" — because running prose can contain the same generic words
# ("...designers, developers, and editors who commented..." opens the Rules
# Compendium's introduction). The legal phrases are distinctive enough to
# count wherever they appear. Matching runs against the page's text with all
# whitespace squeezed out and upper-cased, so letter-spaced roles compact to
# their word; longer phrases come first so a match on a longer marker is not
# re-counted by a shorter one it contains.
_ROLE_MARKERS = (
    "MANAGINGDEVELOPER", "DIRECTOROFRPGR&D", "VISUALCREATIVE",
    "CREATIVEDIRECTOR", "ADDITIONALDESIGN", "EDITORIALASSISTANCE",
    "MANAGINGEDITOR", "PRODUCTIONMANAGER", "CATEGORYMANAGER",
    "DESIGNMANAGER", "WEBDEVELOPMENT", "CORED&DCREATIVE", "ARTDIRECTOR",
    "BASEDONTHEORIGINAL", "GRAPHICDESIGN", "DEVELOPMENT", "DEVELOPER",
    "PLAYTESTERS", "EDITORIAL", "EDITORS", "EDITING", "COVERART", "EDITOR",
    "DESIGNERS", "AUTHORS", "DESIGN",
)
_ROLE_RE = re.compile("|".join(re.escape(m) for m in _ROLE_MARKERS))
_LEGAL_MARKERS = (
    "ALLRIGHTSRESERVED", "P.O.BOX", "VISITOURWEBSITEATWWW",
    "WIZARDSOFTHECOAST,INC", "DISTRIBUTEDWORLDWIDE", "D20SYSTEMLICENSE",
    "U.S.,CANADA", "EUROPEANHEADQUARTERS", "ASIA,PACIFIC", "ISBN",
    "MADEINTHEU.S.A", "FENNLTD",
)
_LEGAL_RE = re.compile("|".join(re.escape(m) for m in _LEGAL_MARKERS))
MIN_CREDIT_KINDS = 3  # distinct markers needed to condemn a page
FRONT_MATTER_PAGES = 12  # credits live at the front; never scan deeper


def _letterspaced(text: str) -> bool:
    """True for a line set in letter-spaced caps ("E D I T O R S Julia Martin,")."""
    alpha = [w for w in text.split() if any(c.isalpha() for c in w)]
    return len(alpha) >= 4 and sum(1 for w in alpha if len(w) == 1) >= 0.6 * len(alpha)


def is_front_matter(lines: list[Line], page_number: int, body: float = 10.0) -> bool:
    """True when a page is publisher front matter: designer credits, the
    legal/licensing and address block, or a cover banner with no prose.

    Credits need several *distinct* markers so a content page that merely
    mentions editors or a copyright once is never condemned.
    """
    if page_number > FRONT_MATTER_PAGES:
        return False
    texts = [t for t in (render_line(ln).strip() for ln in lines) if t]
    if not texts:
        return False
    kinds: set[str] = set()
    for t in texts:
        compact = re.sub(r"\s+", "", t).upper()
        if _letterspaced(t):
            kinds.update(_ROLE_RE.findall(compact))
        m = re.match(r"[A-Z&]+:", compact)
        if m and _ROLE_RE.fullmatch(m.group(0)[:-1]):
            kinds.add(m.group(0)[:-1])
        kinds.update(_LEGAL_RE.findall(compact))
    if len(kinds) >= MIN_CREDIT_KINDS:
        return True
    # A cover page: a couple of short banner lines in display type and no
    # prose (every line well above body size, so content pages never match).
    return (
        page_number <= 2
        and len(texts) <= 3
        and all(ln.size >= 1.12 * body and len(render_line(ln)) <= 60 for ln in lines)
        and sum(len(t) for t in texts) < 120
    )


def strip_front_toc_tail(lines: list[Line], page_number: int, body: float) -> list[Line]:
    """Drop a contents-page tail that carries no heading (front pages only).

    Some books start or continue their contents block without a "Contents"
    heading on the page — the block's heading sat on the title/credits page
    before it, so no block is ever accepted there. When a *front* page is
    dominated by entry lines (dot leaders ending in page references) and
    carries no big content heading, it is a contents tail and is dropped
    wholesale: pages dominated by entry lines (a merged multi-column contents
    page), and nearly-empty pages holding only one or two trailing entries.

    A page with a heading-sized line is kept whole: the front of a monster
    book carries a real appendix ("Alphabetical Listing of Monsters") whose
    entry lines are just as dense as a contents page's. Kept off the back of
    the book on purpose too: the "Monsters Ranked by Challenge Rating"
    appendixes the reader chose to keep sit far past the front matter.
    """
    if page_number > FRONT_MATTER_PAGES:
        return lines
    texts = [t for t in (render_line(ln).strip() for ln in lines) if t]
    if not texts:
        return lines
    if any(ln.size >= 1.3 * body for ln in lines if ln.words):
        return lines
    leaders = sum(len(LEADER_RE.findall(t)) for t in texts)
    if len(texts) <= 3 and leaders >= 1:
        return []
    if leaders >= 5 and leaders >= 0.8 * len(texts):
        return []
    return lines
