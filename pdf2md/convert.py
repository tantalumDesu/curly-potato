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
import multiprocessing
import os
import re
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Union

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

from .cleanup import is_front_matter, strip_contents, strip_front_toc_tail, strip_running_text
from .footnotes import DEF_RE, OR_COMPARATIVE_RE, normalize_label
from .frames import Frames
from .layout import LEFT, ReadingOrder, detect_gutter, group_columns, regroup_full_bands
from .matrix import MPage, read_matrix
from .sectioned import PageInfo, read_tables
from .strips import read_strips
from .tables import (
    GUTTER_FACTOR,
    NOTE_RE,
    AlignedResult,
    TableBlock,
    _segments,
    find_aligned_tables,
    find_indexed_tables,
    find_ruled_tables,
    render_table,
    stitch_straddle_halves,
)
from .text import (
    BULLET_RE,
    Line,
    Word,
    clean_extracted_text,
    flag_superscripts,
    group_lines,
    is_ornament,
    render_line,
)

_TABLE_STRATEGIES = frozenset({"auto", "lines", "text", "none"})


def _is_fraction(value: object, upper: float) -> bool:
    # bool is an int subclass, so without the explicit check True/False would
    # pass the range test and silently mean 1.0/0.0.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and 0.0 <= value <= upper
    except (OverflowError, TypeError):
        return False


@dataclass
class Options:
    table_strategy: str = "auto"  # auto | lines | text | none
    footnote_zone: float = 0.5  # small text below this fraction of page height may be footnotes
    strip_margins: bool = True  # drop running headers/footers repeated across pages
    margin: float = 0.07  # top/bottom band (fraction of page height) checked for headers/footers
    page_markers: bool = False  # emit <!-- page N --> comments between pages
    strip_contents: bool = True  # drop table-of-contents and index blocks
    strip_front_matter: bool = True  # drop cover/credits/legal front-matter pages
    sectioned_tables: bool = True  # read section-headed reference tables across columns and pages
    matrix_tables: bool = True  # read stat-style matrix tables (independent of sectioned_tables)
    strip_tables: bool = True  # read roll tables whose entries snake across page strips
    # Consult the rules and bars a page draws when it draws them: a line above
    # the box the printer started below it is a title, not a header row.
    table_frames: bool = False
    # Rebuild a table that the page's inner margin cut in two. Reads the far edge of
    # a block as the seam, joins the halves into one grid, and lets a cell that spans
    # the seam stand for the whole grid width. Off by default: it recovers wide
    # two-column tables such as the class tables in the *Player's Handbook*, and the
    # merge is not yet sound where the two halves do not share their row geometry.
    table_seam: bool = False
    workers: Optional[int] = None  # extraction processes; None = auto, 1 = serial

    def __post_init__(self) -> None:
        if self.table_strategy not in _TABLE_STRATEGIES:
            choices = ", ".join(sorted(_TABLE_STRATEGIES))
            raise ValueError(f"table_strategy must be one of: {choices}")
        if not _is_fraction(self.footnote_zone, 1.0):
            raise ValueError("footnote_zone must be a number between 0 and 1")
        if not _is_fraction(self.margin, 0.5):
            raise ValueError("margin must be a number between 0 and 0.5")
        if self.workers is not None and (
            isinstance(self.workers, bool) or not isinstance(self.workers, int) or self.workers < 1
        ):
            raise ValueError("workers must be a positive integer or None")


@dataclass
class _Page:
    number: int
    height: float
    words: list[Word]
    # Baselines (0.5pt grid) of words the matrix/strip readers took: their
    # rows never become lines, so readers downstream of layout cannot see
    # what a straddling table's other half sits beside.
    consumed_rows: frozenset = frozenset()
    # The page's drawn regions, reduced to numbers for the same reason.
    frames: Optional[Frames] = None
    # Deliberately no pdfplumber page object: retaining one per page would
    # keep the whole book's resolved objects alive (see _extract_serial).


@dataclass
class _Footnote:
    raw: str
    page: int
    parts: list[str]
    top: float
    bottom: float
    label: str = ""
    printed: str = ""  # marker as printed, before normalizing ("01", "1", "*")
    fixed: bool = False  # label belongs to a scoped reader (sectioned tables), not a page note
    scope: Optional[tuple] = None  # source this note belongs to: column group, table, or run


@dataclass
class _Block:
    kind: str  # para | item | heading | table | markdown
    top: float
    bottom: float
    order: tuple = (0, 0, 0.0)  # (band, column, top): reading-order sort key
    lines: list[Line] = field(default_factory=list)
    level: int = 0
    table: Optional[TableBlock] = None
    text: str = ""  # pre-rendered Markdown (kind == "markdown")
    caption: str = ""  # lines to print directly above a table
    footnote_scope: Optional[tuple] = None  # source whose notes this block's markers cite first


@dataclass
class _Prep:
    page: _Page
    ruled: list
    gutter: Optional[tuple]
    lines: list[Line]
    order: ReadingOrder
    body: float  # body size of this page


@dataclass
class _Layout:
    number: int
    blocks: list[_Block]
    footnotes: list[_Footnote]


def _is_white(color) -> bool:
    """True for white fill in gray, RGB or CMYK colour spaces."""
    if not color:
        return False
    vals = [float(v) for v in (color if isinstance(color, (list, tuple)) else [color])]
    if len(vals) == 1:
        return vals[0] >= 0.95
    if len(vals) == 3:
        return all(v >= 0.95 for v in vals)
    if len(vals) == 4:
        return all(v <= 0.05 for v in vals)
    return False


@contextmanager
def _open_pdf(path: Union[str, Path]):
    """Open a PDF, presenting parser failures as ``ValueError``.

    pdfplumber otherwise leaks pdfminer's exception type to callers, forcing
    every consumer to depend on an implementation detail of the PDF parser.
    Errors raised while lazily reading pages inside the ``with`` block are
    normalised in the same way. File-system errors (``OSError``) pass through.
    """
    try:
        with pdfplumber.open(str(path)) as pdf:
            yield pdf
    except PdfminerException as exc:
        raise ValueError(f"{path}: could not read PDF ({exc})") from exc


def _page_words(page, opts: Options):
    """Extract one page's words. Returns (height, words, filtered page)."""
    # Rotated text is margin decoration (e.g. vertical sidebar titles), not content.
    page = page.filter(lambda obj: obj.get("object_type") != "char" or obj.get("upright", True))
    raw = page.extract_words(
        extra_attrs=["size", "fontname", "non_stroking_color"], x_tolerance=1.5
    )
    height = float(page.height)
    if opts.strip_margins:
        # White text in the page margin is knocked out of a dark header band.
        # It is not readable on paper, so it is running-header decoration -
        # except a contents/index heading: books print that on the dark band
        # too (the Update Booklet's "Table of Contents"), and deleting it
        # hides the anchor the contents-strip needs, leaving the entries to
        # be read as a bogus digit table. A knockout line that opens with
        # such a heading is kept.
        edge = opts.margin * height
        band: dict[int, list] = {}
        for w in raw:
            if _is_white(w.get("non_stroking_color")) and (
                w["top"] < edge or w["bottom"] > page.height - edge
            ):
                band.setdefault(round(w["top"] / 3.0), []).append(w)
        keep: set[int] = set()
        for group in band.values():
            first = " ".join(
                str(w["text"]).lower()
                for w in sorted(group, key=lambda w: w["x0"])[:3]
            )
            if first in ("table of contents", "contents", "index"):
                keep.update(id(w) for w in group)
        raw = [
            w for w in raw
            if id(w) in keep
            or not (
                _is_white(w.get("non_stroking_color"))
                and (w["top"] < edge or w["bottom"] > page.height - edge)
            )
        ]
    words = []
    for w in raw:
        text = w["text"]
        # Ornament runs keep their text and ride along as hidden words: every
        # structural heuristic (gutter search, table columns, row continuation)
        # was tuned with them present, and dropping them upfront measurably
        # regroups pages. They are skipped only when text is rendered.
        hidden = is_ornament(text)
        words.append(
            Word(
                text=text if hidden else clean_extracted_text(text),
                x0=float(w["x0"]),
                x1=float(w["x1"]),
                top=float(w["top"]),
                bottom=float(w["bottom"]),
                size=float(w.get("size") or 0.0),
                bold=_is_bold(str(w.get("fontname", ""))),
                hidden=hidden,
            )
        )
    return height, words, page


MIN_PARALLEL_PAGES = 8  # pool startup is only worth it for longer documents

_WORKER_STATE: dict = {}


def _init_extract_worker(path, strip_margins, margin, use_lines, use_frames):
    _WORKER_STATE["pdf"] = pdfplumber.open(path)
    _WORKER_STATE["path"] = path
    _WORKER_STATE["opts"] = Options(strip_margins=strip_margins, margin=margin)
    _WORKER_STATE["use_lines"] = use_lines
    _WORKER_STATE["use_frames"] = use_frames


def _extract_page_task(number: int):
    """Worker task: extract one page and detect its ruled tables.

    Ruled-table detection is safe to do here, before the document's body
    size is known, because the grid builder never actually uses that size.
    Results come back in page order (``imap``), so output is deterministic.
    """
    pdf = _WORKER_STATE["pdf"]
    try:
        height, words, filtered = _page_words(pdf.pages[number - 1], _WORKER_STATE["opts"])
        ruled = find_ruled_tables(filtered, words, 0.0) if _WORKER_STATE["use_lines"] else []
        frames = Frames.from_page(filtered) if _WORKER_STATE["use_frames"] else None
    except PdfminerException as exc:
        raise ValueError(f"{_WORKER_STATE['path']}: could not read PDF ({exc})") from exc
    return number, height, words, ruled, frames


