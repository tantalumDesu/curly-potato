"""Tests for pdf2md.frames: the structure a page draws.

Where the geometry matters, these tests use the numbers measured from the real
books (Dungeon Master's Guide page 96, three ruled blocks and a caption set over
the left one) rather than invented ones, because a synthetic page that draws a
tidier grid than the books do would test the predicate and not the world.
"""

import pytest
from make_fixture import build_fixture, build_shaded_table_fixture

from pdf2md import Options, convert_pdf
from pdf2md.frames import Frames

# --- Dungeon Master's Guide p96, as the file draws it (pdfplumber coordinates) ---
# Three blocks, each 151pt wide, rules every 20.8pt. The left block's first rule
# sits at y 84.7 and the other two at 62.2: they do not share a row grid.
DMG_P96 = {
    "left": (74.0, 225.0, [84.7 + 20.8 * i for i in range(20)]),
    "mid": (249.0, 400.0, [62.2 + 20.8 * i for i in range(22)]),
    "right": (423.0, 575.0, [62.2 + 20.8 * i for i in range(24)]),
}
CAPTION = (64.0, 116.0, 44.3, 53.0)  # "Table 3-25:" - left of the box, above its first rule


def hline(x0, x1, y):
    return {"x0": x0, "x1": x1, "top": y, "bottom": y, "fill": False}


def bar(x0, x1, y0, y1):
    return {"x0": x0, "x1": x1, "top": y0, "bottom": y1, "fill": True}


class FakePage:
    """The three collections Frames reads off a pdfplumber page."""

    def __init__(self, lines=(), rects=(), curves=()):
        self.lines, self.rects, self.curves = list(lines), list(rects), list(curves)


def dm_page():
    lines = [hline(x0, x1, y) for x0, x1, ys in DMG_P96.values() for y in ys]
    return Frames.from_page(FakePage(lines=lines))


def test_blocks_become_three_regions():
    frames = dm_page()
    assert len(frames.regions) == 3
    assert {round(r.x0) for r in frames.regions} == {74, 249, 423}
    for r in frames.regions:
        assert r.regular and abs(r.pitch - 20.8) < 0.5


def test_caption_is_a_title_over_the_left_block():
    frames = dm_page()
    x0, x1, top, bottom = CAPTION
    # The table's own width spans all three blocks; the caption's ink does not.
    assert frames.title_above_box(x0, x1, top, bottom, 74.0, 575.0)


def test_a_row_inside_the_box_is_not_a_title():
    frames = dm_page()
    # First data row of the left block: inside its x-range, below its top rule.
    assert not frames.title_above_box(80.0, 140.0, 86.0, 95.0, 74.0, 575.0)


def test_ink_that_does_not_hang_is_not_a_title():
    frames = dm_page()
    # Same height as the caption, but flush with the block's left rule: a header.
    assert not frames.title_above_box(74.0, 120.0, 44.3, 53.0, 74.0, 575.0)


def test_box_too_far_below_is_a_different_block():
    frames = dm_page()
    # A paragraph ending 60pt above the rules is prose, and its table (if any)
    # is elsewhere: the predicate must not claim a title relationship here.
    # 10-19 is more than two printed rows above the first rule (62.2), so no
    # title relationship is claimed: that ink belongs to the text above.
    assert not frames.title_above_box(64.0, 116.0, 10.0, 32.0, 74.0, 575.0)


def test_short_edges_are_not_rules():
    # Underscores and ticks: 20pt is under MIN_EDGE_WIDTH.
    frames = Frames.from_page(FakePage(lines=[hline(70, 90, 100 + i) for i in range(6)]))
    assert frames.regions == []


def test_irregular_spacing_is_not_a_row_grid():
    # Hatching or a shadow: edges bunched at one pitch then far apart.
    ys = [100, 102, 104, 106, 108, 160, 210, 260]
    frames = Frames.from_page(FakePage(lines=[hline(70, 300, y) for y in ys]))
    assert len(frames.regions) == 1
    assert frames.regions[0].regular is False
    assert frames.grid_regions() == []


