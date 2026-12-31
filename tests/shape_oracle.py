"""Score a converter build against the pages whose printed shape was read.

The corpus gate answers "did the output change". It cannot answer "is this flag
better", because every heuristic trades one page against another: the seam merge
recovers *Player's Handbook* page 31 as a 16-column table and folds *Dungeon
Master's Guide* page 317's right-half header away, and a byte diff reports both
as changes of equal standing.

This module compares a build with the printed shape of the nine pages recorded in
``shape_expectations.json`` - each one read off the rendered page - and counts
the pages it gets right. The score is a number that can go up and down, so a
flag can be judged by it instead of by "something moved".

Two things the oracle itself established when it was first run, and which are
kept in this module's docstring because they are easy to get wrong again:

* **The handoff's page numbers mix two numbering systems.** ``DMG 320`` is the
  printed folio of PDF page 314 (its *List of Numbered Tables*); every other
  row is a PDF page index. The expectation file records both.
* **A page being untouched by a flag is not the same as the page being right.**
  The handoff marks PHB page 325 ``ok`` because the seam flag leaves it alone,
  but the page prints two 4-column skill tables and both builds read them as
  prose. Scoring the printed shape says so.

Deliberately narrow: a page can be wrong in ways this does not see (a cell value
in the wrong column while the shape is right). The score says which pages are
worth opening, not that the other pages are correct. The acceptance bar still
requires the image.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTATIONS = HERE / "shape_expectations.json"

MARKER_SPLIT = re.compile(r"^<!-- page (\d+) -->\s*$", re.M)
GFM_SEP = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+")


def load_expectations() -> list[dict]:
    return json.loads(EXPECTATIONS.read_text(encoding="utf-8"))["expected"]


def page_sections(md: str) -> dict[int, str]:
    """``<!-- page N -->`` sections, 1-based. Unmarked text is page 0."""
    parts = MARKER_SPLIT.split(md)
    if len(parts) == 1:
        return {0: md}
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def tables_on_page(section: str) -> list[dict]:
    """Every GFM and HTML table in one page's markdown, in reading order.

    Each entry is ``{"kind", "cols", "rows", "header"}``; ``cols`` for an HTML
    table is the widest row's cell count, and ``rows`` counts ``<tr>`` rows.
    """
    out: list[dict] = []
    lines = section.splitlines()
    i = 0
    while i < len(lines):
        if lines[i].startswith("|"):
            block = [lines[i]]
            j = i + 1
            while j < len(lines) and lines[j].startswith("|"):
                block.append(lines[j])
                j += 1
            if len(block) >= 2 and GFM_SEP.match(block[1]):
                header = [c.strip() for c in block[0].strip().strip("|").split("|")]
                first = []
                if len(block) > 2:
                    first = [c.strip() for c in block[2].strip().strip("|").split("|")]
                out.append({"kind": "gfm", "cols": len(header), "rows": len(block) - 2,
                            "header": header, "first_row": first})
            i = j
            continue
        i += 1
    for m in re.finditer(r"<table>(.*?)</table>", section, re.S):
        body = m.group(1)
        rows = re.findall(r"<tr>(.*?)</tr>", body, re.S)
        cols = max((len(re.findall(r"<t[dh]", r)) for r in rows), default=0)
        out.append({"kind": "html", "cols": cols, "rows": len(rows), "header": []})
    return out


def data_tables(tables: list[dict]) -> list[dict]:
    """Tables with at least one data row.

    One-row HTML tables on the spell sheets are printed header stubs: the
    11 labels of the grid that follows, each in its own ``<tr><td>``. Counting
    them as tables would say the spell sheets already print 11 columns.
    """
    return [t for t in tables if t["rows"] >= 1 and t["kind"] == "gfm"]


def widest_cols(tables: list[dict]) -> int:
    return max((t["cols"] for t in tables), default=0)


def _norm(x: str) -> str:
    return re.sub(r"<br\s*/?>", " ", x, flags=re.I).strip().lower()


def header_tokens_present(table: dict, tokens: list[str]) -> bool:
    """Are all these printed header labels in the grid's header or first row?

    A two-line printed header is emitted as one line in the GFM header and the
    other in the first data row (PHB p31), and a folded header may put the
    label words in either. Both rows are read, as one lower-cased string.
    """
    rows = [table["header"]]
    if table.get("first_row"):
        rows.append(table["first_row"])
    text = _norm(" | ".join(c for row in rows for c in row))
    return all(tok in text for tok in tokens)


def score_page(expected: dict, section: str) -> tuple[bool, str]:
    """(matched, explanation) for one ground-truth page."""
    tables = tables_on_page(section)
    real = data_tables(tables)

    if expected.get("printed_cols") is not None:
        cols = widest_cols(real)
        ok = cols == expected["printed_cols"]
        if ok and expected.get("header_tokens"):
            widest = [t for t in real if t["cols"] == cols]
            ok = any(header_tokens_present(t, expected["header_tokens"]) for t in widest)
            if not ok:
                got = [t["header"][:8] for t in widest]
                return False, f"cols {cols} right, header labels missing: {got}"
        return ok, f"cols {cols} (printed {expected['printed_cols']})"

    if expected.get("printed_tables") is not None:
        want = list(expected["printed_tables"])
        got = [t["cols"] for t in real]
        return got == want, f"col-shapes {got} (printed {want})"

    return True, f"no table expected; emitted {[(t['cols'], t['rows']) for t in tables]}"


def score_build(markdown_by_book: dict[str, str]) -> list[dict]:
    """Score every expectation against a build, keyed by book stem.

    ``markdown_by_book`` holds the full markdown for each book, page-marked.
    A book that is absent from the mapping is reported as ``missing`` rather
    than silently passed.
    """
    results = []
    for exp in load_expectations():
        book = exp["book"]
        md = markdown_by_book.get(book)
        if md is None:
            results.append({"book": book, "page": exp["page"], "what": exp["what"],
                            "ok": False, "why": "book not converted"})
            continue
        section = page_sections(md).get(exp["page"], "")
        ok, why = score_page(exp, section)
        results.append({"book": book, "page": exp["page"], "what": exp["what"],
                        "ok": ok, "why": why})
    return results


def tally(results: list[dict]) -> tuple[int, int]:
    return sum(1 for r in results if r["ok"]), len(results)
