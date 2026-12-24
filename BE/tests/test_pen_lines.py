"""Cutting and joining the strokes of a word (services/pen_lines.py): built from our own points, compared on its own."""
import copy
from types import SimpleNamespace

import pytest

from app.services import pen_lines as pl, sketch_geometry as geo, writing_order as wo
from tests.test_api_workshop import cust, policy, staff, store, wcat  # noqa: F401
from tests.test_stroke_order_finalize import _finalize
from tests.test_u4_regions import _detail, _ot1
from tests.test_writing_order import H, SW, _claim, _document, _jobs, _lease, gpu, settings  # noqa: F401


def _doc():
    """w1 = "n": a stem in two strokes that meet, an arch from the middle of the stem, and a mark; then a canvas line and w2."""
    def s(i, points, word="w1", kind="base", **more):
        return {"id": f"s{i}", "kind": kind, "word": word, "provenance": "RECOVERED", "points": points, **more}
    strokes = [s(1, [[20.0, 30.0], [20.0, 25.0]]), s(2, [[20.0, 20.0], [20.0, 25.0]]), s(3, [[20.0, 25.0], [23.0, 22.0], [26.0, 25.0], [26.0, 30.0]]),
               s(4, [[22.0, 17.0], [24.0, 15.0]], kind="mark"), s(5, [[10.0, 40.0], [50.0, 40.0]], None, "canvas"),
               s(6, [[40.0, 20.0], [40.0, 30.0]], "w2"), s(7, [[43.0, 20.0], [43.0, 30.0]], "w2")]
    words = [{"id": "w1", "stroke_ids": ["s1", "s2", "s3", "s4"], "bbox": [20, 15, 26, 30], "label": "ORIGINAL", "text": None},
             {"id": "w2", "stroke_ids": ["s6", "s7"], "bbox": [40, 20, 43, 30], "label": "ORIGINAL", "text": None}]
    return {"format": "vhrs-sketch/2", "engine": {"name": "x"}, "next_id": 8, "pages": [
        {"no": 1, "paper_size": "A4", "width_mm": 210, "height_mm": 297, "strokes": strokes, "words": words,
         "lines": [{"id": "l1", "word_ids": ["w1", "w2"]}], "paragraphs": []}]}


# down the stem, back up its lower half, over the arch; then the mark, the other way
HAND = [[["s2", 0, 1], ["s1", 1, 0], ["s1", 0, 1], ["s3", 0, 3]], [["s4", 1, 0]]]


def _answer(lines, order=("s2", "s1", "s3", "s4"), back=("s1",), fmt=wo.RESULT_FORMAT):
    return {"format": fmt, "words": [{"page": 1, "word": "w1", "status": "APPLIED", "reason": None, "order": list(order),
                                      "reversed": list(back), "lines": lines}]}


def test_the_stem_and_the_arch_are_one_line_of_the_pen():
    doc = _doc()
    frozen, kept = copy.deepcopy(doc), {}
    new = wo.apply_result(doc, _answer(HAND), kept)
    page = new["pages"][0]
    assert doc == frozen and kept == {(1, "w1"): None}
    assert [s["id"] for s in page["strokes"]] == ["s8", "s4", "s5", "s6", "s7"] and new["next_id"] == 9
    assert page["strokes"][0] == {"id": "s8", "kind": "base", "word": "w1", "provenance": "RECOVERED", "points": [
        [20.0, 20.0], [20.0, 25.0], [20.0, 30.0], [20.0, 25.0], [23.0, 22.0], [26.0, 25.0], [26.0, 30.0]]}
    assert page["strokes"][1]["points"] == [[24.0, 15.0], [22.0, 17.0]]                      # written whole: its own id
    assert page["words"][0]["stroke_ids"] == ["s8", "s4"] and page["words"][1] == doc["pages"][0]["words"][1]
    # the rows of the regions: w1, then w2, which moved up by two
    rows = [SimpleNamespace(page_no=1, region_no=n, stroke_start=a, stroke_end=b) for n, (a, b) in enumerate([(0, 4), (5, 7)])]
    assert wo.check_regions(doc, new, rows) == [(0, 2), (3, 5)]
    with pytest.raises(wo.Rejected):                                                         # half of a word that is cut otherwise now
        wo.check_regions(doc, new, [SimpleNamespace(page_no=1, region_no=1, stroke_start=0, stroke_end=2)])
    _, stats = wo._kept(doc, _answer(HAND), 5, new, kept)
    assert (stats["strokes_before"], stats["strokes_after"], stats["changed"], stats["words"]) == (6, 4, 1, 2)


