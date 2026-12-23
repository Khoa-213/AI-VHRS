"""Stroke order queue (InkSight, migration 0047): the check of an answer, the jobs made on save, the GPU machine's calls.

The model is never run and nothing is downloaded: the "machine" here is the test, calling the same HTTP routes. Jobs carry a
model revision of this test only, so a real GPU machine on the same database never sees them, nor they its jobs.
"""
import copy
import threading
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import _factory, get_engine
from app.models.order import Order
from app.models.sketch import Sketch
from app.models.writing_order import WritingOrder
from app.services import sketch_geometry as geo, writing_order as wo
from tests.conftest import PREFIX
from tests.test_api_workshop import W, _accepted, _err, cust, policy, staff, store, wcat  # noqa: F401
from tests.test_u4_regions import _detail, _ot1

KEY, REVISION = "test-worker-key-0123456789", f"{PREFIX}rev"[:64]
API = "/api/v1"
SW = f"{API}/stroke-worker"
H = {"Authorization": f"Bearer {KEY}"}


# ---------------------------------------------------------------------------------------------------------- the check
def _doc():
    def s(i, word, kind="base", x=10.0):
        return {"id": f"s{i}", "kind": kind, "word": word, "provenance": "RECOVERED",
                "points": [[x + i, 20.0], [x + i + 0.5, 21.25], [x + i + 1, 24.0]]}
    strokes = [s(1, "w1"), s(2, "w1"), s(3, "w1", "canvas"), s(4, "w1", "mark"), s(5, "w2"), s(6, "w2"), s(7, None, "canvas")]
    words = [{"id": "w1", "stroke_ids": ["s1", "s2", "s3", "s4"], "bbox": [1, 2, 3, 4], "text": "bí mật", "label": "ORIGINAL"},
             {"id": "w2", "stroke_ids": ["s5", "s6"], "bbox": [1, 2, 3, 4], "text": None, "label": "ORIGINAL"}]
    return {"format": "vhrs-sketch/2", "engine": {"name": "x"}, "next_id": 8, "pages": [
        {"no": 1, "paper_size": "A4", "width_mm": 210, "height_mm": 297, "strokes": strokes, "words": words,
         "lines": [{"id": "l1", "word_ids": ["w1", "w2"]}], "paragraphs": []}]}


def _answer(*words, fmt=wo.RESULT_FORMAT):
    return {"format": fmt, "words": [{"page": 1, "word": w, "status": "APPLIED", "reason": None, "order": o, "reversed": r}
                                     for w, o, r in words]}


def test_an_answer_moves_strokes_only_between_the_places_of_the_word():
    doc = _doc()
    frozen = copy.deepcopy(doc)
    new = wo.apply_result(doc, _answer(("w1", ["s4", "s1", "s2"], ["s2"]), ("w2", ["s6", "s5"], [])))
    page = new["pages"][0]
    assert [s["id"] for s in page["strokes"]] == ["s4", "s1", "s3", "s2", "s6", "s5", "s7"]      # canvas s3, s7 did not move
    assert page["words"][0]["stroke_ids"] == ["s4", "s1", "s3", "s2"]
    old = {s["id"]: s for s in doc["pages"][0]["strokes"]}
    assert all(s["points"] == (old[s["id"]]["points"][::-1] if s["id"] == "s2" else old[s["id"]]["points"])
               for s in page["strokes"])
    assert doc == frozen and geo.geometry_hash(new) != geo.geometry_hash(doc)
    kept = {"format": wo.RESULT_FORMAT, "words": [{"page": 1, "word": "w1", "status": "KEPT", "reason": "TOO_FAR"}]}
    assert wo.apply_result(doc, kept) == doc