def _worker_count(opts: Options, npages: int) -> int:
    """How many extraction processes to use (1 = serial, in-process)."""
    if npages < 1 or multiprocessing.current_process().daemon:
        return 1  # daemonic processes cannot spawn a pool; stay serial
    if opts.workers is not None:
        return min(opts.workers, npages)
    if npages < MIN_PARALLEL_PAGES:
        return 1
    return min(os.cpu_count() or 1, npages)


def _extract_parallel(path, npages: int, opts: Options, processes: int) -> list:
    use_lines = opts.table_strategy in ("auto", "lines")
    ctx = multiprocessing.get_context()
    initargs = (str(path), opts.strip_margins, opts.margin, use_lines, opts.table_frames)
    with ctx.Pool(
        processes=processes,
        initializer=_init_extract_worker,
        initargs=initargs,
        # A worker's pdfplumber instance accumulates megabytes of resolved
        # page objects per page, so recycle workers regularly to bound the
        # memory of long, dense books (see _extract_serial).
        maxtasksperchild=_WORKER_MAX_TASKS,
    ) as pool:
        pending = [pool.apply_async(_extract_page_task, (n,)) for n in range(1, npages + 1)]
        try:
            return [res.get(timeout=_STALL_SECONDS) for res in pending]
        except multiprocessing.TimeoutError:
            # A task that never returns means its worker died (hard crash,
            # OOM kill); collecting results would otherwise wait forever.
            pool.terminate()
            raise ValueError(
                f"{path}: page extraction stalled; a worker process appears "
                "to have died (possibly out of memory). Try workers=1 or "
                "free more memory."
            ) from None


_WORKER_MAX_TASKS = 25  # pages one worker interprets before it is recycled
_STALL_SECONDS = 120  # no single page result may take longer than this
_EXTRACT_BATCH = 25  # pages one pdfplumber instance interprets before reopening


def _extract_serial(path, npages: int, opts: Options):
    """Serial extraction: (pages, ruled tables by page), obj-free.

    pdfplumber retains every interpreted page's resolved objects in the
    open instance (roughly 12 MB per page on dense books), so the document
    is reopened every _EXTRACT_BATCH pages and no page object outlives its
    batch; keeping all of them would need gigabytes on book-length input.
    Ruled tables are detected here, as in the worker processes, so the
    prepared pages never need the pdfplumber page again.
    """
    use_lines = opts.table_strategy in ("auto", "lines")
    pages: list[_Page] = []
    ruled_by_page: dict[int, list] = {}
    for start in range(1, npages + 1, _EXTRACT_BATCH):
        with _open_pdf(path) as pdf:
            for i in range(start, min(start + _EXTRACT_BATCH, npages + 1)):
                height, words, filtered = _page_words(pdf.pages[i - 1], opts)
                frames = Frames.from_page(filtered) if opts.table_frames else None
                pages.append(_Page(number=i, height=height, words=words, frames=frames))
                ruled_by_page[i] = find_ruled_tables(filtered, words, 0.0) if use_lines else []
    return pages, ruled_by_page


def convert_pdf(path: Union[str, Path], options: Optional[Options] = None) -> str:
    """Convert a PDF file to a Markdown string.

    Page extraction may run in parallel in worker processes (see
    ``Options.workers``); the Markdown produced is identical either way.

    Raises:
        OSError: the file cannot be opened or read (missing file, permissions).
        ValueError: the PDF cannot be parsed (corrupt or encrypted input), or
            it contains no extractable text — for example a scanned document,
            which needs OCR before conversion.
    """
    opts = options or Options()
    # Page extraction (pdfminer's page interpretation) is most of the
    # conversion cost and is independent per page, so it can run in
    # parallel worker processes; everything after it stays in-process.
    # Either way the extracted pages carry no pdfplumber objects (see
    # _extract_serial), so conversion memory stays bounded on long books.
    with _open_pdf(path) as pdf:
        npages = len(pdf.pages)
    processes = _worker_count(opts, npages)
    pages: list[_Page] = []
    ruled_by_page: dict[int, list] = {}
    if processes > 1:
        extracted = _extract_parallel(path, npages, opts, processes)
        pages = [_Page(number=n, height=h, words=w, frames=f) for n, h, w, _r, f in extracted]
        ruled_by_page = {n: r for n, _h, _w, r, _f in extracted}
    else:
        pages, ruled_by_page = _extract_serial(path, npages, opts)

    # The emptiness check runs on the extracted words, before the table
    # readers consume any: a page (or whole document) whose text is entirely
    # inside a detected table has no words left afterwards, but it converted.
    if not any(p.words for p in pages):
        raise ValueError(
            f"{path}: no extractable text found. The PDF may be scanned "
            "images; OCR is not supported."
        )

    # One line grouping per page serves both the body-size estimate and
    # the running-text strip (each used to group the whole document).
    full_lines = [group_lines(p.words) for p in pages]
    body = _body_size(pages, full_lines)
    if opts.strip_margins:
        strip_running_text(pages, opts.margin, full_lines)

    # Stat-style matrix tables are read from raw words, before the column layout.
    mres = _matrix(pages, body, opts)
    sres = _strips(pages, body, opts)
    preps: list[_Prep] = []
    contents_open = False
    for p in pages:
        boxes = [(b[0], b[1], b[2]) for b, _ in mres.get(p.number, [])]
        boxes += [(b[0], b[1], b[2]) for b, _ in sres.get(p.number, [])]
        prep, contents_open = _prepare(
            p, body, opts, boxes, ruled_by_page.get(p.number), contents_open,
        )
        preps.append(prep)
    extra = _sectioned(preps, opts)
    layouts = [
        _layout_page(pr, opts, extra, mres.get(pr.page.number, []), sres.get(pr.page.number, []))
        for pr in preps
    ]

    return _assemble(layouts, opts)


def _is_bold(fontname: str) -> bool:
    name = fontname.lower()
    return "bold" in name or "black" in name or "heavy" in name or "semibold" in name


def _body_size(pages: list[_Page], full_lines: Optional[list] = None) -> float:
    """Most common size of running text, weighted by characters.

    Only lines of six or more words count, so tables, captions and footnotes
    (often set smaller) do not pull the estimate down.
    """
    counter: Counter = Counter()
    for i, p in enumerate(pages):
        for ln in full_lines[i] if full_lines is not None else group_lines(p.words):
            if len(ln.words) >= 6:
                counter[round(ln.size, 1)] += sum(len(w.text) for w in ln.words)
    if not counter:
        # No line carries six words (covers, title pages): fall back to the
        # most common size over every word. The counts must accumulate per
        # size; building the Counter from a dict would keep one word's char
        # count per size and let a single long word outvote the body text.
        for p in pages:
            for w in p.words:
                counter[round(w.size, 1)] += len(w.text)
    return counter.most_common(1)[0][0] if counter else 10.0


def _local_body(lines: list[Line], default: float) -> float:
    counter: Counter = Counter()
    for ln in lines:
        if len(ln.words) >= 6:
            counter[round(ln.size, 1)] += sum(len(w.text) for w in ln.words)
    if sum(counter.values()) < 200:  # too little running text on this page
        return default
    return counter.most_common(1)[0][0]


def _prepare(
    p: _Page, body: float, opts: Options, boxes=(), ruled=None, contents_open: bool = False
):
    """Prepare one page. Returns ``(_Prep, contents_still_open)`` — the second
    value tells the next page that a contents/index block runs onto it."""
    # Ruled tables are detected during extraction (in this process or the
    # workers), so preparation never needs the pdfplumber page again.
    ruled = ruled or []
    ruled_boxes = [t.bbox for t in ruled]
    # The gutter is measured on exactly the words the pre-folio rules fed it:
    # a decorative folio is one more text row, and dropping it first can
    # change the row count the gutter search tolerates, which flips the
    # elected gutter and regroups the whole page (the BoED contents pages
    # detach that way). The folio words are still removed before lines are
    # formed, so they can never join a prose line.
    base_numbers, numbers = _margin_number_sets(p.words, p.height)
    gutter = detect_gutter(
        [w for w in p.words if not any(_in_box(w, b) for b in ruled_boxes)
         and id(w) not in base_numbers]
    )
    body_words = [
        w for w in p.words
        if not any(_in_box(w, b) for b in ruled_boxes) and id(w) not in numbers
    ]
    lines = group_columns(body_words, gutter)
    flag_superscripts(lines)
    # Body size is estimated per page: the booklet mixes 9pt prose with 8pt
    # tables. Estimated before the band re-group (which needs it to judge
    # fused lines) and again after, on the final line set.
    local = _local_body(lines, body)
    lines = regroup_full_bands(lines, body_words, gutter, local)
    local = _local_body(lines, body)
    order = ReadingOrder(lines, gutter, boxes)
    lines.sort(key=lambda ln: order.key_line(ln))
    still_open = False
    if opts.strip_front_matter and is_front_matter(lines, p.number, local):
        return (
            _Prep(page=p, ruled=ruled, gutter=gutter, lines=[], order=order, body=local),
            False,
        )
    if opts.strip_contents:
        lines, still_open = strip_contents(
            lines, order.line_col, local, continuing=contents_open, page_number=p.number
        )
        if not still_open:
            lines = strip_front_toc_tail(lines, p.number, local)
    return (
        _Prep(page=p, ruled=ruled, gutter=gutter, lines=lines, order=order, body=local),
        still_open,
    )


