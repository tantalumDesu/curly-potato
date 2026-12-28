"""Unit tests for the stat-matrix reader (pdf2md.matrix)."""

from pdf2md.matrix import (
    COLUMN_MERGE_GAP,
    MPage,
    _adjacent_runs,
    _Chunk,
    _continues_run,
    read_matrix,
)
from pdf2md.text import Word


def _w(text, x0, x1, top, size=9.0, bold=False):
    return Word(text=text, x0=x0, x1=x1, top=top, bottom=top + size, size=size, bold=bold)


def _matrix_page(number):
    """A small stat table: two bold column headers, three bold 'Label:' rows."""
    words = [
        _w("Orc", 110, 134, 88, bold=True),
        _w("Goblin", 230, 266, 88, bold=True),
        _w("Hit Dice:", 72, 110, 100, bold=True),
        _w("Speed:", 72, 104, 112, bold=True),
        _w("Attack:", 72, 106, 124, bold=True),
        _w("1 hd", 110, 134, 100),
        _w("fast", 230, 254, 100),
        _w("30 ft", 110, 138, 112),
        _w("40 ft", 230, 258, 112),
        _w("club", 110, 130, 124),
        _w("sword", 230, 254, 124),
    ]
    return MPage(number=number, words=words, body=9.0, height=800.0)


def _run_chunk(page, x0, x1, top, bottom, family="Orc", labels=("Hit Dice:", "Speed:")):
    return _Chunk(
        page=page,
        x0=x0,
        x1=x1,
        top=top,
        bottom=bottom,
        columns=[("H", x1 - 50)],
        rows=[(lab, ["v"]) for lab in labels],
        consumed=[],
        family=family,
        labels=labels,
    )


# ---------------------------------------------------------------- merge rule

def test_side_by_side_chunks_on_one_page_merge():
    run = [_run_chunk(1, 72, 250, 100, 200)]
    assert _continues_run(run, _run_chunk(1, 260, 450, 100, 200))


def test_stacked_identical_tables_on_one_page_do_not_merge():
    run = [_run_chunk(1, 72, 250, 100, 200)]
    # Same label column, no vertical overlap: a second table below, not columns.
    assert not _continues_run(run, _run_chunk(1, 72, 250, 300, 400))


def test_overlapping_same_page_chunk_does_not_merge():
    run = [_run_chunk(1, 72, 250, 100, 200)]
    # Starting at the same x it cannot be a new column block.
    assert not _continues_run(run, _run_chunk(1, 72, 250, 100, 200))


def test_continuation_on_the_next_page_merges():
    run = [_run_chunk(1, 72, 250, 100, 200)]
    assert _continues_run(run, _run_chunk(2, 72, 250, 100, 200))


def test_next_page_chunk_in_a_disjoint_column_does_not_merge():
    run = [_run_chunk(1, 72, 250, 100, 200)]
    assert not _continues_run(run, _run_chunk(2, 330, 560, 100, 200))


def test_table_two_pages_later_does_not_merge():
    run = [_run_chunk(1, 72, 250, 100, 200)]
    assert not _continues_run(run, _run_chunk(3, 72, 250, 100, 200))


def test_adjacent_runs_split_a_family_by_distance():
    chunks = [
        _run_chunk(1, 72, 250, 100, 200),
        _run_chunk(1, 260, 450, 100, 200),
        _run_chunk(2, 72, 250, 100, 200),
        _run_chunk(4, 72, 250, 100, 200),
    ]
    runs = _adjacent_runs(chunks)
    assert [len(r) for r in runs] == [3, 1]


def test_column_merge_gap_constant_is_small_against_page_columns():
    # The same-page merge needs a clear offset; a page column starts far
    # beyond it, and a repeated label column never moves by more than this.
    assert COLUMN_MERGE_GAP == 20.0


# ------------------------------------------------------------- end-to-end

def test_matrix_page_is_read_as_one_table():
    res = read_matrix([_matrix_page(1)])
    assert list(res.blocks) == [1]
    (_bbox, md), = res.blocks[1]
    assert "|  | Orc | Goblin |" in md
    assert "| Hit Dice: | 1 hd | fast |" in md
    assert "| Speed: | 30 ft | 40 ft |" in md
    assert "| Attack: | club | sword |" in md
    # Every word of the table is consumed, so the layout never sees it.
    assert len(res.consumed[1]) == len({id(w) for w in _matrix_page(1).words})


def test_fewer_than_three_labels_is_not_a_matrix():
    words = [
        _w("Orc", 110, 134, 88, bold=True),
        _w("Hit Dice:", 72, 110, 100, bold=True),
        _w("Speed:", 72, 104, 112, bold=True),
        _w("1 hd", 110, 134, 100),
        _w("30 ft", 110, 138, 112),
    ]
    res = read_matrix([MPage(number=1, words=words, body=9.0, height=800.0)])
    assert not res.blocks and not res.consumed


def test_chain_across_three_pages_merges():
    # Consecutive-page continuations chain: one table over pages 1-3.
    res = read_matrix([_matrix_page(1), _matrix_page(2), _matrix_page(3)])
    assert sorted(res.blocks) == [1]
    (_bbox, md), = res.blocks[1]
    assert sum(1 for ln in md.splitlines() if ln.startswith("| ---")) == 1


def test_identical_tables_on_distant_pages_stay_separate():
    res = read_matrix([_matrix_page(1), _matrix_page(3)])
    assert sorted(res.blocks) == [1, 3]
    assert len(res.blocks[1]) == 1 and len(res.blocks[3]) == 1


def test_continuation_on_the_next_page_merges_into_one_table():
    res = read_matrix([_matrix_page(1), _matrix_page(2)])
    assert sorted(res.blocks) == [1]
    (_bbox, md), = res.blocks[1]
    # One table: the labels column plus a value column per chunk (2 + 2).
    assert sum(1 for ln in md.splitlines() if ln.startswith("| ---")) == 1
    assert "|  | Orc | Goblin | Orc | Goblin |" in md
    assert res.consumed[1] and res.consumed[2]
