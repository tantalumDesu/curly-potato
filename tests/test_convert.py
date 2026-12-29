import os
import subprocess
import sys
from pathlib import Path

import pytest
from make_fixture import build_fixture

import pdf2md
from pdf2md import Options, convert_pdf
from pdf2md.footnotes import DEF_RE, normalize_label
from pdf2md.text import Line, Word


def _cli_env():
    """Environment for CLI subprocesses: inherit ours, with the repo importable."""
    env = os.environ.copy()
    root = str(Path(__file__).resolve().parent.parent)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = root if not existing else root + os.pathsep + existing
    return env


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
    assert (
        "Management expects growth to continue into the next financial year, "
        "subject to market conditions."
    ) in md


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
    subprocess.run(
        [sys.executable, "-m", "pdf2md", str(fixture_pdf), "-o", str(out), "--page-markers"],
        capture_output=True,
        text=True,
        cwd=str(tmp_path.parent),
        env=_cli_env(),
        check=True,
    )
    text = out.read_text(encoding="utf-8")
    assert "<!-- page 1 -->" in text and "<!-- page 2 -->" in text


def test_cli_missing_file_returns_error(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "pdf2md", str(tmp_path / "nope.pdf")],
        capture_output=True,
        text=True,
        env=_cli_env(),
        check=False,  # the missing file must exit 1, checked below
    )
    assert result.returncode == 1
    assert "error:" in result.stderr


def test_package_version_matches_installed_metadata():
    from importlib.metadata import PackageNotFoundError, version

    try:
        expected = version("pdf2md")
    except PackageNotFoundError:
        expected = "0.2.1"  # source-tree fallback
    assert pdf2md.__version__ == expected


def test_cli_stdout_is_utf8_even_when_the_locale_is_not(fixture_pdf, monkeypatch):
    # Book output carries characters outside the Windows ANSI code pages;
    # with output redirected, Python would encode stdout with the locale
    # encoding and crash midway. The CLI reconfigures stdout to UTF-8.
    import io

    from pdf2md.__main__ import main

    buf = io.BytesIO()
    wrapper = io.TextIOWrapper(buf, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", wrapper)
    assert main([str(fixture_pdf)]) == 0
    wrapper.flush()
    assert "# Financial Summary" in buf.getvalue().decode("utf-8")


def test_cli_version_flag(capsys):
    from pdf2md.__main__ import main

    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert capsys.readouterr().out.startswith("pdf2md ")


def test_image_only_pdf_reports_no_extractable_text(tmp_path, capsys):
    from make_fixture import build_image_only_fixture

    from pdf2md.__main__ import main

    path = tmp_path / "scanned.pdf"
    build_image_only_fixture(path)
    with pytest.raises(ValueError, match="no extractable text"):
        convert_pdf(path)
    assert main([str(path)]) == 1
    assert "no extractable text" in capsys.readouterr().err


def test_atomic_write_replaces_and_preserves_on_failure(tmp_path, monkeypatch):
    from pdf2md.__main__ import _write_output

    out = tmp_path / "out.md"
    out.write_text("old contents\n", encoding="utf-8")
    _write_output(out, "new contents\n")
    assert out.read_text(encoding="utf-8") == "new contents\n"

    def failing_replace(src, dst):
        raise OSError("simulated rename failure")

    monkeypatch.setattr("pdf2md.__main__.os.replace", failing_replace)
    with pytest.raises(OSError, match="simulated rename failure"):
        _write_output(out, "must not land\n")
    # The previous file survives and no temporary file is left behind.
    assert out.read_text(encoding="utf-8") == "new contents\n"
    assert [p.name for p in tmp_path.iterdir()] == ["out.md"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"table_strategy": "bogus"},
        {"table_strategy": None},
        {"footnote_zone": -0.1},
        {"footnote_zone": 1.1},
        {"footnote_zone": True},
        {"footnote_zone": False},
        {"footnote_zone": [0.5]},
        {"footnote_zone": float("nan")},
        {"footnote_zone": float("inf")},
        {"footnote_zone": "0.5"},
        {"margin": -0.1},
        {"margin": 0.51},
        {"margin": True},
        {"workers": 0},
        {"workers": -2},
        {"workers": 1.5},
        {"workers": "2"},
    ],
)
def test_invalid_options_are_rejected(kwargs):
    with pytest.raises(ValueError):
        Options(**kwargs)


def test_options_accept_int_fractions():
    # Whole numbers are fine for the fraction options; bools are not.
    opts = Options(footnote_zone=1, margin=0)
    assert opts.footnote_zone == 1 and opts.margin == 0


def test_parallel_extraction_matches_serial(fixture_pdf):
    serial = convert_pdf(fixture_pdf, Options(workers=1))
    parallel = convert_pdf(fixture_pdf, Options(workers=2))
    assert parallel == serial


