"""The memory and the choice of the fastest way; real processes, a stand-in for the model."""
import json
import os
import time

import numpy as np
import pytest

from test_sketch import document
from vhrs_strokes import cards, speed, weights


class Stand:
    """Two processes on a card are faster; with WHILE it is faster still but one picture comes out differently."""
    def __init__(self, folder, batch, xla=None):
        if xla == "":
            raise RuntimeError("unknown flag")
        self.gpus, self.card, self.wrong = ["Test GPU"], os.environ["CUDA_VISIBLE_DEVICES"], bool(xla and "WHILE" in xla)

    def derender(self, pictures):
        time.sleep(0.05 if self.wrong else 0.6)
        return [[[(float(p.sum() % 97) + self.wrong, 1.0), (2.0, 2.0)]] for p in pictures]


def picture(n):
    p = np.full((224, 224), 255, np.uint8)
    p[0, 0] = n
    return p


def test_a_picture_seen_before_is_not_drawn_again():
    asked = []

    def model(pictures):
        asked.append([int(p[0, 0]) for p in pictures])
        return [[[(float(p[0, 0]), 0.0)]] if p[0, 0] != 9 else [] for p in pictures]
    known = speed.Remembered(model, keep=3)
    assert known([picture(1), picture(2), picture(1)]) == [[[(1.0, 0.0)]], [[(2.0, 0.0)]], [[(1.0, 0.0)]]]
    assert known([picture(2), picture(3)]) == [[[(2.0, 0.0)]], [[(3.0, 0.0)]]] and known([picture(1)])
    assert asked == [[1, 2], [3]]
    known([picture(9)]), known([picture(9)])                                       # nothing was drawn: tried again
    assert asked[2:] == [[9], [9]]
    known([picture(4)]), known([picture(2)])                                       # the oldest one is forgotten
    assert asked[4:] == [[4], [2]]


def test_the_fastest_way_with_the_same_answers_is_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(weights, "check", lambda folder: None)
    monkeypatch.setattr(cards, "found", lambda: ["0"])
    file, out = tmp_path / "speed.json", tmp_path / "bench.txt"
    assert speed.bench(document(), None, out, file, Stand) == 0
    text = out.read_text("utf-8")
    assert "drawn differently, not used" in text and "does not work here" in text
    way = speed.load(file)
    assert way == speed.Way(2, None) and f"kept: {way}" in text
    d = json.loads(file.read_text())
    assert d["seconds"] < d["plain_seconds"]


@pytest.mark.parametrize("text", [None, "", "{}", '{"per_card": "x"}', "[]"])
def test_without_a_usable_file_the_plain_way_is_used(tmp_path, text):
    if text is not None:
        (tmp_path / "speed.json").write_text(text)
    assert speed.load(tmp_path / "speed.json") == speed.Way()
