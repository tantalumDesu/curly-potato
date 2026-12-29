#!/usr/bin/env python3
"""Audit the page-column split of every page of a list of books.

The converter decides a page's column layout once, in ``layout.detect_gutter``,
by looking for a band in the middle of the page that no text row crosses. That
decision is upstream of every table rule: when it is wrong the page's two prose
columns are read as one stream, sentences from opposite sides of the page are
glued into one line, and the borderless-table reader sees the column gap as a
table column and fabricates a header out of two unrelated sentences.

This tool judges that decision with a method of its own rather than the
converter's. ``_find_gutter`` asks *where is there no ink*; this asks *where does
the ink stop* — where many rows end and many rows begin at the same pair of
x-positions. A word space inside a column has no such pile-up, because its
position differs in every line.

Each page is recorded three ways: what the converter's band search found, what
the edge-seam fallback added to it, and what this tool's independent seam
estimate says. One pass therefore counts the pages the fallback rescues, the
pages it still misses, and any page it split that this tool cannot back up.

Usage:
    python tools/audit_columns.py PDF_DIR [--out RECORDS.tsv] [--limit N]

Runs one book per process, single-threaded, so the words handed to
``detect_gutter`` are exactly what a normal run hands it. Keep --workers low: a
book converts in memory and several at once will exhaust a small machine.
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import sys
from pathlib import Path
from typing import Optional

from pdf2md import Options, convert_pdf
from pdf2md import layout as L

EDGE_TOL = 1  # points of jitter two rows' same edge may differ by and still agree
MIN_SEAM = 3.0  # narrowest gutter an edge pair can be
MAX_SEAM = 40.0  # widest
EDGE_SHARE = 0.30  # share of rows that must align on both sides to believe a seam


def _fmt(gutter: Optional[tuple[float, float]]) -> str:
    return "-" if gutter is None else f"{gutter[0]:.0f}-{gutter[1]:.0f}"


def _row_runs(words: list) -> dict[int, list[tuple[float, float]]]:
    """Merged x-intervals per text row (2pt buckets), as ``_find_gutter`` groups."""
    rows: dict[int, list] = {}
    for w in words:
        rows.setdefault(L._row_of(w), []).append(w)
    out: dict[int, list[tuple[float, float]]] = {}
    for row, ws in rows.items():
        ws.sort(key=lambda w: w.x0)
        merged: list[list[float]] = []
        for w in ws:
            if merged and w.x0 <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], w.x1)
            else:
                merged.append([w.x0, w.x1])
        out[row] = [(a, b) for a, b in merged]
    return out


def _crossed(runs: dict[int, list[tuple[float, float]]], x: float) -> int:
    return sum(1 for iv in runs.values() if any(a <= x < b for a, b in iv))


def _spread(hist: dict[int, set]) -> dict[int, int]:
    """Count rows aligned at each position, carrying each edge to its neighbours."""
    out: dict[int, int] = {}
    for k, rows in hist.items():
        for x in range(k - EDGE_TOL, k + EDGE_TOL + 1):
            out[x] = max(out.get(x, 0), len(rows))
    return out


def _best_seam(words: list) -> dict:
    """The page's most likely column seam, found by edge alignment alone."""
    if len(words) < 8:
        return {}
    x0 = min(w.x0 for w in words)
    x1 = max(w.x1 for w in words)
    width = x1 - x0
    if width <= 0:
        return {}
    runs = _row_runs(words)
    n = len(runs)
    lo, hi = x0 + 0.3 * width, x0 + 0.7 * width
    tolerance = max(1, int(0.10 * n))
    need = max(4, int(EDGE_SHARE * n))

    ends: dict[int, set] = {}
    starts: dict[int, set] = {}
    for row, iv in runs.items():
        for prev, nxt in zip(iv, iv[1:]):
            if not MIN_SEAM <= nxt[0] - prev[1] <= MAX_SEAM:
                continue
            for which, x in ((0, prev[1]), (1, nxt[0])):
                if not lo - EDGE_TOL <= x <= hi + EDGE_TOL:
                    continue
                bucket = round(x)
                (ends if which == 0 else starts).setdefault(bucket, set()).add(row)
    end_n, start_n = _spread(ends), _spread(starts)

    best: Optional[tuple[int, float]] = None
    seam_a = seam_b = 0
    for a, ca in end_n.items():
        if ca < need or not lo - 1 <= a <= hi + 1:
            continue
        for b in range(a + int(MIN_SEAM), min(a + int(MAX_SEAM) + 1, int(hi) + 1)):
            cb = start_n.get(b, 0)
            if cb < need or _crossed(runs, (a + b) / 2.0) > tolerance:
                continue
            align = min(ca, cb)
            if best is None or (align, b - a) > best:
                best = (align, float(b - a))
                seam_a, seam_b = a, b
    if best is None:
        return {}
    align, seam_w = best
    return {
        "seam": f"{seam_a}-{seam_b}",
        "width": round(seam_w, 1),
        "cross": _crossed(runs, (seam_a + seam_b) / 2.0),
        "rows": n,
        "align": align,
        "share": round(align / max(n, 1), 2),
    }


