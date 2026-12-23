"""Finalizing with the stroke order found by the GPU machine (services/writing_order.py `choose`, SketchService.finalize).

The machine is the test itself (tests/test_writing_order.py); no model runs.
"""
import hashlib
import json
import threading
from datetime import timedelta

import cv2
import numpy as np
from sqlalchemy import text

from app.core import production_signing as ps
from app.core.config import get_settings
from app.db.session import get_engine
from app.services import sketch_geometry as geo, writing_order as wo
from app.services.sketches import SketchService
from tests import test_api_workshop as shop
from tests.test_api_orders import _sql
from tests.test_api_payments import _paid
from tests.test_api_scheduling import _at, _sched, mgr, robot, tech  # noqa: F401
from tests.test_api_workshop import W, _err, cust, policy, staff, store, wcat  # noqa: F401
from tests.test_u4_regions import _detail, _ot1, _region_strokes
from tests.test_writing_order import (H, SW, _claim, _document, _edit, _jobs, _lease, _reversed_words, _set, gpu,  # noqa: F401
                                      settings)


def _finalize(client, sh, oid, v, **params):
    return client.post(f"{W}/orders/{oid}/sketches/{v}/finalize", headers=sh, params=params)


def _versions(client, sh, oid):
    return {s["version"]: s for s in client.get(f"{W}/orders/{oid}/sketches", headers=sh).json()}


def _answer(client, gpu, result=None):                                                             # noqa: F811
    got = _claim(client, gpu)
    r = client.post(f"{SW}/jobs/{got['id']}/result", headers=H,
                    json={**gpu, **_lease(got), "result": result(got) if result else _reversed_words(got)})
    assert r.status_code == 200, r.text
    return got


def _state(client, sh, oid, v):
    r = client.get(f"{W}/orders/{oid}/sketches/{v}/stroke-order", headers=sh)
    assert r.status_code == 200, r.text
    return r.json()


def _reason(oid):
    with get_engine().connect() as c:
        return c.execute(text("""select new_value->'stroke_order' from audit_logs where action = 'SKETCH_FINALIZE'
                                 and (new_value->>'order_id')::bigint = :o order by id desc limit 1"""), {"o": oid}).scalar()


def _final_as_it_was(client, sh, oid, v, reason):
    """v itself is final, nothing was added, and the audit row says why the order stayed."""
    rows = _versions(client, sh, oid)
    assert rows[v]["is_final"] and max(rows) == v and _reason(oid) == {"requested_version": v, "used": False, "reason": reason}