@pytest.mark.parametrize("answer, code", [
    (_answer(("w1", ["s1", "s2"], [])), "NOT_A_PERMUTATION"),                       # a stroke is missing
    (_answer(("w1", ["s1", "s2", "s4", "s5"], [])), "NOT_A_PERMUTATION"),           # one too many, from another word
    (_answer(("w1", ["s1", "s2", "s5"], [])), "NOT_A_PERMUTATION"),                 # swapped with another word's
    (_answer(("w1", ["s1", "s1", "s2"], [])), "NOT_A_PERMUTATION"),
    (_answer(("w1", ["s1", "s2", "s3"], [])), "NOT_A_PERMUTATION"),                 # a canvas stroke may not move
    (_answer(("w1", ["s1", "s2", "s4"], ["s3"])), "REVERSED_UNKNOWN"),              # ... nor turn
    (_answer(("w1", ["s1", "s2", "s4"], ["s1", "s1"])), "REVERSED_UNKNOWN"),
    (_answer(("w9", ["s1"], [])), "WORD_UNKNOWN"),
    (_answer(("w2", ["s5", "s6"], []), ("w2", ["s6", "s5"], [])), "WORD_TWICE"),
    (_answer(fmt="something/9"), "FORMAT_UNKNOWN"),
])
def test_a_wrong_answer_is_refused_whole(answer, code):
    with pytest.raises(wo.Rejected) as e:
        wo.apply_result(_doc(), answer)
    assert e.value.code == code


def _swap(p, i, j):
    p["strokes"][i], p["strokes"][j] = p["strokes"][j], p["strokes"][i]


@pytest.mark.parametrize("change, code", [
    (lambda d: d["pages"].append(copy.deepcopy(d["pages"][0])), "PAGES_DIFFER"),
    (lambda d: d["pages"][0].update(paper_size="A5"), "PAPER_DIFFERS"),
    (lambda d: d["pages"][0]["strokes"].pop(), "STROKES_DIFFER"),
    (lambda d: d["pages"][0]["strokes"].append(copy.deepcopy(d["pages"][0]["strokes"][0])), "STROKE_TWICE"),
    (lambda d: d["pages"][0]["strokes"][0]["points"][1].__setitem__(0, 11.51), "POINTS_CHANGED"),      # one point, 0.01 mm
    (lambda d: d["pages"][0]["strokes"][0]["points"].pop(1), "POINTS_CHANGED"),
    (lambda d: d["pages"][0]["strokes"][0].update(kind="mark"), "STROKE_CHANGED"),
    (lambda d: d["pages"][0]["strokes"][0].update(word="w2"), "STROKE_CHANGED"),
    (lambda d: _swap(d["pages"][0], 0, 4), "WORD_ORDER_CHANGED"),
    (lambda d: _swap(d["pages"][0], 0, 2), "FIXED_STROKE_MOVED"),
    (lambda d: d["pages"][0]["strokes"][6]["points"].reverse(), "FIXED_STROKE_MOVED"),
    (lambda d: d["pages"][0]["words"].reverse(), "WORDS_CHANGED"),
    (lambda d: d["pages"][0]["words"][0].update(text="khác"), "WORDS_CHANGED"),
    (lambda d: d["pages"][0]["lines"].clear(), "WORDS_CHANGED"),
    (lambda d: (d["pages"][0]["words"][0]["stroke_ids"].append("s5"), d["pages"][0]["words"][1]["stroke_ids"].remove("s5")),
     "STROKE_IN_ANOTHER_WORD"),
    (lambda d: _swap(d["pages"][0], 0, 1), "WORDS_CHANGED"),                       # stroke_ids no longer in writing order
])
def test_the_comparison_finds_every_difference_on_its_own(change, code):
    before, after = _doc(), _doc()
    wo.check_same_strokes(before, after)
    change(after)
    with pytest.raises(wo.Rejected) as e:
        wo.check_same_strokes(before, after)
    assert e.value.code == code


def test_the_machine_gets_strokes_and_ids_only():
    sent = wo.for_worker(_doc())
    assert "bí mật" not in str(sent) and set(sent) == {"format", "pages"} and set(sent["pages"][0]) == {"no", "strokes", "words"}
    assert set(sent["pages"][0]["words"][0]) == {"id", "stroke_ids"}
    assert set(sent["pages"][0]["strokes"][0]) == {"id", "kind", "points", "word"}


def test_the_backend_and_the_worker_pin_the_same_model():
    from pathlib import Path
    weights = Path(__file__).resolve().parents[2] / "stroke_worker" / "vhrs_strokes" / "weights.py"
    source = weights.read_text(encoding="utf8")
    assert f'"{wo.MODEL_NAME}"' in source and f'"{wo.MODEL_REVISION}"' in source


