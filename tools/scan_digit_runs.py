"""Flag prose paragraphs that carry a digit-led run (d-table rows fused as prose).

Signature: a paragraph of 40+ words containing four or more
"<1-2 digit> <Capitalised>" segments whose digits are non-decreasing across
at least 80% of the steps between them. Roll tables read as one paragraph
show exactly that shape; lists of numbered spell descriptions can too, so
flags are hints for a page diff, not verdicts.

Usage:
    python tools/scan_digit_runs.py CORPUS_DIR
"""
import re
import sys
from pathlib import Path

SEG = re.compile(r"(?:^|[\s(])(\d{1,2})\s+[A-Z]")
PARA_SPLIT = re.compile(r"\n\s*\n")


def pages(md: str) -> dict[int, str]:
    parts = re.split(r"<!-- page (\d+) -->", md)
    if len(parts) == 1:
        return {1: md}
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    hits = 0
    for path in sorted(Path(sys.argv[1]).glob("*.md")):
        for pno, seg in pages(path.read_text()).items():
            for para in PARA_SPLIT.split(seg):
                words = para.split()
                if len(words) < 40:
                    continue
                ms = list(SEG.finditer(para))
                if len(ms) < 4:
                    continue
                vals = [int(m.group(1)) for m in ms]
                nondec = sum(1 for a, b in zip(vals, vals[1:]) if b >= a)
                if vals and nondec / max(len(vals) - 1, 1) >= 0.8:
                    hits += 1
                    snippet = " ".join(words[:18])
                    print(f"{path.name[:36]:36} p{pno:>4}: {snippet}\u2026")
    print(f"TOTAL {hits} flagged paragraphs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