# ---------------------------------------------------------------------------------------------------------- READY
def test_the_answer_becomes_a_new_version_with_the_same_picture(client, cust, staff, wcat, store, gpu, settings):  # noqa: F811
    sh, staff_id = staff
    oid, made = _ot1(client, cust, staff, wcat, store, faded_gray=170)
    v = made["version"]
    client.patch(f"{W}/orders/{oid}/sketches/{v}", headers=sh, json={"approach_note": "ghi chú", "suggested_complexity": "COMPLEX"})
    _answer(client, gpu)
    assert _state(client, sh, oid, v)["state"] == "READY"
    r = _finalize(client, sh, oid, v)
    assert r.status_code == 200 and r.json()["version"] == v + 1 and r.json()["is_final"], r.text
    rows = _versions(client, sh, oid)
    old, new = rows[v], rows[v + 1]
    assert not old["is_final"] and old["content_hash"] != new["content_hash"]
    for key in ("similarity_score", "suggested_complexity", "approach_note", "region_counts", "watermark"):
        assert old[key] == new[key], key
    assert abs(float(old["total_stroke_mm"]) - float(new["total_stroke_mm"])) < 0.1     # measured again on points kept to 0.01 mm
    before, after = _detail(client, sh, oid, v), _detail(client, sh, oid, v + 1)
    # regions: every column but the row's own id, and in each range the same strokes, now last to first and turned round
    assert [{k: x for k, x in g.items() if k != "id"} for g in before["regions"]] == \
           [{k: x for k, x in g.items() if k != "id"} for g in after["regions"]] and before["regions"]
    a, b = _region_strokes(before), _region_strokes(after)
    turned = 0
    for key in a:
        olds, news = [json.loads(s) for s in a[key]], [json.loads(s) for s in b[key]]
        assert sorted(json.dumps(min(s["points"], s["points"][::-1])) for s in olds) == \
               sorted(json.dumps(min(s["points"], s["points"][::-1])) for s in news)
        turned += olds != news
    assert turned
    for p, q in zip(before["trajectory"]["pages"], after["trajectory"]["pages"]):                     # the U8 line: identical
        assert [s for s in p["strokes"] if s["kind"] == "watermark"] == [s for s in q["strokes"] if s["kind"] == "watermark"] != []
    d1, d2 = _document(store, oid, v), _document(store, oid, v + 1)
    wo.check_same_strokes(d1, d2)
    assert geo.geometry_hash(d1) != geo.geometry_hash(d2) and d1["next_id"] == d2["next_id"]
    eng = d2["engine"]
    assert eng["name"] == "stroke-order-inksight" and eng["from_version"] == v and eng["source_sha256"] == old["content_hash"]
    assert eng["model_revision"] == wo.MODEL_REVISION and eng["base_engine"] == d1["engine"] and eng["words_applied"] > 0
    # the customer's picture
    p1, p2 = (cv2.imdecode(np.frombuffer(store.objects[f"orders/{oid}/sketches/v{n}/sketch_p1.jpg"], np.uint8), 0).astype(int)
              for n in (v, v + 1))
    assert p1.shape == p2.shape and (np.abs(p1 - p2) > 40).mean() < 0.002
    assert _reason(oid) == {"requested_version": v, "used": True, "reason": None}
    # a comparison of the two says that nothing was drawn or removed
    cmp = client.get(f"{W}/orders/{oid}/sketches/compare", headers=sh, params={"from_version": v, "to_version": v + 1}).json()
    assert all(not p["changed"] for p in cmp["pages"]) and cmp["regions"] == []
    assert _state(client, sh, oid, v)["applied_version"] == v + 1
    assert (_state(client, sh, oid, v + 1)["state"], _state(client, sh, oid, v + 1)["reason"]) == ("NOT_APPLICABLE", "ALREADY_ORDERED")
    # asked again, for either version: the same one, nothing new, no second job
    assert _finalize(client, sh, oid, v).json()["version"] == _finalize(client, sh, oid, v + 1).json()["version"] == v + 1
    assert max(_versions(client, sh, oid)) == v + 1 and len(_jobs(oid)) == 1
    assert staff_id


def test_one_file_from_the_finalized_sketch_to_the_robot(client, cust, staff, mgr, wcat, robot, tech, store, gpu, settings,  # noqa: F811
                                                         monkeypatch):
    """The hash of the version with the new order = the approval's = the signed package's = the file the robot gets."""
    settings["stroke_order_types"] = ["OT3_TEMPLATE"]
    seen = {}

    def with_sketch(client, cust, staff_h, cat, **kw):                                             # noqa: F811
        oid = shop._accepted(client, cust, staff_h, cat, **kw)
        v = client.post(f"{W}/orders/{oid}/sketches/generate", headers=staff_h, json={}).json()["version"]
        _answer(client, gpu)
        r = _finalize(client, staff_h, oid, v)
        assert r.status_code == 200 and r.json()["version"] == v + 1, r.text
        seen.update(r.json())
        return oid
    monkeypatch.setattr(shop, "_with_sketch", with_sketch)
    oid, _, _ = _paid(client, cust, staff[0], wcat)
    r = _sched(client, mgr, oid, robot, tech[1], _at(1, 9))
    assert r.status_code == 201, r.text
    jid = r.json()["id"]
    raw = store.objects[_sql("select package_uri from production_jobs where id = :j", j=jid)]
    h = seen["content_hash"]
    assert hashlib.sha256(raw).hexdigest() == h and _sql("select sketch_id from production_jobs where id = :j", j=jid) == seen["id"]
    assert _sql("select sketch_content_hash from sketch_approvals where order_id = :o", o=oid) == h
    snap = client.get(f"/api/v1/technician/jobs/{jid}/package", headers=tech[0]).json()["snapshot"]
    payload = ps.verify_package(snap, get_settings().production_key_ring, trajectory_sha256=h, job_order_id=oid, job_sketch_id=seen["id"])
    assert payload["sketch"]["trajectory_sha256"] == payload["approval"]["sketch_content_hash"] == h
    assert json.loads(raw)["engine"]["name"] == "stroke-order-inksight"


