#!/usr/bin/env python3
"""Audit emitted tables against the page that produced them.

The count-based checks in this folder measure whether a table is *consistent*: a
grid with no ragged rows, no prose glued into data, a header of the right length.
None of them asks the harder question, which is whether the table is *supported*
by the page it came from. The *Cityscape* tables that pass every one of those
counts are still wrong, and wrong in ways the counts are blind to:

  * one emitted column holds two printed columns, so `| d% Encounter | Number CR |`
    stands where the page prints five columns - *Cityscape* p145, 52x3, fill 1.00;
  * one header cell swallows the names of two columns, so the header no longer
    says what its columns hold;
  * section subtitles inside a table ("SKILLS", "WEAPONS") become a header row or
    a row of the grid;
  * merged cells leave claimed-but-empty holes a markdown reader cannot see;
  * a paragraph beside a table is taken as the table's header.

Two classes this folder might be expected to catch are deliberately *not* checked,
because attempts at them measured as false-positive generators: rows split in two
by a periodicity in the drawing (the books stripe every *other* row, so a period
says nothing about row height) and ink continuing past the table's own edge (that
is the adjacent page column of a two-column book, 150 times over on the *Player's
Handbook*). See `tools/README.md`.

So this tool runs the real converter and captures every ``TableBlock`` a page
layout returns, then tests each one against its own claimed geometry plus the
drawn structure of its page. A table that passes all of it is not necessarily
correct - but a table that fails one of these is definitely not the table the
page printed.

Checks
------
  fused_blocks     the table spans a page gutter and the page draws >= 2 ruled
                   blocks inside its x-range: the print says several tables, the
                   reader emitted one
  split_column     an emitted column whose cells hold two values separated by the
                   same gap in most rows: a printed boundary the reader missed,
                   so | 01-02 Allip | 1 3 | stands where the page prints 5 columns
  glued_header     a header cell whose ink crosses a column edge the data rows
                   respect: two column names merged into one cell
  subtitle_row     a data row with exactly one value in a multi-column table
  dead_column      a column claimed by the grid and filled in no row
  thin_fill        a claimed grid mostly empty (rowspan/colspan holes)
  nested           a cell's bbox swallows a sibling's: the grid is a lie
  prose_header     a header full of prose words: a paragraph emitted as a table

Usage
-----
    python tools/audit_irregular.py PDF... [--json OUT] [--max-per-book N]

Runs single-process: the capture hook lives in this process, and the converter's
parallel path calls ``_layout_page`` inside a worker, where this hook cannot see
it. That is the cost of auditing the reader's claims instead of the markdown's.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import statistics
import sys
from pathlib import Path

from pdf2md import Options, convert_pdf
from pdf2md import convert as C
from pdf2md.frames import Frames
from pdf2md.text import render_line

SUBTITLE = re.compile(r"^[A-Z][A-Z0-9 ,/(&'\u2013.\-]{3,}$|^[IVX]{1,5}$|^\d{1,3}$")
SENTENCE = re.compile(r"\b(" + "|".join(
    r"the|and|of|to|a|an|in|is|are|as|for|with|that|this|be|by|or|you|your|it|its|from|can"
) + r")\b", re.I)
LOW_WORDS = {"the", "and", "of", "to", "a", "in", "is", "as", "for", "with", "that", "by",
             "you", "your", "it", "its", "from", "can", "be", "are", "or", "an"}
# A page gutter this wide means the ink on either side belongs to different
# blocks, whatever the reader decided to call them.
GUTTER = 20.0


def _line_pitch(words):
    """Median baseline spacing of a page's text lines: the unit of one row."""
    tops = sorted({round(w.top / 2.0) * 2.0 for w in words})
    deltas = [b - a for a, b in zip(tops, tops[1:]) if 6.0 <= b - a <= 18.0]
    return statistics.median(deltas) if deltas else 0.0


def _clusters(values, tol=4.0):
    """[(centre, count)] for values grouped within tol, left to right."""
    groups = []
    for v in sorted(values):
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [(sum(g) / len(g), len(g)) for g in groups]


def _cell_text(cell):
    if cell is None:
        return ""
    return " ".join(render_line(ln) for ln in cell.lines if ln.words).strip()


def _filled(tb):
    return [[_cell_text(c) for c in row] for row in tb.grid]


def _interior_edges(tb):
    """x positions of the column boundaries the data rows respect."""
    first = 1 if tb.has_header else 0
    edges = []
    for c in range(tb.ncols - 1):
        right, left = [], []
        for r in range(first, tb.nrows):
            row = tb.grid[r]
            a = row[c] if c < len(row) else None
            b = row[c + 1] if c + 1 < len(row) else None
            if a is not None and not a.empty:
                right.append(a.bbox[2])
            if b is not None and not b.empty:
                left.append(b.bbox[0])
        if len(right) >= 2 and len(left) >= 2:
            edges.append((statistics.median(right) + statistics.median(left)) / 2.0)
    return edges


