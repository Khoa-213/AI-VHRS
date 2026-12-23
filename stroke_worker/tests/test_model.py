"""How pictures are put into calls; the model itself is a stand-in, so no TensorFlow here."""
import types

import numpy as np
import pytest

from vhrs_strokes.model import PROMPT, InkSight
from vhrs_strokes.picture import draw_word


class Full(Exception):
    pass


def model(batch, fits=99, silent=()):
    """Answers every picture with one point (its number, 0); `fits`: the largest call the card takes."""
    made = InkSight.__new__(InkSight)
    made.batch, made.calls = batch, []

    def run(**given):
        prompts, data = given["input_text"], given["image/encoded"]
        made.calls.append((prompts[0], len(data)))
        if len(data) > fits:
            raise Full
        out = [f"<ink_token_450><ink_token_{names[d]}><ink_token_225>" if prompts[0] != PROMPT or names[d] not in silent else ""
               for (d,) in data]
        return {"output_0": types.SimpleNamespace(numpy=lambda: np.array([[o.encode()] for o in out], object))}
    names = {}
    made.tf = types.SimpleNamespace(constant=lambda v, _: v, string=None, errors=types.SimpleNamespace(ResourceExhaustedError=Full))
    made._run = run
    from vhrs_strokes.picture import jpeg
    made.pictures = [draw_word([[[0, 0], [10, 0]]] + [[[k, 0], [k, 1 + k]] for k in range(9 - n)])[0] for n in range(5)]
    names.update({jpeg(p): n for n, p in enumerate(made.pictures)})
    return made


def firsts(drawn):
    return [d[0][0][0] for d in drawn]


@pytest.mark.parametrize("batch, calls", [(1, [1] * 5), (2, [2, 2, 2]), (8, [8])])
def test_answers_come_back_in_the_order_asked_and_calls_have_one_size(batch, calls):
    m = model(batch)
    assert firsts(m.derender(m.pictures)) == [0, 1, 2, 3, 4] and [n for _, n in m.calls] == calls
    assert m.derender([]) == []


def test_a_card_without_the_memory_goes_on_with_smaller_calls():
    m = model(8, fits=2)
    assert firsts(m.derender(m.pictures)) == [0, 1, 2, 3, 4] and m.batch == 2
    with pytest.raises(Full):
        model(8, fits=0).derender(m.pictures)


def test_only_pictures_without_an_answer_are_asked_again():
    m = model(8, silent=(3,))
    assert firsts(m.derender(m.pictures)) == [0, 1, 2, 3, 4] and len(m.calls) == 2
