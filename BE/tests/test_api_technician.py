"""Phase 4a, the workshop floor: the Technical Staff's jobs (UC-31..39, FR-43..49, BR-17, BR-19, BR-20).

Real database, real DB triggers, the in-memory storage double. Every test gets its own 'pytest_' robot and technician,
so the workshop's real robot and people are never touched. Nothing here talks to a robot: the workstation's reports
(simulation result, progress, safety stops) are posted by the test the way the Flutter app / Robot Agent would.
"""
import uuid
import hashlib
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.api.v1.orders import optional_storage
from app.main import app
from tests.conftest import agent_h, auth
from tests.test_api_orders import API, _sql, issue_paper
from tests.test_api_payments import _paid
from tests.test_api_scheduling import _at, _prod, _sched, mgr, robot, tech  # noqa: F401
from tests.test_api_workshop import _err, _user, cust, policy, staff, store, wcat  # noqa: F401

T = f"{API}/technician"
M = f"{API}/manager"
POINTS = [{"x": 0, "y": 0, "z": 10.0}, {"x": 100, "y": 0, "z": 10.1}, {"x": 0, "y": 100, "z": 10.2}]
CHECKLIST = {"frame_mounted": True, "paper_clamped": True, "pen_installed": True, "force_zeroed": True}
CAL = {"checklist": CHECKLIST, "force_zero_offset": 0.02, "probe_points": POINTS}
# The same calibration with the measured motion block (TEST FIXTURES, not measurements of any robot): with it the server
# re-validates the trajectory itself, which a REAL writing run needs (A03, tests/test_audit_crosscheck.py).
# Its points are the corners of the test catalogue's A5 sheet (148 x 210 mm), turning the way a sheet that is read does: a REAL
# run is refused on corners that do not span the job's paper (SHEET_SIZE_MISMATCH, tests/test_paper_positions.py).
SHEET_A5 = [{"x": 0, "y": 210, "z": 10.0}, {"x": 148, "y": 210, "z": 10.1}, {"x": 0, "y": 0, "z": 10.2}]
CAL_MOTION = {**CAL, "probe_points": SHEET_A5, "frame_transform": {
    "schema": "vhrs-motion/1",
    "motion": {"a_lat_mm_s2": 2000.0, "a_tan_mm_s2": 1000.0, "travel_speed_mm_s": 100.0, "approach_speed_mm_s": 10.0,
               "pen_up_clearance_mm": 5.0, "spring_k_n_per_mm": 0.4, "max_spring_travel_mm": 6.0},
    "workspace": {"box_min_mm": [-100, -100, -50], "box_max_mm": [600, 600, 200]}}}
SUMMARY = {"f_mean": 0.61, "f_max": 0.98, "rms_err_pct": 4.5, "in_band_pct": 97.2, "samples": 5000}


# ---- helpers ----------------------------------------------------------------------------------------
def _job(client, cust, staff, mgr, wcat, robot, tech, **kw):
    """A paid order scheduled for `tech` on `robot`. Returns (order id, job id)."""
    oid, _, _ = _paid(client, cust, staff[0], wcat, **kw)
    r = _sched(client, mgr, oid, robot, tech[1], _at(1, 9))
    assert r.status_code == 201, r.text
    return oid, r.json()["id"]


EARLY = {"reason": "Test làm trước lịch"}        # the test jobs are booked for tomorrow: starting them now needs a reason


def _post(client, tech, jid, path, body=None, status=None):
    if path == "prepare" and body is None:
        body = EARLY
    r = client.post(f"{T}/jobs/{jid}/{path}", headers=tech[0], json=body)
    if status is not None:
        assert r.status_code == status, (path, r.status_code, r.text)
    return r


def _ready(client, cust, staff, mgr, wcat, robot, tech, cal=None, **kw):
    """Downloaded, preparing, calibrated and simulated (passed): one call from START. `cal`: another calibration than CAL."""
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech, **kw)
    assert client.get(f"{T}/jobs/{jid}/package", headers=tech[0]).status_code == 200
    issue_paper(client, tech[0], jid)
    _post(client, tech, jid, "prepare", status=200)
    _post(client, tech, jid, "calibration", cal or CAL, status=201)
    _post(client, tech, jid, "simulation", {"passed": True}, status=200)
    return oid, jid


def _running(client, cust, staff, mgr, wcat, robot, tech, **kw):
    oid, jid = _ready(client, cust, staff, mgr, wcat, robot, tech, **kw)
    _post(client, tech, jid, "start", status=200)
    return oid, jid


def _status(jid):
    return _sql("select status::text from production_jobs where id=:j", j=jid)


