"""The shipped corpus as a regression gate.

``md/`` is not documentation. It is 41 books converted by the code in this
repository, and every layout fix so far was proved by rebuilding the corpus and
diffing it against what is committed. That diff was manual: roughly half an
hour of converting, four scanner runs, a scorecard, and a sha256 comparison to
be sure no book had been left stale -- twice now a stale ``md/`` was the only
thing standing between a silent regression and a merged one.

Two tests, deliberately split by cost.

``test_shipped_corpus_meets_budgets`` reads ``md/`` alone: no PDFs, no
conversion, about a second. It runs in every matrix leg. This is the ratchet --
a pull request that regenerates the corpus with more invalid table rows, more
bogus headers, or fewer recovered columns cannot land without the numbers
changing here in the diff, where they are reviewable.

``test_golden_book_matches_shipped_markdown`` converts nine books and compares
them byte for byte with ``md/``. That catches the failure the budgets cannot:
the converter changed and only some books were regenerated. It costs minutes,
so it is opt-in locally and runs as its own job in CI::

    PDF2MD_GOLDEN=1 pytest -q tests/test_golden_corpus.py
"""

import difflib
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from pdf2md import Options, convert_pdf

ROOT = Path(__file__).resolve().parent.parent
MD_DIR = ROOT / "md"

# The corpus in md/ was produced with this pdfplumber release. A newer one is
# allowed -- the package requirement is a floor -- but a different library
# version can move the output, and a hash mismatch caused by that must not be
# mistaken for a code regression. Bump this only together with a regenerated
# corpus whose diff has been read.
PINNED_PDFPLUMBER = "0.11.11"

# Pinned for byte comparison: nine books chosen for how differently they break,
# not for size. Together they are the whole defect inventory -- all three bogus
# headers and 84 of the 236 HTML table fallbacks -- which is what makes a byte
# mismatch here worth reading before it is regenerated away.
#
#   Player's Handbook      free-rule wide tables (Table 1-1) and the ivory filled
#                          row bands that mark one printed row
#   Dungeon Master's Guide borderless grids, and three ruled blocks that share a
#                          page and disagree about where their rows start (p96)
#   Monster Manual         the stat matrix, and a stat-label row read as a header
#   Spell Compendium       two-column prose threaded with spell blocks
#   Rules Compendium       dense small-type tables, where cell gutters are a few
#                          points wide and the tolerances are tightest
#   Cityscape              the worst GFM-to-HTML fallback in the corpus: 12 HTML
#                          tables out of only 28 detected
#   Complete Divine        the page whose overhung gutter defeated the band search
#                          (p27 produced the last bogus header)
#   Epic Level Handbook    57 HTML tables -- a quarter of every fallback left --
#                          plus one of the three bogus headers
#   3.5 Update Booklet     38 of the corpus's 46 <th> header rows: the only book
#                          that exercises headers kept inside HTML tables
GOLDEN_BOOKS = [
    "Player's Handbook",
    "Dungeon Master's Guide",
    "Monster Manual",
    "Spell Compendium",
    "Rules Compendium",
    "Cityscape",
    "Complete Divine",
    "Epic Level Handbook [3.0]",
    "3.5 Update Booklet",
]

# Budgets over the whole corpus, measured on md/ at the time of writing. Floors
# (>=) protect what the converter recovers; ceilings (<=) protect against a
# regression that the hash check would only catch for the seven pinned books.
# Every number here is the measured value plus slack: tightening one is a
# deliberate act, and a fix that makes a number better should tighten it.
BUDGETS = {
    # An invalid row is a table GFM renderers will show wrong. No slack on this.
    "gfm_bad_rows": (0, "must stay 0: data rows whose cell count differs from the header"),
    # The failure that found this gate: a delimiter row that disagrees with the
    # header means GFM renders no table at all, just a line of pipes. Measured 0.
    "gfm_bad_separator": (0, "must stay 0: separator width differs from the header"),
    # Measured 3 (DMG, Epic Level Handbook, Monster Manual), all caption or
    # stat-label rows absorbed as headers. 0.2.0 had 9; 0.2.1 had 4.
    "bogus_headers": (3, "ceiling: rows printed as a table's header that are really data"),
    # Measured 90 (89 before the rejoin round). A seam-cut merged cell that used to
    # fold five rows into a header band is five visible rows now, and the fold the
    # repetition rule refuses adds back what it takes off. 0.2.1 measured 118: a
    # ceiling with slack, not a target.
    "gfm_prose_rows": (110, "ceiling: table rows that read as wrapped prose"),
    "gfm_tables": (3050, "floor: measured 3,072; ten invented prose grids removed"),
    "gfm_data_rows": (34000, "floor: measured 34,554"),
    # Columns went UP as fragments merged into whole grids: 11,666 (0.2.1) to
    # 11,876, then 11,882 once a seam-cut merged cell stopped stealing the rows
    # under it, then down to 11,854 when the tight-gutter floor stopped reading a
    # word space as a cell break: the columns lost were ten one-row grids made of
    # ordinary sentences. A fall from here means wide tables are being cut again.
    "gfm_columns": (11700, "floor: measured 11,832; recovered wide columns"),
    # A borderless table that defeats the grid detector falls back to HTML.
    "html_tables": (300, "ceiling: measured 236; more means tables lost their GFM grid"),
    # 0.2.0 emitted HTML tables with no header at all; 46 with <th> is the
    # recovered state.
    "html_th": (40, "floor: measured 46; header rows kept inside HTML tables"),
}

