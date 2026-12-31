"""Word/line primitives shared by the layout and table code."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

# Characters that are usually footnote markers when they are set small and raised.
SUPERSCRIPT_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
MARKER_RE = re.compile(r"^(?:\d{1,3}|[*†‡§¶]{1,3}|[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})$")
BULLET_RE = re.compile(r"^[•●▪◦·\-–—*]\s+")
_CID_RE = re.compile(r"\(cid:\d+\)")
# Decorative border glyphs of sidebar boxes in the WotC 3.5 books map to the
# letters p, q, r and s, printing runs like "pqqqqrs" mid-page. They are
# ornament, not words.
_ORNAMENT_RE = re.compile(r"^[a-z]?p?q{2,}r?s?$", re.IGNORECASE)
# A typographic rule set as text: a run of six or more dash-like or leader
# characters. These are leaders under a spanning header ("Bonus Spells (by
# Spell Level) ————————"), or the rule drawn through a merged cell ("———— Can't
# cast spells tied to this ability ————"). They are ink, never a value: a score
# row's "—" is one character and stays.
_RULE_RE = re.compile(r"^[\u2014\u2013\u2012\u2011_\u00b7\u2022\u2026\-]{6,}$")


def clean_extracted_text(text: str) -> str:
    """Replace glyphs that pdfminer could not map to Unicode.

    Such glyphs arrive as internal ``(cid:NNN)`` strings. In the documents this
    converter targets they are symbol or bullet glyphs whose font lacks a
    ToUnicode map, so a bullet is a safer visible placeholder than leaking the
    extractor's internal notation into the Markdown.

    Ornament runs ("pqqqqrs") are not blanked here: they are flagged as
    hidden words instead (see :func:`is_ornament`), because emptying their
    text before layout changes structure decisions (gutters, table columns)
    that were tuned with them present.
    """
    return _CID_RE.sub("•", text)


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    sup: bool = False  # True when the word is a superscript footnote marker
    bold: bool = False
    hidden: bool = False  # ornament run: shapes structure, never rendered

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass
class Line:
    words: list[Word] = field(default_factory=list)
    side: Optional[int] = None  # column assigned when the page is split into columns
    # True when the line belongs to a group the virtual gutter cuts: its
    # whole text (or both halves after the cut) takes part in the post-split
    # table pass. Physically split sidebars never set it.
    virtual: bool = False
    # Lazily cached geometry. Lines are immutable once group_lines returns
    # (only flag_superscripts touches them later, flipping word flags), so
    # the cached values are exactly what recomputing would give.
    _top: Optional[float] = field(default=None, init=False, repr=False, compare=False)
    _bottom: Optional[float] = field(default=None, init=False, repr=False, compare=False)
    _x0: Optional[float] = field(default=None, init=False, repr=False, compare=False)
    _x1: Optional[float] = field(default=None, init=False, repr=False, compare=False)
    _size: Optional[float] = field(default=None, init=False, repr=False, compare=False)

    @property
    def top(self) -> float:
        if self._top is None:
            self._top = min(w.top for w in self.words)
        return self._top

    @property
    def bottom(self) -> float:
        if self._bottom is None:
            self._bottom = max(w.bottom for w in self.words)
        return self._bottom

    @property
    def x0(self) -> float:
        if self._x0 is None:
            self._x0 = min(w.x0 for w in self.words)
        return self._x0

    @property
    def x1(self) -> float:
        if self._x1 is None:
            self._x1 = max(w.x1 for w in self.words)
        return self._x1

    @property
    def mid(self) -> float:
        return sum(w.mid for w in self.words) / len(self.words)

    @property
    def bold(self) -> bool:
        """True when most of the line's characters are bold."""
        total = sum(len(w.text) for w in self.words) or 1
        return sum(len(w.text) for w in self.words if w.bold) * 2 > total

    @property
    def size(self) -> float:
        """Font size of the line's text: the size carrying the most characters.

        Superscript markers are ignored, and a one-character bullet cannot
        outvote the words around it. The vote is cached because the words are
        frozen once the line is built; flag_superscripts resets the cache for
        the lines it flags.
        """
        if self._size is None:
            self._size = vote_size(self.words)
        return self._size


def vote_size(words: list[Word]) -> float:
    """The font size carrying the most characters in ``words``.

    Superscript markers are ignored, and a one-character bullet cannot
    outvote the words around it. Empty word lists fall back to the largest
    size present.
    """
    weight: dict[float, int] = {}
    for w in words:
        if not w.sup:
            key = round(w.size, 1)
            weight[key] = weight.get(key, 0) + max(len(w.text), 1)
    if not weight:
        return max(w.size for w in words)
    return max(weight, key=lambda k: (weight[k], k))