def _matrix(pages: list[_Page], body: float, opts: Options) -> dict[int, list]:
    """Find stat-style matrix tables; their words are removed from the pages."""
    if not opts.matrix_tables or opts.table_strategy == "none":
        return {}
    res = read_matrix(
        [MPage(number=p.number, words=p.words, body=body, height=p.height) for p in pages]
    )
    for p in pages:
        gone = res.consumed.get(p.number)
        if gone:
            p.consumed_rows |= frozenset(round(w.top * 2.0) for w in p.words if id(w) in gone)
            p.words = [w for w in p.words if id(w) not in gone]
    return res.blocks


def _strips(pages: list[_Page], body: float, opts: Options) -> dict[int, list]:
    """Find snaking strip tables; their words are removed from the pages."""
    if not opts.strip_tables or opts.table_strategy == "none":
        return {}
    res = read_strips(
        [MPage(number=p.number, words=p.words, body=body, height=p.height) for p in pages]
    )
    for p in pages:
        gone = res.consumed.get(p.number)
        if gone:
            p.consumed_rows |= frozenset(round(w.top * 2.0) for w in p.words if id(w) in gone)
            p.words = [w for w in p.words if id(w) not in gone]
    return res.blocks


def _sectioned(preps: list[_Prep], opts: Options):
    """Read section-headed tables over the whole document, so runs can cross pages."""
    if not opts.sectioned_tables or opts.table_strategy == "none":
        return None
    pages = [
        PageInfo(number=pr.page.number, lines=pr.lines, side_of=pr.order.line_col,
                 key_of=pr.order.key_line, body=pr.body, height=pr.page.height)
        for pr in preps
    ]
    return read_tables(pages)


