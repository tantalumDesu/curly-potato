"""Unit tests for the strip-table reader's plausibility gates (pdf2md.strips).

The gates decide whether a run of numbered entries is a roll table or plain
prose. Their boundaries are easy to get wrong silently, so they are pinned
here: a table at each boundary must be accepted, one step outside dropped.
"""

from pdf2md.strips import (
    MAX_STRIP_WIDTH,
    MIN_STRIP_ENTRIES,
    MIN_TOTAL_ENTRIES,
    _chains,
    _Entry,
    _plausible,
    _Strip,
)
from pdf2md.text import Word


def _entry(value, top, numx=72.0, size=8.3):
    num = Word(text=f"{value:02d}", x0=numx, x1=numx + 12, top=top, bottom=top + size, size=size)
    name = [
        Word(
            text=f"Item {value}", x0=numx + 20, x1=numx + 60, top=top, bottom=top + size, size=size
        )
    ]
    return _Entry(num=num, value=value, name=name)


def _strip(numx, first_value, count, top=100.0, row_h=12.0, size=8.3):
    entries = [_entry(first_value + i, top + i * row_h, numx=numx, size=size) for i in range(count)]
    return _Strip(
        numx=numx, rightx=numx + 12, entries=entries, size=size, namex=numx + 20, row_h=row_h
    )


def test_minimum_viable_chain_is_plausible():
    # Two strips of eight entries, starting at 1: the smallest table accepted.
    chain = [_strip(72, 1, 8), _strip(250, 9, 8)]
    assert sum(len(s.entries) for s in chain) == MIN_TOTAL_ENTRIES
    assert len(chain[0].entries) >= MIN_STRIP_ENTRIES
    assert _plausible(chain, body=9.0)


def test_one_entry_short_of_the_minimum_is_dropped():
    chain = [_strip(72, 1, 7), _strip(250, 8, 8)]
    assert sum(len(s.entries) for s in chain) == MIN_TOTAL_ENTRIES - 1
    assert not _plausible(chain, body=9.0)


def test_sequence_starting_at_two_is_dropped():
    chain = [_strip(72, 2, 8), _strip(250, 10, 8)]
    assert not _plausible(chain, body=9.0)


def test_sequence_starting_at_zero_is_plausible():
    chain = [_strip(72, 0, 8), _strip(250, 8, 8)]
    assert _plausible(chain, body=9.0)


def test_a_single_strip_is_dropped():
    assert not _plausible([_strip(72, 1, MIN_TOTAL_ENTRIES)], body=9.0)


def test_strip_wider_than_the_limit_is_dropped():
    wide = _strip(72, 1, 8)
    # An entry name reaching far beyond MAX_STRIP_WIDTH from the roll column.
    wide.entries[0].name.append(
        Word(
            text="tail",
            x0=72 + MAX_STRIP_WIDTH + 5,
            x1=72 + MAX_STRIP_WIDTH + 25,
            top=100.0,
            bottom=108.3,
            size=8.3,
        )
    )
    assert not _plausible([wide, _strip(400, 9, 8)], body=9.0)


def test_mixed_entry_sizes_are_dropped():
    chain = [_strip(72, 1, 8), _strip(250, 9, 8, size=10.0)]
    assert abs(chain[1].size - chain[0].size) > 1.0
    assert not _plausible(chain, body=11.0)


def test_entry_larger_than_the_body_is_dropped():
    chain = [_strip(72, 1, 8), _strip(250, 9, 8, size=10.0)]
    assert not _plausible(chain, body=9.0)


def test_strips_that_do_not_overlap_are_dropped():
    # Side-by-side strips share their vertical span; a strip far below the
    # first one is a separate list, not the snake's next strip.
    chain = [_strip(72, 1, 8, top=100.0), _strip(250, 9, 8, top=400.0)]
    assert not _plausible(chain, body=9.0)


def test_chains_split_on_sequence_gaps():
    s1, s2, s3 = _strip(72, 1, 8), _strip(250, 9, 8), _strip(430, 30, 8)
    chains = _chains([s3, s1, s2])  # order on input must not matter
    assert [len(c) for c in chains] == [2, 1]
    assert chains[0] == [s1, s2]