def _robot_wrote(client, tech, jid, mode="SIM", copies=1):
    """The robot's side of "written" (D06): a run of this job that ended DONE, one for each copy (A02). `finish` is refused
    with fewer than the order's quantity."""
    if copies > 1:
        return [_robot_wrote(client, tech, jid, mode) for _ in range(copies)][-1]
    if mode != "REAL":
        # L1 (2026-11-28): on a real robot only a REAL run is a written copy. These tests are about what happens AFTER the
        # writing, so their robot is one the Manager marked as simulated, where a finished simulated run counts.
        _sql("update robots set is_simulated = true where id = (select robot_id from production_jobs where id=:j) returning 1", j=jid)
    key = "run-" + uuid.uuid4().hex[:10]
    r = client.post(f"{T}/jobs/{jid}/runs", headers=agent_h(jid), json={"run_id": key, "mode": mode, "dry_run": False, "total_strokes": 10})
    assert r.status_code == 201, r.text
    r = client.patch(f"{T}/runs/{key}", headers=agent_h(run=key), json={"result": "DONE", "completed_strokes": 10, "total_strokes": 10})
    assert r.status_code == 200, r.text
    return key


def _event_types(client, h, jid, base=T):
    items = client.get(f"{base}/jobs/{jid}/events", headers=h, params={"page_size": 500}).json()["items"]
    return [e["event_type"] for e in items]


# ---- access: BR-19 -----------------------------------------------------------------------------------
def test_only_the_assigned_technician_can_see_or_touch_a_job(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech, qty=2)
    other = _user(client, "TECHNICAL_STAFF")
    calls = [("get", f"/jobs/{jid}", None), ("get", f"/jobs/{jid}/package", None), ("post", f"/jobs/{jid}/prepare", None),
             ("post", f"/jobs/{jid}/calibration", CAL), ("post", f"/jobs/{jid}/simulation", {"passed": True}),
             ("post", f"/jobs/{jid}/start", None), ("post", f"/jobs/{jid}/events", {"event_type": "PROGRESS", "progress_pct": 5}),
             ("get", f"/jobs/{jid}/events", None), ("post", f"/jobs/{jid}/finish", None),
             ("post", f"/jobs/{jid}/incidents", {"type": "ROBOT", "description": "x"})]
    for method, path, body in calls:                                  # someone else's job is simply not found
        r = client.request(method.upper(), f"{T}{path}", headers=other[0], json=body)
        assert r.status_code == 404 and _err(r) == "JOB_NOT_FOUND", path
    assert client.get(f"{T}/jobs", headers=other[0]).json()["total"] == 0
    assert client.get(f"{T}/jobs/999999999", headers=tech[0]).status_code == 404
    assert _status(jid) == "SCHEDULED" and _prod(oid) == "SCHEDULED"      # none of that changed anything

    mine = client.get(f"{T}/jobs", headers=tech[0]).json()
    assert [j["id"] for j in mine["items"]] == [jid] and mine["items"][0]["order_code"] and mine["total"] == 1
    assert client.get(f"{T}/jobs", headers=tech[0], params={"status": "SCHEDULED"}).json()["total"] == 1
    assert client.get(f"{T}/jobs", headers=tech[0], params={"status": "DONE"}).json()["total"] == 0
    assert client.get(f"{T}/jobs", headers=tech[0], params={"from": "2999-01-01T00:00:00+00:00"}).json()["total"] == 0

    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["status"] == "SCHEDULED" and d["can_start"] is False and d["calibration"] is None and d["incidents"] == []
    assert d["quantity"] == 2 and d["paper_name"] == "Giay test A5" and d["pen_name"] == "But gel test" and d["ink_name"] == "Den"
    assert d["order_type"] == "OT3_TEMPLATE" and d["simulation_passed"] is None and d["downloaded_at"] is None
    assert not {"customer_id", "customer_name", "customer_note", "delivery_address"} & set(d)   # no customer data on the floor
    # the Manager's scheduling step already packaged the job (FR-38)
    assert _sql("""select package_uri is not null and packaged_at is not null and package_hash is not null
                   from production_jobs where id=:j""", j=jid)


def test_reference_shows_sketch_materials_and_stock_without_side_effects(client, cust, staff, mgr, wcat, robot, tech, store):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    r = client.get(f"{T}/jobs/{jid}/reference", headers=tech[0])
    assert r.status_code == 200, r.text
    ref = r.json()
    qty = _sql("select quantity from orders where id=:o", o=oid)
    assert ref["job_id"] == jid and ref["quantity"] == qty and ref["pages"] >= 1 and ref["pages_assumed"] is False
    assert ref["preview_url"] and ref["preview_url_expires_in"] > 0 and ref["sketch_version"] >= 1
    assert ref["paper"]["name"] == "Giay test A5" and ref["paper"]["need"] == qty * ref["pages"]
    assert ref["paper"]["stock"] == _sql("select p.stock_qty from paper_types p join orders o on o.paper_type_id=p.id where o.id=:o", o=oid)
    # 0033 (Q1): a pen and its ink are taken only when the pen on the robot is replaced, never per job
    assert ref["pen"]["need"] == 0 and ref["pen"]["category"] == "GEL" and ref["ink"] == {
        "name": "Den", "hex": "#000000", "need": 0, "stock": ref["ink"]["stock"]}
    assert "customer_note" not in ref                                       # no customer data on the floor
    assert _event_types(client, tech[0], jid) == []                          # read only: not a download
    assert _sql("select downloaded_at is null from production_jobs where id=:j", j=jid)

    app.dependency_overrides[optional_storage] = lambda: None
    ref = client.get(f"{T}/jobs/{jid}/reference", headers=tech[0]).json()
    assert ref["preview_url"] is None and ref["pages"] == 1 and ref["pages_assumed"] is True
    app.dependency_overrides[optional_storage] = lambda: store
    assert client.get(f"{T}/jobs/{jid}/reference", headers=staff[0]).status_code == 403