# ---------------------------------------------------------------------------------------------------------- the queue
@pytest.fixture
def gpu(monkeypatch):
    monkeypatch.setattr(get_settings(), "stroke_worker_key", KEY)
    monkeypatch.setattr(wo, "MODEL_REVISION", REVISION)
    with get_engine().begin() as c:                       # what an earlier test of this file left waiting
        c.execute(text("delete from writing_orders where model_revision = :r"), {"r": REVISION})
        c.execute(text("delete from stroke_workers where model_revision = :r"), {"r": REVISION})
    return {"worker": f"{PREFIX}gpu"[:80], "model": wo.MODEL_NAME, "model_revision": REVISION, "device": "test"}


@pytest.fixture
def settings(monkeypatch):
    """Settings for this process only: the row of the shared database is not touched."""
    given = {}
    real = wo._setting
    monkeypatch.setattr(wo, "_setting", lambda s, k: given[k] if k in given else real(s, k))
    given.update(wo.SETTINGS_DEFAULTS)
    return given


def _jobs(oid):
    with get_engine().connect() as c:
        return c.execute(text("""select s.version, w.* from writing_orders w join sketches s on s.id = w.sketch_id
                                 where s.order_id = :o order by s.version"""), {"o": oid}).mappings().all()


def _set(job_id, **cols):
    with get_engine().begin() as c:
        c.execute(text(f"update writing_orders set {', '.join(f'{k} = :{k}' for k in cols)} where id = :i"), {"i": job_id, **cols})


def _claim(client, gpu):
    r = client.post(f"{SW}/claim", headers=H, json=gpu)
    assert r.status_code == 200, r.text
    return r.json()["job"]


def _lease(job):
    return {"lease_token": job["lease_token"], "source_sha256": job["source_sha256"]}


def _reversed_words(job):
    """Every word written backwards: last stroke first, each the other way."""
    words = []
    for p in job["document"]["pages"]:
        for w in p["words"]:
            ids = [s["id"] for s in p["strokes"] if s["word"] == w["id"] and s["kind"] in wo.MOVABLE]
            words.append({"page": p["no"], "word": w["id"], "status": "APPLIED", "order": ids[::-1], "reversed": ids})
    return {"format": wo.RESULT_FORMAT, "words": words}


def _edit(client, sh, oid, v, word_id):
    """A new version by the Staff: one word moved a little."""
    r = client.post(f"{W}/orders/{oid}/sketches/{v}/edit", headers=sh,
                    json={"op": "translate", "word_ids": [word_id], "params": {"dx_mm": 0.5, "dy_mm": 0}, "note": "nhích chữ"})
    assert r.status_code in (200, 201), r.text


def _document(store, oid, v):                              # noqa: F811
    from app.services.sketches import SketchService
    with _factory()() as s:
        row = s.query(Sketch).filter_by(order_id=oid, version=v).one()
        return SketchService(s, None, store).document_of(row)


def test_from_the_save_to_a_checked_answer(client, cust, staff, wcat, store, gpu, settings):      # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    (job,) = _jobs(oid)
    assert (job["version"], job["status"], job["attempts"]) == (made["version"], "PENDING", 0)
    got = _claim(client, gpu)
    assert got["id"] == job["id"] and got["source_sha256"] == job["source_sha256"]
    assert got["document"]["pages"][0]["strokes"] and _claim(client, gpu) is None                 # one job, one machine
    before = _detail(client, sh, oid, made["version"])
    r = client.post(f"{SW}/jobs/{got['id']}/result", headers=H, json={**gpu, **_lease(got), "result": _reversed_words(got)})
    assert r.status_code == 200 and r.json() == {"status": "READY", "error": None}, r.text
    (job,) = _jobs(oid)
    n = sum(len(p["words"]) for p in got["document"]["pages"])
    assert job["status"] == "READY" and job["lease_token"] is None and job["finished_at"] and job["worker_name"] == gpu["worker"]
    assert job["stats"]["words"] == job["stats"]["applied"] == job["stats"]["changed"] == n and job["stats"]["kept"] == 0
    assert "points" not in str(job["result"])
    # the answer waits for the finalize step: the sketch itself is exactly as it was
    assert _detail(client, sh, oid, made["version"])["trajectory"] == before["trajectory"] and len(_jobs(oid)) == 1
    document = _document(store, oid, made["version"])
    assert geo.geometry_hash(wo.apply_result(document, job["result"])) != geo.geometry_hash(document)
    again = client.post(f"{SW}/jobs/{got['id']}/result", headers=H, json={**gpu, **_lease(got), "result": _reversed_words(got)})
    assert again.status_code == 409 and _err(again) == "STROKE_JOB_LOST"