def group_lines(words: list[Word]) -> list[Line]:
    """Cluster words into visual lines by vertical midpoint, in top-to-bottom order."""
    lines: list[Line] = []
    # Line mid/size are recomputed from the words on every access, which made
    # this search cubic in the number of words. Cache them per line and
    # refresh only the line that just gained a word; the values (and so the
    # clustering decisions) are exactly the ones the properties would give.
    stats: list[list] = []  # [mid, size] per line, parallel to ``lines``
    # Bucket lines by midpoint so a word only tests lines that could be
    # within tolerance of it (at most ``radius`` away). Eligibility and the
    # earliest-line tie-break are unchanged; buckets only skip lines whose
    # distance already exceeds every possible tolerance.
    radius = 0.5 * max((w.size for w in words), default=0.0) + 0.05
    width = radius if radius > 0 else 1.0
    buckets: dict[int, list[int]] = {}
    line_bucket: list[int] = []

    def _bucket(mid: float) -> int:
        return int(mid // width)

    for w in sorted(words, key=lambda w: (w.top, w.x0)):
        w_mid, w_size = w.mid, w.size
        best, best_d = -1, None
        for b in range(_bucket(w_mid - radius), _bucket(w_mid + radius) + 1):
            for i in buckets.get(b, ()):
                d = abs(w_mid - stats[i][0])
                tol = 0.5 * max(w_size, stats[i][1])
                if d <= tol and (best_d is None or d < best_d or (d == best_d and i < best)):
                    best, best_d = i, d
        if best < 0:
            lines.append(Line([w]))
            # vote_size, not the cached property: caches must stay empty
            # while lines are still growing.
            stats.append([w_mid, vote_size(lines[-1].words)])
            line_bucket.append(_bucket(w_mid))
            buckets.setdefault(line_bucket[-1], []).append(len(lines) - 1)
        else:
            ln = lines[best]
            ln.words.append(w)
            stats[best] = [sum(x.mid for x in ln.words) / len(ln.words), vote_size(ln.words)]
            new_bucket = _bucket(stats[best][0])
            if new_bucket != line_bucket[best]:
                buckets[line_bucket[best]].remove(best)
                buckets.setdefault(new_bucket, []).append(best)
                line_bucket[best] = new_bucket
    lines.sort(key=lambda ln: ln.top)
    for ln in lines:
        ln.words.sort(key=lambda w: w.x0)
    return lines


def flag_superscripts(lines: list[Line]) -> None:
    """Mark small raised numeric/symbol words that touch the preceding word."""
    for ln in lines:
        for i in range(1, len(ln.words)):
            w, prev = ln.words[i], ln.words[i - 1]
            attached = (w.x0 - prev.x1) < 1.0
            smaller = w.size < 0.85 * prev.size
            if attached and smaller and MARKER_RE.match(w.text):
                w.sup = True
        # Flagged markers change the size vote (they are excluded from it).
        ln._size = None


# Ligatures (fi, fl) are sometimes extracted as separate pieces: "defi nes", "fi ght".
LIGATURE_FRAGMENTS = {"fi", "fl", "ff", "ffi", "ffl"}


def joins_fragment(prev: str, nxt: str) -> bool:
    """True when a space between two extracted words is a ligature artefact."""
    if not nxt or not nxt[:1].islower() or not prev:
        return False
    if prev in LIGATURE_FRAGMENTS:
        return True
    return len(prev) >= 3 and prev.isalpha() and prev.islower() and prev[-2:] in ("fi", "fl")


def is_ornament(text: str) -> bool:
    """True for sidebar-border ornament runs and for typographic rules.

    Covers the border glyphs ("pqqqqrs", "fpqqqrs", "pqqrs") and a run of six or
    more dash-like characters: a leader or rule that a book sets as text. The run
    need not repeat one character - stat blocks mix em- and en-dashes freely
    ("Spells per Day —–—————") - but it must be all rule, so "2–3" and "–5" stay
    words. Both kinds shape the page and neither is content, so both ride along as
    hidden words and are dropped only when text is emitted.
    """
    if _ORNAMENT_RE.match(text):
        return True
    return bool(_RULE_RE.match(text))


def render_line(
    line: Line, resolve: Optional[Callable[[str], Optional[str]]] = None,
    skip_hidden: bool = False,
) -> str:
    """Join a line's words into text.

    Superscript markers become ``[^label]`` when ``resolve`` maps them to a
    footnote label; otherwise they are emitted as plain text.

    Words flagged ``hidden`` (ornament runs) take part in every structural
    decision — gutters, line grouping, table columns, row continuation —
    because removing them beforehand measurably regroups whole pages (an
    ornament word is one more row or segment to every heuristic). They are
    skipped only here, when text is actually emitted, so callers must pass
    ``skip_hidden=True`` at output sites and keep the default at detection
    sites.
    """
    out: list[str] = []
    prev: Optional[Word] = None
    for w in line.words:
        if skip_hidden and w.hidden:
            continue
        if (
            prev is not None
            and not w.sup
            and (w.x0 - prev.x1) >= 1.0
            and not joins_fragment(prev.text, w.text)
        ):
            out.append(" ")
        if w.sup:
            label = resolve(w.text) if resolve else None
            out.append(f"[^{label}]" if label else w.text)
        else:
            out.append(w.text)
        prev = w
    return "".join(out).strip()


def layout_words(words: list[Word]) -> list[Line]:
    """Group words into lines and flag superscript markers."""
    lines = group_lines(words)
    flag_superscripts(lines)
    return lines
