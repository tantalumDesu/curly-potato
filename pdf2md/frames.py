"""The structure a page draws, as opposed to the structure it prints.

Everything in ``pdf2md`` so far is decided from words: columns from where ink
sits, rows from clustering baselines, a header from weight and wording, a
caption from a regex. That is the right model for a borderless table, and it is
an incomplete one for the rest, because these documents also *draw* what they
mean. A *Dungeon Master's Guide* page rules its three encounter lists as three
blocks 151pt wide whose rows start 20 points apart; a *Player's Handbook* page
fills one printed row with a single ivory bar that happens to hold two lines of
text; the block on page 96 of the DMG starts its first rule at y 84.7 while the
caption over it sits at y 44.3, eleven points left of the box.

None of that is in the words. This module reads it: horizontal edges (stroked
lines, filled bars and the borders of rects), grouped into the regions they
bound, and answers the questions the table code asks - is this line above the
box, does a rule separate these two lines, how tall is a printed row here.

Two notes on trust. Filled rects are as much decoration as structure: a sidebar
tint and a row stripe look identical to a detector that counts rectangles, so a
region needs several roughly evenly spaced edges before anything is concluded
from it. And the geometry is only ever a veto or a confirmation of what the word
model decided, never a replacement: where a page draws nothing, every heuristic
in ``tables.py`` still has to do its job alone.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

# A horizontal edge: nearly flat, and long enough to be a rule rather than an
# underscore, a hyphen or a tick mark in a diagram.
MIN_EDGE_WIDTH = 30.0
FLAT_TOL = 1.5
# Fewest edges that make a region. Two can be a bracket; three is a grid.
MIN_EDGES = 3
# A printed row is between these many points tall. Outside the range the edges
# are a page frame, a text box or hatching, not table rows.
MIN_PITCH = 6.0
MAX_PITCH = 60.0
# How much the spacings inside one region may disagree before it is not a grid.
PITCH_CV = 0.35


@dataclass
class Region:
    """Several roughly evenly spaced horizontal edges sharing an x-range."""

    x0: float
    x1: float
    ys: list[float] = field(default_factory=list)

    @property
    def top(self) -> float:
        return self.ys[0]

    @property
    def bottom(self) -> float:
        return self.ys[-1]

    @property
    def pitch(self) -> float:
        """Median distance between consecutive edges: the printed row height."""
        gaps = [b - a for a, b in zip(self.ys, self.ys[1:]) if b - a > 1.0]
        return statistics.median(gaps) if gaps else 0.0

    @property
    def regular(self) -> bool:
        """Evenly spaced enough to be rows.

        Measured against the median, not the extremes: a printed table omits a
        rule where a cell spans two rows, and where a section heading sits in one
        column but not its neighbour (the *Dungeon Master's Guide* page 96 blocks
        each miss one of their 29 rules that way). A spread test rejects exactly
        those pages, which are the ones worth reading.
        """
        gaps = [b - a for a, b in zip(self.ys, self.ys[1:]) if b - a > 1.0]
        if len(gaps) < 2:
            return False
        med = statistics.median(gaps)
        if not MIN_PITCH <= med <= MAX_PITCH:
            return False
        near = sum(1 for g in gaps if abs(g - med) <= PITCH_CV * med)
        return near >= 0.6 * len(gaps)

    def coverage(self, x0: float, x1: float) -> float:
        """What share of this ink's width the region runs under."""
        width = max(x1 - x0, 0.001)
        return max(0.0, min(x1, self.x1) - max(x0, self.x0)) / width

    def overlaps_x(self, x0: float, x1: float) -> bool:
        return x0 < self.x1 and x1 > self.x0


