"""Reference tables whose rows are grouped under bold section headings.

The layout this reads is common in rulebooks and reference sheets:

    SECTION  AoO Page              <- bold heading that repeats the value columns
    Label          Yes 84          <- row: label, then value cells
      Sub-label    No 12           <- indented under the row above
    Wrapped label that carries
      on to a second line  Yes 3  <- continuation lines join the row above
    1 Note text, numbered         <- numbered notes that follow the table

The table can run down one column, across to the next column, and onto the
next page. Its rows are read in document reading order, so one table comes out
even when it is split. The result is a single Markdown table whose first
column is the section, plus footnote definitions for the numbered notes.

Only runs that start at a bold heading with value headers are read. Ordinary
prose, and tables without section headings, are left to the other detectors.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from .footnotes import sup_to_ascii
from .text import SUPERSCRIPT_DIGITS, Line, Word, joins_fragment

HEADER_WORDS = {"AoO", "Page"}
AOO_RE = re.compile(r"^(?:Yes|No|Maybe)\*?$")
PAGE_RE = re.compile(r"^(?:\d{1,3}|—)$")
SUP_RE = re.compile(r"^(\d{1,3}|[*†‡§¶]{1,3}|[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})([,.;]?)$")
CONJUNCTIONS = {"or", "and", "of", "the", "a", "an", "to", "with", "in", "on", "for", "from"}
INDENT_STEP = 6.0  # indentation (pt) at which a row counts as one level deeper
NOTE_HANG = 4.0  # continuation lines of a note sit at least this far right of its number

HEADERS = ["Action Type", "Group", "Action", "AoO", "Page"]


@dataclass
class PageInfo:
    number: int
    lines: list[Line]
    side_of: Callable[[Line], int]
    key_of: Callable[[Line], tuple]
    body: float
    height: float = 0.0


@dataclass
class Row:
    section: str
    label: str
    aoo: str
    page_value: str
    x0: float
    region: tuple
    depth: int = 0
    group: str = ""


@dataclass
class Note:
    label: str
    text: str
    page: int
    scope: str = ""  # identifies the table run this note belongs to


@dataclass
class Extraction:
    consumed: dict[int, set] = field(default_factory=dict)  # page -> ids of consumed lines
    # page -> (sort key, markdown, run scope); the scope ties a block to its notes
    blocks: dict[int, list[tuple[tuple, str, str]]] = field(default_factory=dict)
    notes: dict[int, list[Note]] = field(default_factory=dict)


# ---------------------------------------------------------------- word helpers

def _plain(words: list[Word]) -> str:
    return " ".join(w.text for w in words if not w.hidden)


def _is_sup_marker(w: Word) -> bool:
    """True when a word is a superscript marker.

    Either it was flagged small and raised, or it is printed with superscript
    digit glyphs (¹, ², …), which announce themselves whatever their size.
    """
    return w.sup or (bool(w.text) and all(ch in SUPERSCRIPT_DIGITS for ch in w.text))


def _is_header_word(w: Word) -> bool:
    return re.sub(r"\d+$", "", w.text) in HEADER_WORDS and not w.sup


def _has_header(ln: Line) -> bool:
    return ln.bold and any(_is_header_word(w) for w in ln.words)


def _render(words: list[Word], body: float) -> str:
    """Join words; small raised words attached to the previous word become [^n] markers."""
    out: list[str] = []
    prev: Optional[Word] = None
    prev_tail = ""  # punctuation after a marker, e.g. the comma in "5, 7"
    for w in words:
        attached = prev is not None and (w.x0 - prev.x1) < 2.0
        small = w.size < 0.85 * body
        m = SUP_RE.match(w.text)
        if attached and (small or _is_sup_marker(w)) and m:
            sep = " " if prev_tail else ""
            out.append(f"{sep}[^{sup_to_ascii(m.group(1))}]{m.group(2)}")
            prev_tail = m.group(2)
            prev = w
            continue
        if prev is not None and not (
            not w.sup and joins_fragment(prev.text, w.text) and prev_tail == ""
        ):
            out.append(" ")
        out.append(w.text)
        prev_tail = ""
        prev = w
    return "".join(out).replace(" ,", ",").strip()


def _values(words: list[Word]) -> tuple[list[Word], str, str]:
    """Split a line into (label words, aoo, page). Empty aoo/page when absent."""
    plain = [w for w in words if not _is_sup_marker(w)]
    if len(plain) >= 2 and AOO_RE.match(plain[-2].text) and PAGE_RE.match(plain[-1].text):
        idx = words.index(plain[-2])
        return words[:idx], plain[-2].text, plain[-1].text
    if plain and AOO_RE.match(plain[-1].text):
        idx = words.index(plain[-1])
        return words[:idx], plain[-1].text, ""
    return words, "", ""


def _balanced(text: str) -> bool:
    return text.count("(") <= text.count(")")


def _joins_previous(prev_text: str, text: str) -> bool:
    """A valueless line that completes the label above it."""
    if not _balanced(prev_text):
        return True
    if text[:1].islower() or text[:1] in ")(":
        return True
    last = prev_text.rstrip().split(" ")[-1].lower() if prev_text.strip() else ""
    return last in CONJUNCTIONS


def _join_note(parts: list[str]) -> str:
    out = ""
    for t in parts:
        if not t:
            continue
        if not out:
            out = t
        elif out.endswith("-") and len(out) > 1 and out[-2].isalpha() and t[:1].islower():
            out = out[:-1] + t
        else:
            out += " " + t
    return out


# ---------------------------------------------------------------- reader

@dataclass
class _Entry:
    page: PageInfo
    ln: Line
    side: int
    text: str


class _Run:
    """State while reading one table run through the document."""

    def __init__(self, body: float):
        self.body = body
        self.rows: list[Row] = []
        self.consumed: list[tuple[PageInfo, Line]] = []
        self.notes: list[tuple[PageInfo, Note, float]] = []  # (page, note, x0)
        self.title: Optional[tuple[PageInfo, Line]] = None
        self.header_line: Optional[Line] = None
        self.section = ""
        self.pending: list[_Entry] = []
        self.pending_x0: Optional[float] = None
        self.note_x: Optional[float] = None
        self.expected = 1
        self.in_notes = False
        self.start_key: Optional[tuple] = None
        self.start_page: Optional[PageInfo] = None
        self.last_region: Optional[tuple] = None

    def take(self, page: PageInfo, ln: Line) -> None:
        self.consumed.append((page, ln))


def read_tables(pages: list[PageInfo]) -> Extraction:
    """Find every sectioned table in the document and render it."""
    ex = Extraction()
    seq: list[_Entry] = []
    for p in pages:
        for ln in p.lines:
            seq.append(_Entry(p, ln, p.side_of(ln), _plain(ln.words)))

    i = 0
    n = len(seq)
    run_number = 0
    while i < n:
        start = _start_run(seq, i)
        if start is None:
            i += 1
            continue
        run, i = _read_run(seq, start, pages)
        run_number += 1
        _emit(run, pages, ex, run_number)
    return ex


def _start_run(seq: list[_Entry], i: int) -> Optional[int]:
    e = seq[i]
    if _has_header(e.ln) and _section_name(e.ln, e.page.body):
        return i
    if e.ln.bold and not _has_header(e.ln) and i + 1 < len(seq):
        nxt = seq[i + 1]
        if nxt.page is e.page and _has_header(nxt.ln) and e.ln.size >= 8.0:
            return i
    return None


def _is_page_number(e: _Entry) -> bool:
    """A bare number in the top or bottom margin of a page."""
    if not re.fullmatch(r"\d{1,4}", e.text.strip()):
        return False
    h = e.page.height or 0.0
    return h > 0 and (e.ln.top > 0.85 * h or e.ln.bottom < 0.06 * h)


def _section_name(ln: Line, body: float) -> str:
    names: list[Word] = []
    for w in ln.words:
        if _is_header_word(w):
            break
        names.append(w)
    return _render(names, body)


def _read_run(seq: list[_Entry], start: int, pages: list[PageInfo]) -> tuple[_Run, int]:
    e0 = seq[start]
    run = _Run(e0.page.body)
    run.start_key = e0.page.key_of(e0.ln)
    run.start_page = e0.page
    i = start
    if not _has_header(e0.ln):  # a caption above the table
        run.title = (e0.page, e0.ln)
        run.take(e0.page, e0.ln)
        i += 1
    n = len(seq)
    while i < n:
        e = seq[i]
        ln = e.ln
        body = e.page.body
        if _has_header(ln):
            if run.pending:
                break  # pending lines were not a label of any row
            name = _section_name(ln, body)
            if run.in_notes:
                break
            if name:
                run.section = name
            if run.header_line is None:
                run.header_line = ln
            run.take(e.page, ln)
            i += 1
            continue
        if _is_page_number(e):
            run.take(e.page, ln)  # running page number: not content, and not a break in the table
            i += 1
            continue
        if ln.bold:
            break  # a bold line that is not a section heading of this table ends the run
        aoo_label, aoo, pval = _values(ln.words)
        has_values = bool(aoo or pval)
        if has_values:
            if run.in_notes:
                break
            label_words = aoo_label
            label = _render(label_words, body)
            x0 = ln.x0
            if run.pending:
                prev_text = " ".join(_render(p.ln.words, body) for p in run.pending)
                if _joins_previous(prev_text, label):
                    # A wrapped label is placed by its first line, not by the continuation.
                    label = _join_note([prev_text, label])
                    x0 = run.pending_x0 if run.pending_x0 is not None else ln.x0
                    for p in run.pending:
                        run.take(p.page, p.ln)
                else:
                    _flush_pending(run, body)
            run.pending = []
            run.pending_x0 = None
            region = (e.page.number, e.side)
            run.rows.append(Row(section=run.section, label=label, aoo=aoo, page_value=pval,
                                x0=x0, region=region))
            run.take(e.page, ln)
            i += 1
            continue
        # valueless, not bold
        if run.in_notes:
            if sup_to_ascii(e.text.split(" ")[0]) == str(run.expected):
                run.expected += 1
                note = Note(
                    label=str(run.expected - 1),
                    text=_render(ln.words[1:], body),
                    page=e.page.number,
                )
                run.notes.append((e.page, note, ln.x0))
                run.note_x = ln.x0
                run.take(e.page, ln)
                i += 1
                continue
            if run.note_x is not None and ln.x0 > run.note_x + NOTE_HANG:
                _page, note, _x0 = run.notes[-1]
                note.text = _join_note([note.text, _render(ln.words, body)])
                run.take(e.page, ln)
                i += 1
                continue
            break  # back to ordinary text
        if sup_to_ascii(e.text.split(" ")[0]) == "1" and run.expected == 1 and not run.pending:
            run.in_notes = True
            run.notes.append(
                (
                    e.page,
                    Note(label="1", text=_render(ln.words[1:], body), page=e.page.number),
                    ln.x0,
                )
            )
            run.note_x = ln.x0
            run.expected = 2
            run.take(e.page, ln)
            i += 1
            continue
        if run.pending:
            prev_text = " ".join(_render(p.ln.words, body) for p in run.pending)
            if not _joins_previous(prev_text, e.text):
                break
        if not run.pending:
            run.pending_x0 = ln.x0
        run.pending.append(e)
        i += 1
    # Pending lines left over at the end were never followed by a row: they stay text.
    run.pending = []
    return run, i


def _flush_pending(run: _Run, body: float) -> None:
    """Pending label lines that are followed by a row, but not merged into it: a group heading."""
    if not run.pending:
        return
    label = " ".join(_render(p.ln.words, body) for p in run.pending)
    first = run.pending[0]
    run.rows.append(Row(section=run.section, label=label, aoo="", page_value="", x0=first.ln.x0,
                        region=(first.page.number, first.side)))
    for p in run.pending:
        run.take(p.page, p.ln)
    run.pending = []


# ---------------------------------------------------------------- output

def _assign_groups(rows: list[Row]) -> None:
    """Depth from indentation within each column; group = nearest shallower row above."""
    base: dict[tuple, float] = {}
    for r in rows:
        base[r.region] = min(base.get(r.region, r.x0), r.x0)
    for r in rows:
        indent = r.x0 - base[r.region]
        r.depth = 0 if indent < INDENT_STEP else (1 if indent < 2 * INDENT_STEP + 4 else 2)
    stack: list[Row] = []
    section = None
    for r in rows:
        if r.section != section:
            stack = []
            section = r.section
        while stack and stack[-1].depth >= r.depth:
            stack.pop()
        r.group = stack[-1].label if stack else ""
        stack.append(r)


def _emit(run: _Run, pages: list[PageInfo], ex: Extraction, run_number: int = 0) -> None:
    if not run.rows:
        return
    scope = f"run-{run_number}"
    for _page, note, _x0 in run.notes:
        note.scope = scope
    _assign_groups(run.rows)
    body = run.start_page.body
    header = HEADERS[:]
    if run.header_line is not None:
        hl = run.header_line.words
        for k, w in enumerate(hl):
            if _is_header_word(w) and w.text.startswith("AoO"):
                nxt = hl[k + 1] if k + 1 < len(hl) else None
                if nxt is not None and _is_sup_marker(nxt):
                    m = SUP_RE.match(nxt.text)
                    if m:
                        header[3] = f"AoO[^{sup_to_ascii(m.group(1))}]"
    lines_md = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * len(header)) + " |",
    ]
    for r in run.rows:
        cells = [r.section, r.group, r.label, r.aoo, r.page_value]
        lines_md.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    text = "\n".join(lines_md)
    if run.title is not None:
        cap = _render(run.title[1].words, body)
        text = f"## {cap}\n\n{text}"
    first_page = run.start_page.number
    ex.blocks.setdefault(first_page, []).append((run.start_key, text, scope))
    for page, ln in run.consumed:
        ex.consumed.setdefault(page.number, set()).add(id(ln))
    for page, note, _x in run.notes:
        ex.notes.setdefault(page.number, []).append(note)