def test_shared_bar_edges_are_collapsed():
    # A striped table: each bar's bottom edge is the next bar's top edge. Counted
    # twice, the pitch would look like half a row.
    bars = [bar(70, 300, 100 + 20 * i, 120 + 20 * i) for i in range(6)]
    frames = Frames.from_page(FakePage(rects=bars))
    region = frames.regions[0]
    assert region.ys == pytest.approx([100 + 20 * i for i in range(7)], abs=0.01)
    assert region.pitch == pytest.approx(20.0, abs=0.6)


def test_edges_between_and_row_pitch():
    frames = dm_page()
    # The left block's rules are at 84.7, 105.5: a line pair straddling 105.5 is
    # two printed rows, a pair inside one band is one row that wrapped.
    assert frames.edge_between(86.0, 108.0, 80.0, 200.0)
    assert not frames.edge_between(86.0, 92.0, 80.0, 200.0)  # two lines of one row
    assert frames.row_pitch(80.0, 200.0) == pytest.approx(20.8, abs=0.5)
    assert frames.first_edge_below(86.0, 80.0, 200.0) == pytest.approx(105.5, abs=0.6)


def test_row_pitch_asks_only_the_region_inside_the_band():
    """A table must be judged by its own box, not its neighbour's striping.

    Two blocks share an x-range and rule at different periods. Asked without a
    y-band, ``row_pitch`` answers with the page's widest region, so a table is
    measured against a drawing that does not belong to it - the bug that made
    *Cityscape*'s correct d% lists look like split rows.
    """
    near = [hline(70, 230, 100.0 + 20.8 * i) for i in range(9)]  # 188pt tall
    far = [hline(70, 230, 400.0 + 10.4 * i) for i in range(19)]  # below it
    frames = Frames.from_page(FakePage(lines=near + far))
    assert len(frames.regions) == 2

    # The lower table, asked with its own band: the lower period.
    assert frames.row_pitch(70.0, 230.0, 400.0, 590.0) == pytest.approx(10.4, abs=0.4)
    # The upper table, asked with its own band: the upper period.
    assert frames.row_pitch(70.0, 230.0, 100.0, 270.0) == pytest.approx(20.8, abs=0.5)
    # Asked with no band, the two grids must not be averaged into a third period
    # belonging to neither: the page does not answer, and says so.
    assert frames.row_pitch(70.0, 230.0) == 0.0


def test_page_drawing_nothing_gives_no_frames():
    frames = Frames.from_page(FakePage())
    assert frames.regions == []
    assert not frames.title_above_box(10, 200, 10, 20, 10, 200)


# --- against generated PDFs, and through the parallel extraction path ---

def test_frames_read_a_generated_ruled_table(tmp_path):
    import pdfplumber

    path = tmp_path / "ruled.pdf"
    build_fixture(path)  # its first table is ruled, with merged cells
    with pdfplumber.open(path) as pdf:
        frames = Frames.from_page(pdf.pages[0])
    assert frames.regions, "a ruled fixture page drew no region for Frames to find"


def test_frames_read_shaded_bars(tmp_path):
    import pdfplumber

    path = tmp_path / "shaded.pdf"
    build_shaded_table_fixture(path)
    with pdfplumber.open(path) as pdf:
        frames = Frames.from_page(pdf.pages[0])
    assert frames.grid_regions(), "shaded rows should read as a row grid"


def test_frames_option_is_picklable_across_workers(tmp_path):
    """Frames travel from the extraction worker to layout; a dataclass that
    cannot pickle there would fall back or die, never in the serial path."""
    path = tmp_path / "ruled.pdf"
    build_fixture(path)
    serial = convert_pdf(path, Options(workers=1, table_frames=True))
    parallel = convert_pdf(path, Options(workers=2, table_frames=True))
    assert parallel == serial


def test_frames_option_default_leaves_output_untouched(tmp_path):
    path = tmp_path / "ruled.pdf"
    build_fixture(path)
    assert Options().table_frames is False
    assert convert_pdf(path, Options(table_frames=False)) == convert_pdf(path)
