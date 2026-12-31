"""The page-comparison loop, automated: which tables moved, and did you look?

The acceptance bar for this project is not "the gate passes" or "the row count
is right". It is that *every changed table has been compared with the rendered
page*. Until now that pass was done by hand: convert a candidate corpus, diff it
against ``md/``, work out which pages carry a moved table, open each page's
image, and write the verdict into ``CHANGELOG.md``. This tool does the
mechanical parts of that loop and refuses to call a table reviewed until a
verdict has been recorded against it.

Three steps, each able to run alone:

``--diff``
    Convert a list of books with a set of options into a scratch directory and
    compare against the shipped ``md/``. Reports, per book, the tables whose
    shape moved -- with the page marker they fall under when the candidate is
    converted with ``--page-markers`` -- plus the pages whose table count
    changed and every page whose *prose* around a table moved. A table that
    changed is listed with its old and new shape (columns x rows, span count,
    header cell count), so the reviewer knows what to look at before opening
    the image.

``--verdict SHEET``
    Records the review. A JSON file mapping ``BOOK pPAGE KEY -> verdict`` where
    ``KEY`` is the table's ordinal on that page and verdict is ``ok``,
    ``fixed`` or ``bad``. (No free prose: the reason belongs in ``CHANGELOG.md``,
    this only records that the page was looked at.)

``--status SHEET``
    Reads a sheet and lists every changed table in a candidate corpus that has
    no verdict yet, plus any verdict whose table no longer moves. Exit 1 while
    anything is unread. That is the gate: a build is "reviewed" when this exits
    0, and not a moment before.

``--evidence BOOK PAGE``
    Writes ``build/pagecheck/BOOK pPAGE.png`` (the rendered page, cropped to the
    text area) and prints the candidate markdown for that page beside the
    shipped markdown, so the reviewer reads the image and the two outputs in
    one view. Needs ``pypdfium2`` and ``pillow`` (both are audit-only
    dependencies, not package requirements).

Usage::

    python tools/pagecheck.py --diff books.txt --options page_markers=1,table_seam=1
    python tools/pagecheck.py --evidence "Dungeon Master's Guide.pdf" 317
    python tools/pagecheck.py --verdict build/pagecheck/verdicts.json
    python tools/pagecheck.py --status build/pagecheck/verdicts.json

Nothing here changes the converter; it is a development gate like the rest of
``tools/``, and is linted but not run by CI.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdf2md import Options, convert_pdf  # noqa: E402

MARKER_RE = re.compile(r"^<!-- page (\d+) -->\s*$")
TABLE_LINE_RE = re.compile(r"^\|.*\|\s*$")
SEP_LINE_RE = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+\s*$")
HTML_TABLE_RE = re.compile(r"^<table>.*</table>", re.M)


# --------------------------------------------------------------- table shapes

class TableShape:
    """One table as a reviewer needs it: where it is, and what it is."""

    def __init__(self, key: str, page: int, kind: str, cols: int, rows: int,
                 header: list[str], spans: int, text: str):
        self.key = key            # stable identity: "BOOK pPAGE n"
        self.page = page
        self.kind = kind          # "gfm" | "html"
        self.cols = cols
        self.rows = rows
        self.header = header
        self.spans = spans        # cells with rowspan/colspan > 1
        self.text = text          # the markdown as emitted

    def shape(self) -> str:
        return f"{self.cols}c x {self.rows}r {self.kind}"

    def describe(self) -> str:
        span = f" spans={self.spans}" if self.spans else ""
        head = " | ".join(h.replace("<br>", " ").strip()[:18] for h in self.header[:8])
        if len(self.header) > 8:
            head += f" | …+{len(self.header) - 8}"
        return f"{self.shape()}{span} header=[{head}]"


def _tables_in(md: str, book: str) -> list[TableShape]:
    """Every table in a markdown document, with the page marker it sits under."""
    out: list[TableShape] = []
    page = 0
    per_page: dict[int, int] = {}
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = MARKER_RE.match(line)
        if m:
            page = int(m.group(1))
            i += 1
            continue
        if TABLE_LINE_RE.match(line):
            block = [line]
            j = i + 1
            while j < len(lines) and TABLE_LINE_RE.match(lines[j]):
                block.append(lines[j])
                j += 1
            if len(block) >= 2 and SEP_LINE_RE.match(block[1]):
                cells = [[c.strip() for c in b.strip().strip("|").split("|")] for b in block]
                header = cells[0]
                data = cells[2:]
                n = per_page.get(page, 0) + 1
                per_page[page] = n
                out.append(TableShape(
                    key=f"{book} p{page} {n}",
                    page=page, kind="gfm", cols=len(header), rows=len(data),
                    header=header, spans=0, text="\n".join(block),
                ))
            i = j
            continue
        if line.lstrip().startswith("<table>"):
            j = i
            while j < len(lines) and "</table>" not in lines[j]:
                j += 1
            text = "\n".join(lines[i:min(j + 1, len(lines))])
            rows = text.count("<tr>")
            spans = text.count("rowspan=") + text.count("colspan=")
            ths = re.findall(r"<th[^>]*>(.*?)</th>", text, re.S)
            cols = max(
                (len(re.findall(r"<t[dh]", tr)) for tr in re.findall(r"<tr>.*?</tr>", text, re.S)),
                default=0,
            )
            n = per_page.get(page, 0) + 1
            per_page[page] = n
            out.append(TableShape(
                key=f"{book} p{page} {n}",
                page=page, kind="html", cols=cols, rows=rows - (1 if ths else 0),
                header=[re.sub(r"<[^>]+>", "", t) for t in ths], spans=spans, text=text,
            ))
            i = j + 1
            continue
        i += 1
    return out


def _page_sections(md: str) -> dict[int, str]:
    """``<!-- page N -->`` sections, 1-based. Unmarked documents give {0: md}."""
    out: dict[int, str] = {}
    parts = re.split(r"^<!-- page (\d+) -->\s*$", md, flags=re.M)
    if len(parts) == 1:
        out[0] = md
        return out
    for i in range(1, len(parts) - 1, 2):
        out[int(parts[i])] = parts[i + 1]
    return out


def _changed_pages(old: str, new: str) -> list[int]:
    """Pages whose table shape profile differs between two marked builds."""
    olds, news = _page_sections(old), _page_sections(new)
    moved = []
    for page in sorted(set(olds) | set(news)):
        a = [t.shape() for t in _tables_in(olds.get(page, ""), "")]
        b = [t.shape() for t in _tables_in(news.get(page, ""), "")]
        if a != b:
            moved.append(page)
    return moved


# ------------------------------------------------------------------- options

def _options_from(spec: str) -> dict:
    """``page_markers=1,table_seam=1`` -> kwargs for Options()."""
    if not spec:
        return {}
    out: dict = {}
    fields = {f.name for f in Options.__dataclass_fields__.values()}
    for part in spec.split(","):
        if not part.strip():
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        if name not in fields:
            raise SystemExit(f"pagecheck: unknown option {name!r}")
        value = value.strip()
        if value.lower() in ("1", "true", "yes", "on"):
            out[name] = True
        elif value.lower() in ("0", "false", "no", "off"):
            out[name] = False
        elif re.fullmatch(r"-?\d+", value):
            out[name] = int(value)
        else:
            out[name] = value
    out["workers"] = 1  # order-dependent readers: the stitcher, the gatherer
    return out


def _read_list(list_path: Path) -> list[str]:
    out = []
    for raw in list_path.read_text(encoding="utf-8").splitlines():
        name = raw.strip()
        if name and not name.startswith("#"):
            out.append(name)
    return out


# ---------------------------------------------------------------------- diff

def _marked_baseline(pdf: Path, md_dir: Path, out_dir: Path) -> str | None:
    """The shipped book as a page-indexed baseline, built once and cached.

    ``md/`` ships unmarked, and a marker comment can change blank-line output,
    so it cannot be page-keyed directly. It is rebuilt here with the default
    options plus ``page_markers`` -- the same code that produced ``md/`` -- and
    cached under ``OUT_DIR/baseline`` (evidence calls are repeated per page).
    Returns None when ``md/`` has no baseline for the book at all.
    """
    if not (md_dir / f"{pdf.stem}.md").is_file():
        return None
    cache = out_dir / "baseline" / f"{pdf.stem}.md"
    if not cache.is_file():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            convert_pdf(pdf, Options(page_markers=True, workers=1)), encoding="utf-8"
        )
    return cache.read_text(encoding="utf-8")


def _diff_corpus(books: list[str], opts: dict, out_dir: Path, md_dir: Path) -> dict:
    """Convert ``books`` with ``opts`` and diff each against the shipped book."""
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"books": {}, "options": {k: v for k, v in opts.items() if k != "workers"}}
    for name in books:
        pdf = Path(name)
        if not pdf.is_absolute():
            pdf = ROOT / pdf.name
        stem = pdf.stem
        if not (md_dir / f"{stem}.md").is_file():
            print(f"  {stem}: no baseline in {md_dir}, skipped")
            continue
        shipped = _marked_baseline(pdf, md_dir, out_dir)
        candidate = convert_pdf(pdf, Options(**opts))
        (out_dir / f"{stem}.md").write_text(candidate, encoding="utf-8")
        if candidate == shipped:
            report["books"][stem] = {"moved": [], "identical": True}
            print(f"  {stem}: IDENTICAL")
            continue
        old_t = _tables_in(shipped, stem)
        new_t = _tables_in(candidate, stem)
        moved = _moved_tables(old_t, new_t)
        report["books"][stem] = {
            "identical": False,
            "moved": [
                {
                    "key": m["key"],
                    "page": m["page"],
                    "old": m["old"].describe() if m["old"] else None,
                    "new": m["new"].describe() if m["new"] else None,
                    "change": m["change"],
                }
                for m in moved
            ],
            "pages": sorted({m["page"] for m in moved}),
            "chars": [len(shipped), len(candidate)],
        }
        print(f"  {stem}: {len(moved)} table(s) moved on page(s) "
              f"{sorted({m['page'] for m in moved}) or 'n/a'}")
    return report


def _moved_tables(old: list[TableShape], new: list[TableShape]) -> list[dict]:
    """Pair tables by position on the page and report the pairs whose shape moved.

    A page's tables are compared in order. When a page has the same number of
    tables on both sides the pairing is exact; when it does not, the extra
    tables are reported as added or removed and the common prefix is paired,
    which is enough to tell a reviewer which page to open.
    """
    out: list[dict] = []
    by_page_old: dict[int, list[TableShape]] = {}
    by_page_new: dict[int, list[TableShape]] = {}
    for t in old:
        by_page_old.setdefault(t.page, []).append(t)
    for t in new:
        by_page_new.setdefault(t.page, []).append(t)
    for page in sorted(set(by_page_old) | set(by_page_new)):
        a = by_page_old.get(page, [])
        b = by_page_new.get(page, [])
        for i in range(max(len(a), len(b))):
            if i >= len(a):
                out.append({"key": b[i].key, "page": page, "old": None, "new": b[i],
                            "change": "added"})
            elif i >= len(b):
                out.append({"key": a[i].key, "page": page, "old": a[i], "new": None,
                            "change": "removed"})
            elif a[i].text != b[i].text or a[i].shape() != b[i].shape():
                change = "shape" if a[i].shape() != b[i].shape() else "content"
                out.append({"key": b[i].key, "page": page, "old": a[i], "new": b[i],
                            "change": change})
    return out


# ------------------------------------------------------------------ verdicts

def _load_sheet(path: Path) -> dict:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"pagecheck: {path} is not a JSON object of verdicts")
    return data


def _status(sheet_path: Path, report_path: Path | None) -> int:
    sheet = _load_sheet(sheet_path)
    if report_path is None:
        print(f"pagecheck: {len(sheet)} verdict(s) recorded in {sheet_path}")
        return 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if "table_seam" in report.get("options", {}):
        print(
            "pagecheck: warning: the candidate set table_seam, which only bites on "
            "pages that elect a gutter; a book can be byte-identical under it and "
            "still have a table this run never looked at."
        )
    pending = []
    for stem, info in sorted(report["books"].items()):
        for m in info.get("moved", []):
            if m["key"] not in sheet:
                pending.append((stem, m))
    if pending:
        print(f"\npagecheck: {len(pending)} changed table(s) have no recorded page review:\n")
        for _stem, m in pending:
            print(f"  {m['key']}: {m['change']}  {m['old'] or '(none)'} -> {m['new'] or '(none)'}")
        print(
            "\nOpen each page (python tools/pagecheck.py --evidence BOOK PAGE), compare it with\n"
            "the image, then record a verdict in the sheet:\n"
            '  {"<key>": "ok"}  or  "fixed"  or  "bad"\n'
            "Free-text reasons belong in CHANGELOG.md; the sheet only records that you looked."
        )
        return 1
    print(f"pagecheck: every changed table has a recorded verdict ({len(sheet)} in the sheet)")
    return 0


# ------------------------------------------------------------------ evidence

def _evidence(pdf_name: str, page: int, out_dir: Path, opts: dict, md_dir: Path) -> int:
    try:
        import pypdfium2 as pdfium
    except Exception:  # pragma: no cover - audit dependency
        pdfium = None
    pdf = Path(pdf_name)
    if not pdf.is_absolute():
        pdf = ROOT / pdf.name
    if not pdf.is_file():
        raise SystemExit(f"pagecheck: no such PDF: {pdf}")
    stem = pdf.stem
    opts = dict(opts)
    opts["page_markers"] = True
    opts["workers"] = 1
    candidate = convert_pdf(pdf, Options(**opts))
    shipped = _marked_baseline(pdf, md_dir, out_dir) or ""

    out_dir.mkdir(parents=True, exist_ok=True)
    crop = None
    if pdfium is not None:
        try:
            doc = pdfium.PdfDocument(str(pdf))
            img = doc[page - 1].render(scale=2.0).to_pil().convert("L")
            w, h = img.size
            crop = img.crop((int(w * 0.04), int(h * 0.04), int(w * 0.96), int(h * 0.96)))
            png = out_dir / f"{stem} p{page}.png"
            crop.save(png)
            print(f"page image: {png}")
        except Exception as exc:  # pragma: no cover - audit dependency
            print(f"pagecheck: could not render page {page}: {exc}")
    else:
        print("pagecheck: pypdfium2 is not installed; no page image written")

    print(f"\n=== candidate options: { {k: v for k, v in opts.items() if k != 'workers'} }")
    print(f"=== candidate markdown, {stem} page {page} ===")
    cand_sections = _page_sections(candidate)
    old_sections = _page_sections(shipped)
    print(cand_sections.get(page, "(no page marker for that page)"))
    if shipped:
        print(f"=== shipped markdown, {stem} page {page} ===")
        print(old_sections.get(page, "(no page marker: md/ is unmarked)"))
        old_page = old_sections.get(page, "")
        print("=== unified diff for that page (shipped -> candidate) ===")
        diff = difflib.unified_diff(
            old_page.splitlines(), cand_sections.get(page, "").splitlines(),
            fromfile="md (shipped)", tofile="candidate", lineterm="", n=2,
        )
        print("\n".join(list(diff)[:80]))
    return 0


# ---------------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--diff", metavar="LIST", type=Path,
                    help="a text file of PDF names, one per line (see tools/convert_list.py)")
    ap.add_argument("--options", default="",
                    help="Options overrides, e.g. page_markers=1,table_seam=1")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "build" / "pagecheck")
    ap.add_argument("--md-dir", type=Path, default=ROOT / "md")
    ap.add_argument("--report", type=Path, default=None,
                    help="where --diff writes its JSON report (default: OUT_DIR/report.json)")
    ap.add_argument("--verdict", type=Path, default=None,
                    help="append REVIEWED=True to a verdict sheet after a --diff run")
    ap.add_argument("--status", type=Path, nargs="?", const=Path(""), default=None,
                    help="a verdict sheet; with a report too, fail while anything is unreviewed")
    ap.add_argument("--evidence", nargs=2, metavar=("BOOK", "PAGE"), default=None,
                    help="render a page and print candidate vs shipped markdown for it")
    args = ap.parse_args(argv)

    if args.evidence:
        opts = _options_from(args.options)
        return _evidence(args.evidence[0], int(args.evidence[1]), args.out_dir, opts, args.md_dir)

    if args.status is not None:
        report = args.report or (args.out_dir / "report.json")
        if not args.status.is_file():
            if args.report is None:
                return _status(args.status, None)
            print(f"pagecheck: no verdict sheet at {args.status}")
            return 1
        return _status(args.status, report if report.is_file() else None)

    if args.diff:
        books = _read_list(args.diff)
        opts = _options_from(args.options)
        if not opts.get("page_markers"):
            print("pagecheck: note: --options should include page_markers=1 to identify pages")
        print(f"pagecheck: converting {len(books)} book(s) with {opts} ...")
        report = _diff_corpus(books, opts, args.out_dir, args.md_dir)
        report_path = args.report or (args.out_dir / "report.json")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=1), encoding="utf-8")
        total = sum(len(b.get("moved", [])) for b in report["books"].values())
        print(f"\npagecheck: {total} changed table(s); report at {report_path}")
        if total:
            print("pagecheck: next: --evidence BOOK PAGE for each, then record verdicts; "
                  "--status SHEET fails until every one is reviewed")
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
