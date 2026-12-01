"""Faster pen lifts (owner 2026-11-30: "tăng tốc độ viết ... càng gần tốc độ người viết càng tốt"): a low hop between near strokes,
a fast retract, a plunge fast through the air and slow near the paper. All opt-in; the validator re-checks every one of them.
Pure computation; the numbers are TEST FIXTURES, not measurements of any robot."""
from dataclasses import replace

import numpy as np
import pytest

from app.services.motion import plan as mp
from app.services.motion.frame import build_frame
from app.services.motion.validate import validate
from tests.test_motion_geometry import BOX, CFG, page, probes

FAST = replace(CFG, near_hop_mm=2.0, near_hop_within_mm=15.0, retract_speed_mm_s=60.0, plunge_slow_mm=1.0)
NEAR = [(10, 10), (14, 10)]
NEAR2 = [(18, 10), (22, 10)]          # starts 4 mm after NEAR ends: near
FAR = [(120, 10), (124, 10)]          # 96 mm away: far


def _lift(frame, pts):
    rel = np.asarray(pts) - frame.origin
    return rel @ frame.normal - frame.height(rel @ frame.x_axis, rel @ frame.y_axis)


def _moves(cfg, *strokes):
    frame = build_frame(probes())
    return frame, mp.plan_page(page(*strokes), frame, cfg).moves


def test_without_the_new_settings_the_plan_is_exactly_as_before():
    _, moves = _moves(CFG, NEAR, NEAR2, FAR)
    assert [m.kind for m in moves].count("plunge") == 3                   # one plunge per stroke
    frame = build_frame(probes())
    for m in moves:
        if m.kind == "travel":
            assert _lift(frame, m.points) == pytest.approx([CFG.pen_up_clearance_mm] * 2)
        if m.kind in ("plunge", "retract"):
            assert np.all(m.speeds == CFG.approach_speed_mm_s)


def test_a_near_stroke_gets_a_low_hop_and_a_far_one_the_full_clearance():
    frame, moves = _moves(FAST, NEAR, NEAR2, FAR)
    travels = [m for m in moves if m.kind == "travel"]
    assert _lift(frame, travels[0].points) == pytest.approx([2.0, 2.0])    # NEAR -> NEAR2: 4 mm apart
    assert _lift(frame, travels[1].points) == pytest.approx([5.0, 5.0])    # NEAR2 -> FAR: 96 mm apart
    last_retract = [m for m in moves if m.kind == "retract"][-1]
    assert _lift(frame, last_retract.points[-1:]) == pytest.approx([5.0])  # the page ends at full height


def test_the_retract_is_fast_and_the_plunge_is_fast_then_slow():
    frame, moves = _moves(FAST, NEAR, FAR)
    kinds = [m.kind for m in moves]
    assert kinds[:4] == ["plunge", "plunge", "write", "retract"]
    fast, slow = moves[0], moves[1]
    assert np.all(fast.speeds == FAST.travel_speed_mm_s) and np.all(slow.speeds == FAST.approach_speed_mm_s)
    assert _lift(frame, fast.points) == pytest.approx([5.0, 1.0])          # full height down to 1 mm above the paper
    assert _lift(frame, slow.points) == pytest.approx([1.0, -FAST.press_mm])
    assert np.all(moves[3].speeds == 60.0)


def test_a_low_hop_too_short_for_a_fast_plunge_plunges_slowly():
    frame, moves = _moves(replace(FAST, near_hop_mm=1.2), NEAR, NEAR2)
    second = [m for m in moves if m.kind == "plunge" and m.stroke_index == 1]
    assert len(second) == 1 and np.all(second[0].speeds == FAST.approach_speed_mm_s)   # 1.2 - 1.0 < 0.5 mm: not worth it


def test_the_validator_passes_the_fast_plan():
    rep, plans = validate([page(NEAR, NEAR2, FAR)], probes(), FAST, BOX)
    assert rep.passed, rep.error_texts()
    assert plans and plans[0].n_strokes == 3


def test_the_validator_refuses_a_low_travel_over_a_long_distance():
    """A plan made with a wider 'near' than the station allows (or tampered with) is refused, not trusted."""
    wide = replace(FAST, near_hop_within_mm=200.0)
    frame = build_frame(probes())
    plan = mp.plan_page(page(NEAR, FAR), frame, wide)
    from app.services.motion.validate import Report, _check_plan
    rep = Report()
    _check_plan(rep, plan, frame, FAST, BOX, mp.DEFAULT_DS_MM, 0)
    assert "PEN_DOWN_DURING_TRAVEL" in [e.code for e in rep.errors]


def test_the_validator_refuses_a_fast_plunge_into_the_slow_zone():
    frame = build_frame(probes())
    plan = mp.plan_page(page(NEAR, FAR), frame, FAST)
    slow = next(m for m in plan.moves if m.kind == "plunge" and m.speeds[0] == FAST.approach_speed_mm_s)
    slow.speeds[:] = FAST.travel_speed_mm_s                                # the contact at travel speed
    from app.services.motion.validate import Report, _check_plan
    rep = Report()
    _check_plan(rep, plan, frame, FAST, BOX, mp.DEFAULT_DS_MM, 0)
    assert "SPEED_ABOVE_APPROACH_LIMIT" in [e.code for e in rep.errors]


@pytest.mark.parametrize("bad, words", [
    (dict(near_hop_within_mm=None), "đi cùng nhau"),
    (dict(near_hop_mm=6.0), "near_hop_mm"),
    (dict(retract_speed_mm_s=150.0), "retract_speed_mm_s"),
    (dict(plunge_slow_mm=5.0), "plunge_slow_mm"),
])
def test_settings_that_make_no_sense_are_refused(bad, words):
    with pytest.raises(mp.PlanError) as err:
        replace(FAST, **bad).require()
    assert err.value.code == "INVALID_CONFIG" and words in err.value.message


def test_the_new_settings_are_read_from_the_station_motion_block():
    cfg = mp.MotionConfig.from_dict({**{f: getattr(CFG, f) for f in ("a_lat_mm_s2", "a_tan_mm_s2", "travel_speed_mm_s",
                                                                       "approach_speed_mm_s", "pen_up_clearance_mm",
                                                                       "spring_k_n_per_mm", "max_spring_travel_mm",
                                                                       "f_target_n", "v_max_mm_s")},
                                     "near_hop_mm": 2, "near_hop_within_mm": 15, "retract_speed_mm_s": 60, "plunge_slow_mm": 1})
    assert (cfg.near_hop_mm, cfg.near_hop_within_mm, cfg.retract_speed_mm_s, cfg.plunge_slow_mm) == (2.0, 15.0, 60.0, 1.0)
    assert cfg.missing() == []
