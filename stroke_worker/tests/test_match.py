"""The hand's order is known, the sketch gets it shuffled and turned round, a made-up drawing stands in for InkSight's."""
import math
import random

import numpy as np
import pytest

from vhrs_strokes.match import APPLIED, KEPT, match_word


def line(*pts, n=20):
    pts = np.array(pts, float)
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return [tuple(p) for p in out]


def arc(cx, cy, r, start, end, n=40):
    return [(cx + r * math.cos(math.radians(start + (end - start) * k / n)),
             cy + r * math.sin(math.radians(start + (end - start) * k / n))) for k in range(n + 1)]


# "tâm": t (stem, bar), a (bowl, stem), m, then the hat of the a. Millimetres, y down.
HAND = [
    line((2, 0), (2, 8), (3.5, 9)), line((0.5, 3), (4, 3)),
    arc(8, 6.5, 2.5, -20, -380), line((10.6, 4), (10.6, 9)),
    line((13, 4), (13, 9)) + arc(14.5, 6, 1.5, 180, 360) + line((16, 6), (16, 9)),
    line((6.8, 3), (8, 1.6), (9.2, 3)),
]
MARKS = [False] * 5 + [True]


def noisy(strokes, mm, seed=1):
    r = np.random.default_rng(seed)
    out = []
    for s in strokes:
        p = np.array(s)
        slow = np.stack([np.interp(np.arange(len(p)), np.linspace(0, len(p) - 1, 5), r.normal(0, mm, 5)) for _ in "xy"], 1)
        out.append([tuple(q) for q in p + slow])
    return out


def shuffled(seed):
    r = random.Random(seed)
    idx = list(range(len(HAND)))
    r.shuffle(idx)
    turned = [r.random() < 0.5 for _ in idx]
    return idx, turned, [HAND[i][::-1] if t else HAND[i] for i, t in zip(idx, turned)]


def restored(m, strokes):
    return [strokes[i][::-1] if i in m.reversed else strokes[i] for i in m.order]


@pytest.mark.parametrize("seed", range(12))
def test_order_and_direction_come_back(seed):
    idx, _, given = shuffled(seed)
    m = match_word(given, noisy(HAND, 0.08, seed), [MARKS[i] for i in idx])     # 1 pixel; InkSight was about half a pixel off
    assert m.status == APPLIED and m.unclear == 0
    assert restored(m, given) == HAND


def test_the_ink_may_be_cut_into_other_strokes():
    """The model writes stem and bowl of the a in one go, and the m in two."""
    ink = [HAND[0], HAND[1], HAND[2] + HAND[3], HAND[4][:30], HAND[4][30:], HAND[5]]
    idx, _, given = shuffled(3)
    m = match_word(given, ink, [MARKS[i] for i in idx])
    assert restored(m, given) == HAND


def test_the_strokes_given_are_not_changed():
    _, _, given = shuffled(4)
    before = [list(s) for s in given]
    match_word(given, noisy(HAND, 0.2))
    assert given == before


def test_crossing_strokes_keep_their_own_direction():
    cross = [line((0, 0), (10, 10)), line((10, 0), (0, 10))]
    m = match_word([cross[1][::-1], cross[0]], cross)
    assert (m.order, m.reversed) == ([1, 0], [0])


def test_a_stroke_the_ink_goes_over_both_ways_keeps_its_direction():
    bar = line((3, 9), (13, 9))
    ink = [line((0, 0), (0, 10)) + line((0, 10), (0, 0))[1:], bar]
    for given in (line((0, 0), (0, 10)), line((0, 10), (0, 0))):
        m = match_word([given, bar], ink)
        assert m.status == APPLIED and m.reversed == [] and m.unclear == 1


def test_a_stroke_joined_from_opposite_pieces_keeps_its_direction():
    """The hand writes the bowl from its top right leftwards, then the tail; the sketch goes over the top and down the tail."""
    top, tail = arc(5, 5, 2, 180, 360), line((7, 5), (7, 8), (8, 9))
    m = match_word([top + tail[1:]], [top[::-1], tail])
    assert m.reversed == [] and m.unclear == 1


