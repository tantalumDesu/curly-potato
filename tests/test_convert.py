import subprocess
import sys

import pytest

from make_fixture import build_fixture
from pdf2md import Options, convert_pdf
from pdf2md.footnotes import DEF_RE, normalize_label


@pytest.fixture(scope="module")
def fixture_pdf(tmp_path_factory):
    path = tmp_path_factory.mktemp("pdf") / "fixture.pdf"
    build_fixture(path)
    return path


@pytest.fixture(scope="module")
def md(fixture_pdf):
    return convert_pdf(fixture_pdf)


def test_heading_and_paragraph(md):
    assert md.startswith("# Financial Summary")
    assert "# Outlook" in md
    assert "Management expects growth to continue into the next financial year, subject to market conditions." in md


def test_running_header_and_page_numbers_removed(md):
    assert "ACME Annual Report" not in md
    assert "Page 1 of 2" not in md and "Page 2 of 2" not in md


def test_ruled_table_keeps_merged_cells(md):
    assert '<th rowspan="2">Region</th>' in md
    assert '<th colspan="2">Revenue ($m)</th>' in md
    assert "<td>EMEA</td>" in md and "<td>130</td>" in md


def test_borderless_table_detected_as_pipe_table(md):
    assert "| Segment | Q1 | Q2 |" in md
    assert "| Online and<br>stores | 42 | 47 |" in md
    assert "| Wholesale |  | 19 |" in md


def test_prose_is_not_mistaken_for_table(md):
    assert "| Management" not in md
    assert "| Guidance" not in md


def test_footnote_references_and_definitions(md):
    # Labels are page-prefixed only when the marker repeats in the document.
    assert "strongly[^p1-1]" in md
    assert "year on year.[^2]" in md
    assert "4.2%[^p2-1]" in md
    assert "[^p1-1]: Adjusted for currency effects." in md
    # Continuation line joins the definition it belongs to.
    assert "[^2]: Excludes one-off restructuring costs of $4m." in md
    assert "[^p2-1]: Preliminary, unaudited." in md


def test_no_tables_option_leaves_text(fixture_pdf):
    md = convert_pdf(fixture_pdf, Options(table_strategy="none"))
    assert "<table>" not in md
    assert "| Segment" not in md
    assert "Segment" in md and "Wholesale" in md


def test_keep_margins_option(fixture_pdf):
    md = convert_pdf(fixture_pdf, Options(strip_margins=False))
    assert "ACME Annual Report" in md


