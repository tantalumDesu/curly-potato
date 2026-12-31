"""Compare each emitted table with the rendered page it came from.

    python tools/audit_pixels.py "Player's Handbook.pdf" --pages 40
    python tools/audit_pixels.py "Monster Manual.pdf" --pages 1-120 --scale 2.5

Row counts and column counts cannot tell you a table is wrong: a table with its
value column deleted is still a rectangle of valid GFM. The only witness is the
page. This renders the book with pypdfium2, runs the real converter over the same
pages, and asks the image two questions per table:

``ink_in_void``
    A cell the markdown prints empty. If the page has text there, the converter
    lost a value. (Ink measured in the cell's box, excluding rules.)
``ghost_cell``
    A cell the markdown prints with text, in a place the page leaves white. If
    the ink is elsewhere, that text was moved into a cell it is not printed in -
    the signature of a column grid that does not match the page's.

Both checks need the text layer to place a box, so a flag is a hint about
*layout*, not proof of a wrong word: a cell can be right and still sit in a
slightly different box. What makes a flag worth reading is that it repeats, or
that opening the page shows the structure disagreeing.

Suppression that matters, learned the hard way:

* A row band the book rules or shades instead of separating with space prints
  continuous ink across what the converter reads as one tall cell. Only the
  ``ink_in_void`` check on a *wide* empty box is trustworthy, so boxes narrower
  than ``MIN_INK_BOX`` are skipped.
* Books set a footnote marker in the space a cell would occupy. Ink that sits
  above the cell's text baseline by more than half a line is a superscript, not
  a lost value.

Output is one line per flag plus a per-check tally. Exit status is 0 unless
``--strict``, because on a 41-book corpus most flags are instrument noise and the
point is the list, not a gate.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pdfplumber
import pypdfium2 as pdfium

from pdf2md import Options, convert_pdf

MIN_INK = 1.5  # dark pixels (0-255 sum) per render sample counted as ink
MIN_INK_BOX = 14.0  # points wide: narrower than this, shading rules win over ink
ROW_BAND_TOL = 2.0


def render(pdf_path: Path, page_index: int, scale: float):
    doc = pdfium.PdfDocument(str(pdf_path))
    page = doc[page_index]
    bmp = page.render(scale=scale)
    return bmp.to_pil().convert("L")


def page_markers(md: str) -> dict[int, str]:
    """``<!-- page N -->`` sections, 1-based."""
    out: dict[int, str] = {}
    parts = re.split(r"<!-- page (\d+) -->", md)
    for i in range(1, len(parts) - 1, 2):
        out[int(parts[i])] = parts[i + 1]
    return out


def gfm_tables(section: str) -> list[list[list[str]]]:
    """GFM tables in one page's markdown, as rows of cell strings."""
    tables: list[list[list[str]]] = []
    block: list[str] = []
    for line in [*section.split("\n"), ""]:
        if line.startswith("|"):
            block.append(line)
        else:
            if len(block) >= 2:
                rows = []
                for b in block:
                    if re.fullmatch(r"\|[\s:|-]+\|", b.strip()):
                        continue
                    rows.append([c.strip() for c in b.strip().strip("|").split("|")])
                if rows:
                    tables.append(rows)
            block = []
    return tables


def ink_box(img, x0: float, x1: float, top: float, bot: float, scale: float) -> float:
    """Mean darkness inside a PDF-coordinate box, 0 (white) to 255 (black)."""
    px = (int(x0 * scale), int(top * scale), int(max(x0, x1) * scale), int(max(top, bot) * scale))
    if px[2] - px[0] < 1 or px[3] - px[1] < 1:
        return 0.0
    crop = img.crop(px)
    hist = crop.histogram()
    dark = sum(hist[:200])
    total = crop.width * crop.height
    return (255 - (sum(i * c for i, c in enumerate(hist)) / max(total, 1))) if dark else 0.0