@dataclass
class Frames:
    """The drawn regions of one page."""

    regions: list[Region] = field(default_factory=list)

    @classmethod
    def from_page(cls, page) -> Frames:
        edges = []
        for obj in list(page.lines) + list(page.rects) + list(page.curves):
            x0, x1 = float(obj["x0"]), float(obj["x1"])
            top, bottom = float(obj["top"]), float(obj["bottom"])
            if x1 - x0 < MIN_EDGE_WIDTH:
                continue
            if bottom - top <= FLAT_TOL:
                edges.append((x0, x1, (top + bottom) / 2.0))
            elif obj.get("fill"):
                # A filled bar is one printed band: both its sides are edges.
                edges.append((x0, x1, top))
                edges.append((x0, x1, bottom))
        if not edges:
            return cls()
        groups: list[Region] = []
        for x0, x1, y in sorted(edges, key=lambda e: e[2]):
            for g in groups:
                if g.x0 < x1 and g.x1 > x0:
                    g.x0, g.x1 = min(g.x0, x0), max(g.x1, x1)
                    g.ys.append(y)
                    break
            else:
                groups.append(Region(x0, x1, [y]))
        # Collapse near-duplicate edges (a rule drawn twice, or a bar sharing an
        # edge with its neighbour) before judging regularity.
        for g in groups:
            g.ys = _dedupe(sorted(g.ys))
        cls_regions = [g for g in groups if len(g.ys) >= MIN_EDGES]
        return cls(regions=cls_regions)

    def grid_regions(self) -> list[Region]:
        """Regions evenly enough spaced to be rows rather than decoration."""
        return [r for r in self.regions if r.regular]

    def covering(self, x0: float, x1: float, y0: float, y1: float) -> list[Region]:
        """Regions that span this line's x-range and contain any of its y-range."""
        return [
            r for r in self.grid_regions()
            if r.overlaps_x(x0, x1) and x1 - x0 <= (r.x1 - r.x0) + 2.0
            and y0 <= r.bottom and y1 >= r.top
        ]

    def title_above_box(
        self, x0, x1, y0, y1, table_x0=None, table_x1=None
    ) -> bool:
        """True when this ink is a title printed over the grid, not a row of it.

        Three things have to hold, and each one exists to reject a real case
        seen in the sample books:

        * no region already holds the ink - a header line sits inside the box
          whose top rule is above it, and striped tables put their bars on the
          header rather than under it;
        * some region starts just below it, within a couple of printed rows, and
          spans the table's own width - otherwise the box is some other block
          further down the page;
        * the ink hangs outside that box. A table's header belongs to the grid
          it names, so its ink lies between the first and last rule; a title is
          set over the table, and here that means it reaches past the rules, as
          *Dungeon Master's Guide* page 96 sets "Table 3-25:" eleven points into
          the left margin of the block it titles. Without this test the veto
          fires on narrow first lines of folded headers ("Base" over "Attack
          Bonus", "Weekly Net"), which are the header itself.
        """
        if self.covering(x0, x1, y0, y1):
            return False
        gx0 = x0 if table_x0 is None else table_x0
        gx1 = x1 if table_x1 is None else table_x1
        for r in self.grid_regions():
            # Two x-tests, both needed: the region belongs to this table (it spans
            # the grid's width) and the ink stands mostly over it. Without the
            # second, a row whose ink already spans several blocks is judged
            # against whichever neighbour it touches, and reads as hanging outside
            # a box it is nowhere near. That is how this fired on a *Dungeon
            # Master's Guide* data row and stayed quiet on the caption it should
            # have caught: the fused row is what the converter produced, and the
            # defect is exactly that the row is fused.
            if not r.overlaps_x(gx0, gx1) or r.coverage(x0, x1) < 0.5:
                continue
            if r.top <= y1 + 0.5:
                continue
            if r.top - y1 > 2.5 * max(r.pitch, 8.0):
                continue
            # A hang has to be a hang: titles are set flush with, or out beyond,
            # the block's left edge. Ink that merely overshoots the right rule by
            # a point or two is column alignment noise, and measuring it as a
            # hang vetoes real header rows ("Weekly Net" in Cityscape).
            if x0 < r.x0 - 3.0:
                return True
        return False

    def edge_between(self, y_a: float, y_b: float, x0: float, x1: float) -> bool:
        """True when a drawn rule separates two text lines.

        Words that a rule divides cannot be one wrapped cell: the print says
        they are two rows.
        """
        lo, hi = min(y_a, y_b), max(y_a, y_b)
        for r in self.regions:
            if not r.overlaps_x(x0, x1):
                continue
            if any(lo + 0.8 < y < hi - 0.8 for y in r.ys):
                return True
        return False

    def row_pitch(self, x0: float, x1: float) -> float:
        """The printed row height over this x-range, if the page draws one."""
        cand = [r.pitch for r in self.grid_regions() if r.overlaps_x(x0, x1)]
        return max(cand) if cand else 0.0

    def first_edge_below(self, y: float, x0: float, x1: float) -> float:
        ys = [
            e for r in self.regions if r.overlaps_x(x0, x1)
            for e in r.ys if e > y + 0.8
        ]
        return min(ys) if ys else float("inf")


def _dedupe(ys: list[float], tol: float = 1.2) -> list[float]:
    out: list[float] = []
    for y in ys:
        if out and y - out[-1] <= tol:
            continue
        out.append(y)
    return out
