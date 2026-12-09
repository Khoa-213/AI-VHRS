"""OT-1 stroke tracing, second version (`skeleton_trace.py`, 2026-12-09): strokes are not cut at every bump or crossing."""
import math

import cv2
import numpy as np

from app.services.stroke_ai import recovery_v2, skeleton_trace as st

PEN = 7


def _canvas(w: int = 300, h: int = 220) -> np.ndarray:
    return np.zeros((h, w), np.uint8)


def _ragged(ink: np.ndarray, seed: int = 1) -> np.ndarray:
    """Bumps along the outline, as a photo's binarisation leaves them (the first tracer cut the line at each)."""
    rng = np.random.default_rng(seed)
    edge = cv2.morphologyEx(ink, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
    ys, xs = np.nonzero(edge)
    pick = rng.random(len(ys)) < 0.08
    out = ink.copy()
    for y, x in zip(ys[pick], xs[pick]):
        cv2.circle(out, (int(x), int(y)), 2, 255, -1)
    return out


def _length(p: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def test_a_ragged_line_is_one_stroke_without_spurs():
    ink = _canvas()
    cv2.line(ink, (30, 110), (270, 120), 255, PEN)
    strokes, _, width = st.trace(_ragged(ink))
    assert len(strokes) == 1
    assert _length(strokes[0]) > 220
    assert 5 <= width <= 13                                  # ink area / length: the bumps add area


def test_a_crossing_is_two_strokes_written_straight_through():
    ink = _canvas()
    cv2.line(ink, (40, 40), (260, 180), 255, PEN)
    cv2.line(ink, (40, 180), (260, 40), 255, PEN)
    strokes, _, _ = st.trace(ink)
    assert len(strokes) == 2
    for p in strokes:                                          # each runs corner to corner
        assert np.linalg.norm(p[-1] - p[0]) > 220


def test_the_short_halves_of_a_t_cross_bar_are_kept():
    ink = _canvas()
    cv2.line(ink, (150, 30), (150, 190), 255, PEN)
    cv2.line(ink, (132, 70), (168, 70), 255, PEN)              # 18 px each side: about two and a half pen widths
    strokes, _, _ = st.trace(ink)
    xs = np.concatenate([p[:, 0] for p in strokes])
    assert xs.min() < 140 and xs.max() > 160                   # both halves are written
    assert len(strokes) <= 3


def test_an_o_is_one_closed_stroke_from_its_top_right_counter_clockwise():
    ink = _canvas()
    cv2.ellipse(ink, (150, 110), (45, 60), 0, 0, 360, 255, PEN)
    strokes, _, _ = st.trace(_ragged(ink, 2))
    assert len(strokes) == 1
    p = strokes[0]
    assert np.linalg.norm(p[0] - p[-1]) < 2
    assert p[0, 1] < 90 and p[0, 0] >= 140                     # starts on the top, right of the middle
    x, y = p[:, 0], p[:, 1]
    assert 0.5 * float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1])) < 0   # counter-clockwise on the page (y down)


def test_a_stroke_cut_by_a_removed_ruling_line_is_joined():
    ink = _canvas()
    cv2.line(ink, (40, 60), (260, 160), 255, PEN)
    cv2.line(ink, (0, 108), (300, 108), 0, 12)                 # the ruling took 12 px (under two pen widths) out of it
    strokes, _, _ = st.trace(ink)
    assert len(strokes) == 1


def test_letters_apart_are_not_joined():
    ink = _canvas()
    cv2.line(ink, (40, 60), (40, 160), 255, PEN)
    cv2.line(ink, (70, 60), (70, 160), 255, PEN)               # side by side, ends do not face each other
    strokes, _, _ = st.trace(ink)
    assert len(strokes) == 2