def _records(path: Path) -> list[dict]:
    """Convert one book with ``detect_gutter`` wrapped, returning per-page records."""
    records: list[dict] = []
    seen: list[int] = []
    real = L.detect_gutter
    real_seam = L._seam_gutter
    import pdf2md.convert as C

    real_layout = C._layout_page

    def layout_hook(pr, *args, **kwargs):
        seen.append(pr.page.number)  # the gutter search runs inside this page
        return real_layout(pr, *args, **kwargs)

    def hook(words, min_gap: float = 12.0):
        band = _band_only(words, real, real_seam, min_gap)
        elected = real(words, min_gap)
        info = _best_seam(list(words))
        info["band"] = _fmt(band)
        info["gutter"] = _fmt(elected)
        # Pages with no body text never reach the layout stage, so a call counter
        # drifts off the real page number: take it from the page being laid out.
        info["page"] = seen[-1] if seen else len(records) + 1
        info["book"] = path.stem
        records.append(info)
        return elected

    L.detect_gutter = hook
    C.detect_gutter = hook
    C._layout_page = layout_hook
    try:
        convert_pdf(path, Options(workers=1, page_markers=False))
    except Exception as exc:  # a broken book must not stop the audit
        return [{"book": path.stem, "error": f"{type(exc).__name__}: {exc}"}]
    finally:
        L.detect_gutter = real
        L._seam_gutter = real_seam
        C.detect_gutter = real
        C._layout_page = real_layout
    return records


def _band_only(words, real, real_seam, min_gap: float):
    """What ``detect_gutter`` finds with the edge-seam fallback switched off."""
    L._seam_gutter = lambda ws: None
    try:
        return real(words, min_gap)
    finally:
        L._seam_gutter = real_seam


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdf_dir", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="TSV of raw per-page records")
    ap.add_argument("--limit", type=int, default=0, help="audit only the first N books")
    ap.add_argument("--workers", type=int, default=2, help="books in parallel (0 = all CPUs)")
    args = ap.parse_args(argv)

    books = sorted(args.pdf_dir.glob("*.pdf"))
    if args.limit:
        books = books[: args.limit]
    if not books:
        print(f"no PDFs in {args.pdf_dir}", file=sys.stderr)
        return 2

    nproc = args.workers or min(len(books), mp.cpu_count())
    with mp.Pool(nproc) as pool:
        chunks = pool.map(_records, books)
    rows = [r for chunk in chunks for r in chunk]

    errs = [r for r in rows if "error" in r]
    pages = [r for r in rows if "error" not in r]
    n = max(len(pages), 1)
    band_split = [r for r in pages if r["band"] != "-"]
    rescued = [r for r in pages if r["band"] == "-" and r["gutter"] != "-"]
    unsplit = [r for r in pages if r["gutter"] == "-"]
    missed = [
        r
        for r in unsplit
        if r.get("rows", 0) >= 10
        and r.get("cross", 99) <= max(1, int(0.10 * r["rows"]))
        and r.get("share", 0) >= EDGE_SHARE
    ]
    unbacked = [r for r in rescued if r.get("share", 0) < EDGE_SHARE]

    print(f"books            {len(books)}   errors {len(errs)}")
    print(f"pages            {len(pages)}")
    print(f"band search split      {len(band_split):>6} ({len(band_split) / n:.1%})")
    print(f"edge-seam rescue       {len(rescued):>6} ({len(rescued) / n:.1%})")
    print(f"left one column        {len(unsplit):>6} ({len(unsplit) / n:.1%})")
    print(f"  still unsplit, strong seam (MISSED): {len(missed)}")
    print(f"  rescued without edge evidence:       {len(unbacked)}")
    for label, group in (("rescued by the fallback", rescued), ("still missed", missed)):
        if not group:
            continue
        by: dict[str, int] = {}
        for r in group:
            by[r["book"]] = by.get(r["book"], 0) + 1
        print(f"\n{label}: {len(group)} pages, by book:")
        for b, c in sorted(by.items(), key=lambda kv: -kv[1])[:30]:
            print(f"  {c:>4}  {b}")
        print("  strongest examples:")
        for r in sorted(group, key=lambda r: -r.get("share", 0))[:12]:
            print(
                f"    {r['book']} p{r['page']:<4} seam={r.get('seam', '-'):<9} "
                f"w={r.get('width', '-'):<5} rows={r.get('rows', '-'):<3} "
                f"cross={r.get('cross', '-'):<2} share={r.get('share', '-')}"
            )
    for e in errs[:8]:
        print(f"  error {e['book']}: {e['error']}", file=sys.stderr)

    if args.out:
        cols = ["book", "page", "band", "gutter", "seam", "width",
                "rows", "cross", "align", "share"]
        with args.out.open("w", encoding="utf-8") as fh:
            fh.write("\t".join(cols) + "\n")
            for r in pages:
                fh.write("\t".join(str(r.get(c, "-")) for c in cols) + "\n")
        print(f"\nrecords -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