def audit_table(tb, frames, pitch, words):
    """Reasons this table is not supported by the page that produced it."""
    reasons = []
    x0, y0, x1, y1 = tb.bbox
    nrows, ncols = tb.nrows, tb.ncols
    filled = _filled(tb)

    # --- nested: a cell that contains a sibling ---
    boxes = [c.bbox for row in tb.grid for c in row if c is not None and not c.empty]
    for a in boxes:
        for b in boxes:
            if a is b:
                continue
            aw, ah = a[2] - a[0], a[3] - a[1]
            bw, bh = b[2] - b[0], b[3] - b[1]
            if aw > bw * 1.6 and ah > bh * 1.6 and b[0] >= a[0] - 1 and b[2] <= a[2] + 1 \
                    and b[1] >= a[1] - 1 and b[3] <= a[3] + 1:
                reasons.append("nested")
                break
        if "nested" in reasons:
            break

    # --- fused_blocks: a gutter inside the table, ruled blocks either side ---
    if ncols >= 3 and tb.detector != "frame":
        col_x = []
        for c in range(ncols):
            xs = [tb.grid[r][c].bbox[0] for r in range(nrows)
                  if c < len(tb.grid[r]) and tb.grid[r][c] is not None and not tb.grid[r][c].empty]
            if xs:
                col_x.append(statistics.median(xs))
        gutters = [b - a for a, b in zip(col_x, col_x[1:]) if b - a > GUTTER]
        if len(gutters) >= 2 and len(frames.covering(x0, x1, y0, y1)) >= 2:
            reasons.append("fused_blocks")

    # --- thin_fill: holes the merge geometry leaves behind ---
    fill = tb.fill_ratio()
    if nrows * ncols >= 12 and fill < 0.80:
        reasons.append("thin_fill")

    # --- dead_column: claimed by the grid, filled by nobody ---
    if ncols >= 2 and nrows >= 3:
        for c in range(ncols):
            if not any(filled[r][c] for r in range(min(nrows, len(filled))) if c < len(filled[r])):
                reasons.append("dead_column")
                break

    # --- subtitle_row: a lone label spanning a multi-column grid ---
    if ncols >= 3 and nrows >= 3:
        runs = 0
        for r in range(1, min(nrows, len(filled))):
            vals = [t for t in filled[r] if t]
            if len(vals) == 1 and SUBTITLE.match(vals[0]) and len(vals[0]) <= 40:
                runs += 1
        if runs:
            reasons.append("subtitle_row")

    # --- prose_header: a paragraph, emitted as a table ---
    if tb.has_header and ncols >= 3:
        head = " ".join(filled[0])
        toks = [t for t in re.findall(r"[A-Za-z']+", head) if t]
        low = sum(1 for t in toks if t.lower() in LOW_WORDS)
        if len(toks) >= 8 and low >= 4 and (low / max(1, len(toks))) > 0.25:
            reasons.append("prose_header")

    # --- split_column: an emitted column that is really two ---
    # The page prints a boundary the reader never found, so every cell of the
    # column holds two values with a gap in them. One such cell proves nothing
    # ("Lawful good" is two words); the same gap at the same x in most rows is a
    # printed column edge, and the values on either side belong to columns of
    # their own. Cityscape p145 emits 3 columns where the page prints 5, and its
    # roll table reads | 01-02 Allip | 1 3 | 3 |.
    if nrows >= 4:
        for c in range(ncols):
            cuts, cells = [], 0
            for r in range(nrows):
                cell = tb.grid[r][c] if c < len(tb.grid[r]) else None
                if cell is None or cell.empty or cell.colspan > 1:
                    continue
                cells += 1
                for ln in cell.lines:
                    ws = sorted(
                        (w for w in ln.words if (w.text or "").strip()), key=lambda w: w.x0
                    )
                    # A printed column gap, not a wide space between words:
                    # 10pt is about three spaces at these sizes, and measured
                    # intra-cell word spacing in the same cells runs 3-6pt.
                    for a, b in zip(ws, ws[1:]):
                        if b.x0 - a.x1 >= 10.0:
                            cuts.append((a.x1 + b.x0) / 2.0)
            if cells >= 4 and [
                g for g in _clusters(cuts) if g[1] >= max(3, int(0.55 * cells))
            ]:
                reasons.append("split_column")
                break

    # --- glued_header: one header cell holding two column names ---
    # "d% Encounter", "Number CR", "Base Attack Level": the printed header has a
    # column the grid does not, so two names land in one cell and GFM renders a
    # clean table with a meaningless header. Flag the cell whose ink crosses a
    # boundary the data rows respect, with a real gap at that crossing - the
    # boundary the rest of the table honours and this cell does not.
    if tb.has_header and ncols >= 3:
        edges = _interior_edges(tb)
        for j, cell in enumerate(tb.grid[0]):
            if cell is None or cell.empty or cell.colspan > 1:
                continue
            xs = sorted(w.x0 for ln in cell.lines for w in ln.words if (w.text or "").strip())
            nxt = tb.grid[0][j + 1] if j + 1 < ncols else None
            for e in edges:
                left = [x for x in xs if x < e - 1.0]
                right = [x for x in xs if x >= e + 1.0]
                if not left or not right:
                    continue
                if (min(right) - max(left)) < 2.0:
                    continue
                # A name merely wider than a narrow column is normal: it is only
                # a merge when the ink past the edge lines up with what the next
                # data column actually holds, i.e. it is standing in its place.
                if nxt is None or nxt.empty:
                    continue
                if min(right) >= nxt.bbox[0] - 2.0:
                    reasons.append("glued_header")
                    break
            if "glued_header" in reasons:
                break
    return reasons


