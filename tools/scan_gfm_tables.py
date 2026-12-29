"""Scan a corpus of Markdown for structurally malformed tables.

Checks are syntax-only, so this runs on a corpus without the PDFs:

* GFM table rows must agree on their column count, and a table needs a
  separator row of dashes as its second line. A row whose cell count differs
  renders as literal text or shifts every value one column over.
* A GFM table with a single data row is a fragment, not a table.
* A row of three or more long cells of which two read mid-sentence (lowercase
  start, no stop) is a wrapped paragraph cut up by the column edges and glued
  to the bottom of a table.
* HTML tables are counted, together with any ``<th>`` inside them. The
  renderer emits ``<th>`` only when a header was detected, so the count is a
  cheap way to watch header promotion move between builds.

Word-loss audits cannot catch any of this: a table split in the wrong place,
or a data row promoted to the header, keeps every word.

Usage:
    python tools/scan_gfm_tables.py DIR [DIR ...]
"""

import re
import sys
from collections import Counter
from pathlib import Path

SEP_RE = re.compile(r"^\|(\s*:?-{2,}:?\s*\|)+\s*$")
ROW_RE = re.compile(r"^\|.*\|$", re.DOTALL)


def cells(line: str) -> int:
    """Number of cells in a GFM row, counting escaped pipes as content."""
    return len(re.findall(r"(?<!\\)\|", line)) - 1


def prose_cells(line: str) -> int:
    """Cells of a row holding four or more words: prose, not a table value.

    A real row puts its sentence-length text in one column (Special, Notes).
    When three or more cells of a row are long, the row is a wrapped paragraph
    that was cut by the column edges - prose glued to the bottom of a table.
    """
    body = line.strip().strip("|")
    return sum(1 for cell in body.split("|") if len(cell.split()) >= 4)


def scrambled_cells(line: str) -> int:
    """Cells that read as the middle of a sentence: lowercase start, no stop.

    Variant stat tables legitimately hold long text in every column ("Speed: |
    20 ft. (4 squares), fly 40 ft. |"), so length alone is not evidence. A
    paragraph cut by the column edges leaves cells that begin mid-sentence and
    end mid-sentence, which no printed value does.
    """
    body = line.strip().strip("|")
    out = 0
    for cell in body.split("|"):
        text = cell.strip()
        if len(text.split()) >= 2 and text[0].islower() and text[-1] not in ".!?)\u2026\u2014":
            out += 1
    return out


def scan_file(path: Path) -> tuple[Counter, list[str]]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    stats: Counter = Counter()
    issues: list[str] = []
    i = 0
    while i < len(lines):
        if not ROW_RE.match(lines[i]):
            if lines[i].strip() == "<table>":
                stats["html_tables"] += 1
                j, block = i, []
                while j < len(lines) and "</table>" not in lines[j]:
                    block.append(lines[j])
                    j += 1
                stats["html_th"] += sum(ln.count("<th") for ln in block)
                i = j
            i += 1
            continue
        # A GFM table: consecutive pipe rows.
        j = i
        while j < len(lines) and ROW_RE.match(lines[j]):
            j += 1
        table = lines[i:j]
        stats["gfm_tables"] += 1
        if len(table) < 3:
            issues.append(f"{path.name}:{i + 1}: GFM table with {len(table)} line(s)")
        elif not SEP_RE.match(table[1]):
            issues.append(f"{path.name}:{i + 1}: GFM table has no separator row")
        else:
            width = cells(table[0])
            if width < 1:
                issues.append(f"{path.name}:{i + 1}: empty GFM header row")
            sep = cells(table[1])
            if sep != width:
                # Worth its own counter, because it is worse than a bad data row:
                # GFM parses no table at all when the delimiter row disagrees with
                # the header, so the block renders as a line of literal pipes.
                issues.append(
                    f"{path.name}:{i + 2}: GFM separator declares {sep} cells, "
                    f"header {width} (GFM renders no table)"
                )
                stats["gfm_bad_separator"] += 1
            bad = [
                (i + 1 + k, cells(ln))
                for k, ln in enumerate(table)
                if k != 1 and cells(ln) != width
            ]
            for at, got in bad:
                issues.append(
                    f"{path.name}:{at}: GFM row has {got} cells, table declares {width}"
                )
                stats["gfm_bad_rows"] += 1
            stats["gfm_columns"] += width
            stats["gfm_data_rows"] += len(table) - 2
            for k, ln in enumerate(table[2:]):
                if prose_cells(ln) >= 3 and scrambled_cells(ln) >= 2:
                    stats["gfm_prose_rows"] += 1
                    issues.append(
                        f"{path.name}:{i + 3 + k}: row reads as wrapped prose "
                        f"({prose_cells(ln)} long cells, {scrambled_cells(ln)} mid-sentence)"
                    )
        i = j
    return stats, issues


def main() -> int:
    dirs = [Path(a) for a in sys.argv[1:]] or [Path("md")]
    total: Counter = Counter()
    issues: list[str] = []
    for d in dirs:
        files = sorted(d.glob("*.md")) if d.is_dir() else [d]
        for path in files:
            stats, found = scan_file(path)
            total.update(stats)
            issues.extend(f"{path.parent.name}/{f}" if d.is_dir() else f for f in found)
    keys = (
        "gfm_tables",
        "gfm_data_rows",
        "gfm_columns",
        "gfm_bad_rows",
        "gfm_prose_rows",
        "html_tables",
        "html_th",
    )
    for key in keys:
        print(f"{key:>14}: {total[key]}")
    print(f"{'issues':>14}: {len(issues)}")
    for line in issues[:40]:
        print(" ", line)
    if len(issues) > 40:
        print(f"  ... and {len(issues) - 40} more")
    return 0


if __name__ == "__main__":
    sys.exit(main())
