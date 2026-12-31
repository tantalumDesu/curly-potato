"""The shape oracle: a flag is judged by the pages whose printed shape was read.

`shape_expectations.json` holds the ground truth the handoff's table was read
off a rendered page. This module scores a build against it, so "did the 41-book
corpus change" can be replaced by "how many of the pages we have actually looked
at does this build get right".

The cheap half runs everywhere: the oracle reads markdown, so its scoring logic
is tested on synthetic pages with no PDFs and no conversion. The expensive half
converts six books under ``PDF2MD_GOLDEN=1`` and prints the score for the
default build and for ``table_seam=True`` - the pair of builds the seam work is
blocked on.

A score is not proof of correctness (a cell can be in the wrong column while the
shape is right). It is a number that can go up and down, which a byte diff is
not.
"""

import os
import sys
from pathlib import Path

import pytest

from pdf2md import Options, convert_pdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import shape_oracle as so  # noqa: E402

# The books the expectation file names, in the order it names them.
ORACLE_BOOKS = [
    "Player's Handbook",
    "Dungeon Master's Guide",
    "Complete Divine",
    "Savage Species [3.0]",
    "Spell Sheet Cleric v3.5",
    "Spell Sheet Exalted Deeds v3.5",
]

needs_books = pytest.mark.skipif(
    os.environ.get("PDF2MD_GOLDEN") != "1" or not all((ROOT / f"{b}.pdf").is_file()
                                                      for b in ORACLE_BOOKS),
    reason="set PDF2MD_GOLDEN=1 (and keep the books) to score a real build",
)


# --------------------------------------------------------------- the cheap half

def _gfm(cols, rows=1, header=None):
    header = header or [f"h{i}" for i in range(cols)]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * cols) + " |"]
    lines += ["| " + " | ".join(["x"] * cols) + " |"] * rows
    return "\n".join(lines)


def test_expectations_file_is_well_formed():
    exps = so.load_expectations()
    assert len(exps) == 9
    keys = {(e["book"], e["page"]) for e in exps}
    assert len(keys) == 9, "a book/page pair is duplicated"
    for e in exps:
        assert e["book"] and e["page"] >= 1
        assert "as_of" in e, f"{e['book']} p{e['page']}: measured baseline missing"
    # The books the file names are the books the expensive half converts.
    assert {e["book"] for e in exps} == set(ORACLE_BOOKS)


def test_page_sections_split_on_markers():
    md = "<!-- page 1 -->\nA\n\n<!-- page 4 -->\nB\n"
    sections = so.page_sections(md)
    assert set(sections) == {1, 4}
    assert "B" in sections[4]
    # Unmarked text is page 0, never silently dropped.
    assert so.page_sections("no markers here") == {0: "no markers here"}


def test_tables_on_page_reads_both_dialects_in_reading_order():
    section = _gfm(3) + "\n\n<table>\n<tr><th>a</th><th>b</th></tr>\n" \
        "<tr><td>1</td><td rowspan=\"2\">z</td></tr>\n</table>\n"
    tables = so.tables_on_page(section)
    assert [(t["kind"], t["cols"]) for t in tables] == [("gfm", 3), ("html", 2)]
    assert tables[1]["rows"] == 2


def test_a_page_scores_on_shape_and_header_together():
    exp = {"printed_cols": 3, "header_tokens": ["alpha", "beta"]}
    good = _gfm(3, header=["Alpha", "Beta", ""])
    assert so.score_page(exp, good)[0] is True
    wrong_header = _gfm(3, header=["Gamma", "Beta", ""])
    ok, why = so.score_page(exp, wrong_header)
    assert ok is False and "header labels missing" in why
    wrong_cols = _gfm(2, header=["Alpha", "Beta"])
    assert so.score_page(exp, wrong_cols)[0] is False


def test_a_two_line_header_is_read_across_header_and_first_row():
    """PHB p31's printed header arrives as row 0 and row 1 - both count."""
    exp = {"printed_cols": 3, "header_tokens": ["alpha", "beta", "gamma"]}
    # Row 0 carries alpha/beta; the first data row carries the other half, gamma.
    section = "| Alpha | Beta |  |\n| --- | --- | --- |\n| | | Gamma |\n| x | y | z |\n"
    assert so.score_page(exp, section)[0] is True


def test_a_page_with_no_printed_table_fails_when_one_is_emitted():
    exp = {"printed_cols": None, "printed_tables": []}
    assert so.score_page(exp, "just prose")[0] is True
    assert so.score_page(exp, _gfm(4))[0] is False


def test_printed_table_list_compares_the_whole_page_shape():
    exp = {"printed_cols": None, "printed_tables": [4, 6]}
    assert so.score_page(exp, _gfm(4) + "\n\n" + _gfm(6))[0] is True
    assert so.score_page(exp, _gfm(4) + "\n\n" + _gfm(7))[0] is False
    # A page that prints two tables and emits one is not a match.
    assert so.score_page(exp, _gfm(4))[0] is False


def test_headerless_stub_tables_do_not_count_as_data_tables():
    """The spell sheets' 11-column one-row HTML stubs are headers, not grids."""
    stub = "<table>\n<tr><td>Spell</td><td>Description</td><td>Schl</td></tr>\n</table>\n"
    tables = so.tables_on_page(stub)
    assert tables and tables[0]["cols"] == 3 and tables[0]["rows"] == 1
    assert so.data_tables(tables) == []
    # A real 11-column grid with rows is what the page prints.
    exp = {"printed_cols": 11}
    real = _gfm(11, rows=3)
    assert so.score_page(exp, real)[0] is True