@pytest.mark.parametrize("lines, code", [
    ([[["s2", 0, 1], ["s1", 1, 0], ["s1", 0, 1], ["s3", 0, 2]], [["s4", 0, 1]]], "STROKE_LOST"),        # the end of the arch
    ([[["s2", 0, 1], ["s1", 1, 0], ["s1", 0, 1], ["s3", 0, 3]]], "STROKE_LOST"),                        # the mark
    ([[["s2", 0, 1], ["s1", 1, 0], ["s3", 0, 3]], [["s4", 0, 1]]], "LINE_BROKEN"),                      # from the foot to the arch
    ([[["s2", 0, 1], ["s1", 1, 0], ["s1", 0, 1], ["s3", 0, 3]], [["s4", 0, 1]], [["s6", 0, 1]]], "STROKE_UNKNOWN"),
    ([[["s2", 0, 1], ["s1", 1, 0], ["s1", 0, 1], ["s3", 0, 3.5]], [["s4", 0, 1]]], "SPAN_OUTSIDE"),
    ([[["s2", 0, 1], ["s2", 1, 1], ["s1", 1, 0], ["s1", 0, 1], ["s3", 0, 3]], [["s4", 0, 1]]], "SPAN_OUTSIDE"),
    ([HAND[0], HAND[0], [["s4", 0, 1]]], "WRITTEN_TWICE"),
    ([HAND[0], [["s4", 0, 1]], []], "EMPTY_LINE"),
])
def test_lines_that_do_not_pass_leave_the_plain_order(lines, code):
    kept = {}
    new = wo.apply_result(_doc(), _answer(lines), kept)
    assert kept == {(1, "w1"): code} and new["next_id"] == 8
    assert new == wo.apply_result(_doc(), {**_answer(None)}) and [s["id"] for s in new["pages"][0]["strokes"]][:4] == ["s2", "s1", "s3", "s4"]
    result, stats = wo._kept(_doc(), _answer(lines), 5, new, kept)
    assert "lines" not in result["words"][0] and stats["lines_refused"] == {code: 1}


def test_an_answer_of_a_machine_that_is_not_updated_is_still_taken():
    new = wo.apply_result(_doc(), _answer(None, fmt="vhrs-stroke-order/2"))
    assert [s["id"] for s in new["pages"][0]["strokes"]][:4] == ["s2", "s1", "s3", "s4"]


def test_an_edited_stroke_makes_the_line_edited_and_a_fixed_one_between_keeps_the_word_whole():
    doc = _doc()
    doc["pages"][0]["strokes"][1].update(provenance="EDITED", edits=2, edited_by=["STAFF"])
    line = wo.apply_result(doc, _answer(HAND))["pages"][0]["strokes"][0]
    assert (line["provenance"], line["edits"], line["edited_by"]) == ("EDITED", 2, ["STAFF"])
    doc["pages"][0]["strokes"][1]["provenance"] = "INFERRED"
    kept = {}
    wo.apply_result(doc, _answer(HAND), kept)
    assert kept == {(1, "w1"): "MIXED_STROKES"}
    doc = _doc()
    page = doc["pages"][0]
    page["strokes"].insert(2, {"id": "s9", "kind": "manual", "word": "w1", "provenance": "EDITED", "points": [[21, 21], [22, 22]]})
    page["words"][0]["stroke_ids"].insert(2, "s9")
    wo.apply_result(doc, _answer(HAND), kept)
    assert kept == {(1, "w1"): "NOT_TOGETHER"}