def test_nothing_to_change_makes_no_version(client, cust, staff, wcat, store, gpu, settings):                    # noqa: F811
    def same(job):
        out = _reversed_words(job)
        for w in out["words"]:
            w["order"], w["reversed"] = w["order"][::-1], []
        return out
    oid, made = _ot1(client, cust, staff, wcat, store)
    _answer(client, gpu, same)
    assert _finalize(client, staff[0], oid, made["version"]).json()["version"] == made["version"]
    _final_as_it_was(client, staff[0], oid, made["version"], "NOTHING_TO_CHANGE")


def test_two_finalizes_at_once_make_one_version(client, cust, staff, wcat, store, gpu, settings):                # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    _answer(client, gpu)
    got, gate = [], threading.Barrier(3)

    def one():
        gate.wait()
        got.append(_finalize(client, sh, oid, made["version"]))
    threads = [threading.Thread(target=one) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert [r.status_code for r in got] == [200] * 3 and {r.json()["version"] for r in got} == {made["version"] + 1}
    rows = _versions(client, sh, oid)
    assert max(rows) == made["version"] + 1 and [v for v, s in rows.items() if s["is_final"]] == [made["version"] + 1]


def test_an_edit_after_the_new_order_is_ordered_again(client, cust, staff, wcat, store, gpu, settings):          # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    got = _answer(client, gpu)
    n = _finalize(client, sh, oid, made["version"]).json()["version"]
    _edit(client, sh, oid, n, got["document"]["pages"][0]["words"][0]["id"])
    v = n + 1
    assert _state(client, sh, oid, v)["state"] == "PENDING"                   # its engine record comes from an ordered version
    _answer(client, gpu)
    assert _finalize(client, sh, oid, v).json()["version"] == v + 1


# ---------------------------------------------------------------------------------------------------------- waiting
def test_waiting_while_the_machine_works_then_not_any_longer(client, cust, staff, wcat, store, gpu, settings):   # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    v = made["version"]
    got = _claim(client, gpu)                                                                     # alive, and on it
    r = _finalize(client, sh, oid, v)
    assert r.status_code == 409 and _err(r) == "STROKE_ORDER_PENDING", r.text
    d = r.json()["error"]["details"]
    assert 0 < d["retry_after_seconds"] <= 5 and 0 < d["seconds_left"] <= 60 and r.headers["Retry-After"] == str(d["retry_after_seconds"])
    assert not _versions(client, sh, oid)[v]["is_final"] and _state(client, sh, oid, v)["state"] == "RUNNING"
    _set(got["id"], queued_at=wo._now() - timedelta(seconds=61))
    assert _finalize(client, sh, oid, v).json()["version"] == v
    _final_as_it_was(client, sh, oid, v, "WAIT_EXCEEDED")
    late = client.post(f"{SW}/jobs/{got['id']}/result", headers=H, json={**gpu, **_lease(got), "result": _reversed_words(got)})
    assert late.status_code == 409 and _finalize(client, sh, oid, v).json()["version"] == v      # final stays final


def test_no_machine_never_holds_up_a_finalize(client, cust, staff, wcat, store, gpu, settings):                  # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)                                            # never connected
    assert _finalize(client, sh, oid, made["version"]).status_code == 200
    _final_as_it_was(client, sh, oid, made["version"], "NO_WORKER")
    oid, made = _ot1(client, cust, staff, wcat, store)                                            # connected, then switched off
    _claim(client, gpu)
    with get_engine().begin() as c:
        c.execute(text("update stroke_workers set last_seen_at = now() - interval '2 minutes' where name = :n"), {"n": gpu["worker"]})
    assert _finalize(client, sh, oid, made["version"]).status_code == 200
    _final_as_it_was(client, sh, oid, made["version"], "NO_WORKER")


def test_the_staff_may_skip_the_step(client, cust, staff, wcat, store, gpu, settings):                           # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    _claim(client, gpu)
    assert _finalize(client, sh, oid, made["version"], skip_stroke_order=True).status_code == 200
    _final_as_it_was(client, sh, oid, made["version"], "SKIPPED")
    oid, made = _ot1(client, cust, staff, wcat, store)                                            # also with an answer there
    _answer(client, gpu)
    assert _finalize(client, sh, oid, made["version"], skip_stroke_order="true").json()["version"] == made["version"]
    _final_as_it_was(client, sh, oid, made["version"], "SKIPPED")


def test_a_version_without_a_job_is_queued_when_finalized(client, cust, staff, wcat, store, gpu, settings):      # noqa: F811
    """An older version (its job was cancelled by the newer one): asked for again, and the job survives the 409."""
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    v = made["version"]
    word = _document(store, oid, v)["pages"][0]["words"][0]["id"]
    _edit(client, sh, oid, v, word)
    assert _state(client, sh, oid, v)["reason"] == "NEWER_VERSION"
    client.post(f"{SW}/heartbeat", headers=H, json=gpu)
    assert _finalize(client, sh, oid, v).status_code == 409
    assert [j["status"] for j in _jobs(oid)] == ["PENDING", "PENDING"]
    with get_engine().begin() as c:                                                               # only the older one is of interest
        c.execute(text("update writing_orders set status = 'CANCELLED' where id = :i"), {"i": _jobs(oid)[1]["id"]})
    _answer(client, gpu)
    r = _finalize(client, sh, oid, v)
    assert r.status_code == 200 and r.json()["version"] == v + 2 and r.json()["content_hash"] != made["content_hash"]


# ---------------------------------------------------------------------------------------------------------- failures
def test_a_failed_or_spoilt_answer_leaves_the_order(client, cust, staff, wcat, store, gpu, settings, monkeypatch):  # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    got = _claim(client, gpu)
    client.post(f"{SW}/jobs/{got['id']}/fail", headers=H, json={**gpu, **_lease(got), "error": "OOM"})
    assert _finalize(client, sh, oid, made["version"]).status_code == 200
    _final_as_it_was(client, sh, oid, made["version"], "WORKER")
    # an answer that was changed in the database after it was checked
    oid, made = _ot1(client, cust, staff, wcat, store)
    got = _answer(client, gpu)
    with get_engine().begin() as c:
        c.execute(text("update writing_orders set result = jsonb_set(result, '{words,0,order,0}', '\"s99999\"') where id = :i"), {"i": got["id"]})
    assert _finalize(client, sh, oid, made["version"]).status_code == 200
    _final_as_it_was(client, sh, oid, made["version"], "REJECTED")
    assert _jobs(oid)[0]["status"] == "FAILED" and "NOT_A_PERMUTATION" in _jobs(oid)[0]["error"]
    # an error of ours in the middle of the save: nothing of the new version stays
    oid, made = _ot1(client, cust, staff, wcat, store)
    _answer(client, gpu)
    real = SketchService._persist

    def broken(self, *a, **kw):
        real(self, *a, **kw)
        raise RuntimeError("after the row was written")
    monkeypatch.setattr(SketchService, "_persist", broken)
    assert _finalize(client, sh, oid, made["version"]).status_code == 200
    _final_as_it_was(client, sh, oid, made["version"], "APPLY_FAILED")


# ---------------------------------------------------------------------------------------------------------- settings
def test_off_is_the_old_finalize_and_shadow_changes_nothing(client, cust, staff, wcat, store, gpu, settings):    # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    _answer(client, gpu)
    settings["stroke_order_engine"] = "off"
    assert _state(client, sh, oid, made["version"])["state"] == "OFF"
    assert _finalize(client, sh, oid, made["version"]).json()["version"] == made["version"] and _reason(oid) is None
    settings["stroke_order_engine"] = "shadow"
    oid, made = _ot1(client, cust, staff, wcat, store)
    _claim(client, gpu)                                                                            # shadow never waits either
    assert _finalize(client, sh, oid, made["version"]).status_code == 200
    _final_as_it_was(client, sh, oid, made["version"], "SHADOW")
    assert _versions(client, sh, oid)[made["version"]]["content_hash"] == made["content_hash"]


def test_without_a_key_or_for_another_type_finalize_is_untouched(client, cust, staff, wcat, store, gpu, settings, monkeypatch):  # noqa: F811
    sh, _ = staff
    client.post(f"{SW}/heartbeat", headers=H, json=gpu)
    ot3 = shop._accepted(client, cust, sh, wcat)
    v = client.post(f"{W}/orders/{ot3}/sketches/generate", headers=sh, json={}).json()["version"]
    assert _state(client, sh, ot3, v)["reason"] == "ORDER_TYPE"
    assert _finalize(client, sh, ot3, v).json()["version"] == v and _reason(ot3) is None
    oid, made = _ot1(client, cust, staff, wcat, store)
    monkeypatch.setattr(get_settings(), "stroke_worker_key", None)
    assert _state(client, sh, oid, made["version"])["state"] == "OFF"
    assert _finalize(client, sh, oid, made["version"]).json()["version"] == made["version"] and _reason(oid) is None


# ---------------------------------------------------------------------------------------------------------- Staff calls
def test_the_staff_ask_again_before_finalizing(client, cust, staff, wcat, store, gpu, settings):                 # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    v, url = made["version"], f"{W}/orders/{oid}/sketches/{made['version']}/stroke-order/retry"
    got = _claim(client, gpu)
    client.post(f"{SW}/jobs/{got['id']}/fail", headers=H, json={**gpu, **_lease(got), "error": "secret path /home/x"})
    s = _state(client, sh, oid, v)
    assert (s["state"], s["reason"]) == ("FAILED", "WORKER") and "secret" not in json.dumps(s)
    r = client.post(url, headers=sh)
    assert r.status_code == 200 and r.json()["state"] == "PENDING" and r.json()["seconds_left"] > 50, r.text
    _set(got["id"], queued_at=wo._now() - timedelta(minutes=5))
    assert _state(client, sh, oid, v)["seconds_left"] == 0 and client.post(url, headers=sh).json()["seconds_left"] > 50
    _answer(client, gpu)
    s = _state(client, sh, oid, v)
    assert s["state"] == "READY" and s["words"] == s["words_applied"] + s["words_kept"] and s["words_changed"] > 0
    assert client.post(url, headers=sh).json()["state"] == "READY"                                 # an answer is not thrown away
    n = _finalize(client, sh, oid, v).json()["version"]
    r = client.post(f"{W}/orders/{oid}/sketches/{n}/stroke-order/retry", headers=sh)
    assert r.status_code == 409 and _err(r) == "SKETCH_ALREADY_FINAL"
    settings["stroke_order_engine"] = "off"
    r = client.post(url, headers=sh)
    assert r.status_code == 409 and _err(r) == "STROKE_ORDER_NOT_APPLICABLE"
    assert client.get(f"{W}/orders/{oid}/sketches/99/stroke-order", headers=sh).status_code == 404
    assert client.get(f"{W}/orders/{oid}/sketches/{v}/stroke-order", headers=cust).status_code == 403


def test_a_faithful_order_still_finalizes_and_its_checks_come_first(client, cust, staff, wcat, store, gpu, settings):  # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store, mode="FAITHFUL")
    _answer(client, gpu)
    r = _finalize(client, sh, oid, made["version"])
    assert r.status_code == 200 and r.json()["version"] == made["version"] + 1, r.text
    oid, made = _ot1(client, cust, staff, wcat, store, mode="FAITHFUL")
    _claim(client, gpu)
    with get_engine().begin() as c:
        c.execute(text("update sketch_regions set label = 'INFERRED' where sketch_id = :s"), {"s": made["id"]})
    assert _err(_finalize(client, sh, oid, made["version"])) == "INFERRED_NOT_ALLOWED"             # not "please wait"