def test_a_dot_of_the_pen_is_kept_and_a_column_of_ruling_specks_is_not():
    ink = _canvas()
    cv2.line(ink, (40, 150), (200, 150), 255, PEN)
    cv2.circle(ink, (120, 120), 3, 255, -1)                    # the dot of an i
    for y in (20, 50, 80, 110, 140, 170):                      # what is left of a vertical printed line
        cv2.rectangle(ink, (260, y), (264, y + 8), 255, -1)
    strokes, _, _ = st.trace(ink)
    centres = [p.mean(axis=0) for p in strokes]
    assert any(np.hypot(c[0] - 120, c[1] - 120) < 4 for c in centres)
    assert not any(c[0] > 250 for c in centres)


def test_a_looped_letter_is_written_in_one_stroke_through_its_crossing():
    """The eye of a cursive e / l: the pen comes in, loops and leaves, crossing its own line once."""
    ink = _canvas()
    t = np.linspace(-0.6 * math.pi, 2.6 * math.pi, 400)
    x = 40 + 20 * t - 38 * np.sin(t)
    y = 110 + 38 * np.cos(t)
    cv2.polylines(ink, [np.round(np.c_[x, y]).astype(np.int32).reshape(-1, 1, 2)], False, 255, PEN)
    strokes, _, _ = st.trace(ink)
    assert len(strokes) == 1
    assert _length(strokes[0]) > 0.85 * float(np.hypot(np.diff(x), np.diff(y)).sum())


def test_recovery_v2_uses_the_new_tracer_and_keeps_the_old_one_for_comparison():
    assert recovery_v2.TRACER == "v2"
    ink = _canvas()
    cv2.line(ink, (30, 110), (270, 120), 255, PEN)
    saved = recovery_v2.TRACER
    try:
        recovery_v2.TRACER = "v1"
        old = recovery_v2._trace(ink)
    finally:
        recovery_v2.TRACER = saved
    new = recovery_v2._trace(ink)
    assert len(old) == len(new) == 3 and len(new[0]) == 1


def test_a_dot_on_the_page_is_long_enough_for_the_staff_editor():
    from app.services import sketch_geometry
    assert recovery_v2.DOT_MM >= sketch_geometry.MIN_STROKE_MM
    dot = recovery_v2._min_length(np.array([[10.0, 10.0], [10.08, 10.0]]))
    assert np.linalg.norm(dot[1] - dot[0]) >= sketch_geometry.MIN_STROKE_MM
    assert np.allclose(dot.mean(axis=0), [10.04, 10.0])
    line = np.array([[0.0, 0.0], [3.0, 4.0]])
    assert recovery_v2._min_length(line) is line


def test_a_short_bar_across_a_stroke_is_kept_and_a_bump_on_one_side_is_not():
    """The bar of a t in a small photo: a bump on either side of the stem, each of them alone a spur."""
    from app.services.stroke_ai import skeleton_trace as T

    def stem():
        m = np.zeros((200, 120), np.uint8)
        cv2.line(m, (60, 30), (60, 170), 255, 7)
        return m
    crossed = stem()
    cv2.line(crossed, (52, 70), (68, 70), 255, 5)             # sticks out 4-5 px on either side of a 7 px stem
    assert len(T.trace(crossed)[0]) == 2
    bumped = stem()
    cv2.line(bumped, (60, 70), (67, 70), 255, 5)              # one side only: a ragged outline
    assert len(T.trace(bumped)[0]) == 1


def test_a_short_tail_rising_off_a_letter_is_kept_and_one_hanging_down_is_not():
    """The horn of ư / ơ is a short tail off the top of the letter; the same tail under a stroke is a ragged outline."""
    from app.services.stroke_ai import skeleton_trace as st

    def tails(dy: int) -> int:
        ink = np.zeros((120, 260), np.uint8)
        cv2.line(ink, (20, 60), (240, 60), 255, 7)
        cv2.line(ink, (130, 60), (136, 60 + dy), 255, 5)
        strokes = st.trace(ink)[0]
        return sum(1 for p in strokes if abs(float(p[:, 1].max() - p[:, 1].min())) >= 4 and len(p) >= 2
                   and 120 <= p[:, 0].mean() <= 146)

    assert tails(-9) >= 1 and tails(9) == 0
