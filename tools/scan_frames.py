"""How much of the corpus is governed by structure the PDF already draws?

The remaining defect classes are all decisions the converter makes from word
positions alone: whether a line above a grid is a caption or a header row,
whether two text lines are one printed row or two rows, whether a wide grid is
one table or three blocks that disagree about where their rows start. Many of
these books draw the answer: rules, bars and boxes in the content stream.

This scans the PDFs only - no markdown, no converter - and reports what the
drawn structure says, so the payoff of a frame-aware pass can be measured
before any of it is trusted. Run:

    python tools/scan_frames.py PDF... [--pages N]

Per book it reports:

  framed     pages that draw >=3 horizontal edges in one x-range (a ruled region)
  pitch2x    of those, pages whose edge pitch is ~2x the text line pitch, i.e.
             printed cells hold two text lines: rows the word model splits
  tall-head  framed regions whose first band is taller than its successors: the
             print itself marks a header band
  caption-out  table captions (Table N-N:) whose ink lies outside every drawn
             region: they are titles, not header cells
  caption-in   the same, inside a region (then a caption may really be a header)
"""

import argparse
import re
import statistics
import sys
from collections import Counter, defaultdict

import pdfplumber

EDGE_TOL = 1.5      # a horizontal edge: top and bottom within this
MIN_EDGES = 3       # a drawn region needs at least this many edges
PITCH_TOL = 0.35    # relative slack for "pitch is about 2x the line pitch"
CAPTION_RE = re.compile(r"^[Tt]able\s+\d+(?:[-\u2010\u2013\u2014]\u2006?\d+)?\s*[:.]?")


def edges(page):
    """Horizontal edges from stroked lines and from filled rect borders."""
    out = []
    for o in list(page.lines) + list(page.rects) + list(page.curves):
        x0, x1 = float(o["x0"]), float(o["x1"])
        top, bot = float(o["top"]), float(o["bottom"])
        if bot - top <= EDGE_TOL and x1 - x0 > 30:
            out.append((x0, x1, (top + bot) / 2))
        elif o.get("fill") and x1 - x0 > 30:
            # A filled bar is a band, and both of its sides are edges.
            out.append((x0, x1, top))
            out.append((x0, x1, bot))
    return out


def regions(hs):
    """Group edges into drawn regions by overlapping x-ranges."""
    groups = []
    for x0, x1, y in sorted(hs, key=lambda e: e[2]):
        for g in groups:
            if x0 < g["x1"] and x1 > g["x0"]:
                g["x0"], g["x1"] = min(g["x0"], x0), max(g["x1"], x1)
                g["ys"].append(y)
                break
        else:
            groups.append({"x0": x0, "x1": x1, "ys": [y]})
    return [g for g in groups if len(g["ys"]) >= MIN_EDGES]


def line_pitch(words):
    tops = sorted({round(w["top"], 1) for w in words})
    gaps = [b - a for a, b in zip(tops, tops[1:]) if 3.0 < b - a < 22.0]
    return statistics.median(gaps) if len(gaps) >= 4 else 0.0


def scan(pdf_path, max_pages=0, batch=16):
    """Scan a book, reopening it every ``batch`` pages.

    pdfplumber keeps every interpreted page's resolved objects alive, which is
    tens of megabytes a page on these books: a single long-lived document
    instance is OOM-killed before it can print anything (measured on the 41-book
    run). The converter works around this the same way (_EXTRACT_BATCH).
    """
    c = Counter()
    with pdfplumber.open(pdf_path) as probe:
        total = len(probe.pages)
    limit = min(total, max_pages) if max_pages else total
    for start in range(1, limit + 1, batch):
        with pdfplumber.open(pdf_path) as pdf:
            for number in range(start, min(start + batch, limit + 1)):
                c.update(_scan_page(pdf.pages[number - 1]))
    return c


def _scan_page(page):
    c = Counter()
    if True:
            hs = edges(page)
    regs = regions(hs)
    if not regs:
        return c
    words = page.extract_words(x_tolerance=1.5)
    lp = line_pitch(words)
    if lp <= 0:
        return c
    c["pages"] += 1
    for r in regs:
        ys = sorted(r["ys"])
        pitch = statistics.median([b - a for a, b in zip(ys, ys[1:]) if b - a > 2])
        if not pitch:
            continue
        c["regions"] += 1
        if abs(pitch - 2 * lp) / (2 * lp) <= PITCH_TOL:
            c["pitch2x"] += 1
        head = ys[1] - ys[0]
        if head > 1.5 * pitch:
            c["tall_head"] += 1
    # Captions: "Table 3-25:" arrives as separate words, so lines are
    # reassembled before matching, and the whole line's ink decides
    # whether the drawn structure contains it.
    rows = defaultdict(list)
    for w in words:
        rows[round(w["top"], 1)].append(w)
    for top, ws in rows.items():
        ws.sort(key=lambda w: w["x0"])
        text = " ".join(w["text"] for w in ws)
        if not CAPTION_RE.match(text):
            continue
        x0, x1 = ws[0]["x0"], ws[-1]["x1"]
        inside = any(
            r["x0"] - 4 <= x0 and x1 <= r["x1"] + 4
            and min(r["ys"]) - 4 <= top <= max(r["ys"]) + 4
            for r in regs
        )
        c["caption_in" if inside else "caption_out"] += 1
        c["captions"] += 1
    return c


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdfs", nargs="+")
    ap.add_argument("--pages", type=int, default=0, help="limit pages per book (0 = all)")
    args = ap.parse_args()

    tot = Counter()
    for name in args.pdfs:
        c = scan(name, args.pages)
        tot.update(c)
        framed = c["pages"]
        print(
    f"{name[:30]:30} framed={framed:4}"
    f"  regions={c['regions']:5}  pitch2x={c['pitch2x']:5}"
    f"  tall-head={c['tall_head']:4}  captions out/in={c['caption_out']}/{c['caption_in']}"
        )
    print(
        f"\nTOTAL: {tot['pages']} pages draw a ruled region, {tot['regions']} regions, "
        f"{tot['pitch2x']} with cells ~2 text lines tall, {tot['tall_head']} with a taller "
        f"first band; captions outside every drawn region: {tot['caption_out']},"
        f" inside: {tot['caption_in']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
