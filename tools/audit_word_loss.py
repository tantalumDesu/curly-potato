"""Per-page word-loss audit across a pair of marked corpora.

Compares each page's distinctive word tokens in the OLD corpus against the
whole NEW book and flags pages where three or more tokens vanish. Tokens
that differ only by hyphenation or apostrophes count as matches, and a
token that is two NEW tokens glued together counts as a reflow win (the old
code jammed two wrapped halves into one word), not a loss. Every flag still
deserves a manual diff before it is believed: markup changes
(colspan/underscore runs) dominate the raw output.

Both corpora must be built with --page-markers.

Usage:
    python tools/audit_word_loss.py OLD_DIR NEW_DIR
"""
import re
import sys
from pathlib import Path

TOKEN = re.compile(r"[A-Za-z][A-Za-z'\u2019-]{3,}|[A-Za-z]{2,}\d+|\d{2,}")


def pages(md: str) -> dict[int, str]:
    parts = re.split(r"<!-- page (\d+) -->", md)
    if len(parts) == 1:
        return {1: md}
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def norm(tok: str) -> str:
    return tok.lower().replace("'", "").replace("\u2019", "").replace("-", "")


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    old_dir, new_dir = Path(sys.argv[1]), Path(sys.argv[2])
    total_pages = flagged = 0
    for old_path in sorted(old_dir.glob("*.md")):
        new_path = new_dir / old_path.name
        if not new_path.exists():
            print(f"MISSING {old_path.name}")
            continue
        new_tokens = {norm(t) for t in TOKEN.findall(new_path.read_text())}
        for pno, seg in pages(old_path.read_text()).items():
            total_pages += 1
            lost = []
            for tok in TOKEN.findall(seg):
                n = norm(tok)
                if n in new_tokens:
                    continue
                # jammed halves: the old token is two new tokens glued together
                if any(n[:k] in new_tokens and n[k:] in new_tokens for k in range(2, len(n) - 1)):
                    continue
                lost.append(tok)
            if len(lost) >= 3:
                flagged += 1
                print(f"{old_path.name[:36]:36} p{pno:>4}: {len(lost)} lost: {', '.join(lost[:8])}")
    print(f"TOTAL {total_pages} pages, {flagged} flagged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
