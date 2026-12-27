"""PDF -> Markdown conversion pipeline.

Stages (per document):
1. Extract words with font sizes from every page.
2. Estimate the body font size and drop repeated running headers/footers.
3. Per page: detect tables, then split remaining text into lines.
4. Lines in the lower part of the page set in a smaller font that begin with
   a marker ("1 ...", "*", "(2)") become footnote definitions, and their
   continuation lines are appended to them.
5. Superscript markers in the body that match a definition become ``[^n]``.
6. Emit paragraphs, headings, list items, tables, then the footnote list.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Union

import pdfplumber

from .footnotes import DEF_RE, normalize_label
from .layout import ReadingOrder, detect_gutter, group_columns
from .tables import AlignedResult, TableBlock, find_aligned_tables, find_ruled_tables, render_table
from .text import BULLET_RE, Line, Word, group_lines, flag_superscripts, render_line


@dataclass
class Options:
    table_strategy: str = "auto"  # auto | lines | text | none
    footnote_zone: float = 0.5  # small text below this fraction of page height may be footnotes
    strip_margins: bool = True  # drop running headers/footers repeated across pages
    margin: float = 0.07  # top/bottom band (fraction of page height) checked for headers/footers
    page_markers: bool = False  # emit <!-- page N --> comments between pages


@dataclass
class _Page:
    number: int
    height: float
    words: list[Word]
    obj: object = None  # pdfplumber page


@dataclass
class _Footnote:
    raw: str
    page: int
    parts: list[str]
    top: float
    bottom: float
    label: str = ""


@dataclass
class _Block:
    kind: str  # para | item | heading | table
    top: float
    bottom: float
    order: tuple = (0, 0, 0.0)  # (band, column, top): reading-order sort key
    lines: list[Line] = field(default_factory=list)
    level: int = 0
    table: Optional[TableBlock] = None


@dataclass
class _Layout:
    number: int
    blocks: list[_Block]
    footnotes: list[_Footnote]


def convert_pdf(path: Union[str, Path], options: Optional[Options] = None) -> str:
    """Convert a PDF file to a Markdown string."""
    opts = options or Options()
    with pdfplumber.open(str(path)) as pdf:
        pages: list[_Page] = []
        for i, page in enumerate(pdf.pages, start=1):
            raw = page.extract_words(extra_attrs=["size", "fontname"], x_tolerance=1.5)
            words = [
                Word(
                    text=w["text"].replace("(cid:127)", "•"),  # bullet glyph missing from some fonts
                    x0=float(w["x0"]),
                    x1=float(w["x1"]),
                    top=float(w["top"]),
                    bottom=float(w["bottom"]),
                    size=float(w.get("size") or 0.0),
                    bold=_is_bold(str(w.get("fontname", ""))),
                )
                for w in raw
            ]
            pages.append(_Page(number=i, height=float(page.height), words=words, obj=page))

        body = _body_size(pages)
        if opts.strip_margins and len(pages) >= 2:
            _strip_running_text(pages, opts)

        layouts = [_layout_page(p, body, opts) for p in pages]

    if not any(p.words for p in pages):
        raise ValueError(
            f"{path}: no extractable text found. The PDF may be scanned images; OCR is not supported."
        )
    return _assemble(layouts, opts)


def _is_bold(fontname: str) -> bool:
    name = fontname.lower()
    return "bold" in name or "black" in name or "heavy" in name or "semibold" in name


def _body_size(pages: list[_Page]) -> float:
    """Most common size of running text, weighted by characters.

    Only lines of six or more words count, so tables, captions and footnotes
    (often set smaller) do not pull the estimate down.
    """
    counter: Counter = Counter()
    for p in pages:
        for ln in group_lines(p.words):
            if len(ln.words) >= 6:
                counter[round(ln.size, 1)] += sum(len(w.text) for w in ln.words)
    if not counter:
        counter = Counter({round(w.size, 1): len(w.text) for p in pages for w in p.words})
    return counter.most_common(1)[0][0] if counter else 10.0


def _local_body(lines: list[Line], default: float) -> float:
    counter: Counter = Counter()
    for ln in lines:
        if len(ln.words) >= 6:
            counter[round(ln.size, 1)] += sum(len(w.text) for w in ln.words)
    if sum(counter.values()) < 200:  # too little running text on this page
        return default
    return counter.most_common(1)[0][0]


def _norm_key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", text.lower())).strip()


def _strip_running_text(pages: list[_Page], opts: Options) -> None:
    """Remove lines near the page top/bottom that repeat on at least half the pages."""
    per_page: list[list[tuple[Line, str]]] = []
    counts: Counter = Counter()
    for p in pages:
        margin_lines = []
        for ln in group_lines(p.words):
            near_edge = ln.top < opts.margin * p.height or ln.bottom > (1 - opts.margin) * p.height
            if near_edge:
                key = _norm_key(render_line(ln))
                margin_lines.append((ln, key))
                counts[key] += 1
        per_page.append(margin_lines)

    threshold = max(2, math.ceil(len(pages) / 2))
    for p, margin_lines in zip(pages, per_page):
        drop = set()
        for ln, key in margin_lines:
            is_page_number = bool(re.fullmatch(r"(page )?#( of #)?", key))
            if counts[key] >= threshold or is_page_number:
                drop.update(id(w) for w in ln.words)
        if drop:
            p.words = [w for w in p.words if id(w) not in drop]


def _layout_page(p: _Page, body: float, opts: Options) -> _Layout:
    use_lines = opts.table_strategy in ("auto", "lines")
    use_text = opts.table_strategy in ("auto", "text")

    ruled = find_ruled_tables(p.obj, p.words, body) if use_lines else []
    ruled_boxes = [t.bbox for t in ruled]
    body_words = [w for w in p.words if not any(_in_box(w, b) for b in ruled_boxes)]
    gutter = detect_gutter(body_words)
    lines = group_columns(body_words, gutter)
    flag_superscripts(lines)

    # Body size is estimated per page: the booklet mixes 9pt prose with 8pt tables.
    body = _local_body(lines, body)
    order = ReadingOrder(lines, gutter)
    lines.sort(key=lambda ln: order.key(ln.x0, ln.x1, ln.top))

    # Footnotes are split off first so that their lines are never read as table rows.
    zone = p.height * opts.footnote_zone
    footnotes: list[_Footnote] = []
    text_lines: list[Line] = []
    current: Optional[_Footnote] = None
    current_group: Optional[tuple] = None
    for ln in lines:
        group = order.group(ln.x0, ln.x1, ln.top)
        text = render_line(ln)
        small = ln.size < body * 0.92
        if small and ln.top >= zone:
            m = DEF_RE.match(text)
            if m:
                current = _Footnote(
                    raw=normalize_label(m.group(1)),
                    page=p.number,
                    parts=[m.group(2)],
                    top=ln.top,
                    bottom=ln.bottom,
                )
                current_group = group
                footnotes.append(current)
                continue
            if current is not None and group == current_group and ln.top - current.bottom < 1.5 * ln.size:
                current.parts.append(text)
                current.bottom = ln.bottom
                continue
        current = None
        text_lines.append(ln)

    # Borderless tables are searched within one band and column at a time, so
    # that text from neighbouring columns is never joined into a row.
    aligned: list[tuple[tuple, AlignedResult]] = []
    if use_text:
        groups: list[list[Line]] = []
        for ln in text_lines:
            g = order.group(ln.x0, ln.x1, ln.top)
            if groups and order.group(groups[-1][0].x0, groups[-1][0].x1, groups[-1][0].top) == g:
                groups[-1].append(ln)
            else:
                groups.append([ln])
        for grp in groups:
            g = order.group(grp[0].x0, grp[0].x1, grp[0].top)
            for res in find_aligned_tables(grp, body):
                aligned.append((g, res))
    consumed: set = set()
    for _, a in aligned:
        consumed |= a.line_ids
    body_lines = [ln for ln in text_lines if id(ln) not in consumed]

    blocks = _paragraphs(body_lines, body, order)
    for tb in ruled:
        key = order.key(tb.bbox[0], tb.bbox[2], tb.bbox[1])
        blocks.append(_Block(kind="table", top=tb.bbox[1], bottom=tb.bbox[3], table=tb, order=key))
    for g, a in aligned:
        tb = a.table
        key = order.key(tb.bbox[0], tb.bbox[2], tb.bbox[1])
        blocks.append(_Block(kind="table", top=tb.bbox[1], bottom=tb.bbox[3], table=tb, order=key))
    blocks.sort(key=lambda b: b.order)
    return _Layout(number=p.number, blocks=blocks, footnotes=footnotes)


def _in_box(w: Word, box) -> bool:
    cx, cy = (w.x0 + w.x1) / 2, (w.top + w.bottom) / 2
    return box[0] <= cx <= box[2] and box[1] <= cy <= box[3]


MAX_HEADING_WORDS = 12


def _heading_level(ratio: float) -> int:
    if ratio >= 1.6:
        return 1
    if ratio >= 1.3:
        return 2
    if ratio >= 1.12:
        return 3
    return 0


def _paragraphs(lines: list[Line], body: float, order: ReadingOrder) -> list[_Block]:
    blocks: list[_Block] = []
    cur: Optional[_Block] = None
    cur_group: Optional[tuple] = None
    for ln in lines:
        text = render_line(ln)
        group = order.group(ln.x0, ln.x1, ln.top)
        ratio = ln.size / body if body else 1.0
        level = _heading_level(ratio)
        # Headings are short, and either clearly larger than the text or bold.
        if level and (len(text.split()) > MAX_HEADING_WORDS or (ratio < 1.25 and not ln.bold)):
            level = 0
        gap = ln.top - cur.bottom if cur else math.inf
        same_group = cur is not None and group == cur_group
        if level:
            if cur and cur.kind == "heading" and cur.level == level and same_group and gap <= 0.8 * ln.size:
                cur.lines.append(ln)
                cur.bottom = ln.bottom
            else:
                cur = _Block(kind="heading", level=level, top=ln.top, bottom=ln.bottom, lines=[ln],
                             order=order.key(ln.x0, ln.x1, ln.top))
                blocks.append(cur)
        elif BULLET_RE.match(text):
            cur = _Block(kind="item", top=ln.top, bottom=ln.bottom, lines=[ln],
                         order=order.key(ln.x0, ln.x1, ln.top))
            blocks.append(cur)
        elif cur and same_group and cur.kind in ("para", "item") and gap <= 0.6 * ln.size:
            cur.lines.append(ln)
            cur.bottom = ln.bottom
        else:
            cur = _Block(kind="para", top=ln.top, bottom=ln.bottom, lines=[ln],
                         order=order.key(ln.x0, ln.x1, ln.top))
            blocks.append(cur)
        cur_group = group
    return blocks


def _join_lines(lines: list[Line], resolve: Callable[[str], Optional[str]]) -> str:
    return _join_texts([render_line(ln, resolve) for ln in lines])


def _join_texts(texts: list[str]) -> str:
    out = ""
    for t in texts:
        if not t:
            continue
        if not out:
            out = t
        elif out.endswith("-") and len(out) > 1 and out[-2].isalpha() and t[:1].islower():
            out = out[:-1] + t  # re-flow words hyphenated across a line break
        else:
            out += " " + t
    return re.sub(r"[ \t]{2,}", " ", out)


def _assemble(layouts: list[_Layout], opts: Options) -> str:
    # Footnote labels: the printed marker when unique in the document, else
    # prefixed with the page number to avoid collisions.
    counts = Counter(fn.raw for lay in layouts for fn in lay.footnotes)
    doc_label: dict[str, str] = {}
    for lay in layouts:
        for fn in lay.footnotes:
            fn.label = fn.raw if counts[fn.raw] == 1 else f"p{fn.page}-{fn.raw}"
            if counts[fn.raw] == 1:
                doc_label[fn.raw] = fn.label

    chunks: list[str] = []
    all_footnotes: list[_Footnote] = []
    for lay in layouts:
        page_map: dict[str, str] = {}
        for fn in lay.footnotes:
            page_map.setdefault(fn.raw, fn.label)
        all_footnotes.extend(lay.footnotes)

        def resolve(marker: str, _pm=page_map) -> Optional[str]:
            key = normalize_label(marker)
            if key in _pm:
                return _pm[key]
            return doc_label.get(key)

        if opts.page_markers:
            chunks.append(("comment", f"<!-- page {lay.number} -->"))
        for b in lay.blocks:
            if b.kind == "table":
                chunks.append(("table", render_table(b.table, resolve)))
            elif b.kind == "heading":
                chunks.append(("heading", "#" * b.level + " " + _join_lines(b.lines, resolve)))
            elif b.kind == "item":
                text = BULLET_RE.sub("", _join_lines(b.lines, resolve), count=1)
                chunks.append(("item", "- " + text))
            else:
                chunks.append(("para", _join_lines(b.lines, resolve)))

    # Blocks are separated by blank lines, except consecutive list items.
    pieces: list[str] = []
    prev_kind = None
    for kind, text in chunks:
        if not text.strip():
            continue
        if pieces:
            pieces.append("\n" if kind == "item" and prev_kind == "item" else "\n\n")
        pieces.append(text)
        prev_kind = kind
    body = "".join(pieces)
    if all_footnotes:
        notes = "\n".join(f"[^{fn.label}]: {_join_texts(fn.parts)}" for fn in all_footnotes)
        body = body + "\n\n---\n\n" + notes
    return body.rstrip() + "\n"
