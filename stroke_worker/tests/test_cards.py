"""Real processes, a stand-in for the model: no TensorFlow, no graphics card."""
import os
import subprocess
import time
import types

import numpy as np
import pytest

from vhrs_strokes import cards, weights
from vhrs_strokes.cards import CardError, Cards, NoCards


class Stand:
    """Draws one point: (number in the picture, card). Picture 0 is slow; number 200 fails; 201 ends the process of card 1."""
    def __init__(self, folder, batch, xla=None):
        self.card = int(os.environ["CUDA_VISIBLE_DEVICES"])
        if self.card == 9:
            raise RuntimeError("broken card")
        self.gpus = ["Test GPU"]

    def derender(self, pictures):
        out = []
        for p in pictures:
            n = int(p[0, 0])
            if n == 200 or (n == 202 and self.card == 0):
                raise ValueError("bad picture")
            if n == 203 and self.card == 0:
                raise type("ResourceExhaustedError", (Exception,), {})("no memory")
            if n == 201 and self.card in (1, 7):
                os._exit(1)
            time.sleep(0.8 if n == 0 else 0.02)
            out.append([[(n, self.card)]])
        return out


def pictures(*numbers):
    made = [np.full((224, 224), 255, np.uint8) for _ in numbers]
    for p, n in zip(made, numbers):
        p[0, 0] = n
        p[1, :{0: 100, 203: 100, 201: 50}.get(n, 1)] = 60            # most ink first: 0 and 203 to card 0, 201 to card 1
    return made


@pytest.fixture
def start(monkeypatch):
    monkeypatch.setattr(weights, "check", lambda folder: None)
    made = []

    def go(*which, batch=1):
        made.append(Cards(which, None, batch, Stand))
        return made[-1]
    yield go
    for m in made:
        m.close()


@pytest.mark.parametrize("batch", [1, 3])
def test_both_cards_work_on_one_sketch_and_answers_keep_their_places(start, batch):
    c = start("0", "1", batch=batch)
    assert c.gpus == ["Test GPU"] * 2 and c.derender([]) == []
    asked = [5, 0, 7, 8, 9, 10, 11, 12]
    drawn = [d[0][0] for d in c.derender(pictures(*asked))]
    assert [n for n, _ in drawn] == asked and {card for _, card in drawn} == {0, 1}
    if batch == 1:                                             # the card with the slow picture gets no other meanwhile
        slow = drawn[1][1]
        assert sum(card == slow for _, card in drawn) < 4


def test_a_card_that_stops_leaves_its_pictures_to_the_other(start):
    c = start("0", "1")
    asked = [1, 0, 3, 201, 5]
    for _ in range(2):                                         # the second sketch has one card from the start
        assert [d[0][0] for d in c.derender(pictures(*asked))] == [(n, 0) for n in asked] and c.gpus == ["Test GPU"]


def test_with_no_card_left_the_program_ends(start):
    with pytest.raises(NoCards):
        start("7").derender(pictures(201))
    with pytest.raises(NoCards):
        start("9")


def test_a_card_that_does_not_start_is_left_out(start):
    assert start("9", "0").gpus == ["Test GPU"]


def test_a_picture_that_fails_fails_the_sketch_and_nothing_is_left_over(start):
    c = start("0", "1")
    with pytest.raises(CardError, match="bad picture"):
        c.derender(pictures(1, 200, 0, 3))
    assert [d[0][0][0] for d in c.derender(pictures(4, 5, 6))] == [4, 5, 6] and len(c.gpus) == 2


def test_which_cards(monkeypatch):
    def smi(*_, **__):
        return types.SimpleNamespace(returncode=0, stdout="0\n1\n")
    monkeypatch.setattr(subprocess, "run", smi)
    assert cards.found({}) == ["0", "1"]
    assert cards.found({"CUDA_VISIBLE_DEVICES": "1"}) == ["1"] and cards.found({"CUDA_VISIBLE_DEVICES": ""}) == []

    def none(*_, **__):
        raise FileNotFoundError
    monkeypatch.setattr(subprocess, "run", none)
    assert cards.found({}) == []


def test_names_fit_the_backend():
    assert cards.names(["A", "A", "B"]) == "2x A, B" and cards.names([]) == "" and len(cards.names(["x" * 90])) == 80


def test_a_process_without_memory_leaves_its_pictures_to_the_others(start):
    c = start("0", "1")
    assert c.derender(pictures(203, 5, 6))[0] in ([[(203, 1)]],) and len(c._cards) == 1


def test_two_processes_on_one_card_are_one_card(monkeypatch):
    monkeypatch.setattr(weights, "check", lambda folder: None)
    c = Cards(["0"], None, 1, Stand, per_card=2)
    try:
        assert len(c._cards) == 2 and c.gpus == ["Test GPU"] and [d[0][0][0] for d in c.derender(pictures(5, 6, 7))] == [5, 6, 7]
    finally:
        c.close()