def collect(pdf_path, max_pages=0):
    """(page, TableBlock, frames, pitch, words) for every emitted table.

    ``table_frames=True`` makes the extraction worker build the page's drawn
    regions and carry them into ``_Page.frames`` as numbers - no pdfplumber page
    survives extraction here either, which is the point: the audit reads the same
    geometry the converter was allowed to see. Words come from ``_Page.words``,
    the page's whole filtered word list, so ink the reader assigned to a
    neighbouring block is still visible to ``outside_columns``.
    """
    out = []
    original = C._layout_page

    def spy(page_range, *args, **kwargs):
        layout = original(page_range, *args, **kwargs)
        if not max_pages or layout.number <= max_pages:
            page = page_range.page  # the _Page record; page_range is a slice view
            frames = getattr(page, "frames", None) or Frames(())
            words = list(getattr(page, "words", ()) or ())
            pitch = _line_pitch(words)
            for block in layout.blocks:
                if block.kind == "table" and getattr(block, "table", None) is not None:
                    out.append((layout.number, block.table, frames, pitch, words))
        return layout

    C._layout_page = spy
    try:
        convert_pdf(pdf_path, Options(workers=1, table_frames=True))
    finally:
        C._layout_page = original
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdfs", nargs="+")
    ap.add_argument("--json", default="", help="write every flagged table to this file")
    ap.add_argument("--pages", type=int, default=0, help="audit only the first N pages")
    ap.add_argument("--max-per-book", type=int, default=0, help="print at most N flagged tables")
    args = ap.parse_args(argv)

    all_flags = []
    for path in args.pdfs:
        file = Path(path)
        if not file.exists():
            print(f"missing: {file}", file=sys.stderr)
            continue
        found = collect(file, args.pages)
        flagged = []
        for number, tb, frames, pitch, words in found:
            reasons = audit_table(tb, frames, pitch, words)
            if not reasons:
                continue
            flagged.append({
                "book": file.name, "page": number, "reasons": sorted(set(reasons)),
                "ncols": tb.ncols, "nrows": tb.nrows, "detector": tb.detector,
                "header": tb.has_header, "fill": round(tb.fill_ratio(), 2),
                "bbox": [round(v, 1) for v in tb.bbox],
                "top_left": _cell_text(tb.grid[0][0]) if tb.grid and tb.grid[0] else "",
            })
        counts = collections.Counter(r for f in flagged for r in f["reasons"])
        shown = flagged[: args.max_per_book] if args.max_per_book else flagged
        pct = 100 * len(flagged) / max(1, len(found))
        print(f"\n{'=' * 66}\n{file.name}: {len(found)} tables audited, "
              f"{len(flagged)} SUSPECT ({pct:.1f}%)\n{'=' * 66}")
        if counts:
            print("  " + "  ".join(f"{k}:{v}" for k, v in counts.most_common()))
        for f in shown:
            print(f"  p{f['page']:<5} {'x'.join([str(f['nrows']), str(f['ncols'])]):<8} "
                  f"{f['detector']:<8} fill={f['fill']:<5} {','.join(f['reasons']):<24} "
                  f"{f['top_left'][:28]!r}")
        if args.max_per_book and len(flagged) > args.max_per_book:
            print(f"  ... {len(flagged) - args.max_per_book} more")
        all_flags.extend(flagged)

    if args.json:
        Path(args.json).write_text(json.dumps(all_flags, indent=1), encoding="utf-8")
        print(f"\nwrote {len(all_flags)} flagged tables to {args.json}")
    total = collections.Counter(r for f in all_flags for r in f["reasons"])
    print(f"\nTOTAL suspect tables: {len(all_flags)}")
    for k, v in total.most_common():
        print(f"  {k:<18} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