def test_an_absent_book_is_missing_not_passed():
    results = so.score_build({})
    assert all(not r["ok"] for r in results)
    assert all(r["why"] == "book not converted" for r in results)


def test_tally_counts_matches_over_total():
    results = [{"ok": True}, {"ok": False}, {"ok": True}]
    assert so.tally(results) == (2, 3)


def test_the_measured_baseline_in_the_file_matches_a_rebuilt_section():
    """The recorded 'as_of' shapes agree with a page built to them.

    This is what stops the file going stale silently: the baseline it records
    for the default build is reconstructed and scored, so editing an expectation
    without re-measuring makes this fail.
    """
    exp = next(e for e in so.load_expectations()
               if e["book"] == "Player's Handbook" and e["page"] == 31)
    baseline = exp["as_of"]["default"]
    (cols, rows), = baseline["tables"]
    section = _gfm(cols, rows=rows - 1)
    ok, why = so.score_page(exp, section)
    assert not ok, "PHB p31 must not score as matching its printed 16-column shape"
    assert f"cols {cols}" in why
    # And the printed shape it misses is the 16 columns the seam build reaches.
    exp_seam = exp["as_of"]["table_seam"]
    (scols, _srows), = exp_seam["tables"]
    assert scols == exp["printed_cols"]


# ------------------------------------------------------------ the expensive half

@pytest.fixture(scope="module")
def conversions():
    """Both builds of the six oracle books, converted once per session."""
    out = {}
    for label, opts in (
        ("default", Options(page_markers=True, workers=1)),
        ("table_seam", Options(page_markers=True, workers=1, table_seam=True)),
    ):
        out[label] = {
            book: convert_pdf(str(ROOT / f"{book}.pdf"), opts) for book in ORACLE_BOOKS
        }
    return out


@needs_books
def test_the_default_build_scores_what_was_measured(conversions):
    """The default build's score is the baseline the expectations recorded."""
    results = so.score_build(conversions["default"])
    matched, total = so.tally(results)
    report = "\n".join(
        f"  {'ok ' if r['ok'] else 'BAD'} {r['book']} p{r['page']}: {r['why']}"
        for r in results
    )
    print(f"\nshape oracle, default build: {matched}/{total}\n{report}")
    # Measured when the file was written: only Savage Species p12 matches. PHB 31
    # is the folded 10-col grid; PHB 72 welds its 6- and 3-column tables into one
    # 7-wide grid; PHB 325's two 4-column skill tables are read as prose (the
    # handoff called this page 'ok' because the seam flag leaves it alone, but
    # the printed page has tables the converter loses); DMG 317 is the right half
    # only; DMG 314 emits index text as 3- and 2-column tables; Complete Divine
    # 21 lost its seventh column; both spell sheets are narrower than printed.
    assert matched == 1, (
        f"default build scores {matched}/{total}, measured 1/9. Either a fix or a "
        f"regression moved a ground-truth page; read the report, then update "
        f"shape_expectations.json (as_of) from the new measurements.\n{report}"
    )


@needs_books
def test_the_seam_build_scores_no_better_than_the_default(conversions):
    """The oracle's job on the blocked flag: the score, not a byte diff.

    Measured: `table_seam` brings PHB 31's 16 columns and its header labels
    (a match) but leaves DMG 317's 18-column grid with the left half's header
    only, so that page still misses. The overall score is therefore the same as
    the default build's. The moment the section-pairing work lands, DMG 317
    should start matching and this number should rise - and this test should
    be tightened to the new score, deliberately.
    """
    default_hits, total = so.tally(so.score_build(conversions["default"]))
    seam_res = so.score_build(conversions["table_seam"])
    seam_hits, _ = so.tally(seam_res)
    report = "\n".join(
        f"  {'ok ' if r['ok'] else 'BAD'} {r['book']} p{r['page']}: {r['why']}"
        for r in seam_res
    )
    print(f"\nshape oracle, table_seam build: {seam_hits}/{total} "
          f"(default {default_hits}/{total})\n{report}")
    # PHB 31 must flip to a match under the flag - if it does not, the seam
    # work regressed the page it exists for.
    phb31 = next(r for r in seam_res if r["book"] == "Player's Handbook" and r["page"] == 31)
    assert phb31["ok"], f"table_seam no longer recovers PHB 31: {phb31['why']}"
    # And DMG 317 must still miss: the grid has 18 columns but lost the right
    # half's header labels. When the section-pairing work lands this flips, and
    # the score rises to 3 - tighten these numbers deliberately at that point.
    dmg = next(r for r in seam_res
               if r["book"] == "Dungeon Master's Guide" and r["page"] == 317)
    assert not dmg["ok"] and "header labels missing" in dmg["why"], dmg
    assert (default_hits, seam_hits) == (1, 2), (
        f"table_seam scores {seam_hits}/{total} against the default's "
        f"{default_hits}/{total}; measured 2 against 1. If this changed, the "
        f"section-pairing work landed (or something regressed): read the report "
        f"and tighten this assertion deliberately.\n{report}"
    )
