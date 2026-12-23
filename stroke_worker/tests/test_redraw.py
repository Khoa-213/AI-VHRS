import json

import numpy as np

from test_link import JOB, Backend, link
from test_sketch import document, hand_guide
from vhrs_strokes import redraw


def test_the_steps_of_the_grid_go_away_and_the_line_stays():
    x = np.linspace(0, 20, 120)
    true = np.stack([x, 5 + 3 * np.sin(x / 3)], axis=1)
    cell = 20 / 188                                                      # a 20 mm word in the 224 picture
    steps = np.round(true / cell) * cell
    out = np.asarray(redraw.smooth(steps, 20.0))

    def turning(p):
        d = np.diff(p, axis=0)
        a = np.unwrap(np.arctan2(d[:, 1], d[:, 0])[np.hypot(*d.T) > 0])
        return np.abs(np.diff(a)).sum()
    dense = np.stack([np.interp(x, out[:, 0], out[:, 0]), np.interp(x, out[:, 0], out[:, 1])], axis=1)
    assert np.hypot(*(dense - true).T).max() < 0.15 and len(out) < len(steps) / 2
    assert turning(out) < turning(steps) / 3 and np.allclose(out[[0, -1]], steps[[0, -1]], atol=0.01)


def test_a_dot_is_a_line_the_pen_can_draw():
    for dot in ([(5.0, 5.0)], [(5.0, 5.0), (5.05, 5.0)]):
        out = redraw.smooth(dot, 10.0)
        assert len(out) == 2 and abs(out[1][0] - out[0][0] - 0.3) < 0.02 and out[0][1] == 5.0


def test_a_word_the_model_got_stuck_on_is_not_sent():
    stuck = [(i % 2 * 0.1, 0.0) for i in range(400)]
    line = [(0.0, 0.0), (10.0, 0.0)]
    out = redraw.words({(1, "w1"): (10.0, [line]), (1, "w2"): (10.0, [line, stuck]), (1, "w3"): (10.0, [])})
    assert [w["word"] for w in out["words"]] == ["w1"] and out["format"] == redraw.FORMAT


def test_the_strokes_are_sent_only_when_the_job_asks_for_them():
    for want in (False, True):
        be = Backend(claim=[(200, {"job": {**JOB, "document": document(), "want_ink": want}})])
        assert link(be, hand_guide).step() == 0
        body = be.bodies("result")[0]
        assert ("ink" in body) is want
    assert [w["word"] for w in body["ink"]["words"]] == ["w1", "w2"]
    assert all(len(s) >= 2 for w in body["ink"]["words"] for s in w["strokes"]) and "points" not in json.dumps(body)
