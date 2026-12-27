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


def clean_extracted_text(text: str) -> str:
    """Replace glyphs that pdfminer could not map to Unicode.

    Such glyphs arrive as internal ``(cid:NNN)`` strings. In the documents this
    converter targets they are symbol or bullet glyphs whose font lacks a
    ToUnicode map, so a bullet is a safer visible placeholder than leaking the
    extractor's internal notation into the Markdown.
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

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass
class Line:
    words: list[Word] = field(default_factory=list)
    side: Optional[int] = None  # column assigned when the page is split into columns

    @property
    def top(self) -> float:
        return min(w.top for w in self.words)

    @property
    def bottom(self) -> float:
        return max(w.bottom for w in self.words)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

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
        outvote the words around it.
        """
        weight: dict[float, int] = {}
        for w in self.words:
            if not w.sup:
                weight[round(w.size, 1)] = weight.get(round(w.size, 1), 0) + max(len(w.text), 1)
        if not weight:
            return max(w.size for w in self.words)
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
            stats.append([w_mid, lines[-1].size])
            line_bucket.append(_bucket(w_mid))
            buckets.setdefault(line_bucket[-1], []).append(len(lines) - 1)
        else:
            lines[best].words.append(w)
            stats[best] = [lines[best].mid, lines[best].size]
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


# Ligatures (fi, fl) are sometimes extracted as separate pieces: "defi nes", "fi ght".
LIGATURE_FRAGMENTS = {"fi", "fl", "ff", "ffi", "ffl"}


def joins_fragment(prev: str, nxt: str) -> bool:
    """True when a space between two extracted words is a ligature artefact."""
    if not nxt or not nxt[:1].islower() or not prev:
        return False
    if prev in LIGATURE_FRAGMENTS:
        return True
    return len(prev) >= 3 and prev.isalpha() and prev.islower() and prev[-2:] in ("fi", "fl")


def render_line(line: Line, resolve: Optional[Callable[[str], Optional[str]]] = None) -> str:
    """Join a line's words into text.

    Superscript markers become ``[^label]`` when ``resolve`` maps them to a
    footnote label; otherwise they are emitted as plain text.
    """
    out: list[str] = []
    prev: Optional[Word] = None
    for w in line.words:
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