def test_the_real_worker_code_talks_to_this_backend(client, cust, staff, wcat, store, gpu, settings, monkeypatch):  # noqa: F811
    """stroke_worker's own link, matcher and result format against these routes; only the model is replaced, by one that
    "sees" every word written backwards."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stroke_worker"))
    try:
        from vhrs_strokes import link, picture, pieces
        from vhrs_strokes.config import Config
    finally:
        sys.path.pop(0)
    oid, made = _ot1(client, cust, staff, wcat, store)
    document = _document(store, oid, made["version"])
    inks = []
    for p in document["pages"]:
        for w in p["words"]:
            mine = [s for s in p["strokes"] if s["word"] == w["id"] and s["kind"] in wo.MOVABLE]
            for piece in pieces.cut([s["points"] for s in mine], [s["kind"] == "mark" for s in mine]):
                strokes = [mine[i]["points"] for i in piece]
                _, at = picture.draw_word(strokes)
                inks.append([[tuple(xy) for xy in at.to_px(s[::-1])] for s in strokes[::-1]])
    monkeypatch.setattr(link, "REVISION", REVISION)
    machine = link.Link(Config("https://testserver", KEY, gpu["worker"]), lambda pictures: [inks.pop(0) for _ in pictures], device="test",
                        transport=client._transport)
    machine.beat()
    assert machine.once() is True and machine.once() is False and not inks
    (job,) = _jobs(oid)
    assert job["status"] == "READY" and job["error"] is None and job["stats"]["applied"] >= 1 and job["stats"]["changed"] >= 1
    after = wo.apply_result(document, job["result"])
    turned = [w for w in job["result"]["words"] if w["status"] == "APPLIED" and w["reversed"]]
    assert turned and geo.geometry_hash(after) != geo.geometry_hash(document)


def test_a_wrong_answer_closes_the_job_and_leaves_the_sketch(client, cust, staff, wcat, store, gpu, settings):  # noqa: F811
    oid, _ = _ot1(client, cust, staff, wcat, store)
    got = _claim(client, gpu)
    bad = _reversed_words(got)
    bad["words"][0]["order"] = bad["words"][0]["order"][1:]
    r = client.post(f"{SW}/jobs/{got['id']}/result", headers=H, json={**gpu, **_lease(got), "result": bad})
    assert r.status_code == 200 and r.json()["status"] == "FAILED" and "NOT_A_PERMUTATION" in r.json()["error"]
    (job,) = _jobs(oid)
    assert job["status"] == "FAILED" and job["result"] is None and job["error"].startswith("REJECTED NOT_A_PERMUTATION")
    assert _claim(client, gpu) is None                                                            # not handed out again by itself
    for junk in ({"format": wo.RESULT_FORMAT, "words": "x"}, {"format": wo.RESULT_FORMAT, "words": [{"page": 1}]}):
        assert client.post(f"{SW}/jobs/{got['id']}/result", headers=H,
                           json={**gpu, **_lease(got), "result": junk}).status_code == 422


def test_a_newer_version_cancels_the_waiting_job(client, cust, staff, wcat, store, gpu, settings):               # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    v = made["version"]
    got = _claim(client, gpu)
    _edit(client, sh, oid, v, got["document"]["pages"][0]["words"][0]["id"])
    first, second = _jobs(oid)
    assert (first["status"], first["error"], second["status"]) == ("CANCELLED", "NEWER_VERSION", "PENDING")
    beat = client.post(f"{SW}/heartbeat", headers=H, json={**gpu, "job_id": got["id"], "lease_token": got["lease_token"]})
    assert beat.json() == {"ok": True, "holds_job": False}
    late = client.post(f"{SW}/jobs/{got['id']}/result", headers=H, json={**gpu, **_lease(got), "result": _reversed_words(got)})
    assert late.status_code == 409
    assert _claim(client, gpu)["id"] == second["id"]


def test_a_machine_that_goes_away_gives_the_job_back(client, cust, staff, wcat, store, gpu, settings):           # noqa: F811
    oid, _ = _ot1(client, cust, staff, wcat, store)
    first = _claim(client, gpu)
    past = wo._now() - timedelta(seconds=1)
    beat = {**gpu, "job_id": first["id"], "lease_token": first["lease_token"]}
    _set(first["id"], lease_until=past)
    assert client.post(f"{SW}/heartbeat", headers=H, json=beat).json()["holds_job"] is True         # still its own: extended
    assert _jobs(oid)[0]["lease_until"] > wo._now() and _claim(client, gpu) is None
    _set(first["id"], started_at=wo._now() - wo.MAX_RUN)                                            # a hung model still beating
    assert client.post(f"{SW}/heartbeat", headers=H, json=beat).json()["holds_job"] is False
    for n in range(2, wo.MAX_ATTEMPTS + 1):
        _set(first["id"], lease_until=past)
        again = _claim(client, gpu)
        assert again["id"] == first["id"] and again["lease_token"] != first["lease_token"] and _jobs(oid)[0]["attempts"] == n
    assert client.post(f"{SW}/jobs/{first['id']}/fail", headers=H, json={**gpu, **_lease(first), "error": "x"}).status_code == 409
    _set(first["id"], lease_until=past)
    assert _claim(client, gpu) is None
    assert (_jobs(oid)[0]["status"], _jobs(oid)[0]["error"]) == ("FAILED", "WORKER_LOST")


def test_a_reported_failure_and_a_new_try(client, cust, staff, wcat, store, gpu, settings):                      # noqa: F811
    oid, made = _ot1(client, cust, staff, wcat, store)
    got = _claim(client, gpu)
    r = client.post(f"{SW}/jobs/{got['id']}/fail", headers=H, json={**gpu, **_lease(got), "error": "ResourceExhausted: OOM"})
    assert r.json() == {"status": "FAILED", "error": "WORKER ResourceExhausted: OOM"}
    with _factory()() as s:
        wo.queue(s, s.query(Sketch).filter_by(order_id=oid, version=made["version"]).one())
        s.commit()
    (job,) = _jobs(oid)
    assert (job["status"], job["error"], job["attempts"]) == ("PENDING", None, 0) and _claim(client, gpu)["id"] == got["id"]


def test_two_machines_never_get_the_same_job(client, cust, staff, wcat, store, gpu, settings):                   # noqa: F811
    _ot1(client, cust, staff, wcat, store)
    got, gate = [], threading.Barrier(4)

    def one(i):
        gate.wait()
        got.append(client.post(f"{SW}/claim", headers=H, json={**gpu, "worker": f"{PREFIX}gpu{i}"}).json()["job"])
    threads = [threading.Thread(target=one, args=(i,)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(got) == 4 and sum(j is not None for j in got) == 1


def test_no_job_when_off_another_type_or_no_key(client, cust, staff, wcat, store, gpu, settings, monkeypatch):   # noqa: F811
    sh, _ = staff
    settings["stroke_order_engine"] = "off"
    oid, _ = _ot1(client, cust, staff, wcat, store)
    assert _jobs(oid) == [] and _claim(client, gpu) is None
    settings["stroke_order_engine"] = "shadow"                                                      # shadow jobs do run
    r = client.post(f"{W}/orders/{oid}/sketches/generate", headers=sh, json={})
    assert r.status_code == 201 and [j["status"] for j in _jobs(oid)] == ["PENDING"]
    settings["stroke_order_engine"] = "off"                                                         # turned off while waiting
    assert _claim(client, gpu) is None and _jobs(oid)[0]["error"] == "TURNED_OFF"
    settings["stroke_order_engine"] = "inksight"
    ot3 = _accepted(client, cust, sh, wcat)
    assert client.post(f"{W}/orders/{ot3}/sketches/generate", headers=sh, json={}).status_code == 201
    assert _jobs(ot3) == []                                                                         # OT-3 is not on the list
    monkeypatch.setattr(get_settings(), "stroke_worker_key", " ")
    other, _ = _ot1(client, cust, staff, wcat, store)
    assert _jobs(other) == []
    r = client.post(f"{SW}/claim", headers=H, json=gpu)
    assert r.status_code == 503 and _err(r) == "STROKE_WORKER_NOT_CONFIGURED"


def test_a_finalized_sketch_is_not_sent_out(client, cust, staff, wcat, store, gpu, settings):                    # noqa: F811
    sh, _ = staff
    oid, made = _ot1(client, cust, staff, wcat, store)
    with get_engine().begin() as c:
        c.execute(text("update sketches set is_final = true where order_id = :o"), {"o": oid})
    assert _claim(client, gpu) is None and _jobs(oid)[0]["error"] == "NOT_NEEDED"


def test_an_error_in_the_queue_never_breaks_the_save(client, cust, staff, wcat, store, gpu, settings, monkeypatch):  # noqa: F811
    def broken(session, sketch):
        session.execute(text("select * from no_such_table"))
    monkeypatch.setattr(wo, "queue", broken)
    oid, made = _ot1(client, cust, staff, wcat, store)                    # 201 inside: the sketch, its regions and audit are saved
    assert _detail(client, staff[0], oid, made["version"])["regions"] and _jobs(oid) == []


def test_a_version_made_by_this_step_gets_no_job(client, cust, staff, wcat, store, gpu, settings):               # noqa: F811
    from app.models.account import Account
    from app.services.sketches import SketchService
    from app.services.stroke_ai import trajectory as tj
    oid, made = _ot1(client, cust, staff, wcat, store)
    with _factory()() as s:
        svc = SketchService(s, s.get(Account, staff[1]), store)
        row = s.query(Sketch).filter_by(order_id=oid, version=made["version"]).one()
        doc = svc.document_of(row)
        pages = geo.to_pages(doc)
        svc._persist(s.get(Order, oid), pages, {"name": "x"}, tj.compute_metrics(pages, 30.0), None, None, None, None, doc,
                     queue_order=False)
        assert s.query(WritingOrder).join(Sketch, Sketch.id == WritingOrder.sketch_id).filter(Sketch.order_id == oid).count() == 1
        s.rollback()


def test_the_machine_is_alive_only_while_it_is_heard(client, gpu):
    def alive():
        with _factory()() as s:
            return wo.worker_alive(s)
    assert alive() is False
    assert client.post(f"{SW}/heartbeat", headers=H, json=gpu).json() == {"ok": True, "holds_job": True} and alive()
    with get_engine().begin() as c:
        c.execute(text("update stroke_workers set last_seen_at = now() - interval '46 seconds' where name = :n"), {"n": gpu["worker"]})
    assert alive() is False
    assert _claim(client, gpu) is None and alive()
    other = client.post(f"{SW}/claim", headers=H, json={**gpu, "model_revision": "main"})
    assert other.status_code == 409 and _err(other) == "MODEL_REVISION_MISMATCH"


def test_the_key_opens_these_routes_only(client, gpu):
    for bad in ({}, {"Authorization": f"Basic {KEY}"}, {"Authorization": f"Bearer {KEY}x"}, {"Authorization": "Bearer é".encode()}):
        assert client.post(f"{SW}/claim", headers=bad, json=gpu).status_code == 401
    for path in ("/me", "/workshop/orders", "/manager/pricing-config"):
        assert client.get(API + path, headers=H).status_code == 401
    r = client.post(f"{SW}/jobs/999999999/fail", headers=H, json={**gpu, "lease_token": "x", "source_sha256": "x", "error": "x"})
    assert r.status_code == 404 and _err(r) == "STROKE_JOB_NOT_FOUND"


def test_the_defaults_are_on_for_ot1(client):
    from app.services.admin_system import SPECS
    assert {k: SPECS[k].default for k in wo.SETTINGS_DEFAULTS} == {
        "stroke_order_engine": "inksight", "stroke_order_types": ["OT1_COPY_RESTORE"], "stroke_order_wait_seconds": 60}