MARKER_RE = re.compile(r"^<!-- page \d+ -->\s*$")


def _load_scanner(name):
    """Import a tools/ scanner, so a metric has exactly one definition."""
    path = ROOT / "tools" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses inside the scanner need a real module
    spec.loader.exec_module(module)
    return module


def _corpus_counts():
    """Every budget metric, measured over the tracked corpus."""
    tables = _load_scanner("scan_gfm_tables")
    headers = _load_scanner("scan_bogus_headers")
    from collections import Counter

    total = Counter()
    for md in sorted(MD_DIR.glob("*.md")):
        stats, _lines = tables.scan_file(md)
        total.update(stats)
        total["bogus_headers"] += len(headers.scan_file(md))
    return total


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _first_difference(got, shipped, context=2):
    """The first few differing lines, which is the whole failure message."""
    diff = difflib.unified_diff(
        shipped.splitlines(), got.splitlines(),
        fromfile="md (shipped)", tofile="converted now", lineterm="", n=context,
    )
    return "\n".join(list(diff)[:40])


@pytest.fixture(scope="module")
def corpus():
    if not MD_DIR.is_dir():
        pytest.skip("md/ is not present")
    return _corpus_counts()


def test_shipped_corpus_meets_budgets(corpus):
    regressions = []
    for key, (limit, why) in BUDGETS.items():
        value = corpus.get(key, 0)
        if key in (
            "gfm_bad_rows", "gfm_bad_separator", "bogus_headers", "gfm_prose_rows", "html_tables",
        ):
            if value > limit:
                regressions.append(f"{key}={value} exceeds its ceiling {limit} ({why})")
        elif value < limit:
            regressions.append(f"{key}={value} fell below its floor {limit} ({why})")
    assert not regressions, (
        "the corpus in md/ no longer meets its budgets:\n  " + "\n  ".join(regressions)
    )


def test_no_page_markers_in_the_shipped_corpus():
    """md/ is the unmarked build; a marked corpus is a different corpus.

    Marker comments change blank-line output for context-sensitive pages, so a
    marked build copied over md/ silently invalidates every byte comparison in
    this module. Rebuild unmarked: python tools/convert_list.py LIST md
    """
    if not MD_DIR.is_dir():
        pytest.skip("md/ is not present")
    marked = [
        p.name for p in sorted(MD_DIR.glob("*.md"))
        if any(MARKER_RE.match(ln) for ln in p.read_text(encoding="utf-8").splitlines())
    ]
    assert not marked, f"page markers found in {len(marked)} corpus files: {marked[:5]}"


