"""Unit tests for the sectioned-table reader's marker handling (pdf2md.sectioned)."""

from pdf2md.sectioned import SUP_RE, PageInfo, _render, _values, read_tables
from pdf2md.text import SUPERSCRIPT_DIGITS, Line, Word


def _w(text, x0, x1, top, size=9.0, bold=False):
    return Word(text=text, x0=x0, x1=x1, top=top, bottom=top + size, size=size, bold=bold)


def _line(*words):
    return Line(list(words))


# ------------------------------------------------------------------ SUP_RE

def test_sup_re_matches_ascii_and_unicode_markers():
    for text, marker in [
        ("1", "1"), ("12", "12"), ("123", "123"),
        ("¹", "¹"), ("²³", "²³"),
        ("*", "*"), ("†‡", "†‡"),
        ("1,", "1"), ("2;", "2"),
    ]:
        m = SUP_RE.match(text)
        assert m is not None, text
        assert m.group(1) == marker
    for text in ["", "1.5", "a1", "1st", "mark"]:
        assert SUP_RE.match(text) is None, text


def test_sup_re_covers_every_superscript_digit():
    for ch in SUPERSCRIPT_DIGITS:
        assert SUP_RE.match(ch) is not None, ch


# ------------------------------------------------------------------ _render

def test_unicode_superscript_at_body_size_becomes_a_reference():
    # A full-size ¹ printed right after its word: only the glyph itself
    # marks it as a footnote reference, and it must become [^1].
    words = [
        _w("Attack", 0, 30, 100),
        _w("(melee)", 31, 62, 100),
        _w("¹", 62, 67, 96),  # raised like a marker, but at body size
    ]
    assert _render(words, 9.0) == "Attack (melee)[^1]"


def test_small_ascii_superscript_becomes_a_reference_with_punctuation():
    words = [_w("Action", 0, 30, 100), _w("3", 30, 34, 96, size=5.0), _w(",", 34, 36, 96, size=5.0)]
    assert _render(words, 9.0) == "Action[^3],"


def test_unattached_marker_stays_plain_text():
    words = [_w("Action", 0, 30, 100), _w("¹", 90, 95, 100)]
    out = _render(words, 9.0)
    assert "[^" not in out and "¹" in out


def test_non_marker_small_word_stays_plain_text():
    words = [_w("Deal", 0, 20, 100), _w("dm", 20, 32, 96, size=5.0)]
    out = _render(words, 9.0)
    assert "[^" not in out and "dm" in out


# ------------------------------------------------------------------ _values

def test_values_ignores_a_unicode_superscript_marker():
    words = [
        _w("Trap", 0, 20, 112),
        _w("¹", 20, 24, 108),
        _w("Yes", 120, 134, 112),
        _w("84", 150, 164, 112),
    ]
    label_words, aoo, page = _values(words)
    assert (aoo, page) == ("Yes", "84")
    assert [w.text for w in label_words] == ["Trap", "¹"]


def test_values_reads_aoo_and_page():
    words = [_w("Withdraw", 0, 40, 112), _w("No", 120, 132, 112), _w("94", 150, 164, 112)]
    label_words, aoo, page = _values(words)
    assert (aoo, page) == ("No", "94")
    assert [w.text for w in label_words] == ["Withdraw"]


def test_values_without_values_returns_empty_cells():
    words = [_w("Wrapped label", 0, 50, 112)]
    label_words, aoo, page = _values(words)
    assert (aoo, page) == ("", "")
    assert [w.text for w in label_words] == ["Wrapped label"]


# --------------------------------------------------------------- read_tables

def _pageinfo(lines, number=1, body=9.0):
    return PageInfo(
        number=number,
        lines=lines,
        side_of=lambda ln: 0,
        key_of=lambda ln: (0, 0, ln.top),
        body=body,
        height=800.0,
    )


def _header_line(top=100.0):
    return _line(
        _w("Standard", 0, 40, top, bold=True),
        _w("Action", 41, 80, top, bold=True),
        _w("AoO", 120, 140, top, bold=True),
        _w("Page", 150, 180, top, bold=True),
    )


def _row_line(top=112.0):
    return _line(
        _w("Attack (melee)", 0, 70, top),
        _w("¹", 70, 75, top - 4),
        _w("No", 120, 134, top),
        _w("16", 150, 164, top),
    )


def test_read_tables_renders_unicode_marker_in_row_label():
    ex = read_tables([_pageinfo([_header_line(), _row_line()])])
    (_key, text, scope), = ex.blocks[1]
    assert "| Standard Action |  | Attack (melee)[^1] | No | 16 |" in text
    assert scope  # the run scope ties the block to its notes


def test_read_tables_marks_the_header_marker():
    header = _line(
        _w("Standard", 0, 40, 100, bold=True),
        _w("Action", 41, 80, 100, bold=True),
        _w("AoO", 120, 140, 100, bold=True),
        _w("¹", 140, 145, 96),
        _w("Page", 150, 180, 100, bold=True),
    )
    row = _line(_w("Withdraw", 0, 40, 112), _w("Yes", 120, 134, 112), _w("94", 150, 164, 112))
    ex = read_tables([_pageinfo([header, row])])
    (_key, text, _scope), = ex.blocks[1]
    assert text.startswith("| Action Type | Group | Action | AoO[^1] | Page |")


def test_read_tables_captures_the_tables_numbered_notes():
    # A numbered note after the rows belongs to the table run, whatever glyph
    # its marker is printed with: ASCII "1" and superscript "¹" both count.
    notes = [
        _line(
            _w(marker, 0, 5, 700, size=7.0),
            _w("This", 6, 24, 700, size=7.0),
            _w("note", 25, 44, 700, size=7.0),
            _w("explains.", 45, 90, 700, size=7.0),
        )
        for marker in ("1", "¹")
    ]
    for note in notes:
        ex = read_tables([_pageinfo([_header_line(), _row_line(), note])])
        (note_note,) = ex.notes[1]
        assert note_note.label == "1"
        assert note_note.text == "This note explains."
        # The note line is consumed with the run, so the footnote-zone
        # collector never sees it twice.
        assert id(note) in ex.consumed[1]
        # ...and the table still renders with its reference.
        (_key, text, _scope), = ex.blocks[1]
        assert "Attack (melee)[^1]" in text
