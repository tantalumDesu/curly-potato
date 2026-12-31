"""Unit tests for the word/line primitives in pdf2md.text."""

import random

from pdf2md.text import Line, Word, group_lines, is_ornament, vote_size


def _reference_group_lines(words):
    """The original exhaustive clustering, kept as the behavioural oracle.

    Every word is tested against every line built so far; the nearest line
    within tolerance wins, with ties going to the earliest line. Line values
    are recomputed from the words on every comparison — the oracle grows
    lines in place, so the production Line's cached geometry must not leak
    into it.
    """
    lines = []
    for w in sorted(words, key=lambda w: (w.top, w.x0)):
        best, best_d = None, None
        for ln in lines:
            mid = sum(x.mid for x in ln.words) / len(ln.words)
            d = abs(w.mid - mid)
            tol = 0.5 * max(w.size, vote_size(ln.words))
            if d <= tol and (best_d is None or d < best_d):
                best, best_d = ln, d
        if best is None:
            lines.append(Line([w]))
        else:
            best.words.append(w)
    lines.sort(key=lambda ln: min(w.top for w in ln.words))
    for ln in lines:
        ln.words.sort(key=lambda w: w.x0)
    return lines


def _texts(lines):
    return [[w.text for w in ln.words] for ln in lines]


def test_group_lines_matches_exhaustive_search():
    rng = random.Random(20261227)
    words = []
    for i in range(300):
        top = rng.choice([rng.uniform(0, 700), rng.randrange(0, 70) * 10.0])
        size = rng.choice([8.0, 9.5, 10.0, 10.0, 12.0, 18.5, 24.0])
        words.append(
            Word(
                text=f"w{i}",
                x0=rng.uniform(36, 500),
                x1=rng.uniform(501, 560),
                top=top,
                bottom=top + size,
                size=size,
            )
        )
    assert _texts(group_lines(words)) == _texts(_reference_group_lines(words))


def test_normal_size_variation_on_one_baseline_clusters():
    # "Dragons®" set a point larger than the words beside it stays on the line.
    words = [
        Word("Dungeons", 71, 130, 85.2, 94.2, 9.0),
        Word("Dragons", 131, 185, 84.0, 94.9, 10.9),
    ]
    assert len(group_lines(words)) == 1


def test_word_far_below_stays_separate():
    words = [
        Word("one", 71, 96, 85.2, 94.2, 9.0),
        Word("two", 71, 96, 110.0, 119.0, 9.0),
    ]
    assert len(group_lines(words)) == 2


def test_oversized_decorative_word_joins_the_body_line():
    """Documents a known limitation: clustering is by vertical midpoint with a
    tolerance of half the larger size, so an oversized decorative word whose
    midpoint falls on a body line joins it — the Player's Handbook chapter
    ornament "CHARACTERS" (18pt) lands inside the 9pt introduction line and
    corrupts it ("... the game CHARACTERS that defines ..."). A future change
    that keeps oversized decoration out of body lines flips this on purpose.
    """
    body = [
        Word("This", 71, 96, 85.2, 94.2, 9.0),
        Word("is the", 97, 130, 85.2, 94.2, 9.0),
        Word("game", 292, 320, 85.2, 94.2, 9.0),
    ]
    ornament = Word("CHARACTERS", 464, 560, 85.2, 103.2, 18.0)
    lines = group_lines([*body, ornament])
    assert len(lines) == 1
    assert [w.text for w in lines[0].words] == ["This", "is the", "game", "CHARACTERS"]


def test_typographic_rules_are_hidden_ink_not_words():
    """A run of dashes is a leader drawn in text; a dash is a value.

    Player's Handbook Table 1-1 draws its merged cells with 20-em-dash leaders
    through them, and those runs were printing as cell content.
    """
    assert is_ornament("\u2014" * 20)      # the leader through a merged cell
    assert is_ornament("_" * 12)
    assert is_ornament("\u00b7" * 8)         # dot leaders
    assert is_ornament("------")
    assert not is_ornament("\u2014")          # a score row's "no bonus spells"
    assert not is_ornament("\u20135")         # a negative modifier
    assert not is_ornament("2\u20133")        # a score range
    assert is_ornament("\u2014\u2013\u2014\u2013\u2014\u2013")  # mixed glyphs are still a rule
    assert not is_ornament("\u2014 \u2014 \u2014")   # spaced dashes are separate words
    assert not is_ornament("a-b-c-d-e-f")  # letters make it a word