def _layout_page(pr: _Prep, opts: Options, extra, matrix_blocks=(), strip_blocks=()) -> _Layout:
    p, ruled, order, body = pr.page, pr.ruled, pr.order, pr.body
    use_text = opts.table_strategy in ("auto", "text")
    taken = extra.consumed.get(p.number, set()) if extra else set()
    lines = [ln for ln in pr.lines if id(ln) not in taken]

    # Numbered roll and lore tables (a digit index column beside wrapped
    # prose cells) are claimed first: their rows must never be read as
    # footnote definitions, and their recurring digit|prose gap must never
    # be read as a sidebar margin.
    indexed_ids: set = set()
    indexed_blocks: list[_Block] = []
    if use_text:
        groups: dict[tuple, list[Line]] = {}
        for ln in lines:
            groups.setdefault(order.group_line(ln), []).append(ln)
        # Numbered note chains below or beside tables already read on the
        # page (ruled, matrix, strip, aligned) have the same digit-led shape
        # as an indexed table. Collect those tables' bboxes and the labels
        # their superscripts reference, so find_indexed_tables can refuse
        # them.
        near: list[tuple] = [tb.bbox for tb in ruled]
        near += [(b[0], b[2], b[1], b[3]) for b, _ in matrix_blocks]
        near += [(b[0], b[2], b[1], b[3]) for b, _ in strip_blocks]
        # Lines the virtual gutter will cut are two streams fused end to end:
        # claimed whole, they would form tables mixing both streams' cells
        # (a sidebar's prose beside a table's column). Refuse them here and
        # in the aligned search below; the side-pure fragments get their own
        # indexed pass after the split. The probe runs on shallow copies so
        # the real lines keep their sides until the actual split.
        fused: set[int] = set()
        for grp in groups.values():
            copies = [Line(ln.words) for ln in grp]
            if _split_sidebar_group(copies, order) is not copies:
                continue  # a physical gap already splits it; claims stay as validated
            if _virtual_corridor(copies) is None:
                continue
            for ln2 in grp:
                ln2.virtual = True
            fused.update(id(ln) for ln in grp)
        note_refs: set = set()
        for grp in groups.values():
            for a in find_aligned_tables(
                [ln for ln in grp if id(ln) not in fused],
                body,
                p.frames,
                pr.gutter if opts.table_seam else None,
            ):
                near.append(a.table.bbox)
                for cell in a.table.origins():
                    for ln in cell.lines:
                        for w in ln.words:
                            if w.sup:
                                for part in re.split(r"[,;/]", w.text):
                                    note_refs.add(normalize_label(part))
        for g, grp in groups.items():
            for res in find_indexed_tables(
                [ln for ln in grp if id(ln) not in fused], body, near, note_refs
            ):
                tb = res.table
                key = (order.band(tb.bbox[1]), g[1], tb.bbox[1])
                indexed_blocks.append(
                    _Block(kind="table", top=tb.bbox[1], bottom=tb.bbox[3], table=tb, order=key)
                )
                indexed_ids |= res.line_ids

    # Footnotes are split off first so that their lines are never read as table rows.
    zone = p.height * opts.footnote_zone
    footnotes: list[_Footnote] = []
    text_lines: list[Line] = []
    current: Optional[_Footnote] = None
    current_group: Optional[tuple] = None
    # Typical left edge of each column (mode of line starts over the whole
    # page, so a lone line cannot trivially match its own position): a real
    # footnote definition begins there, while a table cell that happens to
    # start with a digit sits midway across its column.
    starts: dict = {}
    for ln in lines:
        if ln.words:
            col = order.group_line(ln)[1]
            starts.setdefault(col, Counter())[round(ln.words[0].x0 / 2.0) * 2] += 1
    left_edge = {c: counts.most_common(1)[0][0] for c, counts in starts.items()}
    # Baseline map for _is_aligned_run: every baseline and the column groups
    # that have a line on it.
    top_groups: dict = {}
    for ln in lines:
        top_groups.setdefault(round(ln.top * 2.0), set()).add(order.group_line(ln))
    # Every line with its position, so lines released from a bogus note run
    # (see _release_run) can flow back into the text in place.
    kept: dict[int, Line] = {}
    note_runs: list[list[tuple[_Footnote, int]]] = []  # consecutive defs, with line index
    last_was_def = False
    # Rows of a table that straddles the gutter are split into per-column
    # lines, and the value column's line can then open with a digit (a CR or
    # level column value left of the split: "1 Acid resistance 5, air
    # mastery, …"). That line is prose-shaped and at the column edge, but it
    # shares its baseline with a multi-segment line in the sibling column —
    # the rest of the table row. A real note never does, so such lines never
    # open a definition.
    rowish: list[bool] = [
        len(_segments(ln, GUTTER_FACTOR * body)) >= 2 for ln in lines
    ]
    for k, ln in enumerate(lines):
        kept[k] = ln
        if id(ln) in indexed_ids:
            continue
        group = order.group_line(ln)
        text = render_line(ln)
        # 0.92 would miss notes set only slightly smaller than the body (the
        # Book of Exalted Deeds prints 8.8pt notes on 9.5pt body); the other
        # guards (zone, prose, margin, marker) still screen the line.
        small = ln.size < body * 0.95
        if small and ln.top >= zone:
            # A footnote is prose: one unbroken run of words. A line split
            # into several segments by wide gaps is a table row, however it
            # starts — class tables set in small type at the foot of a page
            # ("0 — — — — — Inspire competence") are not footnotes, and
            # eating them here would move whole tables to the end of the
            # document as bogus footnote definitions.
            prose_line = len(_segments(ln, GUTTER_FACTOR * body)) == 1
            m0 = DEF_RE.match(text)
            # The baseline guard screens numeric candidates only: a "*"/"†"
            # note is never a row tail (rows begin with values). And the
            # sibling must be table-like — small type and split into cell
            # segments; multi-column pages (the Dungeon Master's Guide's
            # magic-item tables) set real notes beside other tables' rows.
            label0 = normalize_label(m0.group(1) or m0.group(2)) if m0 else ""
            shares_row = (
                label0.isdigit()
                and any(
                    rowish[j]
                    and j != k
                    and lines[j].size < body * 0.95
                    and abs(lines[j].top - ln.top) < 2.5
                    for j in range(len(lines))
                )
            )
            at_margin = bool(ln.words) and ln.words[0].x0 - left_edge.get(group[1], 0.0) <= ln.size
            m = DEF_RE.match(text)
            if (
                m
                and prose_line
                and not shares_row
                and at_margin
                and not OR_COMPARATIVE_RE.match(m.group(3))
                # A note opens with a sentence; a body whose first word is
                # lowercase is a mid-sentence fragment of prose beside a
                # sidebar ("1 minute (sixty checks per hour!) to 10
                # minutes…" beside the Rules Compendium's design box).
                and not m.group(3)[:1].islower()
            ):
                current = _Footnote(
                    raw=normalize_label(m.group(1) or m.group(2)),
                    page=p.number,
                    parts=[m.group(3)],
                    top=ln.top,
                    bottom=ln.bottom,
                    scope=("group", p.number, group[0], group[1]),
                    printed=(m.group(1) or m.group(2)),
                )
                current_group = group
                footnotes.append(current)
                # Runs are column-local: roll rows in separate columns form
                # separate runs, and a def only continues a run when it sits
                # directly below the previous entry (a real note a few lines
                # below a hook table starts its own run). Lines from other
                # columns interleaved between two rows (two-column lore
                # pages) neither join nor break the run. Entries are
                # (def, line indices, group).
                prev = note_runs[-1][-1][0] if last_was_def and note_runs else None
                adjacent = (
                    prev is not None
                    and note_runs[-1][0][2] == group
                    and ln.top - prev.bottom < 1.5 * ln.size
                )
                if adjacent:
                    note_runs[-1].append((current, [k], group))
                else:
                    note_runs.append([(current, [k], group)])
                last_was_def = True
                continue
            if (
                current is not None and prose_line and group == current_group
                and ln.top - current.bottom < 1.5 * ln.size
            ):
                current.parts.append(text)
                current.bottom = ln.bottom
                if note_runs:
                    fn, ks, _g = note_runs[-1][-1]
                    note_runs[-1][-1] = (fn, [*ks, k], group)
                last_was_def = True
                continue
        current = None
        # A non-def line in another column (left-column prose interleaved
        # with a right-column lore table on the same baselines) does not
        # break a run; a line in the run's own column does.
        if current is None or group == current_group:
            last_was_def = False

    # A run of consecutive small digit-led lines can be a printed roll or
    # lore table, not notes: d20 hook tables zero-pad their entries
    # ("01 Talk your way out of a bargain with a kolyarut.") and lore tables
    # step their DCs by more than one ("32 …", "37 …", "42 …"). Real note
    # runs count 1, 2, 3 … — release runs shaped like tables back to the
    # text, in place. A run of label-led lines is a small-print stat block
    # caught by the zone; it is released the same way.
    # Indices consumed by definitions that stay notes; every other line,
    # including lines released from table-shaped runs, flows into the text.
    consumed: set[int] = set()
    for run in note_runs:
        table_shaped = (
            _is_table_shaped_run(run)
            or _is_statblock_run(run)
            or _is_aligned_run(run, top_groups)
        )
        for fn, ks, _group in run:
            if table_shaped:
                footnotes.remove(fn)
            else:
                consumed.update(ks)
    # ``consumed`` holds footnote keys, while ``indexed_ids`` holds line
    # identities: the rebuild must exclude both.
    text_lines = [
        kept[k]
        for k in sorted(kept)
        if k not in consumed and id(kept[k]) not in indexed_ids
    ]

    # Borderless tables are searched within one band and column at a time, so
    # that text from neighbouring columns is never joined into a row.
    aligned: list[tuple[tuple, AlignedResult]] = []
    if use_text:
        groups: list[list[Line]] = []
        for ln in text_lines:
            g = order.group_line(ln)
            if groups and order.group_line(groups[-1][0]) == g:
                groups[-1].append(ln)
            else:
                groups.append([ln])
        for grp in groups:
            g = order.group_line(grp[0])
            # Fused two-stream lines cannot form a real table: their cells
            # mix both streams (see the virtual-gutter probe above).
            for res in find_aligned_tables(
                [ln for ln in grp if id(ln) not in fused],
                body,
                p.frames,
                pr.gutter if opts.table_seam else None,
            ):
                aligned.append((g, res))
    # A table wider than one column is found as two fragments, one per column;
    # reunite them before their notes and blocks are read, so the page carries
    # one table where the book printed one.
    aligned, stray_bands = stitch_straddle_halves(aligned, pr.gutter, text_lines, body)
    if strays := [ln for ln in text_lines if id(ln) in stray_bands]:
        # The bands were stranded in the half's column; read them with the table.
        for ln in strays:
            ln.side = LEFT
        text_lines.sort(key=lambda ln: order.key_line(ln))
    consumed: set = set()
    for _, a in aligned:
        consumed |= a.line_ids
    # Labels any aligned fragment on the page references by superscript.
    # A table's notes can sit beside the *other* half of a table straddling
    # the gutter, and the marker can live in a fragment other than the one
    # the note is filed under, so the reference check is page-wide.
    page_refs: set = set()
    for _, a in aligned:
        for cell in a.table.origins():
            for ln in cell.lines:
                for w in ln.words:
                    if w.sup:
                        for part in re.split(r"[,;/]", w.text):
                            page_refs.add(normalize_label(part))
    # Numbered notes set directly below a table are its footnotes, wherever they sit on the page.
    for g, a in aligned:
        notes, ids = _table_notes(
            text_lines, consumed, a, g, body, order, p.number, ruled,
            extra_rows=p.consumed_rows, page_refs=page_refs,
        )
        footnotes.extend(notes)
        consumed |= ids
    body_lines = [ln for ln in text_lines if id(ln) not in consumed]
    body_lines = _split_sidebars(body_lines, order)

    # A stream cut off by the sidebar splitter can hold a real numbered table
    # of its own: the prose it sat beside defeated the column split, so the
    # readers above saw its rows fused into prose lines. Give the stream its
    # own indexed pass.
    # After the split every stream sits in its own column group, so a table
    # whose rows were fused with prose (or with a neighbouring table copy)
    # can be read cleanly here; the pre-split pass refused those lines. Both
    # borderless readers get a turn: the indexed one for digit-indexed rows,
    # the aligned one for grids whose index column sits inside the grid.
    sidebar_tables: list[_Block] = []
    if use_text:
        sidebar_ids: set = set()
        sgroups: dict[tuple, list[Line]] = {}
        for ln in body_lines:
            if ln.virtual:
                sgroups.setdefault(order.group_line(ln), []).append(ln)
        for g, grp in sgroups.items():
            for res in find_indexed_tables(grp, body, near, note_refs):
                tb = res.table
                key = (order.band(tb.bbox[1]), g[1], tb.bbox[1])
                sidebar_tables.append(
                    _Block(kind="table", top=tb.bbox[1], bottom=tb.bbox[3], table=tb, order=key)
                )
                sidebar_ids |= res.line_ids
        if sidebar_ids:
            body_lines = [ln for ln in body_lines if id(ln) not in sidebar_ids]
        sgroups = {}
        for ln in body_lines:
            if ln.virtual:
                sgroups.setdefault(order.group_line(ln), []).append(ln)
        for g, grp in sgroups.items():
            for res in find_aligned_tables(grp, body, p.frames):
                tb = res.table
                key = (order.band(tb.bbox[1]), g[1], tb.bbox[1])
                sidebar_tables.append(
                    _Block(kind="table", top=tb.bbox[1], bottom=tb.bbox[3], table=tb, order=key,
                           footnote_scope=("table", id(tb)))
                )
                sidebar_ids |= res.line_ids
        if sidebar_ids:
            body_lines = [ln for ln in body_lines if id(ln) not in sidebar_ids]

    blocks = _paragraphs(body_lines, body, order)
    for tb in ruled:
        key = order.box_key(tb.bbox[0], tb.bbox[2], tb.bbox[1])
        blocks.append(_Block(kind="table", top=tb.bbox[1], bottom=tb.bbox[3], table=tb, order=key))
    for g, a in aligned:
        tb = a.table
        key = (order.band(tb.bbox[1]), g[1], tb.bbox[1])  # the column it was searched in
        blocks.append(_Block(kind="table", top=tb.bbox[1], bottom=tb.bbox[3], table=tb, order=key,
                             caption=a.caption, footnote_scope=("table", id(tb))))
    blocks.extend(indexed_blocks)
    blocks.extend(sidebar_tables)
    for bbox, text in matrix_blocks:
        key = order.box_key(bbox[0], bbox[1], bbox[2])
        blocks.append(_Block(kind="markdown", top=bbox[2], bottom=bbox[3], order=key, text=text))
    for bbox, text in strip_blocks:
        key = order.box_key(bbox[0], bbox[1], bbox[2])
        blocks.append(_Block(kind="markdown", top=bbox[2], bottom=bbox[3], order=key, text=text))
    if extra:
        for key, text, scope in extra.blocks.get(p.number, []):
            blocks.append(_Block(kind="markdown", top=key[2], bottom=key[2], order=key, text=text,
                                 footnote_scope=("sectioned", scope) if scope else None))
        for note in extra.notes.get(p.number, []):
            footnotes.append(_Footnote(raw=note.label, page=p.number, parts=[note.text],
                                       top=0.0, bottom=0.0, fixed=True,
                                       scope=("sectioned", note.scope) if note.scope else None))
    blocks.sort(key=lambda b: b.order)
    return _Layout(number=p.number, blocks=blocks, footnotes=footnotes)


SIDEBAR_GAP = 10.0  # horizontal gap (pt) that can separate two text streams on one line
SIDEBAR_MIN_LINES = 3  # lines sharing a split position before it counts as a stream boundary
SIDEBAR_SIDE = 2  # column value for lines split off into a floated sidebar
# A corridor split leans on a coincidence-free strip of whitespace, which
# short runs of lines can produce by accident; only a sustained fused
# stream justifies cutting without a visible gap.
VIRTUAL_MIN_LINES = 6