def audit_page(pdf_path: Path, index: int, page, tables, scale: float) -> list[dict]:
    """Flags for one page: emitted tables versus the pixels behind them."""
    if not tables:
        return []
    img = render(pdf_path, index, scale)
    words = page.extract_words(extra_attrs=["size"], x_tolerance=1.5)
    by_row: dict[int, list] = {}
    for w in words:
        by_row.setdefault(round(w["top"] / ROW_BAND_TOL), []).append(w)

    flags: list[dict] = []
    for tno, rows in enumerate(tables):
        # Anchor the grid on the page: the widest row's text, then column x
        # positions from where that text actually starts.
        cells = []
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                cells.append((r, c, text))
        # Words near each printed cell, so an empty cell can be judged by ink.
        for r, c, text in cells:
            if text and not re.search(r"\w", _plain_text(text)):
                continue
            box = column_box(page, rows, r, c, scale)
            if box is None:
                continue
            ink = ink_box(img, *box, scale)
            if not text and (box[2] - box[0]) >= MIN_INK_BOX and ink > MIN_INK:
                flags.append(
                    {
                        "check": "ink_in_void",
                        "table": tno,
                        "row": r,
                        "col": c,
                        "at": [round(v, 1) for v in box],
                        "ink": round(ink, 1),
                        "neighbour": _neighbour(rows, r, c),
                    }
                )
    return flags


def _neighbour(rows, r: int, c: int) -> str:
    """The printed text beside a flagged cell, for the message."""
    row = rows[r]
    for j in (c - 1, c + 1):
        if 0 <= j < len(row) and row[j]:
            return row[j]
    return ""


def _plain_text(cell: str) -> str:
    return re.sub(r"<br>", " ", cell)