# ---- UC-32: the package and its hash ----------------------------------------------------------------
def test_package_download_verifies_the_hash(client, cust, staff, mgr, wcat, robot, tech, store):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    uri = _sql("select package_uri from production_jobs where id=:j", j=jid)
    r = client.get(f"{T}/jobs/{jid}/package", headers=tech[0])
    assert r.status_code == 200, r.text
    pkg = r.json()
    assert pkg["package_hash"] == hashlib.sha256(store.objects[uri]).hexdigest() == _sql(
        "select package_hash from production_jobs where id=:j", j=jid)
    assert pkg["hash_algorithm"] == "SHA-256" and pkg["trajectory_url"].endswith(uri) and pkg["pages"] >= 1
    assert pkg["trajectory_format"] == "vhrs-trajectory/1" and pkg["trajectory_url_expires_in"] > 0
    assert pkg["preview_url"] and pkg["order_code"] and pkg["is_rewrite"] is False
    assert pkg["paper"] == {"name": "Giay test A5", "gsm": 120, "surface": "ART", "size": "A5"}
    assert pkg["pen"]["category"] == "GEL" and pkg["pen"]["f_hard_n"] == 3.0 and pkg["pen"]["v_max_mm_s"] == 30.0   # BR-20
    assert (pkg["pen"]["f_min_n"], pkg["pen"]["f_target_n"], pkg["pen"]["f_max_n"]) == (0.3, 0.6, 1.0)
    assert pkg["ink_name"] == "Den" and pkg["ink_hex"] == "#000000"
    assert _sql("select downloaded_at is not null from production_jobs where id=:j", j=jid)
    assert _event_types(client, tech[0], jid) == ["DOWNLOADED"]

    good = store.objects[uri]
    store.objects[uri] = good + b" "                                        # the stored file no longer matches the hash
    r = client.get(f"{T}/jobs/{jid}/package", headers=tech[0])
    assert r.status_code == 409 and _err(r) == "JOB_HASH_MISMATCH"          # MSG14
    assert _event_types(client, tech[0], jid) == ["DOWNLOADED", "HASH_MISMATCH"]      # kept although the request failed
    assert _sql("select count(*) from audit_logs where action='JOB_HASH_MISMATCH' and entity_id=:j", j=jid) == 1
    store.objects.pop(uri)
    r = client.get(f"{T}/jobs/{jid}/package", headers=tech[0])
    assert r.status_code == 409 and _err(r) == "FILE_MISSING"
    store.objects[uri] = good
    assert client.get(f"{T}/jobs/{jid}/package", headers=tech[0]).status_code == 200

    app.dependency_overrides[optional_storage] = lambda: None
    r = client.get(f"{T}/jobs/{jid}/package", headers=tech[0])
    assert r.status_code == 503 and _err(r) == "STORAGE_NOT_CONFIGURED"
    app.dependency_overrides[optional_storage] = lambda: store
    # the job can no longer be changed through the order once the approved sketch differs from the package hash
    _sql("update production_jobs set package_hash=:h where id=:j returning 1", h="0" * 64, j=jid)
    r = client.get(f"{T}/jobs/{jid}/package", headers=tech[0])
    assert r.status_code == 409 and _err(r) == "JOB_HASH_MISMATCH"