def _split_sidebars(lines: list[Line], order: ReadingOrder) -> list[Line]:
    """Split lines that carry two text streams (a floated sidebar beside prose).

    A sidebar box makes the prose wrap beside it, so the two streams share
    baselines and no column gutter exists. Their boundary is still visible as
    a wide horizontal gap recurring at the same x on several lines. Lines are
    split at that gap and the right-hand stream gets its own column value, so
    its sentences read together after the main text instead of interleaving
    with it line by line. Lines without such a persistent gap are untouched.

    The search runs within one column group at a time — on a two-column page
    the neighbouring column is a stream of its own, not a sidebar. Label
    lines take part like any other line: two stat blocks merged at shared
    baselines (Monster Manual variant tables) must still be cut apart, and
    the fragment-length guard below is what protects single stat blocks.
    """
    groups: dict[tuple, list[Line]] = {}
    for ln in lines:
        groups.setdefault(order.group_line(ln), []).append(ln)
    out: list[Line] = []
    for grp in groups.values():
        split = _split_sidebar_group(grp, order)
        if split is grp:
            split = _split_virtual_gutter(grp, order)
        out.extend(split)
    out.sort(key=lambda ln: order.key_line(ln))
    return out


def _cut_stream(
    lines: list[Line], order: ReadingOrder, cut_x: float
) -> list[Line]:
    """Cut every line at ``cut_x`` and send the right half to the sidebar stream.

    The cut goes before each line's first word at or right of the corridor:
    the streams' left edges can be ragged by a few points, but the corridor
    itself is word-free, so the first word beyond it starts the right stream.
    """
    out: list[Line] = []
    for ln in lines:
        if ln.words and ln.words[0].x0 >= cut_x - 2.0:
            ln.side = SIDEBAR_SIDE  # wholly inside the sidebar stream
            out.append(ln)
            continue
        k = next((k for k, w in enumerate(ln.words) if w.x0 >= cut_x - 3.0), None)
        if k is None or k == 0:
            out.append(ln)
            continue
        left = Line(ln.words[:k])
        left.side = ln.side
        left.virtual = ln.virtual
        right = Line(ln.words[k:])
        right.side = SIDEBAR_SIDE
        right.virtual = ln.virtual
        out.extend([left, right])
    out.sort(key=lambda ln: order.key_line(ln))
    return out


def _longest_run(ws: list[Word]) -> int:
    """Words in the longest stretch with no gutter-wide gap between them."""
    best = run = 1
    for a, b in zip(ws, ws[1:]):
        run = 1 if b.x0 - a.x1 >= SIDEBAR_GAP else run + 1
        best = max(best, run)
    return best


def _separates_text_columns(lines: list[Line], cut_x: float) -> bool:
    """True when most lines meeting at ``cut_x`` carry running text beside it.

    The same x can be a page's column boundary and a wide table's inner column
    edge at once - the Vassal of Bahamut page needs the cut for its prose and
    sidebar, and suffers from it for the class table. When lines on both sides
    of the corridor hold runs of running words, the cut is a real column split
    and stays; when nearly everything meeting there is a cell, it is not.
    """
    text = total = 0
    for ln in lines:
        ws = ln.words
        if len(ws) < 2:
            continue
        left = [w for w in ws if w.x1 <= cut_x]
        right = [w for w in ws if w.x0 >= cut_x]
        if not left or not right or right[0].x0 - left[-1].x1 < SIDEBAR_GAP:
            continue
        total += 1
        # Both sides must run: a class table's own "Special" column is a long
        # stretch of words too, but what lies beside it is single cells.
        if _longest_run(left) >= 4 and _longest_run(right) >= 4:
            text += 1
    return text >= 4 and text * 4 >= total


def _is_cell_fragment(ws: list[Word]) -> bool:
    """True when a word fragment reads as table cells, not running text.

    The fragment is cut into runs at gutter-wide gaps. Two or more runs of a
    word or two are cells - a table row; running text keeps its words a space
    apart, so its runs are long whatever the column's width. A lone word is a
    stranded column, which is what cutting a table's label column produces.
    """
    if len(ws) < 2:
        return True
    runs = short = 0
    run_len = 1
    for a, b in zip(ws, ws[1:]):
        if b.x0 - a.x1 >= SIDEBAR_GAP:
            runs += 1
            short += run_len <= 2
            run_len = 1
        else:
            run_len += 1
    runs += 1
    short += run_len <= 2
    return runs >= 2 and short * 2 >= runs


def _virtual_corridor(lines: list[Line]) -> Optional[float]:
    """Find the x of a virtual gutter cutting fused two-stream lines apart.

    A table set beside prose with no clean gutter shares every baseline with
    it, and the prose's ragged right edge can abut the table's first column,
    leaving no gap wide enough for the margin test. The two streams never
    overlap horizontally, though: a vertical corridor that every line's text
    stops short of still separates them. For each line the cut goes before
    its first word at or right of the corridor - the streams' left edges can
    be ragged by a few points, but the corridor itself is word-free. The
    guards: every cut must open a gutter-width gap (ordinary word spaces are
    a few points, so prose flowing across the corridor rejects it); enough
    lines must participate; the right fragments must be substantial (a table's
    inner column boundary cuts off only the last column); and a cut through a
    grid of cells is refused unless the same x really divides two columns of
    running text - see :func:`_separates_text_columns`.

    Pure: reads word positions only, so callers can probe a group without
    disturbing the real lines.
    """
    if not lines:
        return None
    starts: list[tuple[float, int]] = []
    for i, ln in enumerate(lines):
        for w in ln.words:
            starts.append((w.x0, i))
    starts.sort()
    clusters: list[list[tuple[float, int]]] = [[starts[0]]]
    for s in starts[1:]:
        if s[0] - clusters[-1][-1][0] <= 3.0:
            clusters[-1].append(s)
        else:
            clusters.append([s])
    best: Optional[tuple[list, float]] = None
    for cluster in clusters:
        idxs = {i for _, i in cluster}
        if len(idxs) < VIRTUAL_MIN_LINES:
            continue
        cut_x = sum(x for x, _ in cluster) / len(cluster)
        cuts: list[tuple[int, int]] = []
        flowing = False  # a line's prose flows across the corridor
        for i in sorted(idxs):
            k = next(
                (k for k, w in enumerate(lines[i].words) if w.x0 >= cut_x - 3.0),
                None,
            )
            if not k:
                continue  # wholly right of the corridor, or nothing on the right
            # The cut must open a gutter-width gap: if the words on both
            # sides sit a word-space apart, this line is ordinary prose
            # flowing across the corridor, not two streams fused end to end.
            if lines[i].words[k].x0 - lines[i].words[k - 1].x1 < SIDEBAR_GAP:
                flowing = True
                break
            cuts.append((i, k))
        if flowing or len(cuts) < VIRTUAL_MIN_LINES:
            continue
        frag = [len(lines[i].words) - k for i, k in cuts]
        if sum(frag) / len(frag) < 3.0:
            continue
        # A corridor between two text columns and a corridor down the middle of
        # a wide table look alike: either way the fragments carry gutter-wide
        # inner gaps. What separates them is how much text sits between those
        # gaps. A column of prose is a run of a dozen words; a table row is a
        # run of one or two cells. Only when both sides of the cut are cells is
        # the corridor a table's inner column boundary: cutting there makes a
        # second table of the tail columns ("The Crusader" losing its
        # Maneuvers/Stances columns). A stranded column alone (a fragment
        # narrower than a few words) is the same mistake - the label column cut
        # off its rows. The rejection stands aside when the same x is also a
        # genuine column boundary - the Vassal of Bahamut page splits its prose
        # from its sidebar there, and losing that split garbles the whole page.
        left_cells = right_cells = thin = 0
        for i, k in cuts:
            ws = lines[i].words[:k]
            if ws[-1].x1 - ws[0].x0 < 5.0 * lines[i].size:
                thin += 1
            if _is_cell_fragment(ws):
                left_cells += 1
            if _is_cell_fragment(lines[i].words[k:]):
                right_cells += 1
        cells_left = left_cells * 2 >= len(cuts) or thin * 2 >= len(cuts)
        if (
            cells_left
            and right_cells * 2 >= len(cuts)
            and not _separates_text_columns(lines, cut_x)
        ):
            continue
        if best is None or len(cuts) > len(best[0]):
            best = (cuts, cut_x)
    if best is None:
        return None
    return best[1]


def _split_virtual_gutter(lines: list[Line], order: ReadingOrder) -> list[Line]:
    """Cut ``lines`` at the virtual gutter found by :func:`_virtual_corridor`."""
    cut_x = _virtual_corridor(lines)
    if cut_x is None:
        return lines
    return _cut_stream(lines, order, cut_x)


