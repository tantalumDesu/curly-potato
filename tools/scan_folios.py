"""What the folio knockout takes, and what it should.

    python tools/scan_folios.py books.txt --max-pages 120
    FOLIO_GUARD=0 python tools/scan_folios.py books.txt --max-pages 120

The converter recognises bare page numbers by band alone: a digit word with
nothing beside it, in the top 6% or bottom 15% of the page. Books run tables
down into that band, so the knockout can delete a table's value column, which is
what happened to the PHB's Table 3-2 (21, 22 and 23 went, leaving holes). The
guard added in this round keeps a digit that repeats the digit above or below it
in the same horizontal slot at line pitch -- a column -- and this tool is how
that was measured before it was trusted.

Each page's struck digits are classified by rhythm:

* ``folio``   -- nothing else printed within +-20pt of it vertically: a real page number.
* ``table``   -- another bare digit of the same size in the same slot, within the band: a column.

With the guard on, only ``folio`` should ever be struck. A page reporting
``table`` digits while the guard is on means the guard is not firing; a page
reporting them with ``FOLIO_GUARD=0`` is the regression the guard prevents.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pdf2md import Options
from pdf2md import convert as C

DIGIT_RE = re.compile(r"\d{1,4}")
SLOT = 3.0  # points of horizontal overlap for "the same column"
PITCH = 20.0  # a row of a small-type table is never further apart than this


def classify(words, victim) -> str:
    """``folio`` or ``table``, from what is printed near ``victim``."""
    mid = (victim.top + victim.bottom) / 2.0
    for w in words:
        if w is victim or not DIGIT_RE.fullmatch(w.text.strip()):
            continue
        if min(w.x1, victim.x1) - max(w.x0, victim.x0) < -SLOT:
            continue
        other = (w.top + w.bottom) / 2.0
        if 0 < abs(other - mid) <= PITCH and abs(w.size - victim.size) <= 1.5:
            return "table"
    return "folio"


def scan_page(page, opts, height) -> tuple[Counter, list]:
    words = C._page_words(page, opts)[1]
    struck_ids = C._margin_number_sets(words, height)[0]
    tally = Counter()
    tableish = []
    for w in words:
        if id(w) not in struck_ids or not DIGIT_RE.fullmatch(w.text.strip()):
            continue
        kind = classify(words, w)
        tally[kind] += 1
        if kind == "table":
            tableish.append((w.text, round(w.x0, 1), round(w.top, 1)))
    return tally, tableish


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("listfile", type=Path, help="text file with one PDF filename per line")
    ap.add_argument("--pdf-dir", type=Path, default=Path("."))
    ap.add_argument("--max-pages", type=int, default=0, help="0 = whole book")
    ap.add_argument("--show", type=int, default=8, help="pages of table digits to print")
    args = ap.parse_args(argv)

    guard = os.environ.get("FOLIO_GUARD", "1") != "0"
    if not guard:
        C._in_digit_column = lambda w, rows, reach=None: False
    print(f"folio guard: {'ON' if guard else 'OFF'}")

    import pdfplumber

    opts = Options()
    grand = Counter()
    worst: list[tuple[int, str, list]] = []
    for line in args.listfile.read_text().splitlines():
        name = line.strip()
        if not name:
            continue
        pdf = args.pdf_dir / name
        try:
            with pdfplumber.open(str(pdf)) as doc:
                pages = doc.pages if not args.max_pages else doc.pages[: args.max_pages]
                tally = Counter()
                for page in pages:
                    height = float(page.height)
                    t, tableish = scan_page(page, opts, height)
                    tally.update(t)
                    if tableish:
                        worst.append((len(tableish), page.page_number, name))
                        worst.sort(key=lambda x: -x[0])
                        worst[:] = worst[: args.show]
        except OSError as exc:
            print(f"FAILED {name}: {exc}", file=sys.stderr)
            continue
        grand.update(tally)
        print(f"{name:>38}  folio {tally['folio']:>5}   table-ish {tally['table']:>5}")

    print(f"\nTOTAL folio {grand['folio']}   table-ish {grand['table']}")
    if grand["table"]:
        print("worst pages (table digits struck as page numbers):")
        for n, pno, name in worst:
            print(f"   {name} page {pno}: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
