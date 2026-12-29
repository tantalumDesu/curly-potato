"""Print-junk sweep over a corpus directory.

Scans for remnants of the removal scope, per book: leader-dot contents
lines, surviving index/contents headings with content under them, bare
number lines (possible folio remnants), and running headers/footers (a
first or last page line that repeats across four or more pages). A few
bare-number lines are expected in real books (a value printed alone in a
cell); recurring edges and leader lines are the ones that need a look.

Works with or without page markers (with them, the running-edge check runs
per page; without, the whole book is one section).

Usage:
    python tools/scan_junk.py CORPUS_DIR
"""
import re
import sys
from collections import Counter
from pathlib import Path

HEADING_RE = re.compile(
    r"^(#{1,3})\s*(Table of Contents|Contents|Index|Credits|Appendix(?:es)?|Introduction)\s*$",
    re.I | re.M,
)
LEADER_RE = re.compile(r"^\s*\S.{2,}?(?:[.\u00b7\u2026]{2,}|\s\.\s)\s*\d{1,4}\s*$")
BARE_NUM_RE = re.compile(r"^\s*\d{1,4}\s*$")


def sections(md: str) -> dict[int, str]:
    parts = re.split(r"<!-- page (\d+) -->", md)
    if len(parts) == 1:
        return {1: md}
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    for path in sorted(Path(sys.argv[1]).glob("*.md")):
        md = path.read_text()
        secs = sections(md)
        leader_lines = [m.group(0).strip() for m in LEADER_RE.finditer(md)]
        surviving = []
        for m in HEADING_RE.finditer(md):
            title = m.group(2).lower()
            if title not in ("contents", "table of contents", "index"):
                continue
            nxt = md[m.end():m.end() + 600]
            lines = [ln for ln in nxt.splitlines() if ln.strip()][:8]
            surviving.append((m.group(2), lines[:3]))
        bare = [ln.strip() for ln in md.splitlines() if BARE_NUM_RE.match(ln)]
        firsts, lasts = Counter(), Counter()
        for seg in secs.values():
            lines = [ln.strip() for ln in seg.splitlines() if ln.strip()]
            if lines:
                firsts[lines[0]] += 1
                lasts[lines[-1]] += 1
        rec_first = {t: c for t, c in firsts.items() if c >= 4 and not BARE_NUM_RE.match(t)}
        rec_last = {t: c for t, c in lasts.items() if c >= 4 and not BARE_NUM_RE.match(t)}
        findings = []
        if leader_lines:
            findings.append(f"{len(leader_lines)} leader lines")
        if surviving:
            findings.append(f"{len(surviving)} surviving index headings")
        if bare:
            findings.append(f"{len(bare)} bare-number lines")
        if rec_first or rec_last:
            findings.append(f"{len(rec_first) + len(rec_last)} recurring edges")
        print(f"{path.name:45} {'; '.join(findings) if findings else 'clean'}")
        for title, lines in surviving[:2]:
            print("    heading:", title, lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