def _split_sidebar_group(lines: list[Line], order: ReadingOrder) -> list[Line]:
    # Cluster gaps by the left edge of the word after the gap: that is the
    # sidebar's fixed margin, whereas the gap centre moves with the prose.
    gaps: list[tuple[float, int]] = []  # (left edge after the gap, line index)
    for i, ln in enumerate(lines):
        for a, b in zip(ln.words, ln.words[1:]):
            if b.x0 - a.x1 >= SIDEBAR_GAP:
                gaps.append((b.x0, i))
    if not gaps:
        return lines
    gaps.sort()
    clusters: list[list[tuple[float, int]]] = [[gaps[0]]]
    for g in gaps[1:]:
        if g[0] - clusters[-1][-1][0] <= 6.0:
            clusters[-1].append(g)
        else:
            clusters.append([g])
    best = max(clusters, key=lambda c: len({i for _, i in c}))
    if len({i for _, i in best}) < SIDEBAR_MIN_LINES:
        return lines
    # A recurring gap whose left-hand word carries a number on several lines
    # is a table's index column ("18  This strange, rocky creature is…",
    # "01-06  D245  Staff of the woodlands"), not a sidebar margin: cutting
    # there would scatter the indexes into the text and haul the value cells
    # off into a phantom sidebar.
    digit_left = 0
    for cut_x, i in best:
        ln = lines[i]
        for a, b in zip(ln.words, ln.words[1:]):
            if b.x0 - a.x1 >= SIDEBAR_GAP and abs(b.x0 - cut_x) <= 6.0:
                if any(ch.isdigit() for ch in a.text):
                    digit_left += 1
                break
    if digit_left >= SIDEBAR_MIN_LINES:
        return lines
    split_x = sum(c for c, _ in best) / len(best)
    # The text beyond the gap must be a real second stream, not the final
    # word or two of justified lines: in narrow justified columns the spaces
    # before right-aligned last words recur at similar x positions, and
    # splitting there would chop the last word off line after line. Sidebar
    # fragments carry several words each; justified tails average about one.
    frag_words = []
    for ln in lines:
        for k, (a, b) in enumerate(zip(ln.words, ln.words[1:])):
            if b.x0 - a.x1 >= SIDEBAR_GAP and abs(b.x0 - split_x) <= 6.0:
                frag_words.append(len(ln.words) - k - 1)
                break
    if not frag_words or sum(frag_words) / len(frag_words) < 3.0:
        return lines

    out: list[Line] = []
    for ln in lines:
        if ln.words and ln.words[0].x0 >= split_x - 2.0:
            ln.side = SIDEBAR_SIDE  # wholly inside the sidebar stream
            out.append(ln)
            continue
        cut = None
        for k, (a, b) in enumerate(zip(ln.words, ln.words[1:])):
            if b.x0 - a.x1 >= SIDEBAR_GAP and abs(b.x0 - split_x) <= 6.0:
                cut = k
                break
        if cut is None:
            out.append(ln)
            continue
        left = Line(ln.words[: cut + 1])
        left.side = ln.side
        right = Line(ln.words[cut + 1 :])
        right.side = SIDEBAR_SIDE
        out.extend([left, right])
    out.sort(key=lambda ln: order.key_line(ln))
    return out


def _ruled_row_tops(ruled) -> set:
    """Top edge of every cell of every ruled table on a page, on the 0.5pt grid."""
    tops: set = set()
    for tb in ruled or ():
        try:
            origins = tb.origins()
        except AttributeError:
            continue
        for cell in origins:
            tops.add(round(cell.bbox[1] * 2.0))
    return tops


def _table_notes(
    text_lines, consumed, a, g, body, order, page: int, ruled=(), extra_rows=frozenset(),
    page_refs=frozenset(),
):
    """Footnotes that follow a borderless table in its column: "1 If ...", "2 The ..."."""
    bottom = a.table.bbox[3]
    # Lines of the neighbouring column(s) by top, for the straddle guard
    # below: a table that runs across the page gutter is grouped into
    # per-column lines, and its trailing cells can sit directly below a
    # detected fragment of the same table, digit-led and prose-shaped —
    # exactly what its numbered notes would look like. Real notes are
    # typeset on their own baselines; the right half of a table row always
    # shares its baseline with the row's left half, which is digit-led
    # (a level, rank or ordinal cell) or split into cell segments by wide
    # gaps. Prose never looks like that.
    other_lines: dict[int, list] = {}
    for ln in text_lines:
        # Consumed lines stay in the census: a table straddling the gutter is
        # often split between readers, one half consumed as an aligned table
        # in its own column, the other half sitting below a fragment of the
        # same table as "notes". Only the unconsumed half was visible above.
        if order.group_line(ln) != g:
            other_lines.setdefault(round(ln.top * 2.0), []).append(ln)
    # A table can also straddle the gutter against a table whose words never
    # became lines at all: the ruled reader drops them into cells, and the
    # matrix/strip readers remove them from the page before layout. Their
    # row tops are still known (cells, and the consumed words' baselines) —
    # a "note" whose baseline is one of them is that table's row tail,
    # not a note.
    row_tops = _ruled_row_tops(ruled) | extra_rows
    found: list[_Footnote] = []
    ids: set = set()
    current: Optional[_Footnote] = None
    for ln in text_lines:
        if id(ln) in consumed or id(ln) in ids or order.group_line(ln) != g:
            continue
        if ln.top < bottom - 2 or ln.size >= body * 0.95:
            continue
        text = render_line(ln)
        m = NOTE_RE.match(text)
        # Notes begin at the table's left edge; a digit-led cell midway
        # across the table ("... 1 Feat, ...") is a row, not a note.
        at_edge = bool(ln.words) and ln.words[0].x0 - a.table.bbox[0] <= ln.size
        after = text[m.end() - 1:].lstrip() if m else ""
        label = normalize_label(m.group(0).split()[0]) if m else ""
        # A "*" or "†" note is never a table's row tail (rows begin with
        # values), so the baseline guards apply only to numeric labels.
        # Their siblings must also be table rows: set in small type, split
        # into cell segments by wide gaps or digit-led — the left half of a
        # straddling row opens with the row's level or rank. A note column
        # set beside another table (the Dungeon Master's Guide's magic-item
        # pages) can share its baselines too; such notes are kept through
        # ``page_refs`` — the fragment that references them by superscript.
        rowish = round(ln.top * 2.0) in row_tops or (
            label.isdigit()
            and any(
                sib.size < body * 0.95
                and (
                    len(_segments(sib, GUTTER_FACTOR * body)) >= 2
                    or re.match(r"\d", sib.words[0].text)
                )
                for sib in other_lines.get(round(ln.top * 2.0), ())
            )
        )
        if (
            m
            and at_edge
            and not OR_COMPARATIVE_RE.match(after)
            and len(_segments(ln, GUTTER_FACTOR * body)) == 1
            and (not rowish or label in page_refs)
            and (
                # The first note sits within a dozen line-heights of the
                # table; later notes chain from the previous one, so a notes
                # column that runs alongside a long table (the Book of
                # Exalted Deeds' cohort table) keeps its lower entries.
                (current is None and ln.top - bottom <= 12 * ln.size)
                or (current is not None and ln.top - current.bottom < 6 * ln.size)
            )
        ):
            current = _Footnote(raw=label, page=page,
                                parts=[text[m.end() - 1:].lstrip()], top=ln.top, bottom=ln.bottom,
                                scope=("table", id(a.table)))
            found.append(current)
            ids.add(id(ln))
        elif current is not None and ln.top - current.bottom < 1.5 * ln.size:
            current.parts.append(text)
            current.bottom = ln.bottom
            ids.add(id(ln))
        else:
            current = None
    return found, ids


def _in_box(w: Word, box) -> bool:
    cx, cy = (w.x0 + w.x1) / 2, (w.top + w.bottom) / 2
    return box[0] <= cx <= box[2] and box[1] <= cy <= box[3]


MAX_HEADING_WORDS = 12
# A numbered list entry: "1 Expeditious Retreat: …" at the column margin.
# Domain spell lists and similar numbered text print one entry per line; the
# paragraph builder would run them together into one flowing paragraph.
NUM_ENTRY_RE = re.compile(r"^(\d{1,2}) ([A-Z\u201c\u2018(])")


def _heading_level(ratio: float) -> int:
    if ratio >= 1.6:
        return 1
    if ratio >= 1.3:
        return 2
    if ratio >= 1.12:
        return 3
    return 0


def _in_digit_column(w, rows: dict, reach: Optional[float] = None) -> bool:
    """True when ``w`` is one row of a printed column of numbers.

    A page number stands alone in the footer band; nothing is printed directly
    above or below it. A bare digit that repeats another bare digit of the same
    type size at line pitch, in the same horizontal slot, is a table cell: books
    run tables down close to the footer, and a cell number sits in exactly the
    band a folio occupies. The PHB's Table 3-2 lost the last three "Class Skill
    Max Ranks" values that way - 21, 22 and 23 were struck out as page numbers.
    """
    if not re.fullmatch(r"\d{1,4}", w.text.strip()):
        return False
    limit = reach if reach is not None else 2.2 * w.size + 4.0
    mid = (w.top + w.bottom) / 2.0
    span = int(limit / 2.0) + 1
    for k in range(round(w.top / 2.0) - span, round(w.top / 2.0) + span + 1):
        for o in rows.get(k, ()):
            if o is w or abs(o.size - w.size) > 1.0:
                continue
            if not re.fullmatch(r"\d{1,4}", o.text.strip()):
                continue
            if min(w.x1, o.x1) - max(w.x0, o.x0) < 0.5:
                continue
            if 3.0 <= abs((o.top + o.bottom) / 2.0 - mid) <= limit:
                return True
    return False