@pytest.mark.parametrize("change, code", [
    (lambda p: p["strokes"][0]["points"][4].__setitem__(1, 21.0), "INK_LOST"),
    (lambda p: p["strokes"][0]["points"].append([26.0, 30.5]), "INK_ADDED"),
    (lambda p: p["strokes"][0].update(kind="mark"), "KIND_CHANGED"),
    (lambda p: p["strokes"][2]["points"].reverse(), "FIXED_STROKE_MOVED"),
    (lambda p: p["strokes"].append(p["strokes"].pop(0)), "WORD_ORDER_CHANGED"),
    (lambda p: p["words"][0].update(text="khác"), "WORDS_CHANGED"),
    (lambda p: p["words"][0]["stroke_ids"].reverse(), "WORDS_CHANGED"),
    (lambda p: p.update(width_mm=148), "PAPER_DIFFERS"),
    (lambda p: p["strokes"][1].update(id="s8"), "STROKE_TWICE"),
])
def test_the_comparison_does_not_need_the_answer(change, code):
    doc = _doc()
    new = wo.apply_result(doc, _answer(HAND))
    assert pl.differences(doc, new, wo.MOVABLE) is None
    change(new["pages"][0])
    assert pl.differences(doc, new, wo.MOVABLE)[0] == code


def test_joined_lines_reach_the_final_version_with_its_regions(client, cust, staff, wcat, store, gpu, settings):  # noqa: F811
    """Every stroke is sent cut in half, the halves joined again the other way: new strokes, the same ink."""
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    job = _claim(client, gpu)
    words, strokes = [], 0
    for p in job["document"]["pages"]:
        for w in p["words"]:
            mine = [s for s in p["strokes"] if s["word"] == w["id"] and s["kind"] in wo.MOVABLE]
            lines = []
            for s in mine:
                last = len(s["points"]) - 1
                lines += [[[s["id"], last, last / 2]], [[s["id"], last / 2, 0]]]
            strokes += len(mine)
            words.append({"page": p["no"], "word": w["id"], "status": "APPLIED", "order": [s["id"] for s in mine], "reversed": [], "lines": lines})
    r = client.post(f"{SW}/jobs/{job['id']}/result", headers=H,
                    json={**gpu, **_lease(job), "result": {"format": wo.RESULT_FORMAT, "words": words}})
    assert r.json() == {"status": "READY", "error": None}, r.text
    (row,) = _jobs(oid)
    assert row["stats"]["strokes_after"] == 2 * row["stats"]["strokes_before"] == 2 * strokes and row["stats"]["lines_refused"] == {}
    r = _finalize(client, sh, oid, made["version"])
    assert r.status_code == 200 and r.json()["version"] == made["version"] + 1, r.text
    before, after = _document(store, oid, made["version"]), _document(store, oid, made["version"] + 1)
    assert pl.differences({"pages": before["pages"]}, {"pages": after["pages"]}, wo.MOVABLE) is None
    assert geo.geometry_hash(before) != geo.geometry_hash(after)
    old, new = _detail(client, sh, oid, made["version"])["regions"], _detail(client, sh, oid, made["version"] + 1)["regions"]
    assert [x["label"] for x in old] == [x["label"] for x in new] and len(old) == len(new)
    from sqlalchemy import text
    from app.db.session import get_engine
    with get_engine().connect() as c:
        rows = c.execute(text("""select r.page_no, r.stroke_start, r.stroke_end from sketch_regions r join sketches s on s.id = r.sketch_id
                                 where s.order_id = :o and s.version = :v order by 1, 2"""), {"o": oid, "v": made["version"] + 1}).all()
    for page_no, a, b in rows:                                                                # every row is one whole word
        page = after["pages"][page_no - 1]
        owners = {s["word"] for s in page["strokes"][a:b]}
        assert len(owners) == 1 and b - a == sum(s["word"] in owners for s in page["strokes"])
