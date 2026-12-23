"""Level 2 of the stroke order step: the version drawn with InkSight's strokes (services/ink_version.py, SketchService.adopt_ink).

The "machine" is the test itself; the strokes it sends are the sketch's own, redrawn a little differently.
"""
import copy
import json

import numpy as np
import pytest
from sqlalchemy import text

from app.db.session import get_engine
from app.services import ink_version as iv, sketch_geometry as geo, writing_order as wo
from tests.test_api_workshop import W, _err, cust, policy, staff, store, wcat  # noqa: F401
from tests.test_stroke_order_finalize import _finalize, _state, _versions
from tests.test_u4_regions import _detail, _ot1
from tests.test_writing_order import H, SW, _claim, _document, _edit, _jobs, _lease, _reversed_words, gpu, settings  # noqa: F401


# ---------------------------------------------------------------------------------------------------------- one word
def _line(*pts, n=20):
    p = np.asarray(pts, float)
    at = np.linspace(0, len(p) - 1, n)
    return [[float(np.interp(a, range(len(p)), p[:, 0])), float(np.interp(a, range(len(p)), p[:, 1]))] for a in at]


# "đi" and an accent: d = bowl + stem, the bar of the "đ", i = stem + dot, a loose accent above
BOWL = _line((22, 26), (20, 25), (19, 27), (20, 29), (22, 28))
STEM, BAR = _line((22, 20), (22, 29)), _line((21, 21.5), (23.4, 21.5))
I_STEM, DOT, ACCENT = _line((26, 25), (26, 29)), _line((26, 22.8), (26.3, 22.8), n=2), _line((28, 21), (29.5, 19.5))
WORD = [("base", BOWL), ("base", STEM), ("mark", BAR), ("base", I_STEM), ("mark", DOT), ("mark", ACCENT)]
SKETCH = [{"kind": k, "points": p} for k, p in WORD]
INK = [p for _, p in WORD]


def _verdict(ink, width=210, height=297):
    return iv.compare_word(SKETCH, ink, width, height)


def _moved(ink, d):
    r = np.random.default_rng(1)
    return [[[x + float(a), y + float(b)] for (x, y), (a, b) in zip(s, r.normal(0, d, (len(s), 2)))] for s in ink]


def test_the_same_writing_a_little_off_is_used_with_its_kinds():
    assert _verdict(INK) == (None, ["base", "base", "mark", "base", "mark", "mark"])
    turned = [s[::-1] for s in _moved(INK, 0.08)][::-1]
    assert _verdict(turned) == (None, ["mark", "mark", "base", "mark", "base", "base"])
    joined = [INK[0] + INK[1][::-1], *INK[2:]]                                   # bowl and stem without lifting the pen
    assert _verdict(joined) == (None, ["base", "mark", "base", "mark", "mark"])


@pytest.mark.parametrize("ink, reason", [
    ([], "NO_INK"),
    (INK[:2] + INK[3:], "MARK_LOST"),                                            # the bar of the "đ": all of it lies near the stem
    (INK[:4] + INK[5:], "MARK_LOST"),                                            # the dot of the "i"
    (INK[:5], "TOO_FAR"),                                                        # the accent: far from everything else
    (INK[:3] + INK[4:], "TOO_FAR"),                                              # a letter stroke
    (INK + [_line((24, 21), (25, 20))], "NOT_COVERED"),                          # an accent nobody wrote
    (INK + [_line((20.4, 27), (20.7, 27), n=2)], "STROKE_ADDED"),                # ... or a dot
    (INK + INK, "DRAWN_TWICE"),
    ([[[x + 0.6, y + 0.6] for x, y in s] for s in INK], "TOO_FAR"),
    ([[[x * 1.3 - 6, y] for x, y in s] for s in INK], "TOO_FAR"),
])
def test_a_word_that_is_not_the_same_writing_is_not_used(ink, reason):
    assert _verdict(ink)[0] == reason


def test_a_word_over_the_edge_of_the_paper_is_not_used():
    assert _verdict(INK, width=30)[0] == "OUTSIDE_PAPER" and _verdict(INK, width=31)[0] is None