def _margin_number_sets(words: list, height: float) -> tuple[set, set]:
    """ids of bare page numbers in the top or bottom margin, in two tiers.

    Returns ``(default, oversized)``. The default tier is what the column
    gutter was tuned on: isolated margin digits, plus digits that share their
    visual line with text only in the extreme margin band far from every
    other word on the line (a folio beside the last line of a column). The
    oversized tier adds decorative folios set much larger than the text they
    share a baseline with, slightly higher up the band (the Rules Compendium
    prints 22.5pt folios at 0.87 of the page height): content digits never
    dwarf the text they sit beside. Callers measuring the gutter must use the
    default tier; line building uses the oversized tier.
    """
    base: set = set()
    full: set = set()
    if not height:
        return base, full
    # Words that could share the candidate's visual line, bucketed by a 2pt
    # row grid so the neighbour search stays linear (|top1 - top2| <= 2 spans
    # at most three buckets either side after rounding).
    rows: dict[int, list] = {}
    for o in words:
        rows.setdefault(round(o.top / 2.0), []).append(o)
    for w in words:
        if not re.fullmatch(r"\d{1,4}", w.text.strip()):
            continue
        if not (w.top > 0.85 * height or w.bottom < 0.06 * height):
            continue
        # Content first, decoration second: a digit that repeats a digit above or
        # below it is a cell, whatever the band says (see _in_digit_column).
        if _in_digit_column(w, rows):
            continue
        bucket = round(w.top / 2.0)
        peers = (
            rows.get(bucket - 2, [])
            + rows.get(bucket - 1, [])
            + rows.get(bucket, [])
            + rows.get(bucket + 1, [])
            + rows.get(bucket + 2, [])
        )
        neighbours = [o for o in peers if o is not w and abs(o.top - w.top) <= 2.0]
        if not neighbours:
            base.add(id(w))
            full.add(id(w))
            continue
        nearest = min(max(o.x0 - w.x1, w.x0 - o.x1) for o in neighbours)
        if nearest <= 18.0:
            continue
        # A folio can share its visual line with text (e.g. the last line of a
        # column): it is still a page number when it sits far from every other
        # word on the line. In the extreme margin band that alone decides it.
        extreme = w.top > 0.90 * height or w.bottom < 0.05 * height
        if extreme:
            base.add(id(w))
        if extreme or (
            (w.top > 0.86 * height or w.bottom < 0.05 * height)
            and w.size >= 1.5 * max(o.size for o in neighbours)
        ):
            full.add(id(w))
    return base, full


def _margin_numbers(words: list, height: float, oversized: bool = False) -> set:
    """ids of bare page numbers in the top or bottom margin.

    See :func:`_margin_number_sets` for the two tiers; ``oversized=True``
    selects the wider tier used for line building. A number that shares its
    line with other text is a footnote number, not a page number.
    """
    base, full = _margin_number_sets(words, height)
    return full if oversized else base


def _is_aligned_run(run: list[tuple[_Footnote, list, tuple]], top_groups: dict) -> bool:
    """True when a collected note run is really the split rows of a table.

    A table that straddles the page gutter is grouped into per-column lines:
    one column keeps the row's leading cells, the other its trailing cells,
    and every row becomes a pair of lines on exactly the same baseline. When
    the trailing cells open with a digit (a level or CR value left of the
    split), the zone collector reads them as numbered notes. Real notes are
    typeset on their own baseline grid, so their tops do not coincide with
    the neighbouring column's lines; a run whose entries all sit exactly on
    a sibling line's baseline is table rows.
    """
    if len(run) < 3:
        return False
    # A "*" or "†" note run is never a table's value column: those markers
    # label genuine footnotes, several to a table. Only numeric labels can
    # be row values.
    if not all(fn.raw.isdigit() for fn, _ks, _group in run):
        return False
    aligned = 0
    for fn, _ks, group in run:
        groups = top_groups.get(round(fn.top * 2.0))
        if groups and len(groups - {group}) > 0:
            aligned += 1
    return aligned == len(run)


def _is_table_shaped_run(run: list[tuple[_Footnote, list, tuple]]) -> bool:
    """True when a run of consecutive small digit-led lines is a printed
    table, not notes.

    Two shapes are recognised: any zero-padded marker ("01"–"09" — notes are
    never printed with a leading zero), and three or more numeric labels
    stepping by a constant other than one (lore-table DCs run 10, 15, 20 …;
    notes run 1, 2, 3 …). Runs mixing symbol markers with digits are notes.
    """
    if any(re.fullmatch(r"0\d", fn.printed.strip()) for fn, _ks, _group in run):
        return True
    if len(run) < 3:
        return False
    labels = [fn.raw for fn, _ks, _group in run]
    if not all(label.isdigit() for label in labels):
        return False
    values = [int(label) for label in labels]
    # Notes on a page count 1, 2, 3 … — strictly increasing. A run whose
    # labels repeat or fall is a table's value column (level adjustment,
    # challenge rating: 1, 1, 2, 2, 2, 3 …) split off its row by the page
    # gutter, not notes.
    if any(b <= a for a, b in zip(values, values[1:])):
        return True
    step = values[1] - values[0]
    return step != 1 and all(b - a == step for a, b in zip(values, values[1:]))


_STAT_LABELS = (
    "AC", "hp", "Fort", "Ref", "Will", "Init", "Speed", "Melee", "Ranged",
    "Space", "Reach", "SQ", "SA", "Abilities", "Feats", "Skills", "Languages",
    "Weakness", "Possessions", "Base Atk", "Atk Options", "Special Actions",
    "Spell-Like Abilities", "Psionics", "Combat Gear", "Aura", "Senses",
    "Full Attack", "Attack", "Gear", "Saves", "SR", "DR", "Immune", "Resist",
    "Bloodline", "Mysteries Known", "Masteries Known", "Paths", "Fundamentals",
)


def _is_statblock_run(run: list[tuple[_Footnote, list, tuple]]) -> bool:
    """True when a collected note run is really a small-print stat block.

    A stat block caught by the footnote zone (the "Bartleby CR 4" blocks of
    the Tome of Magic start below the zone line) follows its opener line with
    a run of label-led lines: Init +6; …, AC 16, …, hp 12 (4 HD), Fort +2, ….
    Real notes are prose; even a long run of them does not open line after
    line with a stat label. Requiring several label-led lines keeps the
    release away from ordinary notes.
    """
    lines = [part.strip() for fn, _ks, _group in run for part in fn.parts]
    if len(lines) < 6:
        return False
    led = sum(
        1 for text in lines
        if any(text.startswith(label + " ") for label in _STAT_LABELS)
    )
    return led >= 4 and led * 3 >= len(lines)


def _starts_bold(ln: Line) -> bool:
    return bool(ln.words) and ln.words[0].bold


def _is_label_line(ln: Line) -> bool:
    """A line that opens with a bold run ending in a colon, such as ``Hit Dice:``."""
    run = []
    for w in ln.words:
        if not w.bold:
            break
        run.append(w.text)
    return bool(run) and run[-1].endswith(":")


# Words a bold label may end on when it wraps before its colon ("Skill
# Points at Each / Additional Level:", "Turn or Rebuke Un- / dead:").
_LABEL_WRAP_WORDS = frozenset({
    "at", "of", "the", "a", "an", "or", "and", "to", "with", "in", "on",
    "for", "from", "by", "each",
})


