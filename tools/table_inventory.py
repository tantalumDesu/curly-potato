"""Count the tables a book emits, and what shape each one has.

    python tools/table_inventory.py md/*.md --json build/inv.json

The point is the *diff*, not the numbers: a change to the table heuristics is
judged by which tables appeared, vanished, or changed column count. Read with
the page markers on (``Options(page_markers=True)``), so a record names the page
it came from, and with the rendered image to decide whether the change was the
one being asked for. Nothing here knows what a table should look like; it only
makes "the corpus changed" cheap enough that it gets checked on every run.

Each record::

    {"page": 31, "cols": 16, "rows": 21, "header": "Level|Base|...", "first": "1st|+0|..."}

``rows`` excludes the separator line and counts the header as a row.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

PAGE_RE = re.compile(r"<!-- page (\d+) -->")
SEP_RE = re.compile(r"^\|[\s:|-]+\|$")


def inventory_markdown(text: str) -> list[dict]:
    """Tables in one converted document, in reading order."""
    out: list[dict] = []
    page = 0
    block: list[str] = []

    def flush() -> None:
        if not block:
            return
        rows = [ln for ln in block if not SEP_RE.match(ln.strip())]
        cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
        widths = {len(c) for c in cells}
        cols = max(widths) if widths else 0
        head = cells[0] if cells else []
        body = cells[1:] if len(cells) > 1 else []
        out.append(
            {
                "page": page,
                "cols": cols,
                "rows": len(cells),
                "header": "|".join(head),
                "first": "|".join(body[0]) if body else "",
                "ragged": len(widths) > 1,
            }
        )
        block.clear()

    for line in text.split("\n"):
        m = PAGE_RE.search(line)
        if m:
            flush()
            page = int(m.group(1))
        elif line.startswith("|"):
            block.append(line)
        else:
            flush()
    flush()
    return out


def _one(path: Path) -> tuple[str, list[dict]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return path.name, inventory_markdown(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("books", nargs="+", type=Path)
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--pages", default="", help="report these pages only, e.g. 31,35")
    args = ap.parse_args(argv)
    only = {int(p) for p in re.split(r"[,\s]+", args.pages) if p}

    if args.workers > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            results = list(pool.map(_one, args.books))
    else:
        results = [_one(p) for p in args.books]

    data: dict[str, list[dict]] = {}
    total = 0
    for name, recs in results:
        data[name] = recs
        total += len(recs)
        if only:
            show = [r for r in recs if r["page"] in only]
            if show:
                print(f"--- {name}")
                for r in show:
                    print(f"  p{r['page']:>4} {r['rows']:>3}x{r['cols']:>2} "
                          f"{r['header'][:70]}")
        else:
            print(f"{name:>34}  {len(recs):>4} tables")
    print(f"{'TOTAL':>34}  {total:>4} tables")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(data, indent=1), encoding="utf-8")
        print(f"wrote {args.json}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
