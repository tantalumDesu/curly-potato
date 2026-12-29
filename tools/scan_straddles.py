#!/usr/bin/env python3
"""Find pages whose table rows cross the column gutter the page was split at.

`audit_columns.py` asks whether the converter found a gutter at all. This asks
the opposite question: given the gutter it used, how many of the page's text
rows carry ink *inside* it. Rows that ignore the band are a block wider than one
column - a page-width table - and if the conversion shows that block as two
tables, or cuts a sentence in it, the page needs the stitch.

Usage: python tools/scan_straddles.py PDF_DIR [--out TSV] [--pdf A.pdf ...]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pdf2md import layout as L
from pdf2md.convert import Options, _page_words

MIN_ROWS = 3  # a few overhanging words are not a block; rows of a table are


def scan(path: Path) -> list[tuple]:
    import pdfplumber

    opts = Options()
    out = []
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            _h, words, _f = _page_words(page, opts)
            if not words:
                continue
            gutter = L.detect_gutter(words)
            if gutter is None:
                continue
            lo, hi = gutter
            rows: dict[float, list] = {}
            for w in words:
                rows.setdefault(L._row_of(w), []).append(w)
            inside = [top for top, ws in rows.items()
                      if any(w.x1 > lo + 1.0 and w.x0 < hi - 1.0 for w in ws)]
            if not inside:
                continue
            # a cluster: rows within two lines of each other
            inside.sort()
            best, run = 1, 1
            for a, b in zip(inside, inside[1:]):
                run = run + 1 if b - a <= 14 else 1
                best = max(best, run)
            if best >= MIN_ROWS:
                out.append((i, best, len(rows), lo, hi))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dir", nargs="?", default=".")
    ap.add_argument("--out", default="")
    ap.add_argument("--pdf", action="append", default=[])
    args = ap.parse_args()
    root = Path(args.dir)
    pdfs = [Path(p) for p in args.pdf] if args.pdf else sorted(root.glob("*.pdf"))
    lines = []
    for pdf in pdfs:
        try:
            hits = scan(pdf)
        except Exception as exc:  # keep the survey going
            print(f"{pdf.name}: ERROR {exc}", file=sys.stderr)
            continue
        for page, rows, nrows, lo, hi in hits:
            lines.append(f"{pdf.stem}\t{page}\t{rows}\t{nrows}\t{lo:.0f}\t{hi:.0f}")
        print(f"{pdf.name}: {len(hits)} straddling pages", flush=True)
    if args.out:
        Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwrote {args.out or 'stdout'}: {len(lines)} pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