# ---- the whole floor flow ---------------------------------------------------------------------------
def test_job_lifecycle_from_download_to_written(client, cust, staff, mgr, wcat, robot, tech, store):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech, qty=3)
    paper0, pen0, ink0 = (_sql(f"select stock_qty from {t} where id=:i", i=i) for t, i in (
        ("paper_types", wcat["paper"]), ("pen_types", wcat["gel"]), ("ink_colors", wcat["gel_ink"])))

    # nothing can start before the package is downloaded and the job prepared
    assert _err(_post(client, tech, jid, "prepare", status=409)) == "JOB_NOT_DOWNLOADED"
    for path, body in (("calibration", CAL), ("simulation", {"passed": True}), ("start", None)):
        assert _err(_post(client, tech, jid, path, body, status=409)) == "JOB_STATE_CONFLICT", path
    pkg = client.get(f"{T}/jobs/{jid}/package", headers=tech[0]).json()

    # a job that still takes its paper through the issue (0033) gets the spare sheet back at Writing done; Prepare no longer
    # waits for it (owner 2026-12-21, see test_api_stock)
    st = issue_paper(client, tech[0], jid, spare=1)
    assert st["issued"] is True and st["lines"][0]["issued"] == 3 * pkg["pages"] + 1
    r = _post(client, tech, jid, "prepare", status=200)
    assert r.json()["status"] == "PREPARING" and _prod(oid) == "PREPARING"
    assert _err(_post(client, tech, jid, "prepare", status=409)) == "JOB_STATE_CONFLICT"      # not twice

    # BR-19: no run without a calibration; FR-45: none without a passed simulation
    assert _err(_post(client, tech, jid, "start", status=409)) == "CALIBRATION_REQUIRED"
    assert _err(_post(client, tech, jid, "simulation", {"passed": True}, status=409)) == "CALIBRATION_REQUIRED"
    bad = [({**CAL, "checklist": {**CHECKLIST, "paper_clamped": False}}, "CHECKLIST_INCOMPLETE"),
           ({**CAL, "probe_points": POINTS[:2]}, "INVALID_PROBE_POINTS"),
           ({**CAL, "probe_points": [{"x": 0, "y": 0, "z": 0}, {"x": 1, "y": 1, "z": 1}, {"x": 2, "y": 2, "z": 2}]}, "INVALID_PROBE_POINTS")]
    for body, code in bad:
        r = _post(client, tech, jid, "calibration", body, status=422)
        assert _err(r) == code
    for body in ({**CAL, "force_zero_offset": 5000}, {**CAL, "probe_points": "x"}, {"checklist": CHECKLIST}):
        assert _err(_post(client, tech, jid, "calibration", body, status=422)) == "VALIDATION_ERROR"
    assert _sql("select count(*) from calibrations where job_id=:j", j=jid) == 0

    cal1 = _post(client, tech, jid, "calibration", {**CAL, "height_map": {"grid": [[0, 0.1]]}}, status=201).json()
    assert cal1["is_valid"] is True and cal1["robot_id"] == robot and cal1["technician_id"] == tech[1]
    assert cal1["probe_points"] == POINTS and cal1["force_zero_offset"] == 0.02 and cal1["height_map"] == {"grid": [[0, 0.1]]}
    assert _sql("select paper_type_id from calibrations where id=:c", c=cal1["id"]) == wcat["paper"]
    assert _err(_post(client, tech, jid, "start", status=409)) == "SIMULATION_REQUIRED"
    r = _post(client, tech, jid, "simulation", {"passed": True, "errors": ["singularity"]}, status=422)
    assert _err(r) == "SIMULATION_INCONSISTENT"
    r = _post(client, tech, jid, "simulation", {"passed": False, "errors": ["Tầm với vượt 0,9 x 622 mm"],
                                                "report": {"max_reach_mm": 640}}, status=200)
    assert r.json()["simulation_passed"] is False
    assert _err(_post(client, tech, jid, "start", status=409)) == "SIMULATION_FAILED"           # blocked while errors remain

    cal2 = _post(client, tech, jid, "calibration", CAL, status=201).json()                      # re-calibrate: new plane
    assert cal2["id"] != cal1["id"]
    assert [x[0] for x in [(_sql("select is_valid from calibrations where id=:c", c=c["id"]),) for c in (cal1, cal2)]] == [False, True]
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["simulation_passed"] is None and d["can_start"] is False and d["calibration"]["id"] == cal2["id"]
    assert _err(_post(client, tech, jid, "start", status=409)) == "SIMULATION_REQUIRED"         # old simulation is void
    _post(client, tech, jid, "simulation", {"passed": True, "report": {"est_min": 12}}, status=200)
    assert client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()["can_start"] is True
    assert _sql("select simulation_report->'report'->>'est_min' from production_jobs where id=:j", j=jid) == "12"

    r = _post(client, tech, jid, "start", status=200)
    assert r.json()["status"] == "WRITING" and r.json()["started_at"] and _prod(oid) == "WRITING"
    # DB backstop: the constraint chk_job_run_requires_sim is satisfied because the simulation passed
    assert _sql("select simulation_passed from production_jobs where id=:j", j=jid) is True

    def ev(kind, expect=201, **kw):
        r = _post(client, tech, jid, "events", {"event_type": kind, **kw}, status=expect)
        return r

    for body, code in (({"event_type": "START"}, "EVENT_NOT_ALLOWED"), ({"event_type": "WRITTEN"}, "EVENT_NOT_ALLOWED"),
                       ({"event_type": "INCIDENT"}, "EVENT_NOT_ALLOWED"), ({"event_type": "PROGRESS"}, "PROGRESS_REQUIRED"),
                       ({"event_type": "PROGRESS", "progress_pct": 101}, "VALIDATION_ERROR"),
                       ({"event_type": "NOPE"}, "VALIDATION_ERROR"), ({"event_type": "FORCE_SUMMARY"}, "INVALID_FORCE_SUMMARY"),
                       ({"event_type": "FORCE_SUMMARY", "force_summary": {"in_band_pct": 150}}, "INVALID_FORCE_SUMMARY")):
        assert _err(_post(client, tech, jid, "events", body, status=422)) == code, body
    assert _err(ev("RESUME", 409)) == "JOB_STATE_CONFLICT"                                      # not paused

    ev("PROGRESS", stroke_index=3, progress_pct=10)
    ev("PROGRESS", progress_pct=5)                                                               # late message: never goes back
    assert float(_sql("select progress_pct from production_jobs where id=:j", j=jid)) == 10.0
    e = ev("PROGRESS", stroke_index=40, progress_pct=40.5).json()
    assert e["event_type"] == "PROGRESS" and e["stroke_index"] == 40 and e["actor_id"] == tech[1]

    ev("PAUSE")
    assert _status(jid) == "PAUSED" and _prod(oid) == "PAUSED"
    assert _err(ev("PROGRESS", 409, progress_pct=50)) == "JOB_STATE_CONFLICT"                    # nothing is being written
    ev("RESUME")
    assert _status(jid) == "WRITING" and _prod(oid) == "WRITING"
    ev("OVER_FORCE", payload={"f": 3.4})                                                         # arm lifted the pen (NFR-03)
    assert _status(jid) == "PAUSED" and _prod(oid) == "PAUSED"
    ev("ESTOP")                                                                                  # a second stop is logged only
    assert _status(jid) == "PAUSED"
    ev("RESUME")
    ev("SENSOR_LOST")
    assert _status(jid) == "PAUSED"
    ev("RESUME")
    assert _sql("select count(*) from audit_logs where action in ('JOB_OVER_FORCE','JOB_ESTOP') and entity_id=:j", j=jid) == 2
    ev("FORCE_SUMMARY", force_summary=SUMMARY)
    assert _sql("select force_summary->>'in_band_pct' from job_events where job_id=:j and event_type='FORCE_SUMMARY'", j=jid) == "97.2"
    assert _err(_post(client, tech, jid, "start", status=409)) == "JOB_STATE_CONFLICT"            # already writing

    assert _err(_post(client, tech, jid, "finish", status=409)) == "RUN_EVIDENCE_REQUIRED"        # D06: no robot run ended DONE yet
    _robot_wrote(client, tech, jid)
    assert _err(_post(client, tech, jid, "finish", status=409)) == "COPIES_MISSING"               # A02: 3 copies ordered, 1 written
    _robot_wrote(client, tech, jid, copies=2)
    r = _post(client, tech, jid, "finish", status=200)
    assert r.json()["status"] == "WRITTEN" and float(r.json()["progress_pct"]) == 100.0 and r.json()["finished_at"]
    assert _status(jid) == "WRITTEN" and _prod(oid) == "WRITTEN"
    assert _sql("select order_status::text from orders where id=:o", o=oid) == "CONFIRMED"
    # FR-41 + 0033: the sheets used (3 copies x sheets per copy) left the stock; the spare one came back; pens are not used
    # up per job (Q1)
    paper1, pen1, ink1 = (_sql(f"select stock_qty from {t} where id=:i", i=i) for t, i in (
        ("paper_types", wcat["paper"]), ("pen_types", wcat["gel"]), ("ink_colors", wcat["gel_ink"])))
    assert (paper0 - paper1, pen0 - pen1, ink0 - ink1) == (3 * pkg["pages"], 0, 0)
    written = _sql("select payload->'stock'->'paper'->>'used' from job_events where job_id=:j and event_type='WRITTEN'", j=jid)
    assert written == str(3 * pkg["pages"])
    assert _sql("select string_agg(kind || ':' || quantity, ',' order by id) from stock_movements where job_id=:j", j=jid) == \
        f"ISSUE:-{3 * pkg['pages'] + 1},RETURN:1"

    # after WRITTEN the job is closed to everything but a closing force summary
    assert _err(ev("PROGRESS", 409, progress_pct=99)) == "JOB_STATE_CONFLICT"
    ev("FORCE_SUMMARY", force_summary=SUMMARY)
    for path in ("finish", "start", "prepare"):
        assert _err(_post(client, tech, jid, path, status=409)) == "JOB_NOT_ACTIVE", path
    assert _err(_post(client, tech, jid, "incidents", {"type": "ROBOT", "description": "x"}, status=409)) == "JOB_NOT_ACTIVE"
    assert client.get(f"{T}/jobs/{jid}/package", headers=tech[0]).status_code == 409

    # BR-24 / FR-25: every production transition is on record with the technician as the actor
    chain = _sql("""select string_agg(from_status || '>' || to_status, ',' order by id) from status_histories
                    where order_id=:o and state_type='PRODUCTION' and actor_id=:t""", o=oid, t=tech[1])
    assert chain == ("SCHEDULED>PREPARING,PREPARING>WRITING,WRITING>PAUSED,PAUSED>WRITING,WRITING>PAUSED,PAUSED>WRITING,"
                     "WRITING>PAUSED,PAUSED>WRITING,WRITING>WRITTEN")
    types = _event_types(client, tech[0], jid)
    assert types[0] == "DOWNLOADED" and types.count("CALIBRATED") == 2 and types.count("SIMULATED") == 2
    assert types.count("START") == 1 and types.count("WRITTEN") == 1 and types.count("FORCE_SUMMARY") == 2
    # the Manager sees the same job and the same timeline, read-only
    mj = client.get(f"{M}/jobs/{jid}", headers=mgr).json()
    assert mj["status"] == "WRITTEN" and mj["progress_pct"] == 100.0 and mj["downloaded_at"] and mj["simulation_passed"] is True
    assert _event_types(client, mgr, jid, M) == types
    assert client.get(f"{M}/jobs/999999999/events", headers=mgr).status_code == 404


