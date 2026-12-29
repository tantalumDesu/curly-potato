"""Flag GFM tables whose header row is really a data row.

Two signals: the header's first cell ends in a colon (a stat-block label),
or it is one of the row labels a fragment table inherits when a table gets
cut in two and the tail's first row is mistaken for a header. A genuine
two-column table can share a label word ("Alignment | Effect"), so every
flag is a hint to diff the page, not a verdict.

Usage:
    python tools/scan_bogus_headers.py CORPUS_DIR
"""
import re
import sys
from pathlib import Path

# Colon-less row labels: every labelled stat row ends in a colon and is caught
# by that test, so this list only needs the ones printed without it. The
# common genuine-table word "Alignment" stays in, and its real-header uses show
# up as low-count false positives worth a look.
ROW_LABELS = {
    "Environment", "Organization", "Challenge Rating", "Treasure", "Alignment",
    "Advancement", "Level Adjustment", "Space/Reach",
}
SEP_RE = re.compile(r"^\|[\s\-|]+\|\s*$")


def _first_col(lines: list[str], start: int) -> list[str]:
    """The first cell of every data row that follows the header at ``start``."""
    out = []
    for ln in lines[start + 2 :]:
        if not ln.startswith("|"):
            break
        cells = [c.strip() for c in ln.strip("|").split("|")]
        out.append(cells[0] if cells else "")
    return out


def scan_file(path) -> list[tuple[int, str]]:
    """Every flag in one file, as (line number, header line).

    Importable so tests/golden_corpus.py can assert a budget over the shipped
    corpus without restating the rules here.
    """
    lines = Path(path).read_text().splitlines()
    flags = []
    i = 0
    while i < len(lines) - 1:
            if lines[i].startswith("|") and SEP_RE.match(lines[i + 1]):
                cells = [c.strip() for c in lines[i].strip("|").split("|")]
                labelled = cells and (
                    cells[0].endswith(":")
                    # A label word without a colon is only suspicious when the
                    # column beneath it keeps ending in colons: a genuine
                    # "Alignment | Effect" table has plain data below it.
                    or (
                        cells[0] in ROW_LABELS
                        and any(c.endswith(":") for c in _first_col(lines, i))
                    )
                )
                if labelled:
                    flags.append((i + 1, lines[i]))
                i += 2
            else:
                i += 1
    return flags


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    total = 0
    for path in sorted(Path(sys.argv[1]).glob("*.md")):
        flags = scan_file(path)
        if flags:
            total += len(flags)
            print(f"{path.name[:40]:40} {len(flags):>3}  @{flags[0][0]}: {flags[0][1][:80]}")
    print("TOTAL", total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
