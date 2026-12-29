"""Compare two corpus builds book by book: size, definition and table profile.

Both corpora should come from the same PDF list (see convert_list.py), the
first built with the older code, the second with the newer. Reports, per
book, the character count, footnote-definition count and table count on both
sides, any definition labels that appeared or disappeared, and a TOTAL line.
Books missing from one side are reported as MISSING.

Usage:
    python tools/compare_corpora.py OLD_DIR NEW_DIR
"""
import re
import sys
from pathlib import Path

DEF_RE = re.compile(r"^\[\^([^\]]+)\]:", re.M)
GFM_TABLE_RE = re.compile(r"^\|.*\|\s*$\n^\|[-| ]+\|", re.M)


def stats(md: str) -> tuple[int, int, int, set[str]]:
    chars = len(md)
    defs = DEF_RE.findall(md)
    tables = md.count("\n<table>") + len(GFM_TABLE_RE.findall(md))
    return chars, len(defs), tables, set(defs)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    old_dir, new_dir = Path(sys.argv[1]), Path(sys.argv[2])
    total_old = total_new = 0
    for name in sorted(p.name for p in old_dir.glob("*.md")):
        old_path, new_path = old_dir / name, new_dir / name
        if not new_path.exists():
            print(f"MISSING {name}")
            continue
        old_md, new_md = old_path.read_text(), new_path.read_text()
        chars_o, defs_o, tables_o, labels_o = stats(old_md)
        chars_n, defs_n, tables_n, labels_n = stats(new_md)
        total_old += chars_o
        total_new += chars_n
        ident = "IDENTICAL" if old_md == new_md else ""
        print(
            f"{name[:40]:40} ch {chars_o:>8}->{chars_n:>8} defs {defs_o:>3}->{defs_n:>3}"
            f" tables {tables_o:>3}->{tables_n:>3} {ident}"
        )
        removed = sorted(labels_o - labels_n)
        added = sorted(labels_n - labels_o)
        if removed:
            print(f"    defs removed ({len(removed)}):", ", ".join(removed[:12]))
        if added:
            print(f"    defs added   ({len(added)}):", ", ".join(added[:12]))
    print(f"TOTAL chars {total_old} -> {total_new}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