# ---------------------------------------------------------------------------------------------------------- the job
def _ink(job, spoil=()):
    """Every word drawn again: the same lines through other points and the other way round; `spoil`: words that lose half of it."""
    words = []
    for p in job["document"]["pages"]:
        for w in p["words"]:
            strokes = [s["points"] for s in p["strokes"] if s["word"] == w["id"]]
            out = [[s[-1], *([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] for a, b in zip(s[::-1], s[-2::-1])), s[0]] if len(s) > 12 else s[::-1]
                   for s in strokes]
            if w["id"] in spoil:
                out = [out[0][:max(2, len(out[0]) // 4)]]
            words.append({"page": p["no"], "word": w["id"], "strokes": out})
    return {"format": iv.FORMAT, "words": words}


def _answer(client, gpu, *, spoil=None, ink=True):                                                 # noqa: F811
    got = _claim(client, gpu)
    bad = [got["document"]["pages"][0]["words"][spoil]["id"]] if spoil is not None else []
    body = {**gpu, **_lease(got), "result": _reversed_words(got), **({"ink": _ink(got, bad)} if ink else {})}
    r = client.post(f"{SW}/jobs/{got['id']}/result", headers=H, json=body)
    assert r.status_code == 200 and r.json()["status"] == "READY", r.text
    return got


def _adopt(client, sh, oid, v):
    return client.post(f"{W}/orders/{oid}/sketches/{v}/stroke-order/adopt", headers=sh)


def test_the_staff_choose_the_version_inksight_drew(client, cust, staff, wcat, store, gpu, settings):            # noqa: F811
    sh, staff_id = staff
    oid, made = _ot1(client, cust, staff, wcat, store, mode="ASSISTED")
    v = made["version"]
    before = _detail(client, sh, oid, v)
    got = _answer(client, gpu, spoil=1)
    assert got["want_ink"] is True
    s = _state(client, sh, oid, v)
    n = len(got["document"]["pages"][0]["words"])
    assert s["ink"]["allowed"] and s["ink"]["available"] and s["ink"]["words"] == n and s["ink"]["words_used"] == n - 1, s
    assert len(s["ink"]["preview_urls"]) == 1 and sum(s["ink"]["kept_reasons"].values()) == 1
    # nothing changed by itself
    assert _detail(client, sh, oid, v)["trajectory"] == before["trajectory"] and list(_versions(client, sh, oid)) == [v]

    r = _adopt(client, sh, oid, v)
    assert r.status_code == 201 and r.json()["version"] == v + 1 and not r.json()["is_final"], r.text
    old, new = _document(store, oid, v), _document(store, oid, v + 1)
    ow, nw = old["pages"][0]["words"], new["pages"][0]["words"]
    kept_id = ow[1]["id"]
    assert [w["id"] for w in ow] == [w["id"] for w in nw]
    old_ids = {s["id"] for s in old["pages"][0]["strokes"]}
    strokes = {w["id"]: [s for s in new["pages"][0]["strokes"] if s["word"] == w["id"]] for w in nw}
    for w in nw:
        if w["id"] == kept_id:                                                   # the sketch's strokes, in the order of level 1
            assert {s["id"] for s in strokes[w["id"]]} <= old_ids and w["label"] == ow[1]["label"]
            assert [s["id"] for s in strokes[w["id"]]] == ow[1]["stroke_ids"][::-1]
        else:
            assert w["label"] == "RESTORED" and w["confidence"] is None
            assert all(s["id"] not in old_ids and s["provenance"] == "RESTORED" and s["edited_by"] == ["AI"] for s in strokes[w["id"]])
        assert w["stroke_ids"] == [s["id"] for s in strokes[w["id"]]] and w["bbox"] == geo._bbox([p for s in strokes[w["id"]] for p in s["points"]])
    all_ids = [s["id"] for s in new["pages"][0]["strokes"]]
    assert len(set(all_ids)) == len(all_ids) and new["next_id"] > max(int(i[1:]) for i in all_ids)
    eng = new["engine"]
    assert eng["name"] == "inksight-strokes" and eng["words_redrawn"] == n - 1 and eng["words_kept"] == 1 and eng["from_version"] == v
    # the region rows: label, source, and a range that holds exactly the word's strokes in the trajectory file
    after = _detail(client, sh, oid, v + 1)
    rows = {g["region_no"]: g for g in after["regions"]}
    assert len(rows) == len(before["regions"]) == n
    for g_old, w in zip(before["regions"], nw):
        g = rows[g_old["region_no"]]
        inside = after["trajectory"]["pages"][0]["strokes"][g["stroke_start"]:g["stroke_end"]]
        assert [s["points"] for s in inside] == [s["points"] for s in strokes[w["id"]]]
        if w["id"] == kept_id:
            assert (g["label"], g["source"], g["confidence"], g["edited_by"]) == (g_old["label"], g_old["source"], g_old["confidence"], None)
        else:
            assert (g["label"], g["source"], g["confidence"], g["edited_by"]) == ("RESTORED", "AI", None, staff_id)
    assert after["trajectory"]["pages"][0]["strokes"][-1]["kind"] == "watermark"

    # pressed again: the same version; and it is finalized as it is, no other order is looked for
    assert _adopt(client, sh, oid, v).json()["version"] == v + 1 and max(_versions(client, sh, oid)) == v + 1
    assert _state(client, sh, oid, v)["ink"]["adopted_version"] == v + 1 and len(_jobs(oid)) == 1
    assert _state(client, sh, oid, v + 1)["reason"] == "ALREADY_ORDERED"
    r = _finalize(client, sh, oid, v + 1)
    assert r.status_code == 200 and r.json()["version"] == v + 1 and r.json()["content_hash"] == after["content_hash"]
    with get_engine().connect() as c:
        assert c.execute(text("select count(*) from audit_logs where action = 'SKETCH_INK_ADOPT' and entity_id = :i"),
                         {"i": after["id"]}).scalar() == 1


def test_a_faithful_order_never_gets_it(client, cust, staff, wcat, store, gpu, settings):                        # noqa: F811
    sh, _ = staff
    for mode in ("FAITHFUL", None):
        oid, made = _ot1(client, cust, staff, wcat, store, mode=mode)
        got = _answer(client, gpu)                                               # a machine that sends the strokes all the same
        assert got["want_ink"] is False and _jobs(oid)[0]["ink_uri"] is None and "ink" not in _jobs(oid)[0]["stats"]
        s = _state(client, sh, oid, made["version"])["ink"]
        assert (s["allowed"], s["available"], s["preview_urls"]) == (False, False, [])
        r = _adopt(client, sh, oid, made["version"])
        assert r.status_code == 409 and _err(r) == "INKSIGHT_NOT_ALLOWED"
        assert list(_versions(client, sh, oid)) == [made["version"]]


def test_without_strokes_to_use_there_is_nothing_to_choose(client, cust, staff, wcat, store, gpu, settings):     # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store, mode="ASSISTED")
    v = made["version"]
    assert _err(_adopt(client, sh, oid, v)) == "INKSIGHT_NOT_AVAILABLE"                             # no answer yet
    got = _claim(client, gpu)
    ink = _ink(got, [w["id"] for w in got["document"]["pages"][0]["words"]])                       # every word spoilt
    body = {**gpu, **_lease(got), "result": _reversed_words(got), "ink": ink}
    assert client.post(f"{SW}/jobs/{got['id']}/result", headers=H, json=body).json()["status"] == "READY"
    s = _state(client, sh, oid, v)
    assert s["state"] == "READY" and s["ink"]["words_used"] == 0 and not s["ink"]["available"]
    assert _err(_adopt(client, sh, oid, v)) == "INKSIGHT_NOT_AVAILABLE"
    assert _finalize(client, sh, oid, v).json()["version"] == v + 1                                # level 1 goes on without it


def test_strokes_that_cannot_be_kept_do_not_cost_the_order(client, cust, staff, wcat, store, gpu, settings, monkeypatch):  # noqa: F811
    monkeypatch.setattr(iv, "compare_word", lambda *a, **k: 1 / 0)
    oid, made = _ot1(client, cust, staff, wcat, store, mode="ASSISTED")
    _answer(client, gpu)
    (job,) = _jobs(oid)
    assert job["status"] == "READY" and job["ink_uri"] is None and job["stats"]["changed"] > 0


def test_the_strokes_are_compared_again_when_chosen(client, cust, staff, wcat, store, gpu, settings):            # noqa: F811
    """The stored file was changed after it was checked: only words that still are the same writing are used."""
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store, mode="ASSISTED")
    _answer(client, gpu)
    uri = _jobs(oid)[0]["ink_uri"]
    ink = json.loads(store.objects[uri])
    n = len(ink["words"])
    for w in ink["words"][:-1]:
        w["strokes"] = [[[x + 3, y + 3] for x, y in s] for s in w["strokes"]]
    store.objects[uri] = json.dumps(ink).encode()
    r = _adopt(client, sh, oid, made["version"])
    assert r.status_code == 201 and _document(store, oid, r.json()["version"])["engine"]["words_redrawn"] == 1 and n > 1
    oid, made = _ot1(client, cust, staff, wcat, store, mode="ASSISTED")
    _answer(client, gpu)
    del store.objects[_jobs(oid)[0]["ink_uri"]]
    assert _err(_adopt(client, sh, oid, made["version"])) == "INKSIGHT_NOT_AVAILABLE"


def test_only_from_the_newest_version_and_while_the_step_is_on(client, cust, staff, wcat, store, gpu, settings):  # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store, mode="ASSISTED")
    v = made["version"]
    got = _answer(client, gpu)
    for mode in ("off", "shadow"):
        settings["stroke_order_engine"] = mode
        assert _err(_adopt(client, sh, oid, v)) == "INKSIGHT_NOT_AVAILABLE" and not _state(client, sh, oid, v)["ink"]["available"]
    settings["stroke_order_engine"] = "inksight"
    _edit(client, sh, oid, v, got["document"]["pages"][0]["words"][0]["id"])
    r = _adopt(client, sh, oid, v)
    assert r.status_code == 409 and _err(r) == "SKETCH_VERSION_CONFLICT"


def test_an_editor_save_on_that_version_keeps_what_the_customer_is_told(client, cust, staff, wcat, store, gpu, settings):  # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store, mode="ASSISTED")
    _answer(client, gpu)
    n = _adopt(client, sh, oid, made["version"]).json()["version"]
    d = _detail(client, sh, oid, n)
    trajectory = copy.deepcopy(d["trajectory"])
    trajectory["pages"][0]["strokes"].pop(0)
    r = client.post(f"{W}/orders/{oid}/sketches", headers=sh, json={"trajectory": trajectory, "base_version": n})
    assert r.status_code == 201, r.text
    assert r.json()["region_counts"].get("RESTORED") and wo.INKSIGHT == "inksight"


# ---------------------------------------------------------------------------------------------------------- a long line
def _line_of_text(letters):
    """`letters`: "i" (a stem) or "u" (a bowl of the same size), 4 mm high and 3 mm apart, as one word."""
    shapes = {"i": [(0, 0), (0, 4)], "u": [(-1, 0), (-1, 4), (1, 4), (1, 0)]}
    return [_line(*[(20 + 3 * k + x, 40 + y) for x, y in shapes[c]]) for k, c in enumerate(letters)]


def test_other_letters_on_a_long_line_are_not_the_same_writing():
    """2026-12-23: measured by the length of the line, 1 mm off was "near", a quarter of a letter; so other letters passed."""
    text = "iu" * 18                                                             # 105 mm wide, 4 mm high
    sketch = [{"kind": "base", "points": p} for p in _line_of_text(text)]
    assert iv.compare_word(sketch, _moved(_line_of_text(text), 0.03), 210, 297)[0] is None
    assert iv.compare_word(sketch, _line_of_text("ui" * 18), 210, 297)[0] is not None
    one = text[:16] + ("i" if text[16] == "u" else "u") + text[17:]              # a single wrong letter
    assert iv.compare_word(sketch, _line_of_text(one), 210, 297)[0] is not None
