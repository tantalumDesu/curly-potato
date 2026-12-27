"""Unit tests for column detection and reading order (pdf2md.layout)."""

from pdf2md.layout import FULL, LEFT, RIGHT, ReadingOrder, detect_gutter, group_columns
from pdf2md.text import Line, Word


def _col_words(x0, x1, rows, top0=100.0, pitch=14.0, size=9.0):
    return [
        Word(
            text=f"w{r}",
            x0=x0,
            x1=x1,
            top=top0 + r * pitch,
            bottom=top0 + r * pitch + size,
            size=size,
        )
        for r in range(rows)
    ]


# -------------------------------------------------------------- detect_gutter

def test_detect_gutter_finds_the_column_gap():
    words = _col_words(50, 250, 10) + _col_words(360, 560, 10)
    assert detect_gutter(words) == (251.0, 360.0)


def test_detect_gutter_needs_words_on_both_sides():
    words = _col_words(50, 250, 10) + _col_words(360, 560, 5)  # only 5 right-column words
    assert detect_gutter(words) is None


def test_detect_gutter_none_for_full_width_text():
    words = _col_words(50, 560, 10)
    assert detect_gutter(words) is None


def test_detect_gutter_none_for_too_few_words():
    words = _col_words(50, 250, 4) + _col_words(360, 560, 4)
    assert detect_gutter(words) is None


# ------------------------------------------------------------- group_columns

def test_group_columns_assigns_sides():
    words = _col_words(50, 250, 8) + _col_words(360, 560, 8)
    gutter = detect_gutter(words)
    lines = group_columns(words, gutter)
    sides = {ln.side for ln in lines}
    assert sides == {LEFT, RIGHT}
    # Words from the two columns never share a line, even on the same baseline.
    assert all(len(ln.words) == 1 for ln in lines)
    left_tops = {ln.top for ln in lines if ln.side == LEFT}
    right_tops = {ln.top for ln in lines if ln.side == RIGHT}
    assert left_tops == right_tops  # the same rows exist on both sides


def test_full_width_word_is_its_own_line():
    words = _col_words(50, 250, 8) + _col_words(360, 560, 8)
    span = Word(text="Heading", x0=100, x1=520, top=60, bottom=72, size=12.0)
    lines = group_columns([*words, span], detect_gutter(words))
    full = [ln for ln in lines if ln.side == FULL]
    assert len(full) == 1
    assert [w.text for w in full[0].words] == ["Heading"]


def test_group_columns_without_gutter_reads_as_one_column():
    words = _col_words(50, 250, 6)
    lines = group_columns(words, None)
    assert all(ln.side == LEFT for ln in lines)
    assert len(lines) == 6


def test_word_side_classification():
    from pdf2md.layout import _word_side

    lo, hi = 251.0, 360.0
    assert _word_side(Word("l", 50, 250, 0, 9, 9), lo, hi) == LEFT
    assert _word_side(Word("r", 361, 560, 0, 9, 9), lo, hi) == RIGHT
    # A word overhanging the gutter from the left stays in the left column.
    assert _word_side(Word("o", 230, 260, 0, 9, 9), lo, hi) == LEFT
    # ...and one overhanging from the right stays right.
    assert _word_side(Word("o", 350, 380, 0, 9, 9), lo, hi) == RIGHT
    # A word spanning both columns is full-width.
    assert _word_side(Word("s", 100, 520, 0, 9, 9), lo, hi) == FULL


# --------------------------------------------------------------- ReadingOrder

def test_reading_order_bands_and_columns():
    gutter = (251.0, 360.0)
    full = Line([Word("Full", 100, 520, 90, 102, 12.0)], side=FULL)
    left = Line(_col_words(50, 250, 1, top0=110.0), side=LEFT)
    right = Line(_col_words(360, 560, 1, top0=110.0), side=RIGHT)
    order = ReadingOrder([left, full, right], gutter)
    # The full-width line opens the band below itself...
    assert order.band(50) == 0
    assert order.band(90) == 1
    assert order.band(110) == 1
    # ...so the left/right lines below it share a band and a key order.
    assert order.key_line(left) == (1, LEFT, 110.0)
    assert order.key_line(right) == (1, RIGHT, 110.0)
    assert order.key_line(left) < order.key_line(right)
    assert order.group_line(left) == (1, LEFT)


def test_reading_order_box_columns():
    order = ReadingOrder([], (251.0, 360.0))
    # A box spanning the gutter breaks the bands like a full-width line...
    assert order.box_col(100, 520) == FULL
    # ...while a one-column box sits in its column.
    assert order.box_col(50, 250) == LEFT
    assert order.box_col(360, 560) == RIGHT
    # Without a gutter everything is one column.
    order2 = ReadingOrder([], None)
    assert order2.box_col(100, 520) == LEFT
    assert order2.column(100, 520) == LEFT
