"""Unit tests for running-text and contents removal (pdf2md.cleanup)."""

from pdf2md.cleanup import _is_contents_heading, _is_entry, strip_contents, strip_running_text
from pdf2md.text import Line, Word


class _Page:
    """Stand-in for a page: just the words and height the stripper needs."""

    def __init__(self, words, height=800.0):
        self.words = words
        self.height = height


def _w(text, x0, x1, top, size=9.0):
    return Word(text=text, x0=x0, x1=x1, top=top, bottom=top + size, size=size)


def _line(words, side=0):
    return Line(words, side=side)


# ---------------------------------------------------------- strip_running_text

def _page_with_running_header(page_index, header="Chapter One"):
    words = [
        # Margin header at the top and a bare folio at the foot.
        *[_w(t, 50 + i * 30, 76 + i * 30, 30) for i, t in enumerate(header.split())],
        _w(str(page_index + 3), 500, 520, 780, size=8.0),
        # Body text well inside the page.
        *[
            _w(t, 50 + i * 60, 106 + i * 60, 300 + (i // 4) * 12)
            for i, t in enumerate(["The", "survey", "covered", "twelve",
                                   "regional", "offices", "and", "asked"])
        ],
    ]
    return _Page(words)


def test_recurring_headers_and_folios_are_removed():
    pages = [_page_with_running_header(i) for i in range(4)]
    strip_running_text(pages, margin=0.07)
    for p in pages:
        texts = [w.text for w in p.words]
        assert "Chapter" not in texts and "One" not in texts
        assert "3" not in texts and "6" not in texts
        assert "survey" in texts and "asked" in texts


def test_a_unique_margin_line_is_kept():
    pages = [_page_with_running_header(i) for i in range(4)]
    pages[3].words.append(_w("Appendix", 50, 100, 40))
    pages[3].words.append(_w("Notes", 104, 140, 40))
    strip_running_text(pages, margin=0.07)
    texts = [w.text for w in pages[3].words]
    assert "Appendix" in texts and "Notes" in texts


def test_single_page_keeps_its_header():
    # With one page there is no recurrence evidence: only bare numbers go.
    page = _page_with_running_header(0)
    strip_running_text([page], margin=0.07)
    texts = [w.text for w in page.words]
    assert "Chapter" in texts and "One" in texts
    assert "3" not in texts


# ------------------------------------------------------------- _is_entry

def test_entry_lines():
    def line(text_words):
        return _line([_w(t, i * 12, i * 12 + 11, 10) for i, t in enumerate(text_words)])

    assert _is_entry(line(["Alpha", "entry", ".", ".", ".", ".", "3"]))
    assert _is_entry(line(["Introduction"]))  # short fragment, no sentence end
    assert not _is_entry(line(["This", "is", "a", "real", "sentence", "here."]))


# ---------------------------------------------------------- strip_contents

def _contents_page_lines():
    def entry(text, page_ref, top):
        words = [_w(t, 50 + i * 10, 58 + i * 10, top) for i, t in enumerate(text.split())]
        words += [_w(".", 150, 158, top)] * 4
        words.append(_w(page_ref, 200, 215, top))
        return _line(words)

    heading = _line([_w("Contents", 50, 100, 10, size=18.0)])
    entries = [entry(f"Chapter {n} title", str(n * 3), 40 + n * 14) for n in range(1, 4)]
    prose = _line([_w(t, 50 + i * 10, 58 + i * 10, 100) for i, t in enumerate(
        ["The", "introduction", "explains", "how", "to", "use", "this", "book", "in", "play."])])
    return heading, entries, prose


def test_contents_block_is_dropped_and_prose_kept():
    heading, entries, prose = _contents_page_lines()
    lines = [heading, *entries, prose]
    kept, still_open = strip_contents(lines, lambda ln: 0, 9.0)
    assert kept == [prose]
    assert not still_open  # the block ended before the page did


def test_a_block_needs_three_entries():
    heading, entries, prose = _contents_page_lines()
    lines = [heading, *entries[:2], prose]
    kept, still_open = strip_contents(lines, lambda ln: 0, 9.0)
    assert kept == lines
    assert not still_open  # too few entries: nothing was removed


def test_continuing_page_entries_are_dropped_until_prose():
    _, entries, prose = _contents_page_lines()
    next_page = [*entries, prose]  # a contents block that ran off its page
    kept, still_open = strip_contents(next_page, lambda ln: 0, 9.0, continuing=True)
    assert kept == [prose]
    assert not still_open


def test_a_lone_folio_on_the_body_baseline_is_removed():
    # Some books set the folio on the last body line's own band, above the
    # edge zone. Only its equality with the page number identifies it; a
    # bare number that is not the page number (a wrapped stat value) stays.
    words = [
        _w("The", 50, 68, 300),
        _w("vault", 72, 104, 300),
        _w("yawns", 108, 140, 300),
        _w("beyond", 144, 180, 300),
    ]
    page = _Page(words, height=800.0)
    page.number = 167
    page.words.append(_w("167", 560, 584, 704, size=9.0))
    page.words.append(_w("13", 300, 312, 690, size=9.0))
    strip_running_text([page], margin=0.07)
    texts = [w.text for w in page.words]
    assert "167" not in texts and "13" in texts


def test_an_overprinted_folio_is_removed():
    # Some books fake a bold folio by printing each glyph (or the whole
    # number) twice; extraction yields "119922" for folio 192.
    words = [_w("The", 50, 68, 300), _w("vault", 72, 104, 300)]
    page = _Page(words, height=800.0)
    page.number = 192
    page.words.append(_w("119922", 560, 596, 704, size=9.0))
    strip_running_text([page], margin=0.07)
    assert "119922" not in [w.text for w in page.words]


def test_a_heading_shared_with_another_column_is_still_a_heading():
    # The Update Booklet's contents page: "Table of Contents" shares its
    # line with the article heading beside it, across a clear column gap.
    # What follows the heading is column text, not an entry, so only the
    # gap identifies the first words as the contents heading.
    words = [
        _w("Table", 37, 62, 48),
        _w("of", 66, 78, 48),
        _w("Contents", 82, 130, 48),
        _w("The", 320, 342, 48),
        _w("Nature", 346, 386, 48),
        _w("of", 390, 402, 48),
        _w("the", 406, 424, 48),
        _w("Core", 428, 452, 48),
        _w("Changes", 456, 492, 48),
    ]
    assert _is_contents_heading(_line(words))
    # Without the gap the following text is ambiguous and must not trigger.
    tight = [
        _w("Table", 37, 62, 48),
        _w("of", 66, 78, 48),
        _w("Contents", 82, 130, 48),
        _w("The", 134, 156, 48),
        _w("Nature", 160, 200, 48),
        _w("of", 204, 216, 48),
        _w("the", 220, 238, 48),
        _w("Core", 242, 266, 48),
        _w("Changes", 270, 306, 48),
    ]
    assert not _is_contents_heading(_line(tight))