def test_a_paused_job_can_be_recalibrated_and_re_simulated_but_a_writing_one_cannot(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _running(client, cust, staff, mgr, wcat, robot, tech)
    assert _err(_post(client, tech, jid, "calibration", CAL, status=409)) == "JOB_STATE_CONFLICT"          # WRITING: closed
    _post(client, tech, jid, "events", {"event_type": "ESTOP"}, status=201)
    assert _status(jid) == "PAUSED"
    cal = _post(client, tech, jid, "calibration", CAL, status=201).json()                                  # new gripper / paper
    assert _sql("select simulation_passed from production_jobs where id=:j", j=jid) is True               # DB rule keeps the flag...
    assert _sql("select simulation_report->>'stale_after_recalibration' from production_jobs where id=:j", j=jid) == "true"
    assert _err(_post(client, tech, jid, "simulation", {"passed": False, "errors": ["x"]}, status=409)) == "SIMULATION_NOT_PASSED"
    _post(client, tech, jid, "simulation", {"passed": True}, status=200)                                   # ...until replaced
    assert _sql("select simulation_report->>'stale_after_recalibration' from production_jobs where id=:j", j=jid) is None
    assert _sql("select is_valid from calibrations where id=:c", c=cal["id"]) is True
    assert _status(jid) == "PAUSED" and _prod(oid) == "PAUSED"


# ---- stock, concurrency -----------------------------------------------------------------------------
def test_finish_is_idempotent_under_concurrency_and_never_blocked_by_stale_stock(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _running(client, cust, staff, mgr, wcat, robot, tech, qty=3)
    pages = _sql("select (payload->>'pages')::int from job_events where job_id=:j and event_type='DOWNLOADED'", j=jid)
    need = 3 * pages
    assert need >= 1
    # 3 sheets spoiled at the robot: 3 more than were taken; the shelf holds only 2 of them now
    _sql("update paper_types set stock_qty=2 where id=:i returning 1", i=wcat["paper"])
    pen0 = _sql("select stock_qty from pen_types where id=:i", i=wcat["gel"])
    _robot_wrote(client, tech, jid, copies=3)

    def finish(_):
        with TestClient(app) as c:
            return c.post(f"{T}/jobs/{jid}/finish", headers=tech[0], json={"waste": 3}).status_code

    with ThreadPoolExecutor(2) as ex:
        codes = sorted(ex.map(finish, range(2)))
    assert codes == [200, 409], codes                                                            # exactly one wins
    assert _status(jid) == "WRITTEN" and _prod(oid) == "WRITTEN"
    assert _sql("select stock_qty from paper_types where id=:i", i=wcat["paper"]) == 0           # floor at 0, no violation
    assert pen0 == _sql("select stock_qty from pen_types where id=:i", i=wcat["gel"])             # pens: not per job (Q1)
    assert _sql("select count(*) from stock_movements where job_id=:j and kind='ISSUE' and reason like 'Dùng thêm%'",
                j=jid) == 1                                                                   # once, not twice
    assert _sql("select count(*) from job_events where job_id=:j and event_type='WRITTEN'", j=jid) == 1
    assert int(_sql("select payload->'stock'->'paper'->>'shortfall' from job_events where job_id=:j and event_type='WRITTEN'",
                    j=jid)) == 1                                                                 # the gap is reported, not hidden


# ---- UC-37: incidents -------------------------------------------------------------------------------
def test_incident_stops_the_job_and_returns_the_order_to_the_manager(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _running(client, cust, staff, mgr, wcat, robot, tech)
    for body in ({"type": "ROBOT"}, {"type": "ROBOT", "description": "   "}, {"type": "BOOM", "description": "x"},
                 {"type": "ROBOT", "description": "x", "robot_status_after": "AVAILABLE"}):
        assert _post(client, tech, jid, "incidents", body).status_code == 422, body
    assert _status(jid) == "WRITING"

    r = _post(client, tech, jid, "incidents", {"type": "ROBOT", "description": "Servo khớp 3 báo lỗi",
                                               "robot_status_after": "MAINTENANCE"}, status=201)
    inc = r.json()
    assert inc["job_id"] == jid and inc["robot_id"] == robot and inc["reported_by"] == tech[1]
    assert inc["type"] == "ROBOT" and inc["robot_status_after"] == "MAINTENANCE" and inc["resolved_at"] is None
    assert _status(jid) == "FAILED" and _prod(oid) == "FAILED"                                    # FR-48
    assert _sql("select status::text from robots where id=:r", r=robot) == "MAINTENANCE"
    assert _sql("select order_status::text from orders where id=:o", o=oid) == "CONFIRMED"
    assert "INCIDENT" in _event_types(client, tech[0], jid)
    assert _sql("select incident_id from job_events where job_id=:j and event_type='INCIDENT'", j=jid) == inc["id"]
    assert _sql("select count(*) from audit_logs where action='INCIDENT_REPORT' and entity_id=:i", i=inc["id"]) == 1
    assert _sql("""select count(*) from status_histories where order_id=:o and to_status='FAILED' and actor_id=:t
                   and reason like 'Sự cố:%'""", o=oid, t=tech[1]) == 1
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert [i["id"] for i in d["incidents"]] == [inc["id"]] and d["status"] == "FAILED" and d["finished_at"]
    for path, body in (("incidents", {"type": "ROBOT", "description": "x"}), ("start", None), ("finish", None)):
        assert _err(_post(client, tech, jid, path, body, status=409)) == "JOB_NOT_ACTIVE"          # a failed job is closed

    # the Manager sees it, and the order is waiting in the scheduling queue again
    listed = client.get(f"{M}/incidents", headers=mgr, params={"resolved": False, "robot_id": robot}).json()
    assert [i["id"] for i in listed["items"]] == [inc["id"]] and listed["total"] == 1
    assert client.get(f"{M}/incidents", headers=mgr, params={"resolved": True, "robot_id": robot}).json()["total"] == 0
    mine, page = [], 1
    while not mine:                                          # the shared DB may hold more than one page of waiting orders
        d = client.get(f"{M}/schedule/queue", headers=mgr, params={"page": page, "page_size": 100}).json()
        mine = [q for q in d["items"] if q["order_id"] == oid]
        if not d["items"] or page * 100 >= d["total"]:
            break
        page += 1
    assert len(mine) == 1 and mine[0]["production_status"] == "FAILED"
    assert _sched(client, mgr, oid, robot, tech[1], _at(2, 9)).status_code == 409                 # robot is in maintenance
    assert _event_types(client, mgr, jid, M)[-1] == "INCIDENT"

    resolved = client.post(f"{M}/incidents/{inc['id']}/resolve", headers=mgr, json={"note": "Đã thay servo"})
    assert resolved.status_code == 200 and resolved.json()["resolved_at"] and resolved.json()["resolution_note"] == "Đã thay servo"
    again = client.post(f"{M}/incidents/{inc['id']}/resolve", headers=mgr, json={"note": "x"})
    assert again.status_code == 409 and _err(again) == "INCIDENT_ALREADY_RESOLVED"
    assert client.post(f"{M}/incidents/999999999/resolve", headers=mgr, json={"note": "x"}).status_code == 404
    assert client.post(f"{M}/incidents/{inc['id']}/resolve", headers=mgr, json={}).status_code == 422
    assert client.get(f"{M}/incidents", headers=mgr, params={"resolved": False, "robot_id": robot}).json()["total"] == 0

    # robot repaired: the order is planned again on a new job, the old one stays as history
    _sql("update robots set status='AVAILABLE' where id=:r returning 1", r=robot)
    r = _sched(client, mgr, oid, robot, tech[1], _at(2, 9))
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["id"] != jid and new["status"] == "SCHEDULED" and new["is_rewrite"] is False and _prod(oid) == "SCHEDULED"
    assert _status(jid) == "FAILED"
    assert client.get(f"{T}/jobs/{new['id']}/package", headers=tech[0]).status_code == 200


def test_incident_needs_a_started_job(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    r = _post(client, tech, jid, "incidents", {"type": "MATERIAL", "description": "Hết giấy"}, status=409)
    assert _err(r) == "JOB_STATE_CONFLICT"
    assert _status(jid) == "SCHEDULED" and _prod(oid) == "SCHEDULED"
    assert _sql("select count(*) from incidents where job_id=:j", j=jid) == 0


# ---- guards from outside the job ------------------------------------------------------------------------
def test_robot_out_of_service_or_cancelled_order_stops_the_technician(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    assert client.get(f"{T}/jobs/{jid}/package", headers=tech[0]).status_code == 200
    _sql("update robots set status='MAINTENANCE' where id=:r returning 1", r=robot)                # Manager took it out meanwhile
    r = _post(client, tech, jid, "prepare", status=409)
    assert _err(r) == "ROBOT_UNAVAILABLE" and _status(jid) == "SCHEDULED" and _prod(oid) == "SCHEDULED"
    _sql("update robots set status='AVAILABLE' where id=:r returning 1", r=robot)

    _sql("update orders set order_status='CANCELLED', cancel_reason='test' where id=:o returning 1", o=oid)   # BR-17
    for method, path in (("post", "prepare"), ("get", "package")):
        r = client.request(method.upper(), f"{T}/jobs/{jid}/{path}", headers=tech[0])
        assert r.status_code == 409 and _err(r) == "ORDER_NOT_ACTIVE", path
    assert _status(jid) == "SCHEDULED"


def test_technician_endpoints_need_login_and_the_technician_role(client, cust):
    for role in (None, "CUSTOMER", "STAFF", "MANAGER", "ADMIN"):
        h = auth(client, role) if role else {}
        for method, path in (("get", "/technician/jobs"), ("get", "/technician/jobs/1"), ("post", "/technician/jobs/1/start")):
            r = client.request(method.upper(), f"{API}{path}", headers=h)
            assert r.status_code == (403 if role else 401), (role, path)
        for method, path in (("get", "/manager/incidents"), ("post", "/manager/incidents/1/resolve"),
                             ("get", "/manager/jobs/1/events")):
            r = client.request(method.upper(), f"{API}{path}", headers=auth(client, "TECHNICAL_STAFF"), json={})
            assert r.status_code == 403, path                                                     # the Manager's reads stay Manager-only


# ---- what the customer sent, beside the approved sketch ---------------------------------------------
def test_the_technician_sees_the_sketch_and_photos_the_customer_sent(client, cust, staff, mgr, wcat, robot, tech, store,
                                                                     monkeypatch):
    import cv2
    import numpy as np

    from tests import test_api_workshop as tw
    from tests.test_api_orders import _png

    plain = tw._ot3

    def with_customer_sketch(client, cust, cat, **kw):                    # the customer drew a sketch before sending
        oid = plain(client, cust, cat, **{**kw, "submit": False})
        assert client.post(f"{API}/orders/{oid}/sketch/generate", headers=cust).status_code == 201
        assert client.post(f"{API}/orders/{oid}/submit", headers=cust, json={"terms_accepted": True}).status_code == 200
        return oid

    monkeypatch.setattr(tw, "_ot3", with_customer_sketch)
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    monkeypatch.setattr(tw, "_ot3", plain)
    # A photo of the order (OT-3 takes none, so the test puts one in place): turned 90 degrees, left half kept.
    store.put(f"pytest/{oid}/orig.png", _png())
    pid = _sql("""insert into order_inputs (order_id, kind, sort_order, file_url, mime_type, file_size_bytes, rotation_deg,
                  crop_box, is_quality_warning) values (:o, 'ORIGINAL_IMAGE', 5, :p, 'image/png', 1, 90,
                  '{"x": 0, "y": 0, "w": 0.5, "h": 1}', false) returning id""", o=oid, p=f"pytest/{oid}/orig.png")
    pdf = _sql("""insert into order_inputs (order_id, kind, sort_order, file_url, mime_type, file_size_bytes,
                  is_quality_warning) values (:o, 'ORIGINAL_IMAGE', 6, :p, 'application/pdf', 1, false) returning id""",
               o=oid, p=f"pytest/{oid}/orig.pdf")

    r = client.get(f"{T}/jobs/{jid}/customer-original", headers=tech[0])
    assert r.status_code == 200, r.text
    out = r.json()
    rev = _sql("select current_sketch_revision_id from orders where id=:o", o=oid)
    assert out["job_id"] == jid and out["sketch"]["revision_id"] == rev and out["sketch"]["pages"] == 1
    assert out["sketch"]["preview_url"] == f"/api/v1/technician/jobs/{jid}/customer-original/sketch"
    assert [p["input_id"] for p in out["photos"]] == [pid, pdf]
    assert out["photos"][0]["url"] == f"/api/v1/technician/jobs/{jid}/customer-original/photos/{pid}"
    assert out["photos"][0]["file_url"] is None and not out["photos"][0]["is_pdf"]
    assert out["photos"][1]["is_pdf"] and out["photos"][1]["url"] is None and out["photos"][1]["file_url"]

    # the same picture the customer and the workshop see
    mine = client.get(f"{API}/orders/{oid}/sketch/preview", headers=cust)
    img = client.get(f"{T}/jobs/{jid}/customer-original/sketch?page=1", headers=tech[0])
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and img.content == mine.content
    r = client.get(f"{T}/jobs/{jid}/customer-original/sketch?page=2", headers=tech[0])
    assert r.status_code == 404 and _err(r) == "PAGE_NOT_FOUND"
    # the photo as the customer set it: 1200x900 turned is 900x1200, half its width is 450x1200
    ph = client.get(f"{T}/jobs/{jid}/customer-original/photos/{pid}", headers=tech[0])
    assert ph.status_code == 200 and ph.headers["content-type"] == "image/jpeg"
    shown = cv2.imdecode(np.frombuffer(ph.content, np.uint8), cv2.IMREAD_COLOR)
    assert shown.shape[:2] == (1200, 450)
    for bad in (pdf, 999_999_999):
        r = client.get(f"{T}/jobs/{jid}/customer-original/photos/{bad}", headers=tech[0])
        assert r.status_code == 404 and _err(r) == "INPUT_NOT_FOUND"
    # read only: no event, not a download
    assert _event_types(client, tech[0], jid) == []
    # only the technician of the job
    other = auth(client, "TECHNICAL_STAFF")
    for path in ("customer-original", "customer-original/sketch", f"customer-original/photos/{pid}"):
        r = client.get(f"{T}/jobs/{jid}/{path}", headers=other)
        assert r.status_code == 404 and _err(r) == "JOB_NOT_FOUND", path
        assert client.get(f"{T}/jobs/{jid}/{path}", headers=staff[0]).status_code == 403


def test_an_order_sent_without_a_sketch_shows_only_its_photos(client, cust, staff, mgr, wcat, robot, tech, store):
    _, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    out = client.get(f"{T}/jobs/{jid}/customer-original", headers=tech[0]).json()
    assert out["sketch"] is None and out["photos"] == []
    r = client.get(f"{T}/jobs/{jid}/customer-original/sketch", headers=tech[0])
    assert r.status_code == 404 and _err(r) == "SKETCH_NOT_GENERATED"
