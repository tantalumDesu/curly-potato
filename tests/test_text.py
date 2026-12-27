"""Unit tests for the word/line primitives in pdf2md.text."""

import random

from pdf2md.text import Line, Word, group_lines


def _reference_group_lines(words):
    """The original exhaustive clustering, kept as the behavioural oracle.

    Every word is tested against every line built so far; the nearest line
    within tolerance wins, with ties going to the earliest line.
    """
    lines = []
    for w in sorted(words, key=lambda w: (w.top, w.x0)):
        best, best_d = None, None
        for ln in lines:
            d = abs(w.mid - ln.mid)
            tol = 0.5 * max(w.size, ln.size)
            if d <= tol and (best_d is None or d < best_d):
                best, best_d = ln, d
        if best is None:
            lines.append(Line([w]))
        else:
            best.words.append(w)
    lines.sort(key=lambda ln: ln.top)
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