def test_corpus_carries_no_conversion_damage():
    if not MD_DIR.is_dir():
        pytest.skip("md/ is not present")
    for path in sorted(MD_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        assert "(cid:" not in text, f"{path.name}: unmapped glyphs leaked into the corpus"
        for needle in ("Traceback (most recent call last)", "ERROR: ", "WARNING: "):
            assert needle not in text, f"{path.name}: {needle!r} printed into the output"


def test_every_corpus_footnote_reference_is_defined():
    if not MD_DIR.is_dir():
        pytest.skip("md/ is not present")
    for path in sorted(MD_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        defined = set(re.findall(r"\[\^([^\]\s]+)\]:", text))
        dangling = set(re.findall(r"\[\^([^\]\s]+)\]", text)) - defined
        assert not dangling, f"{path.name}: dangling footnote references {sorted(dangling)[:6]}"


def test_corpus_covers_every_pdf_in_the_repository():
    """A book added without a conversion leaves the corpus quietly stale."""
    if not MD_DIR.is_dir():
        pytest.skip("md/ is not present")
    # Tracked files only: a private book in the working tree is not a gap in
    # the corpus. Without git (a tarball checkout) fall back to the directory.
    listing = subprocess.run(
        ["git", "ls-files", "*.pdf"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if listing.returncode == 0 and listing.stdout.strip():
        stems = sorted(Path(name).stem for name in listing.stdout.splitlines() if name.strip())
    else:
        stems = sorted(p.stem for p in ROOT.glob("*.pdf"))
    if not stems:
        pytest.skip("no sample PDFs are tracked in this checkout")
    missing = [stem for stem in stems if not (MD_DIR / f"{stem}.md").is_file()]
    assert not missing, f"PDFs with no file in md/: {missing}"


# ---------------------------------------------------------------- byte for byte

@pytest.fixture(scope="module")
def pdfplumber_version():
    import pdfplumber

    return pdfplumber.__version__


_NEEDS_GOLDEN = pytest.mark.skipif(
    os.environ.get("PDF2MD_GOLDEN") != "1",
    reason="set PDF2MD_GOLDEN=1 to convert the golden books (minutes, not seconds)",
)


def _require_golden_pdf(stem):
    """The pinned book's path, failing rather than skipping when it is absent.

    The books are tracked in this repository, so running the golden gate without
    one means the checkout is broken (a sparse clone, a deleted file) rather than
    that the test does not apply. Skipping is how the whole gate goes green
    having compared nothing, so a missing book is a failure.
    """
    pdf_path = ROOT / f"{stem}.pdf"
    if not pdf_path.is_file():
        pytest.fail(
            f"{pdf_path.name!r} is not present in the repository root, so the pinned "
            "corpus cannot be verified. The books are tracked: restore it with "
            f"`git checkout -- '{pdf_path.name}'`, or drop it from GOLDEN_BOOKS "
            "in this module and say why."
        )
    return pdf_path


def test_golden_books_are_all_present():
    """Every pinned book is in the tree, checked without the golden env.

    The byte comparison only runs under ``PDF2MD_GOLDEN=1``, and it fails (see
    ``_require_golden_pdf``) when a book is missing rather than skipping. This
    is the cheap half of the same guard: it runs in every matrix leg, so a
    book deleted from the tree fails the ordinary test job too.
    """
    listing = subprocess.run(
        ["git", "ls-files", "*.pdf"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    tracked = (
        {Path(name).stem for name in listing.stdout.splitlines() if name.strip()}
        if listing.returncode == 0 and listing.stdout.strip()
        else None
    )
    if tracked is None and not any(ROOT.glob("*.pdf")):
        pytest.skip("no sample PDFs in this checkout (a tarball without the books)")
    missing = [stem for stem in GOLDEN_BOOKS if not (ROOT / f"{stem}.pdf").is_file()]
    assert not missing, f"pinned golden books are missing from the repository root: {missing}"
    if tracked is not None:
        untracked = [stem for stem in GOLDEN_BOOKS if stem not in tracked]
        assert not untracked, (
            f"golden books present but not tracked in git: {untracked} — the CI "
            "checkout would not have them"
        )


def test_a_missing_golden_book_fails_instead_of_skipping():
    """The guard can fail: an absent book raises, and says how to restore it."""
    with pytest.raises(pytest.fail.Exception) as excinfo:
        _require_golden_pdf("This Book Does Not Exist")
    assert "git checkout --" in str(excinfo.value)
    # And a book that is there returns its path, so the guard is not vacuous.
    assert _require_golden_pdf(GOLDEN_BOOKS[0]).name == f"{GOLDEN_BOOKS[0]}.pdf"


@_NEEDS_GOLDEN
@pytest.mark.parametrize("stem", GOLDEN_BOOKS)
def test_golden_book_matches_shipped_markdown(stem, pdfplumber_version):
    """Converting a pinned book must reproduce exactly what md/ ships.

    A mismatch means one of two things: the converter changed and the corpus was
    not regenerated (so md/ no longer describes this code), or it was
    regenerated and this book moved -- in which case read the diff.
    """
    pdf_path = _require_golden_pdf(stem)
    shipped_path = MD_DIR / f"{stem}.md"
    if not shipped_path.is_file():
        pytest.fail(f"md/{shipped_path.name} is missing: the pinned corpus has no baseline for it")
    if pdfplumber_version != PINNED_PDFPLUMBER:
        pytest.fail(
            f"pdfplumber {pdfplumber_version} is installed, but md/ was generated with "
            f"{PINNED_PDFPLUMBER}. A different library version can move the output without "
            "any change in pdf2md. Rebuild the corpus, read the diff, then update "
            "PINNED_PDFPLUMBER in this module."
        )

    got = convert_pdf(pdf_path, Options())  # same options as tools/convert_list.py
    shipped = shipped_path.read_text(encoding="utf-8")
    assert _sha256(got) == _sha256(shipped), (
        f"{stem}: conversion output no longer matches md/{stem}.md\n"
        f"  shipped  {_sha256(shipped)[:16]}  {len(shipped)} chars\n"
        f"  converted {_sha256(got)[:16]}  {len(got)} chars\n"
        f"  rebuild the corpus: python tools/convert_list.py <list> md\n\n"
        f"{_first_difference(got, shipped)}"
    )
