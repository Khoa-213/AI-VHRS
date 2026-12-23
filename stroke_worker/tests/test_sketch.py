import copy

import numpy as np
import pytest

from test_match import HAND, MARKS, shuffled
from vhrs_strokes.picture import draw_word
from vhrs_strokes.sketch import apply_order, order_sketch


def moved(s, dx, dy):
    return [[round(x + dx, 2), round(y + dy, 2)] for x, y in s]


def document(extra_kind=None):
    """One page, two copies of the word with their strokes mixed up; `extra_kind`: a stroke of that kind inside word 2."""
    strokes, words = [], []
    for w, (seed, dx) in enumerate(((1, 20), (2, 60)), start=1):
        idx, _, given = shuffled(seed)
        ids = []
        for i, s in zip(idx, given):
            ids.append(f"s{len(strokes) + 1}")
            strokes.append({"id": ids[-1], "kind": "mark" if MARKS[i] else "base", "points": moved(s, dx, 30), "word": f"w{w}"})
            if w == 2 and extra_kind and len(ids) == 3:
                ids.append("extra")
                strokes.append({"id": "extra", "kind": extra_kind, "points": [[61, 45], [75, 45]], "word": "w2"})
        words.append({"id": f"w{w}", "stroke_ids": ids})
    strokes.append({"id": "free", "kind": "canvas", "points": [[10, 80], [90, 80]], "word": None})
    return {"format": "vhrs-sketch/2", "pages": [{"no": 1, "strokes": strokes, "words": words}]}


def trajectory(doc):
    return {"pages": [{"strokes": [{"kind": s["kind"], "points": s["points"]} for s in p["strokes"]]
                       + [{"kind": "watermark", "points": [[1, 1], [2, 2]]}]} for p in doc["pages"]]}


def hand_guide(picture):
    """Stands in for the model: the hand's own order, in whole pixels like InkSight's."""
    _, at = draw_word([moved(s, 0, 0) for s in HAND])
    return [[tuple(np.round(p)) for p in at.to_px(s)] for s in HAND]


def shapes(doc):
    return [sorted((s["kind"], min(s["points"], s["points"][::-1])) for s in p["strokes"]) for p in doc["pages"]]


def test_every_word_gets_the_hands_order():
    doc = document()
    before = copy.deepcopy(doc)
    result = order_sketch(doc, hand_guide, trajectory(doc))
    assert doc == before
    assert result["stats"]["applied"] == 2 and result["stats"]["kept"] == 0
    new = apply_order(doc, result)
    got = [s["points"] for s in new["pages"][0]["strokes"]]
    assert got == [moved(s, 20, 30) for s in HAND] + [moved(s, 60, 30) for s in HAND] + [[[10, 80], [90, 80]]]
    assert shapes(new) == shapes(doc)


@pytest.mark.parametrize("kind", ["manual", "canvas", "watermark"])
def test_other_kinds_stay_in_place_and_are_not_shown_to_the_model(kind):
    doc = document(kind)
    result = order_sketch(doc, hand_guide)
    assert all("extra" not in w["order"] + w["reversed"] for w in result["words"])
    old, new = doc["pages"][0]["strokes"], apply_order(doc, result)["pages"][0]["strokes"]
    at = [s["id"] for s in old].index("extra")
    assert new[at] == old[at] and new[-1] == old[-1]


def test_words_keep_their_places_and_their_strokes():
    doc = document()
    new = apply_order(doc, order_sketch(doc, hand_guide))["pages"][0]
    assert [s["word"] for s in new["strokes"]] == [s["word"] for s in doc["pages"][0]["strokes"]]
    for a, b in zip(doc["pages"][0]["words"], new["words"]):
        assert a["id"] == b["id"] and sorted(a["stroke_ids"]) == sorted(b["stroke_ids"])
        pos = [[s["id"] for s in new["strokes"]].index(i) for i in b["stroke_ids"]]
        assert pos == sorted(pos)


def test_the_answer_holds_no_coordinates():
    w = order_sketch(document(), hand_guide)["words"][0]
    assert set(w) == {"page", "word", "status", "reason", "distance", "covered", "unclear", "unmatched", "ms", "order",
                      "reversed", "changed"}


def test_a_word_that_differs_from_the_trajectory_is_kept():
    doc = document()
    t = trajectory(doc)
    t["pages"][0]["strokes"][0]["points"] = copy.deepcopy(t["pages"][0]["strokes"][0]["points"])
    t["pages"][0]["strokes"][0]["points"][0][0] += 0.01
    first, second = order_sketch(doc, hand_guide, t)["words"]
    assert (first["status"], first["reason"]) == ("KEPT", "TRAJECTORY_MISMATCH") and second["status"] == "APPLIED"
    del t["pages"][0]["strokes"][3]
    assert order_sketch(doc, hand_guide, t)["stats"]["kept_reasons"] == {"TRAJECTORY_MISMATCH": 2}
    assert order_sketch(doc, hand_guide, {"pages": []})["stats"]["applied"] == 0


def test_unclear_words_are_kept_and_never_reach_the_model():
    def no_model(_):
        raise AssertionError("the model was called")
    doc = document()
    page = doc["pages"][0]
    page["words"][0]["stroke_ids"].append("nowhere")
    page["words"][1]["stroke_ids"].append(page["words"][1]["stroke_ids"][0])
    assert order_sketch(doc, no_model)["stats"]["kept_reasons"] == {"WORD_UNCLEAR": 2}


def test_a_stroke_in_two_words_is_unclear():
    doc = document()
    a, b = doc["pages"][0]["words"]
    b["stroke_ids"].append(a["stroke_ids"][0])
    assert order_sketch(doc, hand_guide)["stats"]["kept_reasons"] == {"WORD_UNCLEAR": 2}


def test_a_word_of_other_kinds_or_no_size_is_kept():
    doc = {"pages": [{"no": 1, "words": [{"id": "w1", "stroke_ids": ["a"]}, {"id": "w2", "stroke_ids": ["b"]}],
                      "strokes": [{"id": "a", "kind": "manual", "points": [[0, 0], [9, 9]], "word": "w1"},
                                  {"id": "b", "kind": "base", "points": [[5, 5], [5.1, 5]], "word": "w2"}]}]}
    assert [w["reason"] for w in order_sketch(doc, hand_guide)["words"]] == ["NOTHING_TO_ORDER", "TOO_SMALL"]


def test_no_drawing_keeps_everything():
    doc = document()
    result = order_sketch(doc, lambda _: [])
    assert result["stats"]["kept_reasons"] == {"NO_INK": 2}
    assert apply_order(doc, result) == doc


def test_an_error_of_the_model_fails_the_job():
    def broken(_):
        raise RuntimeError("out of memory")
    with pytest.raises(RuntimeError):
        order_sketch(document(), broken)