def test_cli_workers_flag(fixture_pdf, tmp_path):
    out = tmp_path / "out.md"
    subprocess.run(
        [sys.executable, "-m", "pdf2md", str(fixture_pdf), "-o", str(out), "--workers", "2"],
        capture_output=True,
        text=True,
        env=_cli_env(),
        check=True,
    )
    assert out.read_text(encoding="utf-8") == convert_pdf(fixture_pdf, Options(workers=1))


def test_convert_corrupt_pdf_raises_value_error(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a PDF at all")
    with pytest.raises(ValueError, match="could not read PDF"):
        convert_pdf(bad)


def test_cli_corrupt_pdf_returns_error(tmp_path, capsys):
    from pdf2md.__main__ import main

    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a PDF at all")
    assert main([str(bad)]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("error:")
    assert "Traceback" not in captured.err


def test_cli_refuses_to_overwrite_input_pdf(fixture_pdf, tmp_path, capsys):
    from pdf2md.__main__ import main

    source = tmp_path / "input.pdf"
    source.write_bytes(fixture_pdf.read_bytes())
    before = source.read_bytes()
    assert main([str(source), "-o", str(source)]) == 1
    assert "output path must be different" in capsys.readouterr().err
    assert source.read_bytes() == before


def test_cli_output_write_error_returns_error(fixture_pdf, tmp_path, capsys):
    from pdf2md.__main__ import main

    # The output path is an existing directory, so writing to it must fail tidily.
    assert main([str(fixture_pdf), "-o", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("error:")
    assert "Traceback" not in captured.err


def test_cli_rejects_out_of_range_footnote_zone(fixture_pdf, capsys):
    from pdf2md.__main__ import main

    assert main([str(fixture_pdf), "--footnote-zone", "2"]) == 1
    assert "footnote_zone" in capsys.readouterr().err


def test_roll_table_run_stays_prose(tmp_path):
    # A zero-padded d20-style hook table ("01 …", "02 …" …) is a printed
    # table, not notes: as a run it stays prose in place, while a genuine
    # note on the same page is still collected.
    from make_fixture import build_roll_table_fixture

    path = tmp_path / "rolltable.pdf"
    build_roll_table_fixture(path)
    md = convert_pdf(path)
    import re as _re

    assert not _re.search(r"\[\^\d+\]:\s*Talk your way", md)
    assert "01 Talk your way out of a bargain" in md
    assert "03 Negotiate peace between a town and a tribe." in md
    assert "[^1]: This note is real and must be collected." in md


def test_score_range_rows_are_not_footnotes(tmp_path):
    # A row whose first column is a score range ("30 or higher ...") starts
    # with what looks like a marker; the digit belongs to the range phrase,
    # so the row stays prose while the real note beside it is collected.
    from make_fixture import build_range_row_fixture

    path = tmp_path / "rangerow.pdf"
    build_range_row_fixture(path)
    md = convert_pdf(path)
    import re as _re

    assert not _re.search(
        r"\[\^[^\]]+\]:\s*or (?:higher|lower|more|less)\b", md
    )
    assert "30 or higher Pool of the Endless" in md
    assert "[^1]: This note is real and must be collected." in md


def test_front_matter_pages_are_dropped(tmp_path):
    # The reader wants the cover, designer credits and legal/address pages
    # gone; content that merely mentions similar words stays.
    from make_fixture import build_front_matter_fixture

    path = tmp_path / "frontmatter.pdf"
    build_front_matter_fixture(path)
    md = convert_pdf(path)
    assert "PLAY MORE" not in md
    assert "Julia Martin" not in md
    assert "P.O. Box" not in md
    assert "The editor of the gazette records every beast" in md


def test_sidebar_ornament_glyphs_are_hidden():
    # WotC 3.5 books draw sidebar borders with a font whose glyphs map to the
    # letters p, q, r and s; the runs are ornament, never words. They are
    # flagged hidden rather than blanked: their geometry still shapes layout
    # (gutters, table columns), and only rendered text skips them.
    from pdf2md.text import clean_extracted_text, is_ornament

    for token in ("pqqqqrs", "pqqqqqqqqqqqqqqqqqqqqrs", "Pqqqqrs", "fpqqqqrs", "pqqrs"):
        assert is_ornament(token), token
        assert clean_extracted_text(token) == token, token
    for word in ("square", "spqr", "quest", "purpose", "pqr", "thoqqua"):
        assert not is_ornament(word), word


def test_notes_slightly_smaller_than_the_body_are_collected(tmp_path):
    from make_fixture import build_small_note_fixture

    path = tmp_path / "smallnote.pdf"
    build_small_note_fixture(path)
    md = convert_pdf(path)
    assert "[^1]: This note is set at eight point eight and is collected." in md
    lines = md.splitlines()
    assert "2 Full body size digits here stay prose, not footnotes." in lines


def test_glued_marker_opens_a_definition(tmp_path):
    from make_fixture import build_glued_marker_fixture

    path = tmp_path / "glued.pdf"
    build_glued_marker_fixture(path)
    md = convert_pdf(path)
    # The star glued to the note's first word still opens the definition...
    assert "[^star]: New spell described in Chapter 6 of this book." in md
    # ...and the glued reference in the body resolves to it.
    assert "body claim[^star] needs a cited source here" in md
    # An ASCII digit glued to a letter ("2nd", "1.5") is a word, not a marker.
    assert "The 2nd level of the dungeon is dark and full of 1.5 mile walks." in md


def test_decorative_oversized_folio_is_removed(tmp_path):
    from make_fixture import build_decorative_folio_fixture

    path = tmp_path / "bigfolio.pdf"
    build_decorative_folio_fixture(path)
    md = convert_pdf(path)
    assert " 30" not in md and not md.rstrip().endswith("30")
    assert "2003" in md  # a body-sized bare number on the line is content
    assert "decorative folio" in md


def test_unresolved_cid_glyphs_do_not_leak():
    from pdf2md.text import clean_extracted_text

    assert clean_extracted_text("(cid:127)") == "•"
    assert clean_extracted_text("(cid:129) Sidebar point") == "• Sidebar point"
    assert "(cid:" not in clean_extracted_text("a(cid:999)b")


def test_matrix_and_sectioned_options_are_independent(tmp_path):
    from make_fixture import build_section_table_fixture, build_stat_matrix_fixture

    stats = tmp_path / "stats.pdf"
    build_stat_matrix_fixture(stats)
    # Turning section-headed tables off must not disable stat matrices.
    assert "| Hit Dice: |" in convert_pdf(stats, Options(sectioned_tables=False))
    assert "| Hit Dice: |" not in convert_pdf(stats, Options(matrix_tables=False))

    sections = tmp_path / "sections.pdf"
    build_section_table_fixture(sections)
    # ...and turning stat matrices off must not disable section-headed tables.
    assert "| Action Type |" in convert_pdf(sections, Options(matrix_tables=False))
    assert "| Action Type |" not in convert_pdf(sections, Options(sectioned_tables=False))


def test_cli_matrix_flag_switches_are_independent(tmp_path, capsys):
    from make_fixture import build_stat_matrix_fixture

    from pdf2md.__main__ import main

    stats = tmp_path / "stats.pdf"
    build_stat_matrix_fixture(stats)
    assert main([str(stats), "--no-sectioned-tables"]) == 0
    assert "| Hit Dice: |" in capsys.readouterr().out
    assert main([str(stats), "--no-matrix-tables"]) == 0
    assert "| Hit Dice: |" not in capsys.readouterr().out


def test_matrix_render_escapes_pipes():
    from pdf2md.matrix import _Chunk, _render

    chunk = _Chunk(
        page=1,
        x0=0.0,
        x1=10.0,
        top=0.0,
        bottom=10.0,
        columns=[("A|B", 0.0)],
        rows=[("Label:|", ["x|y"])],
        consumed=[],
        family="A",
        labels=("Label:|",),
    )
    rendered = _render([chunk])
    assert "| A\\|B |" in rendered
    assert "| Label:\\| | x\\|y |" in rendered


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
    assert (
        "| Standard Action |  | Cast touch spell (1 round casting time) "
        "and touch one target | Yes | 126 |"
    ) in md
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


def test_same_marker_from_three_sources_gets_unique_labels(tmp_path):
    from make_fixture import build_duplicate_footnote_fixture

    path = tmp_path / "dups.pdf"
    build_duplicate_footnote_fixture(path)
    md = convert_pdf(path)
    # Each reference resolves to the note belonging to its own source.
    assert "Body claim[^p1-1] needs" in md
    assert "Alpha[^p1-1-2]" in md
    assert "Beta[^p1-1-3]" in md
    # Every definition is present exactly once, under a unique label.
    assert md.count("[^p1-1]:") == 1
    assert "[^p1-1]: Zone note for the body claim." in md
    assert "[^p1-1-2]: Alpha table note." in md
    assert "[^p1-1-3]: Beta table note." in md


def test_two_section_tables_reusing_a_marker_get_unique_labels(tmp_path):
    from make_fixture import build_two_section_tables_fixture

    path = tmp_path / "twosections.pdf"
    build_two_section_tables_fixture(path)
    md = convert_pdf(path)
    # Each run's row references its own run's note, not the first note printed "1".
    assert "Attack (melee)[^p1-1]" in md
    assert "Withdraw[^p1-1-2]" in md
    assert md.count("[^p1-1]:") == 1
    assert "[^p1-1]: Left table note." in md
    assert "[^p1-1-2]: Right table note." in md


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


def test_book_paragraphs_join_despite_flush_left_headings(tmp_path):
    from make_fixture import build_book_paragraph_fixture

    path = tmp_path / "book.pdf"
    build_book_paragraph_fixture(path)
    md = convert_pdf(path)
    # Wrapped lines join into single paragraphs even though the heading starts
    # further left than the body margin (Monster Manual-style layout).
    assert (
        "The elder arrowhawk circles high above the cliffs and watches for prey below "
        "with eyes that miss very little indeed."
    ) in md
    assert (
        "It dives only when the wind is right and the sun is behind its wings, so "
        "its shadow never betrays the attack."
    ) in md
    # ...and they remain two paragraphs, not one merged block or six fragments.
    assert md.count("The elder arrowhawk") == 1 and md.count("It dives only") == 1


def test_two_column_contents_block_removed(tmp_path):
    from make_fixture import build_two_column_contents_fixture

    path = tmp_path / "toc2.pdf"
    build_two_column_contents_fixture(path)
    md = convert_pdf(path)
    assert "Contents" not in md
    assert "Introduction" not in md and "Incorporeality" not in md
    assert "Methodology notes are real content" in md


def test_contents_entries_sharing_a_line_are_removed():
    # On multi-column contents pages the gutter can be misread, merging two
    # entries (and their dot leaders) into one long line per visual row.
    from pdf2md.cleanup import strip_contents
    from pdf2md.text import Line, Word

    def word(text, x, top, size=9.0):
        return Word(text=text, x0=x, x1=x + 10, top=top, bottom=top + size, size=size)

    def line(words, top, side=0):
        return Line(words, side=side)

    heading = line([word("Contents", 0, 0, 18.0)], 0)
    entries = []
    for r in range(4):
        words = []
        x = 0
        # Leader dots as separate glyphs, as real books render them: ". . . ."
        for token in ["Alpha", "entry"] + ["."] * 12 + ["5", "Beta", "entry"] + ["."] * 12 + ["62"]:
            words.append(word(token, x, 20 + r * 12))
            x += 15
        entries.append(line(words, 20 + r * 12))
    fragment = line([word("62", 300, 30)], 30, side=1)  # page number in the other column
    prose = line(
        [word(w, i * 15, 90) for i, w in enumerate(
            "Real body text follows the contents block and must be kept here always.".split()
        )],
        90,
    )
    lines = [heading, *entries, fragment, prose]
    kept, still_open = strip_contents(lines, lambda ln: (0, ln.side or 0), 9.0)
    assert not still_open
    texts = [" ".join(w.text for w in ln.words) for ln in kept]
    assert texts == [" ".join(w.text for w in prose.words)]


def test_folio_sharing_a_line_is_removed(tmp_path):
    from make_fixture import build_folio_fixture

    path = tmp_path / "folio.pdf"
    build_folio_fixture(path)
    md = convert_pdf(path)
    assert "single careful summary of the findings." in md
    assert "20" not in md.split()
    assert not md.startswith("20")


def test_sidebar_text_does_not_interleave_with_prose(tmp_path):
    from make_fixture import build_sidebar_fixture

    path = tmp_path / "sidebar.pdf"
    build_sidebar_fixture(path)
    md = convert_pdf(path)
    # The main sentences arrive whole, with no sidebar words inside them.
    assert (
        "Main text flows around the box and keeps its own sentences together "
        "here for the reader of this page."
    ) in md
    assert "Side point 1 stays apart" in md
    assert md.index("Main text flows") < md.index("Side point")


def test_paragraph_continues_across_columns(tmp_path):
    from make_fixture import build_cross_column_fixture

    path = tmp_path / "crosscol.pdf"
    build_cross_column_fixture(path)
    md = convert_pdf(path)
    # The sentence started in the left column finishes in the right one.
    assert (
        "each service on a five point scale with results weighted by grade "
        "and region in the final published tables."
    ) in md
    # A capitalised, indented first line in the right column stays a new paragraph.
    assert "Results in brief were also shared with every office." in md
    assert "tables.\n\nResults in brief" in md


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


def test_three_column_contents_is_removed(tmp_path):
    from make_fixture import build_three_column_contents_fixture

    path = tmp_path / "contents3.pdf"
    build_three_column_contents_fixture(path)
    md = convert_pdf(path)
    assert "Alpha Entry" not in md and "Theta Entry" not in md
    assert "Real Opening Chapter" in md
    assert "genuine content that follows" in md


def test_index_continuing_onto_next_page_is_removed(tmp_path):
    from make_fixture import build_index_continuation_fixture

    path = tmp_path / "index2.pdf"
    build_index_continuation_fixture(path)
    md = convert_pdf(path)
    assert "Topic number" not in md and "Zebra topic" not in md
    assert "Afterword Heading" in md
    assert "genuine content that follows the" in md


def test_stat_block_attacks_damage_not_a_table(tmp_path):
    from make_fixture import build_justified_stat_fixture

    path = tmp_path / "stat30.pdf"
    build_justified_stat_fixture(path)
    md = convert_pdf(path)
    assert "Attacks:" in md and "2 touches +49 melee" in md
    assert "Damage:" in md and "eye ray negative level" in md
    assert "|" not in md


def test_shaded_alternating_rows_form_one_table(tmp_path):
    from make_fixture import build_shaded_table_fixture

    path = tmp_path / "shaded.pdf"
    build_shaded_table_fixture(path)
    md = convert_pdf(path)
    assert md.count("| Level | Special |") == 1
    assert "| 21st | — |\n| 22nd | — |\n| 23rd | Bonus feat |" in md
    assert "| 26th | Bonus feat |" in md
    assert "Prose after the table stays prose" in md


def test_wrapped_bold_labels_join_but_titles_stay_separate(tmp_path):
    from make_fixture import build_wrapped_label_fixture

    path = tmp_path / "wrapped.pdf"
    build_wrapped_label_fixture(path)
    md = convert_pdf(path)
    lines = md.splitlines()
    assert "Skill Points at Each Additional Level: 2 + Int modifier" in lines
    assert "Turn or Rebuke Undead: Use the class level for the check" in lines
    assert "Large Magical Beast" in lines
    assert "Hit Dice: 3d10+12 (28 hp)" in lines


def test_small_table_at_page_bottom_is_not_harvested_as_footnotes(tmp_path):
    from make_fixture import build_bottom_table_footnote_fixture

    path = tmp_path / "bottom_table.pdf"
    build_bottom_table_footnote_fixture(path)
    md = convert_pdf(path)
    defs = [ln for ln in md.splitlines() if ln.startswith("[^")]
    # The numeric rows stay a table on the page...
    assert "| 0 | — | — | — | Inspire competence |" in md
    assert "| 2 | 1 | 0 | — | Suggestion |" in md
    assert "1 Feat, improved grab" in md
    # ...and only the genuine note becomes a footnote definition.
    assert defs == ["[^1]: Genuine note for the table above."]


def test_serial_pages_do_not_retain_pdf_objects(fixture_pdf):
    import pdf2md.convert as convert_mod

    pages, ruled = convert_mod._extract_serial(str(fixture_pdf), 2, Options())
    assert [p.number for p in pages] == [1, 2]
    assert all(not hasattr(p, "obj") for p in pages)
    assert sorted(ruled) == [1, 2]
    assert all(p.words for p in pages)


def test_serial_extraction_recycles_the_pdf(fixture_pdf, monkeypatch):
    import pdf2md.convert as convert_mod

    # Reopening the document for every page must not change the output.
    expected = convert_pdf(fixture_pdf, Options(workers=1))
    monkeypatch.setattr(convert_mod, "_EXTRACT_BATCH", 1)
    assert convert_pdf(fixture_pdf, Options(workers=1)) == expected


def _die_worker_task(number):
    """Stand-in extraction task that dies hard, as an OOM-killed worker does."""
    os._exit(1)


@pytest.mark.skipif(
    __import__("multiprocessing").get_start_method() != "fork",
    reason="simulating a dead worker needs fork",
)
def test_dead_worker_reports_stall_instead_of_hanging(fixture_pdf, monkeypatch):
    import pdf2md.convert as convert_mod

    monkeypatch.setattr(convert_mod, "_extract_page_task", _die_worker_task)
    monkeypatch.setattr(convert_mod, "_STALL_SECONDS", 2)
    with pytest.raises(ValueError, match="stalled"):
        convert_pdf(fixture_pdf, Options(workers=2))


def test_snaking_strip_tables_are_reassembled(tmp_path):
    from make_fixture import build_strip_table_fixture

    path = tmp_path / "strips.pdf"
    build_strip_table_fixture(path)
    md = convert_pdf(path)
    lines = md.splitlines()
    # Entries are reassembled in roll order across the snake.
    assert "| d% | Feature/Furnishing |" in lines
    assert lines.index("| 01 | Alcove |") < lines.index("| 09 | Bookcase |")
    assert lines.index("| 09 | Bookcase |") < lines.index("| 17 | Chair |")
    assert lines.index("| 17 | Chair |") < lines.index("| 24 | Workbench |")
    # A wrapped entry name joins its continuation line.
    assert "| 04 | Arrow slit hole (ceiling) |" in lines
    # A priced strip table keeps its right-aligned value column.
    assert "| d% | Item | Market Price |" in lines
    assert "| 01 | Quaal's feather token, anchor | 50 gp |" in lines
    assert "| 08 | Bracers of armor +1 | 1,000 gp |" in lines
    assert "| 16 | Vestment, druid's | 3,750 gp |" in lines
    # No entry is mistaken for a footnote; the prose around survives.
    assert "[^" not in md
    assert "Random furnishings for the dungeon are listed" in md
    assert "After the table, the text continues with" in md


def test_strip_tables_can_be_disabled(tmp_path):
    from make_fixture import build_strip_table_fixture

    path = tmp_path / "strips.pdf"
    build_strip_table_fixture(path)
    md = convert_pdf(path, Options(strip_tables=False))
    assert "| 01 | Alcove |" not in md
    assert "Alcove" in md  # the text still flows, just not as a table


def test_cli_no_strip_tables_flag(tmp_path):
    from make_fixture import build_strip_table_fixture

    src = tmp_path / "strips.pdf"
    build_strip_table_fixture(src)
    out = tmp_path / "out.md"
    subprocess.run(
        [sys.executable, "-m", "pdf2md", str(src), "-o", str(out), "--no-strip-tables"],
        capture_output=True,
        text=True,
        env=_cli_env(),
        check=True,
    )
    assert "| 01 | Alcove |" not in out.read_text(encoding="utf-8")


def test_strip_gate_boundary_cases_stay_text(tmp_path):
    # The strip reader's plausibility gates: a table one entry short of the
    # 16-entry minimum, a sequence starting at 2, and a single strip with no
    # snake all stay plain text (see tests/test_strips.py for the unit pins).
    from make_fixture import (
        build_strip_single_fixture,
        build_strip_table_short_fixture,
        build_strip_table_start2_fixture,
    )

    for build in (
        build_strip_table_short_fixture,
        build_strip_table_start2_fixture,
        build_strip_single_fixture,
    ):
        path = tmp_path / f"{build.__name__}.pdf"
        build(path)
        md = convert_pdf(path)
        assert "| 01 |" not in md, build.__name__
        assert "Alcove" in md, build.__name__


def test_matrix_tables_with_identical_labels_on_distant_pages_stay_separate(tmp_path):
    # The same header family and row-label set recur across a monster book;
    # tables more than one page apart must not merge into one (the merge rule
    # only chains adjacent chunks: beside the previous chunk on the same page,
    # or directly below it on the next page).
    from make_fixture import build_two_matrix_tables_fixture

    path = tmp_path / "twomatrix.pdf"
    build_two_matrix_tables_fixture(path)
    md = convert_pdf(path, Options(page_markers=True))
    before, rest = md.split("<!-- page 2 -->", 1)
    assert "|  | Animated Object, Tiny | Animated Object, Small |" in before
    assert "|  | Animated Object, Large | Animated Object, Huge |" in rest
    def seps(text):
        return sum(1 for ln in text.splitlines() if ln.startswith("| ---"))

    assert seps(before) == 1 and seps(rest) == 1


def test_matrix_continuation_on_the_next_page_merges(tmp_path):
    # The positive case: a chunk repeating the labels at the same position on
    # the next page joins the table, adding its column. Page 2's words are all
    # consumed by the table, which must not be mistaken for a scanned PDF.
    from make_fixture import build_matrix_continuation_fixture

    path = tmp_path / "cont.pdf"
    build_matrix_continuation_fixture(path)
    md = convert_pdf(path, Options(page_markers=True))
    assert sum(1 for ln in md.splitlines() if ln.startswith("| ---")) == 1
    assert "|  | Animated Object, Tiny | Animated Object, Small | Animated Object, Medium |" in md
    assert "| Hit Dice: | 1/2 d10 (2 hp) | 1d10+10 (15 hp) | 4d10+40 (62 hp) |" in md


def test_unicode_superscript_marker_becomes_a_reference(tmp_path):
    # A footnote marker printed as a superscript digit glyph ("¹") at body
    # size announces itself by its characters, not by its size or position.
    from make_fixture import build_unicode_superscript_fixture

    path = tmp_path / "uni.pdf"
    build_unicode_superscript_fixture(path)
    md = convert_pdf(path)
    assert "| Standard Action |  | Attack (melee)[^1] | No | 16 |" in md
    assert "[^1]: This note explains the marker." in md


def test_body_size_fallback_accumulates_every_word():
    # Documents with no six-word line fall back to the most common word size
    # over all words; the counts must accumulate per size, not keep one word's
    # character count (a single long word must not outvote the body text).
    import pdf2md.convert as convert_mod
    from pdf2md.text import Word

    words = [Word("x", 0, 5, 10.0 * i, 10.0 * i + 9, 9.0) for i in range(20)]
    words.append(Word("a long word here", 0, 80, 500, 507, 7.0))
    pages = [convert_mod._Page(number=1, height=800.0, words=words)]
    assert convert_mod._body_size(pages) == 9.0


def test_fused_baselines_split_by_virtual_gutter(tmp_path):
    # Cityscape prints a second table copy beside the real one on shared
    # baselines; every fused line leaves a wide gap before the right-hand
    # stream, but the left fragment ends in a digit (a DC value), which the
    # sidebar margin splitter must keep. Only a virtual gutter cuts the
    # streams apart, and the right stream then reads as an indexed table.
    from make_fixture import build_fused_gutter_fixture

    path = tmp_path / "fused.pdf"
    build_fused_gutter_fixture(path)
    md = convert_pdf(path)
    # The right-hand stream is a table with the real header and rows, and
    # the wrapped continuation joined into the prose cell.
    assert "| DC | Result |" in md
    assert "| 10 | Knows lorem ipsum<br>dolor |" in md
    assert "| 50 | Sings lorem ipsum<br>dolor |" in md
    # The left fragments are content (never discarded) and stay prose.
    assert "Arcana lore 10 History lore 10 Nature lore 20" in md
    assert "Engineering 60 Architecture 60" in md


def test_numbered_domain_list_keeps_entries_separate(tmp_path):
    # Complete Divine prints domain spell lists as numbered entries, one
    # per line with indented wrapped continuations; the builder must start
    # a new paragraph at each running number and rejoin each wrap to its
    # own entry, not run the entries together.
    from make_fixture import build_domain_list_fixture

    path = tmp_path / "domains.pdf"
    build_domain_list_fixture(path)
    md = convert_pdf(path)
    lines = [ln.strip() for ln in md.splitlines() if ln.strip()]
    # Each numbered entry opens a paragraph of its own: the chain steps
    # (1, 2, 3) and the first entry follows the short caption.
    assert "1 Tree Stride: Step from one tree to a distant tree." in lines
    assert "2 Wind Walk: You and your allies turn vaporous and travel fast." in lines
    assert "3 Bless: Allies gain +1 attack and +1 on saves." in lines
    # No entry's wrap leaks into the next entry, and the run never becomes
    # a table (the wraps hang off the prose column's x).
    assert "distant tree. 2 Wind Walk" not in md
    assert "travel fast. 3 Bless" not in md
    assert "<table>" not in md
    # The left column's bold-named entries stay paragraphs with their own
    # wraps rejoined.
    assert (
        "Visage of the Deity: As lesser visage of the deity, "
        "but you become celestial or fiendish."
    ) in lines
    assert (
        "Zealot Pact: You automatically gain combat bonuses "
        "when you attack someone of opposite alignment."
    ) in lines


def test_folio_on_last_body_line_baseline_is_dropped(tmp_path):
    # Monster Manual IV prints the folio on the final body line's baseline,
    # far right beside a border glyph; the line is not a lone folio line, so
    # only the shared-baseline folio word rule removes it — and only the
    # folio, never the body text on that line.
    from make_fixture import build_baseline_folio_fixture

    path = tmp_path / "folio.pdf"
    build_baseline_folio_fixture(path)
    md = convert_pdf(path)
    assert "the page beside the printed folio number and the rule" in md
    lines = [ln.strip() for ln in md.splitlines() if ln.strip()]
    assert not any(ln.endswith(" 1") and "rule" not in ln for ln in lines)


def test_tight_roll_rows_form_one_table(tmp_path):
    # The Magic Item Compendium's level tables mix wide-gutter and
    # tight-gap roll rows; a tight row prints as a single segment and a
    # three-segment row prints with a large gap before the name. The
    # majority rule must pick the segment count shared by most rows (not
    # the widest one), the trailing tight row must not be dropped, and the
    # three-segment row's tail must not stretch the name column's left
    # edge over the roll column.
    from make_fixture import build_tight_roll_fixture

    path = tmp_path / "tightroll.pdf"
    build_tight_roll_fixture(path)
    md = convert_pdf(path)
    # The table reads with its real header and every row, whatever that
    # row's gap printed as.
    assert "| d% | Page Item Name |" in md
    assert "| 01-03 | D244 Staff of earth and stone |" in md
    assert "| 04-05 | M154 Cognizance crystal, 17 points |" in md
    assert "| 15 | D268 Well of many worlds |" in md
    assert "| 43 | D247 Apparatus of Kwalish |" in md
    assert "| 84-100 | M282 +7 weapon |" in md
    assert "| 95-100 | M282 +10 armor |" in md
    # The roll column is not cut off into a phantom second stream, and the
    # flanking prose stays prose.
    assert "<table>" not in md
    assert "Roll on the table to find one at random." in md
    assert "named is the one the party finds in the vault." in md


# ------------------------------------------------------ virtual corridor guard

def _cw(text, x0, top):
    """A word box ~4.5pt per glyph wide, like body text at 10pt."""
    return Word(
        text=text, x0=x0, x1=x0 + len(text) * 4.5, top=top, bottom=top + 10.0, size=10.0
    )


def _class_grid_lines():
    """A wide class table (Tome of Battle's): caption, two bold header lines, rows.

    Every vertical band between the table's column groups is word-free, so
    without the guard the corridor finds a cut that splits one table in two.
    """
    caption = [
        ("Table", 108), ("1-1:", 135), ("The", 154), ("Crusader", 173),
        ("Hit", 270), ("Die:", 288), ("d10", 308),
    ]
    head_a = [
        ("Base", 153), ("Fort", 223), ("Ref", 249), ("Will", 272),
        ("Maneuvers", 453), ("Maneuvers", 508), ("Stances", 561),
    ]
    head_b = [
        ("Level", 120), ("Attack", 153), ("Bonus", 179), ("Save", 222), ("Save", 246),
        ("Save", 270), ("Special", 303), ("Known", 461), ("Readied", 514), ("Known", 563),
    ]
    row = [
        ("1st", 120), ("+1", 153), ("+2", 226), ("+0", 250), ("+0", 274),
        ("Furious", 303), ("counterstrike,", 334), ("steely", 388), ("resolve", 412),
        ("5", 441), ("5", 472), ("5", 520), ("(2)", 527), ("1", 574),
    ]
    lines = [
        Line([_cw(t, x, top) for t, x in words]
             ) for words, top in ((caption, 100.0), (head_a, 113.0), (head_b, 123.0))
    ]
    for i in range(20):
        top = 133.0 + i * 10.0
        lines.append(Line([_cw(t, x, top) for t, x in row]))
    return lines


def _prose_fused_with_roll_lines():
    """A prose stream fused end to end with a roll table: the intended case."""
    lines = []
    for i in range(10):
        top = 100.0 + i * 11.0
        x = 72.0
        words = []
        for t in ["Goblins", "laws", "more", "easily", "than", "their", "smaller"]:
            words.append(_cw(t, x, top))
            x += len(t) * 4.5 + 2.8  # ordinary word spaces
        words.append(_cw("10", 340.0, top))
        words.append(_cw("Knows", 372.0, top))
        words.append(_cw("lorem", 404.0, top))
        lines.append(Line(words))
    return lines


def test_corridor_refuses_a_cut_through_a_column_grid():
    from pdf2md.convert import _virtual_corridor

    # Any cut here would split one wide table into two tables.
    assert _virtual_corridor(_class_grid_lines()) is None


def test_corridor_still_cuts_prose_from_a_fused_table():
    from pdf2md.convert import _virtual_corridor

    cut = _virtual_corridor(_prose_fused_with_roll_lines())
    assert cut is not None and 300 < cut < 360


def test_class_grid_keeps_one_table_and_folds_its_header(tmp_path):
    """A wide class table stays one table, with its two-line header folded."""
    from make_fixture import build_class_grid_fixture

    path = tmp_path / "grid.pdf"
    build_class_grid_fixture(path)
    md = convert_pdf(str(path), Options(workers=1))
    # The tail columns are not cut off into a second table.
    assert md.count("<table>") == 0
    assert md.count("\n| --- |") == 1
    header, _sep, *rows = [ln for ln in md.splitlines() if ln.startswith("|")]
    assert header == (
        "| Level | Base<br>Attack Bonus | Fort<br>Save | Ref<br>Save | Will<br>Save"
        " | Special | Maneuvers<br>Known | Maneuvers<br>Readied | Stances<br>Known |"
    )
    assert rows[0] == (
        "| 1st | +1 | +2 | +0 | +0 | Furious counterstrike | 5 | 5 (2) | 1 |"
    )
    assert rows[-1].startswith("| 8th | +8/+3 | +6 | +2 | +2 | Steely resolve 15 | 8 |")
    # The caption is prose above the table, and the surrounding prose survives.
    assert "Table 1-1: The Crusader" in md
    assert "Crusaders train until the flash of divine inspiration" in md
    assert "the page, which must stay out of the table above it entirely." in md


def test_label_block_without_a_header_is_not_given_one(tmp_path):
    """A headerless label:value stat block renders headerless, not with a
    data row promoted to the GFM header."""
    from make_fixture import build_label_block_fixture

    path = tmp_path / "labels.pdf"
    build_label_block_fixture(path)
    md = convert_pdf(str(path), Options(workers=1))
    assert "| Hit Dice: |" not in md  # not a header row
    assert "<th>" not in md
    assert "<td>Hit Dice:</td>" in md
    assert "<td>Alignment:</td>" in md
    assert "Always neutral evil" in md
    assert "Below the block, ordinary prose continues" in md


def _grid_lines_with_text_columns():
    """A wide table's column grid at the same x where two text columns meet.

    The Vassal of Bahamut page: the corridor between the class table's column
    groups is also the boundary between the article's prose column and its
    stat sidebar, so the cut must survive the cell test on the evidence the
    text columns give it.
    """
    lines = []
    for i in range(12):
        top = 60.0 + i * 12
        cells = [("+1", 150), ("+2", 250), ("+0", 300), ("feat", 356), ("1", 424), ("0", 480)]
        lines.append(Line([_cw(t, x, top) for t, x in cells]))
    for i in range(24):
        top = 230.0 + i * 12
        left = [("word", 72.0 + k * 26.0) for k in range(8)]
        right = [("side", 400.0 + k * 26.0) for k in range(7)]
        lines.append(Line([_cw(t, x, top) for t, x in left + right]))
    return lines


def test_corridor_keeps_a_cut_the_text_columns_need():
    from pdf2md.convert import _separates_text_columns, _virtual_corridor

    lines = _grid_lines_with_text_columns()
    assert _separates_text_columns(lines, 356.0)
    cut = _virtual_corridor(lines)
    # Some corridor in the region is found: the page separates into columns.
    assert cut is not None and cut > 300


def test_corridor_has_no_text_evidence_in_a_table_alone():
    from pdf2md.convert import _separates_text_columns

    assert not _separates_text_columns(_class_grid_lines(), 471.0)