def test_cli_writes_file(fixture_pdf, tmp_path):
    out = tmp_path / "out.md"
    result = subprocess.run(
        [sys.executable, "-m", "pdf2md", str(fixture_pdf), "-o", str(out), "--page-markers"],
        capture_output=True,
        text=True,
        cwd=str(tmp_path.parent),
        env={"PYTHONPATH": str(__import__("pathlib").Path(__file__).resolve().parent.parent), "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 0, result.stderr
    text = out.read_text(encoding="utf-8")
    assert "<!-- page 1 -->" in text and "<!-- page 2 -->" in text


def test_cli_missing_file_returns_error(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "pdf2md", str(tmp_path / "nope.pdf")],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(__import__("pathlib").Path(__file__).resolve().parent.parent), "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 1
    assert "error:" in result.stderr


@pytest.mark.parametrize(
    "line, expected",
    [
        ("1 Adjusted for currency.", "1"),
        ("2. Excludes one-offs", "2"),
        ("(3) Estimate", "3"),
        ("* Preliminary", "star"),
        ("¹ Superscript form", "1"),
    ],
)
def test_definition_markers_match(line, expected):
    m = DEF_RE.match(line)
    assert m is not None
    assert normalize_label(m.group(1)) == expected


@pytest.mark.parametrize("line", ["1.5 million in sales", "2019 data", "Total revenue"])
def test_non_definitions_do_not_match(line):
    assert DEF_RE.match(line) is None


def test_normalize_label():
    assert normalize_label("¹") == "1"
    assert normalize_label("(2)") == "2"
    assert normalize_label("*") == "star"
    assert normalize_label("†") == "dagger"


def test_offset_headers_and_bullets(tmp_path):
    from make_fixture import build_offset_header_fixture

    path = tmp_path / "offset.pdf"
    build_offset_header_fixture(path)
    md = convert_pdf(path)
    # Headers offset from their numbers stay in the same columns.
    assert "| Retail | 1,204 | 1,311 | +8.9% |" in md
    assert "| Online | 96 | 140 | +45.8% |" in md
    assert "H1 2025" in md and "H1 2026" in md
    # Bullets are a list, not a two-column table.
    assert "- Satisfaction rose by four points overall." in md
    assert "- Response rates were higher in every office." in md
    assert "| •" not in md


def test_two_column_page_reads_column_by_column(tmp_path):
    from make_fixture import build_two_column_fixture

    path = tmp_path / "columns.pdf"
    build_two_column_fixture(path)
    md = convert_pdf(path)
    # Prose from the two columns must not be joined or tabled.
    assert "|" not in md
    assert md.startswith("# Methodology")
    # Column-first reading: all LEFT text (including the left-column heading) before any RIGHT text.
    assert md.rindex("LEFT") < md.index("RIGHT")
    assert "Results in brief" in md
    assert md.index("Results in brief") < md.index("RIGHT")


def test_contents_block_and_running_headers_removed(tmp_path):
    from make_fixture import build_toc_and_headers_fixture

    path = tmp_path / "toc.pdf"
    build_toc_and_headers_fixture(path)
    md = convert_pdf(path)
    # Table of contents: heading and dot-leader entries gone, real prose kept.
    assert "Contents" not in md
    assert "Introduction" not in md and "Spells" not in md
    assert "Methodology notes" in md
    # Alternating running headers and bare page numbers are gone.
    assert "Epic Level" not in md and "Handbook" not in md
    assert "\n\n7\n\n" not in md and "\n\n4\n\n" not in md
    # Body content on each page survives.
    for n in range(2, 6):
        assert f"Section {n}" in md
    assert md.count("ordinary running text") == 4


def test_keep_contents_option(tmp_path):
    from make_fixture import build_toc_and_headers_fixture

    path = tmp_path / "toc.pdf"
    build_toc_and_headers_fixture(path)
    md = convert_pdf(path, Options(strip_contents=False))
    assert "Introduction" in md


def test_intro_overhang_and_split_shaded_table(tmp_path):
    from make_fixture import build_split_table_fixture

    path = tmp_path / "split.pdf"
    build_split_table_fixture(path)
    md = convert_pdf(path)
    # The left intro is read before the right column, and the right text is not
    # pulled into the left column's prose.
    assert md.index("whether they provoke") < md.index("Right column text")
    # Wrapped labels join their row; section rows stay with their table.
    assert "Cast touch spell (1 round<br>casting time) and touch one target" in md
    assert "| Make dying friend stable | Yes 73 |" in md
    assert "Standard Action" in md and "Move Action" in md


def test_section_table_across_columns_and_pages(tmp_path):
    from make_fixture import build_section_table_fixture

    path = tmp_path / "sections.pdf"
    build_section_table_fixture(path)
    md = convert_pdf(path)
    # One table for the whole run: both columns and both pages.
    assert md.count("| Action Type |") == 1
    assert "## Combat Actions" in md
    # Section rows, groups and wrapped labels.
    assert "| Standard Action |  | Activate magic item |  |  |" in md
    assert "| Standard Action | Activate magic item | Command | No | 84 |" in md
    assert "| Standard Action |  | Cast touch spell (1 round casting time) and touch one target | Yes | 126 |" in md
    # A section that repeats at the top of the next column is not duplicated.
    assert md.count("| Move Action |") == 3
    assert "| Move Action |  | Sheathe weapon | Yes | — |" in md
    # Markers become references, and the numbered notes become definitions.
    assert "| Standard Action |  | Attack (melee)[^1] | No | 16 |" in md
    assert "| Full-Round Action |  | Withdraw[^2] | No | 94 |" in md
    assert "[^1]: This note explains the column and wraps onto a second line." in md
    assert "[^2]: Second note text." in md
    # Running page numbers are not content.
    assert "# 1" not in md and "# 2" not in md


def test_stat_matrix_table_one_table_with_value_columns(tmp_path):
    from make_fixture import build_stat_matrix_fixture

    path = tmp_path / "stats.pdf"
    build_stat_matrix_fixture(path)
    md = convert_pdf(path)
    # One table with a column per stat block, and the two-word labels kept whole.
    assert sum(1 for ln in md.splitlines() if ln.startswith("| --- |")) == 1
    assert "| Animated Object, Tiny | Animated Object, Small | Animated Object, Medium |" in md
    assert "| Base Attack/Grapple: | +0/–9 | +0/–4 | +1/+2 |" in md
    assert "| Hit Dice: | 1/2 d10 (2 hp) | 1d10+10 (15 hp) | 2d10+20 (31 hp) |" in md
    assert "| Challenge Rating: | 1/2 | 1 | 2 |" in md


def test_stat_block_label_lines_stay_separate(tmp_path):
    from make_fixture import build_stat_block_fixture

    path = tmp_path / "block.pdf"
    build_stat_block_fixture(path)
    md = convert_pdf(path)
    lines = md.splitlines()
    assert "Hit Dice: 3d10+12 (28 hp)" in lines
    assert "Initiative: +0" in lines
    assert "Speed: 30 ft. (6 squares), burrow 20 ft." in md
    # The bare page number in the margin is not content.
    assert "14" not in lines and "# 14" not in md
