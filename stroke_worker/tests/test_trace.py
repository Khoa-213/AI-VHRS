"""A hand's strokes are broken where lines meet and shuffled, as a skeleton gives them; the drawing puts them together again."""
import random

import numpy as np
import pytest

from test_match import arc, line, noisy
from vhrs_strokes import trace

# "đi" then the accent; millimetres, y down. The body and the stem of the d are one pen line, as is the i
BODY = arc(3, 7, 2, -40, -320) + line((4.6, 5.6), (4.6, 0), (4.6, 9), (6, 9.2))
BAR = line((3.4, 2), (6, 2))
EYE = line((8, 5), (8, 8.6), (9.5, 9))
DOT = line((8, 3), (8.3, 3))


def broken(seed, *strokes):
    """Every stroke in the pieces between the given points, shuffled and turned round."""
    r, out = random.Random(seed), []
    for s, cuts in strokes:
        edges = [0, *cuts, len(s) - 1]
        out += [s[a:b + 1] for a, b in zip(edges, edges[1:])]
    out = [s[::-1] if r.random() < 0.5 else s for s in out]
    r.shuffle(out)
    return out


def drawn(strokes, answer):
    return [np.concatenate([trace.between(np.asarray(strokes[i], float), a, b) for i, a, b in ln]) for ln in answer]


def length(strokes):
    return sum(float(np.hypot(*np.diff(np.asarray(s, float), axis=0).T).sum()) for s in strokes)


@pytest.mark.parametrize("seed", range(8))
def test_pieces_become_the_lines_of_the_hand(seed):
    s = line((0, 0), (0, 8), (3, 9), (6, 5), n=8)
    hand = [s, line((8, 5), (8, 9), (11, 9)), line((9, 2), (11, 2))]
    given = broken(seed, (hand[0], [6, 14]), (hand[1], [9]), (hand[2], []))
    marks = [min(q[1] for q in g) == 2 == max(q[1] for q in g) for g in given]
    got = drawn(given, trace.lines(given, noisy(hand, 0.05, seed), marks))
    assert len(got) == 3
    for g, h in zip(got, hand):
        assert np.allclose(g[0], h[0]) and np.allclose(g[-1], h[-1]) and length([g]) == pytest.approx(length([h]))


def test_a_stroke_that_holds_two_moments_is_cut():
    """The skeleton runs from the bar of the t into the next letter; the hand wrote the stem first and the bar last."""
    given = [line((0, 3), (3, 3), (3, 9)), line((3, 0), (3, 3)), line((3, 3), (5, 3))]
    ink = [line((3, 0), (3, 9)), line((0, 3), (5, 3))]
    got = drawn(given, trace.lines(given, ink, [False] * 3))
    assert len(got) == 2
    assert [tuple(g[0]) for g in got] == [(3, 0), (0, 3)] and [tuple(g[-1]) for g in got] == [(3, 9), (5, 3)]


def test_nothing_of_the_sketch_is_left_out():
    given = broken(2, (BODY, [12, 25, 41, 60]), (BAR, [9]), (EYE, []), (DOT, []))
    marks = [length([g]) < 0.5 for g in given]
    answer = trace.lines(given, noisy([BODY, BAR, EYE, DOT], 0.05), marks)
    for i, g in enumerate(given):
        spans = sorted((min(a, b), max(a, b)) for ln in answer for k, a, b in ln if k == i)
        assert spans[0][0] == 0 and spans[-1][1] == len(g) - 1 and all(
            y[0] <= max(s[1] for s in spans[:n]) + 1e-9 for n, y in enumerate(spans) if n)
    assert [i for i, _, _ in answer[-1]] == [marks.index(True)]


def test_a_letter_does_not_come_after_the_one_to_its_right():
    left, right = line((0, 0), (0, 5)), line((4, 0), (4, 5))
    assert [ln[0][0] for ln in trace.lines([left, right], [right, left], [False, False])] == [0, 1]


def test_accents_last_from_left_to_right():
    a, b = line((0, 5), (0, 9)), line((5, 5), (5, 9))
    m, n = line((1, 2), (0, 3)), line((6, 3), (5, 2))
    answer = trace.lines([n, a, m, b], [a, m, b, n], [True, False, True, False])
    assert [ln[0][0] for ln in answer] == [1, 3, 2, 0] and answer[3][0][1:] == (20.0, 0.0)


def test_the_tail_of_a_y_is_written_on_from_its_letter():
    """InkSight draws it towards the letter at times; it is no comma, though it lies behind the word."""
    stem, tail = line((4, 4), (4, 12), (3, 13)), line((4, 9), (6, 7))
    answer = trace.lines([stem, tail], [stem, tail[::-1]], [False, False])
    assert [i for ln in answer for i, _, _ in ln][-1] == 1 and answer[-1][-1][1] < answer[-1][-1][2]


def test_the_hook_of_an_o_is_written_towards_its_letter():
    bowl, hook = arc(3, 7, 2, -90, -450), line((3.9, 3.5), (3.6, 5.1))
    answer = trace.lines([bowl, hook], [bowl, hook], [False, False])
    assert answer[-1][0][0] == 1 and answer[-1][0][1] < answer[-1][0][2]
