"""Smoke tests over the PDFs placed in the repository root.

The sample books are tracked in the repository (force-added past the `*.pdf`
ignore pattern, because `md/` is generated from exactly these files), so in a
normal checkout — CI included — each file up to MAX_BYTES is converted end to
end. That cap is what limits coverage, not tracking: 14 of the 41 books are
under 2 MB, so the biggest tomes stay out of every matrix leg and are covered
instead by the byte comparison in test_golden_corpus.py. The module skips
entirely only when no PDFs are present at all.

The point of the smoke tests is to exercise the heuristics against real-world
layout, which the synthetic fixtures in make_fixture.py approximate; they assert
structure (serial/parallel agreement, no unmapped glyphs, resolvable footnotes)
rather than exact output, so they survive an intended change to the corpus.

Run everything, large books included, with a bigger cap:

    PDF2MD_SMOKE_MAX_BYTES=999999999 pytest tests/test_real_pdfs.py
"""

import os
import re
from pathlib import Path

import pytest

from pdf2md import Options, convert_pdf

ROOT = Path(__file__).resolve().parent.parent
# Small files only by default, so a local run stays quick (a 20 MB tome can
# take minutes); the cap is overridable for a full-corpus run.
MAX_BYTES = int(os.environ.get("PDF2MD_SMOKE_MAX_BYTES", "2_000_000"))

PDFS = sorted(p for p in ROOT.glob("*.pdf") if p.stat().st_size <= MAX_BYTES)

pytestmark = pytest.mark.skipif(not PDFS, reason="no sample PDFs in the repository root")


@pytest.fixture(scope="module", params=PDFS, ids=[p.name for p in PDFS])
def pdf_path(request):
    return request.param


@pytest.fixture(scope="module")
def md(pdf_path):
    return convert_pdf(pdf_path, Options(workers=1))


def test_conversion_produces_markdown(md):
    assert md.strip()


def test_no_unmapped_glyphs_leak_into_the_output(md):
    assert "(cid:" not in md


def test_worker_extraction_matches_serial_output(pdf_path):
    serial = convert_pdf(pdf_path, Options(workers=1))
    parallel = convert_pdf(pdf_path, Options())  # auto: a process pool for 8+ pages
    assert parallel == serial


def test_every_footnote_reference_has_a_definition(md):
    defined = set(re.findall(r"\[\^([^\]\s]+)\]:", md))
    refs = set(re.findall(r"\[\^([^\]\s]+)\]", md))
    dangling = refs - defined
    assert not dangling, f"references with no definition: {sorted(dangling)[:10]}"


def test_no_page_becomes_an_empty_marker_only_section(pdf_path):
    from pdf2md import Options as Opts

    # Front-matter pages (cover, credits, legal) are dropped on purpose, so
    # the guard runs with that stripping disabled: its job is to catch pages
    # whose *content* the converter failed to carry over.
    marked = convert_pdf(pdf_path, Opts(workers=1, page_markers=True, strip_front_matter=False))
    # [1:] keeps every page: a one-page document still emits its marker,
    # and the leading '' element (the text before the first marker) drops.
    sections = marked.split("<!-- page ")[1:]
    assert sections, "page markers were requested but none appear"
    for i, section in enumerate(sections, start=1):
        body = section.split("-->", 1)[1]
        assert body.strip(), f"page {i} converted to nothing"