def _paragraphs(lines: list[Line], body: float, order: ReadingOrder) -> list[_Block]:
    blocks: list[_Block] = []
    cur: Optional[_Block] = None
    cur_group: Optional[tuple] = None
    # Left margin of each column (group): a first-line indent starts a paragraph.
    # The margin is the *typical* line start (the mode, in 2pt buckets), not the
    # minimum: headings, drop caps and side matter can sit further left than the
    # body text, and with the minimum every body line would look indented, so
    # paragraphs would never join (the Monster Manual's layout hits exactly this).
    starts: dict = {}
    ends: dict = {}
    for ln in lines:
        if ln.words:
            g = order.group_line(ln)
            starts.setdefault(g, Counter())[round(ln.words[0].x0 / 2.0) * 2] += 1
            ends.setdefault(g, Counter())[round(ln.x1 / 2.0) * 2] += 1
    margin = {g: counts.most_common(1)[0][0] for g, counts in starts.items()}
    right_edge = {g: counts.most_common(1)[0][0] for g, counts in ends.items()}
    last_entry_num: Optional[int] = None  # number of the most recent list entry
    for ln in lines:
        text = render_line(ln)
        group = order.group_line(ln)
        indented = bool(ln.words) and ln.words[0].x0 - margin.get(group, 0.0) > 0.6 * ln.size
        ratio = ln.size / body if body else 1.0
        level = _heading_level(ratio)
        # Headings are short, and either clearly larger than the text or bold.
        if level and (len(text.split()) > MAX_HEADING_WORDS or (ratio < 1.25 and not ln.bold)):
            level = 0
        gap = ln.top - cur.bottom if cur else math.inf
        same_group = cur is not None and group == cur_group
        # A paragraph can run from the bottom of the left column to the top of
        # the right one (same band, next column). It joins only on a clear
        # continuation signal: the text above ends mid-word or mid-list, or
        # this line starts lowercase after a line that did not end a sentence.
        prev_text = render_line(cur.lines[-1]).rstrip() if cur is not None and cur.lines else ""
        # A bold label can wrap before its colon ("Skill Points at Each /
        # Additional Level: ...", "Turn or Rebuke Un- / dead: ..."): a
        # one-line all-bold block ending mid-phrase (a hyphen or a function
        # word) is the first half of the label, not a finished paragraph.
        # An all-bold title line ("Large Magical Beast") ends with a real
        # word, so the next label still starts its own block there.
        last_word = prev_text.rstrip(".,;").split(" ")[-1].lower() if prev_text.strip() else ""
        wrapped_label = bool(
            cur is not None and cur.kind == "para" and len(cur.lines) == 1
            and cur.lines[0].words and all(w.bold for w in cur.lines[0].words)
            and not prev_text.endswith(":")
            and (prev_text.endswith("-") or last_word in _LABEL_WRAP_WORDS)
        )
        # Text wrapping around an illustration drifts gradually right, so every
        # line can look indented; a line whose predecessor reached the column's
        # typical right edge is a continuation however it starts.
        prev_full = bool(
            cur is not None and cur.lines and cur_group is not None
            and cur.lines[-1].x1 >= right_edge.get(cur_group, math.inf) - ln.size
        )
        cross_column = (
            cur is not None and cur_group is not None and cur.kind in ("para", "item")
            and group[0] == cur_group[0] and cur_group[1] == 0 and group[1] == 1
            and not _is_label_line(ln) and not indented
            and (
                prev_text.endswith(("-", ","))
                or (text[:1].islower() and not prev_text.endswith((".", "!", "?")))
            )
        )
        if level:
            if (
                cur
                and cur.kind == "heading"
                and cur.level == level
                and same_group
                and gap <= 0.8 * ln.size
            ):
                cur.lines.append(ln)
                cur.bottom = ln.bottom
            else:
                cur = _Block(kind="heading", level=level, top=ln.top, bottom=ln.bottom, lines=[ln],
                             order=order.key_line(ln))
                blocks.append(cur)
        elif BULLET_RE.match(text):
            cur = _Block(kind="item", top=ln.top, bottom=ln.bottom, lines=[ln],
                         order=order.key_line(ln))
            blocks.append(cur)
        elif (
            not indented
            and (entry_num := NUM_ENTRY_RE.match(text))
            and (
                (
                    last_entry_num is not None
                    and (
                        int(entry_num.group(1)) == last_entry_num + 1
                        or (entry_num.group(1) == "1" and last_entry_num > 1)
                    )
                )
                or (
                    # A list opener after a short caption: spell lists step
                    # their level from 0, most lists from 1.
                    entry_num.group(1) in ("0", "1")
                    and cur is not None
                    and cur.kind == "para"
                    and len(cur.lines) == 1
                    and not prev_text.rstrip().endswith((".", "!", "?"))
                )
            )
        ):
            # A numbered entry opens a paragraph of its own when the list
            # continues (the number steps, or a fresh list restarts at 1) or
            # when it follows a short caption ("Celerity Domain Spells").
            # ``last_entry_num`` survives a wrapped cell between entries, so
            # the chain holds across continuations. Ordinary prose whose
            # wrap opens with a number ("30 ft. ring") never matches, and
            # the first entry needs a numbered neighbour or a caption -
            # both lines must speak for the list.
            last_entry_num = int(entry_num.group(1))
            cur = _Block(kind="para", top=ln.top, bottom=ln.bottom, lines=[ln],
                         order=order.key_line(ln))
            blocks.append(cur)
        elif (
            cur and cur.kind in ("para", "item")
            and (wrapped_label or not _is_label_line(ln))
            and (
                cross_column
                or (
                    same_group and gap <= 0.6 * ln.size
                    # A wrapped stat value hangs indented under its label; a continuation
                    # (lowercase, or after a trailing comma) still belongs to the row above.
                    and (
                        not indented
                        or prev_full
                        # A wrapped cell hangs indented under its entry
                        # (domain spell lists): lowercase and indented is a
                        # continuation however short the entry line fell of
                        # the column's right edge.
                        or (text[:1].islower() and indented)
                        or (
                            _starts_bold(cur.lines[0])
                            and (
                                text[:1].islower()
                                or render_line(cur.lines[-1]).rstrip().endswith(",")
                            )
                        )
                    )
                )
            )
        ):
            cur.lines.append(ln)
            cur.bottom = ln.bottom
        else:
            cur = _Block(kind="para", top=ln.top, bottom=ln.bottom, lines=[ln],
                         order=order.key_line(ln))
            blocks.append(cur)
        cur_group = group
    return blocks


def _join_lines(lines: list[Line], resolve: Callable[[str], Optional[str]]) -> str:
    return _join_texts([render_line(ln, resolve, skip_hidden=True) for ln in lines])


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


_FOOTNOTE_REF_RE = re.compile(r"\[\^([^\]]+)\]")


def _rewrite_footnote_refs(text: str, resolve: Callable[[str], Optional[str]]) -> str:
    """Point pre-rendered ``[^n]`` references (sectioned tables) at unique labels."""
    def repl(match: re.Match) -> str:
        label = resolve(match.group(1))
        return f"[^{label}]" if label else match.group(0)

    return _FOOTNOTE_REF_RE.sub(repl, text)


class _FootnoteResolver:
    """Maps a printed marker in the body to the label of its note.

    Notes from the same source as the reference (a table's own notes, a
    column's footnote block, a sectioned run's notes) win first. Otherwise,
    when a page carries several notes with the same printed marker, successive
    references are matched to them in reading order; a single note referenced
    repeatedly keeps resolving to that note. As a last resort a marker that is
    unique in the document resolves across pages.
    """

    def __init__(self, page: int, scoped_labels: dict, page_labels: dict, doc_labels: dict):
        self.page = page
        self._scoped = scoped_labels
        self._page = page_labels
        self._doc = doc_labels
        self._next: Counter = Counter()

    def __call__(self, marker: str, scopes: tuple = ()) -> Optional[str]:
        key = normalize_label(marker)
        for scope in scopes:
            notes = self._scoped.get((scope, key))
            if notes:
                return self._take(("scoped", scope, key), [fn.label for fn in notes])
        notes = self._page.get((self.page, key), [])
        general = [fn.label for fn in notes if fn.scope is None or fn.scope[:1] == ("group",)]
        if general:
            return self._take(("page", key), general)
        if notes:
            return self._take(("page-all", key), [fn.label for fn in notes])
        return self._doc.get(key)

    def _take(self, bucket: tuple, labels: list[str]) -> str:
        index = self._next[bucket]
        self._next[bucket] += 1
        return labels[min(index, len(labels) - 1)]


def _assemble(layouts: list[_Layout], opts: Options) -> str:
    # Footnote labels: the printed marker when unique in the document, else
    # prefixed with the page number. Notes that still collide (the same marker
    # printed by two sources on one page) get an occurrence suffix, so every
    # definition has a unique label and no reference is left ambiguous.
    all_notes = [fn for lay in layouts for fn in lay.footnotes]
    counts = Counter(fn.raw for fn in all_notes)
    used_bases: Counter = Counter()
    for fn in all_notes:
        if counts[fn.raw] == 1:
            fn.label = fn.raw
        else:
            base = f"p{fn.page}-{fn.raw}"
            used_bases[base] += 1
            fn.label = base if used_bases[base] == 1 else f"{base}-{used_bases[base]}"

    scoped_labels: dict[tuple, list[_Footnote]] = {}
    page_labels: dict[tuple, list[_Footnote]] = {}
    doc_labels: dict[str, str] = {}
    for fn in all_notes:
        if fn.scope is not None:
            scoped_labels.setdefault((fn.scope, fn.raw), []).append(fn)
        page_labels.setdefault((fn.page, fn.raw), []).append(fn)
        if counts[fn.raw] == 1 and not fn.fixed:
            doc_labels[fn.raw] = fn.label

    chunks: list[str] = []
    all_footnotes: list[_Footnote] = []
    for lay in layouts:
        all_footnotes.extend(lay.footnotes)
        resolve = _FootnoteResolver(lay.number, scoped_labels, page_labels, doc_labels)

        if opts.page_markers:
            chunks.append(("comment", f"<!-- page {lay.number} -->"))
        for b in lay.blocks:
            group_scope = ("group", lay.number, b.order[0], b.order[1])
            if b.kind == "table":
                scopes = tuple(s for s in (b.footnote_scope, group_scope) if s is not None)
                rendered = render_table(
                    b.table, lambda marker, _r=resolve, _s=scopes: _r(marker, _s)
                )
                if b.caption:  # a header band the table's halves left on the page
                    chunks.append(("para", b.caption))
                chunks.append(("table", rendered))
            elif b.kind == "markdown":
                text = b.text
                if b.footnote_scope is not None:
                    text = _rewrite_footnote_refs(
                        text, lambda marker, _r=resolve, _s=b.footnote_scope: _r(marker, (_s,))
                    )
                chunks.append(("table", text))
            elif b.kind == "heading":
                text = _join_lines(
                    b.lines, lambda marker, _r=resolve, _g=group_scope: _r(marker, (_g,))
                )
                # A heading made only of dropped ornament tokens would emit
                # a bare "###"; skip it entirely.
                if text.strip():
                    chunks.append(("heading", "#" * b.level + " " + text))
            elif b.kind == "item":
                text = BULLET_RE.sub(
                    "",
                    _join_lines(
                        b.lines, lambda marker, _r=resolve, _g=group_scope: _r(marker, (_g,))
                    ),
                    count=1,
                )
                if not text.strip():
                    continue
                chunks.append(("item", "- " + text))
            else:
                chunks.append((
                    "para",
                    _join_lines(
                        b.lines, lambda marker, _r=resolve, _g=group_scope: _r(marker, (_g,))
                    ),
                ))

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
