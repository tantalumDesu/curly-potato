"""Score a converter build against the ground-truth pages we have read.

The corpus gate says whether output changed. This says whether it got *right*,
on the nine pages in ``tests/shape_expectations.json`` whose printed shape was
read off the rendered page. Each page is scored on its printed column shape
(and, where the page prints a header, on the header labels), and the score is a
number that can go up and down - which a byte diff is not.

    python tools/shape_score.py                       # default build
    python tools/shape_score.py --options table_seam=1
    python tools/shape_score.py --pages               # per-page report
    python tools/shape_score.py --md build/candidate  # a pre-built marked corpus

Books are converted page-marked and serially (the seam stitcher is
order-dependent). Needs the PDFs in the repository root; without them the tool
leaves the pages unscored rather than passing them.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import shape_oracle as so  # noqa: E402

from pdf2md import Options, convert_pdf  # noqa: E402


def _options(spec: str) -> dict:
    out = {"page_markers": True, "workers": 1}
    for part in (spec or "").split(","):
        if not part.strip():
            continue
        name, _, value = part.partition("=")
        if value.lower() in ("1", "true", "yes", "on"):
            out[name.strip()] = True
        elif value.lower() in ("0", "false", "no", "off"):
            out[name.strip()] = False
        else:
            out[name.strip()] = value if not value.isdigit() else int(value)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--options", default="", help="e.g. table_seam=1")
    ap.add_argument("--md", type=Path, default=None,
                    help="a pre-built marked corpus directory to score instead of converting")
    ap.add_argument("--pages", action="store_true", help="print each page's result")
    args = ap.parse_args(argv)

    books = sorted({e["book"] for e in so.load_expectations()})
    conv: dict[str, str] = {}
    for book in books:
        if args.md is not None:
            path = args.md / f"{book}.md"
            if path.is_file():
                conv[book] = path.read_text(encoding="utf-8")
            continue
        pdf = ROOT / f"{book}.pdf"
        if pdf.is_file():
            conv[book] = convert_pdf(pdf, Options(**_options(args.options)))
        else:
            print(f"shape_score: {pdf.name} is not present; its pages stay unscored")
    results = so.score_build(conv)
    matched, total = so.tally(results)
    if args.pages:
        for r in results:
            print(f"  {'ok ' if r['ok'] else 'BAD'} {r['book']} p{r['page']}: {r['why']}")
    print(f"shape score: {matched}/{total}  options={args.options or 'default'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
