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


def hand_guide(pictures):
    """Stands in for the model: the hand's own order, in whole pixels like InkSight's."""
    _, at = draw_word([moved(s, 0, 0) for s in HAND])
    return [[[tuple(np.round(p)) for p in at.to_px(s)] for s in HAND] for _ in pictures]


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
    assert set(w) == {"page", "word", "status", "reason", "distance", "covered", "unclear", "unmatched", "pieces", "pieces_kept",
                      "order", "reversed", "changed"}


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
    result = order_sketch(doc, lambda pictures: [[] for _ in pictures])
    assert result["stats"]["kept_reasons"] == {"NO_INK": 2}
    assert apply_order(doc, result) == doc


def test_an_error_of_the_model_fails_the_job():
    def broken(_):
        raise RuntimeError("out of memory")
    with pytest.raises(RuntimeError):
        order_sketch(document(), broken)


def long_line(copies=5):
    """The hand's word written `copies` times close together, taken for one word by the sketch: strokes turned round, accents last."""
    strokes = [{"id": f"s{n}_{i}", "kind": "mark" if MARKS[i] else "base", "points": moved(s, 20 + 19 * n, 30)[::-1], "word": "w1"}
               for n in range(copies) for i, s in enumerate(HAND)]
    strokes.sort(key=lambda s: s["kind"] == "mark")
    return {"pages": [{"no": 1, "strokes": strokes, "words": [{"id": "w1", "stroke_ids": [s["id"] for s in strokes]}]}]}


def test_a_long_line_goes_to_the_model_in_pieces_and_comes_back_whole():
    doc, asked = long_line(), []

    def guide(pictures):
        asked.append(len(pictures))
        return hand_guide(pictures)
    result = order_sketch(doc, guide)
    w = result["words"][0]
    assert asked == [5] and (w["pieces"], w["pieces_kept"], result["stats"]["pieces"]) == (5, 0, 5)      # one call for all
    assert w["order"] == [f"s{n}_{i}" for n in range(5) for i in range(len(HAND))]
    new = apply_order(doc, result)
    assert [s["points"] for s in new["pages"][0]["strokes"]] == [moved(s, 20 + 19 * n, 30) for n in range(5) for s in HAND]


def test_a_piece_the_model_got_wrong_keeps_its_order_and_the_others_do_not():
    doc = long_line()

    def guide(pictures):
        drawn = hand_guide(pictures)
        drawn[2] = drawn[2][:1]
        return drawn
    w = order_sketch(doc, guide)["words"][0]
    assert w["status"] == "APPLIED" and w["pieces_kept"] == 1 and len(w["order"]) == len(set(w["order"])) == 5 * len(HAND)
    assert not any(i.startswith("s2_") for i in w["reversed"])
    assert [i for i in w["order"] if i.startswith("s2_")] == [f"s2_{i}" for i in range(len(HAND))]       # as the sketch had them
    assert order_sketch(doc, lambda p: [[] for _ in p])["words"][0]["reason"] == "NO_INK"


def test_an_answer_short_of_pictures_is_an_error():
    with pytest.raises(ValueError):
        order_sketch(document(), lambda pictures: hand_guide(pictures)[1:])


def broken_document():
    """The first letter of the word comes in two strokes, as a skeleton gives it."""
    doc = document()
    page = doc["pages"][0]
    s = max((s for s in page["strokes"] if s["word"] == "w1"), key=lambda s: len(s["points"]))
    k = len(s["points"]) // 2
    page["strokes"].insert(0, {**s, "id": "half", "points": s["points"][k:][::-1]})
    s["points"] = s["points"][:k + 1]
    page["words"][0]["stroke_ids"].insert(0, "half")
    return doc


def test_pieces_of_a_stroke_are_joined_and_the_plain_answer_is_there_too():
    doc = broken_document()
    result = order_sketch(doc, hand_guide)
    w1, w2 = result["words"]
    ids = [i for i in doc["pages"][0]["words"][0]["stroke_ids"]]
    assert len(w1["lines"]) == len(ids) - 1 == len(HAND) and sorted(w1["order"]) == sorted(ids) and "lines" not in w2
    new = apply_order(doc, result)["pages"][0]
    assert len([s for s in new["strokes"] if s["word"] == "w1"]) == len(HAND) == len(new["words"][0]["stroke_ids"])
    for s, hand in zip(new["strokes"], HAND):
        assert np.allclose([s["points"][0], s["points"][-1]], [moved(hand, 20, 30)[0], moved(hand, 20, 30)[-1]], atol=0.02)


def test_a_word_that_cannot_be_cut_keeps_whole_strokes(monkeypatch):
    from vhrs_strokes import trace

    def broken(*_):
        raise IndexError
    for wrong in (broken, lambda strokes, *_: [[(i, 0.0, len(s) - 1.0)] * 2 for i, s in enumerate(strokes)]):      # all written twice
        monkeypatch.setattr(trace, "lines", wrong)
        result = order_sketch(broken_document(), hand_guide)
        assert all(w["status"] == "APPLIED" and "lines" not in w and w["order"] for w in result["words"])