def test_an_unclear_direction_is_kept():
    """The ink covers the stroke half one way and half the other."""
    ink = [line((0, 0), (0, 5)), line((0, 10), (0, 5))]
    for given in (line((0, 0), (0, 10)), line((0, 10), (0, 0))):
        m = match_word([given], ink)
        assert m.status == APPLIED and m.reversed == [] and m.unclear == 1


def test_a_stem_close_to_a_bowl_written_the_other_way():
    bowl, stem = arc(8, 6.5, 2.5, -20, -380), line((10.6, 4), (10.6, 9))
    for seed in range(20):
        m = match_word([stem[::-1], bowl], noisy([bowl, stem], 0.05, seed))
        assert (m.order, m.reversed, m.unclear) == ([1, 0], [0], 0), seed


def test_a_dot_has_no_direction():
    strokes = [line((0, 0), (0, 10)), [(0, -3), (0.1, -3)]]
    m = match_word(strokes, [strokes[0], [(0, -3)]], [False, True])
    assert m.order == [0, 1] and m.reversed == [] and m.unclear == 1


def test_no_ink_keeps_the_word():
    for ink in ([], [[]]):
        m = match_word(HAND, ink)
        assert (m.status, m.reason, m.order) == (KEPT, "NO_INK", [])


def test_ink_elsewhere_keeps_the_word():
    far = [[(x + 4, y + 6) for x, y in s] for s in HAND]
    m = match_word(HAND, far)
    assert m.status == KEPT and m.reason in ("FAR_FROM_INK", "NOT_COVERED")


def test_half_the_word_missing_keeps_the_word():
    m = match_word(HAND, HAND[:3], MARKS)
    assert m.status == KEPT and m.reason in ("FAR_FROM_INK", "NOT_COVERED")


def test_one_letter_stroke_missing_keeps_the_word():
    long_word = [line((x, 0), (x, 6)) for x in range(0, 40, 4)]
    short = line((41, 0), (43, 0))
    m = match_word(long_word + [short], long_word)
    assert (m.status, m.reason) == (KEPT, "STROKE_NOT_IN_INK")


def test_a_missing_accent_is_written_last():
    long_word = [line((x, 0), (x, 6)) for x in range(0, 40, 4)]
    hat = line((9, -3.5), (10, -3.5))
    m = match_word([hat] + long_word[::-1], long_word, [True] + [False] * 10)
    assert m.status == APPLIED and m.unmatched == 1
    assert m.order == list(range(10, 0, -1)) + [0]


def test_the_scale_of_the_word_does_not_matter():
    idx, _, given = shuffled(5)
    small = match_word(given, HAND, [MARKS[i] for i in idx])
    big = match_word([[(x * 7, y * 7) for x, y in s] for s in given], [[(x * 7, y * 7) for x, y in s] for s in HAND],
                     [MARKS[i] for i in idx])
    assert (small.order, small.reversed) == (big.order, big.reversed)


def test_the_loop_of_an_l_keeps_the_way_it_was_written():
    """Up on the right, round the top, down on the left, both lines a hair apart. The sketch has the two lines cut differently."""
    whole = line((0, 9), (2, 7), (4.0, 2), (4.2, 0.5), (3.6, 0), (3.0, 1), (2.6, 3), (1.9, 6), (2.0, 8), (3, 9), (5, 7))
    up_and_over, rest = whole[:131], whole[130:]
    for seed in range(15):
        ink = noisy([whole], 0.1, seed)
        assert match_word([up_and_over, rest], ink).reversed == [], seed
        assert match_word([rest[::-1], up_and_over[::-1]], ink).reversed == [0, 1], seed


def test_a_model_stuck_on_one_spot_does_not_count():
    stuck = [(3 + 0.4 * (k % 2), 5.0) for k in range(400)]
    idx, _, given = shuffled(6)
    m = match_word(given, HAND + [stuck], [MARKS[i] for i in idx])
    assert restored(m, given) == HAND
    assert match_word(given, [stuck]).reason == "NO_INK"