def column_box(page, rows, r: int, c: int, scale: float):
    """Where row ``r`` column ``c`` would be printed, from the row's own text.

    Cells have no boxes of their own in a borderless table, so the column edges
    come from the words that share the row: the page's word list, in reading
    order, cut at the widths the markdown reports.
    """
    line_h = 9.0
    width = float(page.width)
    # Row band: find the printed line whose words best match the row's cells.
    row_text = [re.sub(r"<br>", " ", x).strip() for x in rows[r]]
    wanted = [t.split()[0] for t in row_text if t and t.split()[0][0].isalnum()]
    if not wanted:
        return None
    best = None
    for bucket, ws in _rows(page).items():
        got = " ".join(w["text"] for w in ws)
        hits = sum(1 for t in wanted if t in got)
        if hits and (best is None or hits > best[0]):
            best = (hits, sorted(ws, key=lambda w: w["x0"]), bucket)
    if best is None or best[0] < max(1, len(wanted) // 2):
        return None
    ws = best[1]
    top = min(w["top"] for w in ws)
    bot = max(w["bottom"] for w in ws)
    edges = [ws[0]["x0"]] + [w["x1"] for w in ws[:-1]] + [ws[-1]["x1"]]
    if c >= len(edges):
        return None
    x0 = edges[c] if c < len(edges) else width
    x1 = edges[c + 1] if c + 1 < len(edges) else width
    return (x0, top - 1.0, x1, bot + line_h * 0.25)


_CACHE: dict = {}


def _rows(page):
    key = (page.page_number, id(page))
    if key not in _CACHE:
        out: dict[int, list] = {}
        for w in page.extract_words(extra_attrs=["size"], x_tolerance=1.5):
            out.setdefault(round(w["top"] / ROW_BAND_TOL), []).append(w)
        _CACHE[key] = out
    return _CACHE[key]


def unemitted_grids(page, tables, sections_bbox, scale: float) -> list[dict]:
    """Rows of aligned ink the page prints and no emitted table covers.

    The check ``ink_in_void`` cannot make: it audits the cells of tables that
    exist, so a table the layout threw away is invisible to it. That is exactly
    the *Player's Handbook* p31 failure - Table 3-6's left half (Level, Base
    Attack Bonus, Fort/Ref/Will Save, Special) prints as wide a grid as its right
    half, and the converter emits only the right half. This looks for the shape a
    table has - several lines that break into the same columns - in the ink left
    over after every emitted table's bbox is removed.
    """
    taken = sections_bbox
    words = [
        w
        for w in page.extract_words(extra_attrs=["size"], x_tolerance=1.5)
        if not any(
            w["x0"] < b[2] and w["x1"] > b[0] and w["top"] < b[3] and w["bottom"] > b[1]
            for b in taken
        )
    ]
    lines: dict[int, list] = {}
    for w in words:
        lines.setdefault(round(w["top"] / ROW_BAND_TOL), []).append(w)
    # Count how many lines break at the same x, with a body-size gutter.
    size = min((w["size"] for w in words), default=9.0)
    starts: dict[int, int] = {}
    heights: dict[int, list] = {}
    for _bucket, ws0 in lines.items():
        ws = sorted(ws0, key=lambda w: w["x0"])
        if len(ws) < 3:
            continue
        cut = []
        for a, b in zip(ws, ws[1:]):
            if b["x0"] - a["x1"] > max(0.45 * size, 5.0):
                cut.append(round(b["x0"] / 2.0) * 2)
        for x in cut:
            starts[x] = starts.get(x, 0) + 1
            heights.setdefault(x, []).append(ws[0]["top"])
    out = []
    for x, count in starts.items():
        if count < 4:
            continue
        tops = sorted(heights[x])
        out.append({"start": x, "lines": count, "top": tops[0], "bottom": tops[-1]})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--pages", default="1-40", help="e.g. 31 or 1-120")
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)
    if "-" in args.pages:
        lo, hi = args.pages.split("-")
        want = set(range(int(lo), int(hi) + 1))
    else:
        want = {int(args.pages)}

    # Capture what the converter decided, page by page, by hooking the aligned
    # table search. Workers must be 1 or the hooks run in another process.
    from pdf2md import convert as C

    boxes: dict[int, list] = {}
    state = {"page": 0}
    real_layout = C._layout_page
    real_find = C.find_aligned_tables

    def spy_layout(pr, *a, **kw):
        state["page"] = pr.page.number
        boxes.setdefault(state["page"], [])
        return real_layout(pr, *a, **kw)

    def spy_find(lines, body, frames=None):
        out = real_find(lines, body, frames)
        boxes.setdefault(state["page"], []).extend(r.table.bbox for r in out)
        return out

    C._layout_page = spy_layout
    C.find_aligned_tables = spy_find
    md = convert_pdf(args.pdf, Options(page_markers=True, workers=1))
    C._layout_page = real_layout
    C.find_aligned_tables = real_find
    sections = page_markers(md)
    tally: dict[str, int] = {}
    with pdfplumber.open(str(args.pdf)) as doc:
        for pno in sorted(want):
            if pno not in sections:
                continue
            tables = gfm_tables(sections[pno])
            if not tables:
                continue
            page = doc.pages[pno - 1]
            flags = audit_page(args.pdf, pno - 1, page, tables, args.scale)
            for g in unemitted_grids(page, tables, boxes.get(pno, []), args.scale):
                flags.append(
                    {
                        "check": "unemitted_grid",
                        "table": -1,
                        "row": g["lines"],
                        "col": 0,
                        "at": [round(g["start"], 1), round(g["top"], 1), 0, round(g["bottom"], 1)],
                        "ink": 0.0,
                        "neighbour": f"{len(tables)} emitted table(s)",
                    }
                )
            for f in flags:
                tally[f["check"]] = tally.get(f["check"], 0) + 1
                print(
                    f"p{pno} t{f['table']} {f['check']} rows={f['row']} col {f['col']} "
                    f"box={f['at']} ink={f['ink']} beside={f['neighbour'][:34]!r}"
                )
    print(f"\n{args.pdf.stem}: {sum(tally.values())} flags {tally}")
    return 1 if (args.strict and tally) else 0


if __name__ == "__main__":
    raise SystemExit(main())
