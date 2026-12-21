"""Saved paper positions (owner request 2026-11-29, migrations 0036 and 0037: one per robot and paper SIZE) and the
sheet-size check.

Every coordinate here is a TEST FIXTURE: the corners of an imaginary sheet lying flat on an imaginary table, not a
measurement of any robot. The test catalogue's paper is A5 (148 x 210 mm).
"""
import pytest

from app.services.motion.frame import sheet_mismatch
from app.services.motion.plan import MotionConfig
from app.services.motion.validate import Workspace, validate
from app.services.stroke_ai.trajectory import Page, Stroke
from tests.conftest import agent_h
from tests.test_api_orders import API, _sql, issue_paper
from tests.test_api_robot_ops import open_run
from tests.test_api_scheduling import _give, _robot, mgr, robot, tech  # noqa: F401
from tests.test_api_technician import CAL_MOTION, CHECKLIST, M, T, _err, _job, _post
from tests.test_api_workshop import _user, cust, policy, staff, store, wcat  # noqa: F401


def corners(width: float, height: float, z: float = 10.0) -> list[dict[str, float]]:
    """P0 top-left, P1 top-right, P2 bottom-left, P3 bottom-right of a sheet whose top edge lies at y = height: seen from
    above, P0 -> P1 -> P2 turn the way a sheet that is read does (not mirrored)."""
    return [{"x": 0, "y": height, "z": z}, {"x": width, "y": height, "z": z + 0.1}, {"x": 0, "y": 0, "z": z + 0.2},
            {"x": width, "y": 0, "z": z + 0.3}]


A5, A4 = corners(148, 210), corners(210, 297)
MOTION = CAL_MOTION["frame_transform"]
SAVED_BODY = {"checklist": CHECKLIST, "force_zero_offset": 0.02}


def _save(client, who, robot_id, paper_id, points=None, **kw):
    """A 0036 client: the paper type stands for its size."""
    return client.post(f"{T}/robots/{robot_id}/paper-positions", headers=who[0],
                       json={"paper_type_id": paper_id, "probe_points": A5 if points is None else points,
                             "frame_transform": MOTION, **kw})


def _save_size(client, who, robot_id, size, points, **kw):
    return client.post(f"{T}/robots/{robot_id}/paper-positions", headers=who[0],
                       json={"paper_size": size, "probe_points": points, "frame_transform": MOTION, **kw})


def _prepared(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    assert client.get(f"{T}/jobs/{jid}/package", headers=tech[0]).status_code == 200
    issue_paper(client, tech[0], jid)
    _post(client, tech, jid, "prepare", status=200)
    return oid, jid


# ---------------------------------------------------------------------------------------------- the size check itself
def test_corners_must_span_the_sheet_that_is_written():
    assert sheet_mismatch(A5, 148, 210) is None
    assert sheet_mismatch(corners(140, 203), 148, 210) is None                      # the pen set down a little inside the corners
    wrong = sheet_mismatch(A4, 148, 210)                                            # measured on A4, the job writes A5
    assert wrong == {"p0p1_mm": 210.0, "p0p2_mm": 297.0, "width_mm": 148.0, "height_mm": 210.0, "tolerance_mm": 10.0}
    assert sheet_mismatch(corners(210, 148), 148, 210) is not None                  # the sheet turned a quarter
    assert sheet_mismatch(corners(148, 190), 148, 210) is not None                  # one side is enough


def test_validation_warns_and_still_plans_when_the_corners_are_of_another_sheet():
    page = Page(paper_size="A5", strokes=[Stroke(points=[(20.0, 20.0), (60.0, 20.0)])])
    cfg = MotionConfig.from_dict({**MOTION["motion"], "f_target_n": 0.6, "v_max_mm_s": 30})
    ws = Workspace.from_dict(MOTION["workspace"])
    good, plans = validate([page], A5, cfg, ws)
    assert good.passed and plans and not [w for w in good.warnings if w.code == "SHEET_SIZE_MISMATCH"]
    rep, plans = validate([page], A4, cfg, ws)
    assert rep.passed and plans                                                     # a warning: a simulated station still plans
    assert [w.code for w in rep.warnings] == ["SHEET_SIZE_MISMATCH"] and rep.stats["sheet_mismatch"]["p0p1_mm"] == 210.0


# ---------------------------------------------------------------------------------------------- saving a position
def test_a_technician_saves_the_position_of_a_paper_on_their_robot(client, wcat, robot, tech):
    _give(robot, tech[1])
    before = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()
    assert before["positions"] == [] and before["robot_id"] == robot
    mine = next(p for p in before["papers"] if p["id"] == wcat["paper"])
    assert mine == {"id": wcat["paper"], "code": mine["code"], "name": "Giay test A5", "size": "A5", "width_mm": 148.0,
                    "height_mm": 210.0, "has_position": False, "standard_size": "A5", "orientation": "PORTRAIT", "is_active": True,
                    "writing_area": mine["writing_area"]}
    assert mine["writing_area"]["sheet_width_mm"] is None and mine["writing_area"]["margin_top_mm"] is None

    r = _save(client, tech, robot, wcat["paper"], note="  Cữ trái, kẹp trên  ")
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["is_active"] and row["paper_size"] == "A5" and row["probe_points"] == A5 and row["has_motion"] is True
    assert row["note"] == "Cữ trái, kẹp trên" and row["measured_by"] == tech[1] and row["retired_at"] is None

    after = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()
    assert [p["id"] for p in after["positions"]] == [row["id"]]
    assert next(p for p in after["papers"] if p["id"] == wcat["paper"])["has_position"] is True
    assert next(p for p in after["papers"] if p["id"] == wcat["gloss"])["has_position"] is True    # 0037: the same size, A5
    sizes = {z["size"]: z for z in after["sizes"]}
    assert list(sizes) == ["A4", "A5", "A6"]
    assert sizes["A5"]["has_position"] and not sizes["A4"]["has_position"] and not sizes["A6"]["has_position"]
    assert {"Giay test A5", "Giay test bong"} <= set(sizes["A5"]["papers"])
    assert (sizes["A4"]["width_mm"], sizes["A4"]["height_mm"]) == (210.0, 297.0)
    assert row["paper_type_id"] == wcat["paper"] and (row["width_mm"], row["height_mm"]) == (148.0, 210.0)
    assert _sql("select count(*) from audit_logs where action='PAPER_POSITION_SAVE' and entity_id=:i", i=row["id"]) == 1


def test_measuring_again_replaces_the_position_in_use_and_keeps_the_old_one(client, wcat, robot, tech):
    _give(robot, tech[1])
    first = _save(client, tech, robot, wcat["paper"]).json()["id"]
    second = _save(client, tech, robot, wcat["paper"], points=corners(148, 210, z=12.0)).json()["id"]
    assert second != first
    in_use = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()["positions"]
    assert [p["id"] for p in in_use] == [second] and in_use[0]["probe_points"][0]["z"] == 12.0
    rows = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0], params={"include_retired": True}).json()["positions"]
    assert [(p["id"], p["is_active"]) for p in rows] == [(second, True), (first, False)]
    assert rows[1]["retired_at"] is not None and rows[1]["retired_by_name"]


@pytest.mark.parametrize("points, code", [
    ([A5[0], A5[2], A5[1], A5[3]], "PROBE_ORDER_MIRRORED"),                          # P1 and P2 swapped: mirror writing
    (A4, "SHEET_SIZE_MISMATCH"),                                                    # measured on another sheet size
    ([*A5[:3], {**A5[3], "z": A5[3]["z"] + 5.0}], "PROBE_NOT_ON_PLANE"),             # the check point shows a wrong height
    ([A5[0], {**A5[0], "x": 50}, {**A5[0], "x": 100}, A5[3]], "INVALID_PROBE_POINTS"),   # three points on one line
])
def test_a_position_that_cannot_be_trusted_is_not_saved(client, wcat, robot, tech, points, code):
    _give(robot, tech[1])
    r = _save(client, tech, robot, wcat["paper"], points=points)
    assert r.status_code == 422 and _err(r) == code, r.text
    assert _sql("select count(*) from paper_positions where robot_id=:r", r=robot) == 0


def test_saving_needs_four_points_a_known_paper_and_a_readable_motion_block(client, wcat, robot, tech):
    _give(robot, tech[1])
    assert _save(client, tech, robot, wcat["paper"], points=A5[:3]).status_code == 422            # three points fit any plane
    assert _err(_save(client, tech, robot, 999999999)) == "PAPER_NOT_FOUND"
    r = _save(client, tech, robot, wcat["paper"], frame_transform={"schema": "something-else"})
    assert r.status_code == 422 and _err(r) == "INVALID_CONFIG"
    r = _save(client, tech, robot, wcat["paper"], frame_transform=None)                           # allowed, and said plainly
    assert r.status_code == 201 and r.json()["has_motion"] is False


def test_only_the_robots_technician_or_a_manager_reaches_its_positions(client, wcat, robot, tech, mgr, staff):
    _give(robot, tech[1])
    pid = _save(client, tech, robot, wcat["paper"]).json()["id"]
    other = _user(client, "TECHNICAL_STAFF")
    assert _err(client.get(f"{T}/robots/{robot}/paper-positions", headers=other[0])) == "ROBOT_NOT_FOUND"
    assert _err(_save(client, other, robot, wcat["paper"])) == "ROBOT_NOT_FOUND"
    r = client.post(f"{T}/paper-positions/{pid}/retire", headers=other[0], json={"reason": "không phải robot của tôi"})
    assert r.status_code == 404 and _err(r) == "ROBOT_NOT_FOUND"
    assert client.get(f"{M}/robots/{robot}/paper-positions", headers=staff[0]).status_code == 403   # Staff: not their desk
    seen = client.get(f"{M}/robots/{robot}/paper-positions", headers=mgr)
    assert seen.status_code == 200 and [p["id"] for p in seen.json()["positions"]] == [pid]


# ---------------------------------------------------------------------------------------------- a job takes it
def test_a_job_takes_the_saved_position_of_its_paper_as_its_calibration(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _prepared(client, cust, staff, mgr, wcat, robot, tech)
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["saved_position"] is None and d["paper_size"] == "A5" and d["paper_type_id"] == wcat["paper"]
    r = _post(client, tech, jid, "calibration/saved", SAVED_BODY)
    assert r.status_code == 409 and _err(r) == "PAPER_POSITION_MISSING"             # this paper was never measured here

    pid = _save(client, tech, robot, wcat["paper"]).json()["id"]
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["saved_position"]["id"] == pid and d["saved_position"]["probes"] == 4 and d["saved_position"]["has_motion"] is True

    r = _post(client, tech, jid, "calibration/saved", {"checklist": {**CHECKLIST, "paper_clamped": False}})
    assert r.status_code == 422 and _err(r) == "CHECKLIST_INCOMPLETE"               # the checklist is this job's own
    cal = _post(client, tech, jid, "calibration/saved", SAVED_BODY, status=201).json()
    assert cal["probe_points"] == A5 and cal["frame_transform"] == MOTION and cal["is_valid"] and cal["job_id"] == jid
    assert _sql("""select payload->>'paper_position_id' from job_events where job_id=:j and event_type='CALIBRATED'
                   order by id desc limit 1""", j=jid) == str(pid)

    # everything after the calibration is unchanged: the server validates the path itself, and a REAL run may open
    _post(client, tech, jid, "simulation", {"passed": True}, status=200)
    report = _sql("select simulation_report->'server_validation' from production_jobs where id=:j", j=jid)
    assert report["status"] == "PASS" and report["warnings"] == []
    _post(client, tech, jid, "start", status=200)
    run, _ = open_run(client, tech, jid, mode="REAL", authorized=True, plan_digest="a" * 64)
    assert run.status_code == 201 and run.json()["mode"] == "REAL", run.text


def test_a_position_a_real_run_wrote_on_is_proven_for_the_next_job(client, cust, staff, mgr, wcat, robot, tech):
    """owner 2026-12-21: the app offers to skip the dry run on a position that already wrote a copy for real."""
    oid, jid = _prepared(client, cust, staff, mgr, wcat, robot, tech)
    _save(client, tech, robot, wcat["paper"])
    _post(client, tech, jid, "calibration/saved", SAVED_BODY, status=201)
    assert client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()["position_proven"] is False      # nothing written yet
    _post(client, tech, jid, "simulation", {"passed": True}, status=200)
    _post(client, tech, jid, "start", status=200)
    run, key = open_run(client, tech, jid, mode="REAL", authorized=True, plan_digest="a" * 64)
    assert run.status_code == 201, run.text
    r = client.patch(f"{T}/runs/{key}", headers=agent_h(run=key), json={"result": "DONE", "completed_strokes": 10, "total_strokes": 10})
    assert r.status_code == 200, r.text
    _post(client, tech, jid, "finish", status=200)

    oid2, jid2 = _prepared(client, cust, staff, mgr, wcat, robot, tech)
    assert client.get(f"{T}/jobs/{jid2}", headers=tech[0]).json()["position_proven"] is False      # not calibrated yet
    _post(client, tech, jid2, "calibration/saved", SAVED_BODY, status=201)
    assert client.get(f"{T}/jobs/{jid2}", headers=tech[0]).json()["position_proven"] is True
    _post(client, tech, jid2, "calibration", CAL_MOTION, status=201)                               # measured by hand: not
    assert client.get(f"{T}/jobs/{jid2}", headers=tech[0]).json()["position_proven"] is False


def test_a_position_belongs_to_one_robot_and_one_size(client, cust, staff, mgr, wcat, robot, tech):
    """0037: measured for a size, taken by every paper of that size. The job is on 'Giay test A5'."""
    oid, jid = _prepared(client, cust, staff, mgr, wcat, robot, tech)
    elsewhere = _robot()
    _give(elsewhere, tech[1])
    try:
        assert _save(client, tech, elsewhere, wcat["paper"]).status_code == 201     # the same paper, measured on another table
        assert _save_size(client, tech, robot, "A4", A4).status_code == 201          # this table, another size
        assert client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()["saved_position"] is None
        r = _post(client, tech, jid, "calibration/saved", SAVED_BODY)
        assert _err(r) == "PAPER_POSITION_MISSING" and r.json()["error"]["details"]["paper_size"] == "A5"

        # Measured while another A5 paper was picked: the job on 'Giay test A5' takes it all the same.
        pid = _save(client, tech, robot, wcat["gloss"]).json()["id"]
        saved = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()["saved_position"]
        assert saved["id"] == pid and saved["paper_size"] == "A5" and saved["paper_type_id"] == wcat["gloss"]
        assert _post(client, tech, jid, "calibration/saved", SAVED_BODY, status=201).json()["probe_points"] == A5
    finally:
        _sql("update robots set status='MAINTENANCE' where id=:r returning 1", r=elsewhere)


def test_a_size_is_measured_without_a_paper_type_and_one_position_per_size_is_in_use(client, wcat, robot, tech):
    _give(robot, tech[1])
    r = _save_size(client, tech, robot, "A5", A5, note="cữ trái")
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["paper_size"] == "A5" and first["paper_type_id"] is None and first["paper_name"] == ""
    # A 0036 client measuring an A5 paper type replaces the A5 position, whatever paper type it names.
    second = _save(client, tech, robot, wcat["gloss"]).json()
    rows = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0], params={"include_retired": True}).json()["positions"]
    assert [(p["id"], p["is_active"]) for p in rows] == [(second["id"], True), (first["id"], False)]
    # A6 corners for A6: saved, and the A5 one stays in use.
    assert _save_size(client, tech, robot, "A6", corners(105, 148)).status_code == 201
    in_use = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()["positions"]
    assert sorted(p["paper_size"] for p in in_use) == ["A5", "A6"]
    assert _sql("""select count(*) from paper_positions where robot_id=:r and is_active""", r=robot) == 2


def test_the_size_must_be_named_known_and_agree_with_the_paper_type(client, wcat, robot, tech):
    _give(robot, tech[1])
    r = client.post(f"{T}/robots/{robot}/paper-positions", headers=tech[0], json={"probe_points": A5, "frame_transform": MOTION})
    assert r.status_code == 422 and _err(r) == "PAPER_SIZE_REQUIRED"
    assert _save_size(client, tech, robot, "A3", A5).status_code == 422                # not a size the system writes on
    r = _save(client, tech, robot, wcat["paper"], paper_size="A4", points=A4)           # an A5 paper type named as A4
    assert r.status_code == 422 and _err(r) == "PAPER_SIZE_CONFLICT"
    r = _save_size(client, tech, robot, "A4", A5)                                        # A5 corners for A4
    assert r.status_code == 422 and _err(r) == "SHEET_SIZE_MISMATCH"
    assert _sql("select count(*) from paper_positions where robot_id=:r", r=robot) == 0


def test_a_retired_position_is_no_longer_taken(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _prepared(client, cust, staff, mgr, wcat, robot, tech)
    pid = _save(client, tech, robot, wcat["paper"]).json()["id"]
    r = client.post(f"{M}/paper-positions/{pid}/retire", headers=mgr, json={"reason": "no"})
    assert r.status_code == 422 and _err(r) == "REASON_REQUIRED"
    r = client.post(f"{M}/paper-positions/{pid}/retire", headers=mgr, json={"reason": "Bàn kẹp đã bị xê dịch"})
    assert r.status_code == 200 and r.json()["is_active"] is False and r.json()["retired_at"]
    again = client.post(f"{M}/paper-positions/{pid}/retire", headers=mgr, json={"reason": "Bàn kẹp đã bị xê dịch"})
    assert again.status_code == 409 and _err(again) == "PAPER_POSITION_RETIRED"
    assert client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()["saved_position"] is None
    assert _err(_post(client, tech, jid, "calibration/saved", SAVED_BODY)) == "PAPER_POSITION_MISSING"
    assert _sql("select reason from audit_logs where action='PAPER_POSITION_RETIRE' and entity_id=:i", i=pid) == "Bàn kẹp đã bị xê dịch"
    assert client.post(f"{M}/paper-positions/999999999/retire", headers=mgr, json={"reason": "không có"}).status_code == 404


# ---------------------------------------------------------------------------------------------- a real arm and the size
def test_the_real_robot_does_not_write_on_corners_measured_for_another_sheet(client, cust, staff, mgr, wcat, robot, tech):
    """The job is on A5. Its calibration was measured on an A4 sheet: every other check passes, because the frame only takes
    its origin and directions from the corners. A simulated run is not held back; a REAL one is."""
    oid, jid = _prepared(client, cust, staff, mgr, wcat, robot, tech)
    _post(client, tech, jid, "calibration", {**CAL_MOTION, "probe_points": A4}, status=201)
    _post(client, tech, jid, "simulation", {"passed": True}, status=200)
    report = _sql("select simulation_report->'server_validation' from production_jobs where id=:j", j=jid)
    assert report["status"] == "PASS" and [w["code"] for w in report["warnings"]] == ["SHEET_SIZE_MISMATCH"]
    _post(client, tech, jid, "start", status=200)
    r, _ = open_run(client, tech, jid, mode="REAL", authorized=True, plan_digest="a" * 64)
    assert r.status_code == 409 and _err(r) == "SHEET_SIZE_MISMATCH", r.text
    assert r.json()["error"]["details"]["p0p1_mm"] == 210.0 and r.json()["error"]["details"]["width_mm"] == 148.0
    sim, _ = open_run(client, tech, jid)
    assert sim.status_code == 201
    assert _sql("select count(*) from robot_runs where job_id=:j and mode='REAL'", j=jid) == 0


# ---------------------------------------------------------------------------------------------- 0038: fitted rectangle
def _turned(width: float, height: float, deg: float, at=(40.0, 300.0), z: float = 8.0) -> list[dict[str, float]]:
    """An imaginary sheet turned by `deg` on the table, corners in the P0..P3 order (not mirrored, see corners())."""
    import math
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    def p(x, y):                                              # paper x right, paper y down -> table y decreasing
        return {"x": at[0] + c * x + s * y, "y": at[1] + s * x - c * y, "z": z}
    return [p(0, 0), p(width, 0), p(0, height), p(width, height)]


def _nudge(points, moves):
    return [{**p, "x": p["x"] + dx, "y": p["y"] + dy} for p, (dx, dy) in zip(points, moves)]


def test_hand_measured_corners_become_the_sheet_rectangle_that_fits_them_best():
    import math
    from app.services.motion.frame import fit_sheet
    exact = _turned(210, 297, 1.5)
    hand = _nudge(exact, [(1.2, -0.8), (-0.9, 1.1), (0.7, 1.4), (-1.3, -0.6)])      # each corner set down a little off
    fit = fit_sheet(hand, 210, 297)
    q = fit.points
    d = lambda a, b: math.dist([q[a]["x"], q[a]["y"], q[a]["z"]], [q[b]["x"], q[b]["y"], q[b]["z"]])
    assert [round(d(0, 1), 2), round(d(2, 3), 2), round(d(0, 2), 2), round(d(1, 3), 2)] == [210.0, 210.0, 297.0, 297.0]
    assert round(d(0, 3), 2) == round(d(1, 2), 2) == round(math.hypot(210, 297), 2)  # a rectangle: equal diagonals
    assert max(math.dist([a["x"], a["y"]], [b["x"], b["y"]]) for a, b in zip(q, exact)) < 1.0   # closer than the worst corner
    assert fit.max_mm < 2.0 and not fit.off and fit.to_dict()["ok"]
    assert fit_sheet(exact, 210, 297).max_mm < 0.01                                  # nothing to correct
    # one corner set down 10 mm off. The fit shares that error out (about a third shows on each corner), so the deviations
    # alone do not name it; the leave-one-out search does, whichever corner it is
    for corner, k in (("P0", 0), ("P1", 1), ("P2", 2), ("P3", 3)):
        moves = [(0.0, 0.0)] * 4
        moves[k] = (8.0, -6.0)
        off = fit_sheet(_nudge(exact, moves), 210, 297)
        assert off.off and not off.to_dict()["ok"] and off.suspect == corner, (corner, off)
    assert fit.suspect is None


def test_the_measure_dialog_checks_corners_without_saving(client, wcat, robot, tech):
    _give(robot, tech[1])
    hand = _nudge(_turned(148, 210, -0.8), [(1.0, 0.5), (-0.6, 0.9), (0.4, -1.1), (-0.8, -0.3)])
    r = client.post(f"{T}/robots/{robot}/paper-positions/check", headers=tech[0], json={"paper_size": "A5", "probe_points": hand})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] and body["limit_mm"] == 3.0 and [c["corner"] for c in body["corners"]] == ["P0", "P1", "P2", "P3"]
    assert body["measured_points"] == hand and len(body["probe_points"]) == 4 and body["max_deviation_mm"] < 2
    assert _sql("select count(*) from paper_positions where robot_id=:r", r=robot) == 0
    bad = _nudge(hand, [(0, 0), (0, 0), (0, 0), (7.0, 5.0)])
    r = client.post(f"{T}/robots/{robot}/paper-positions/check", headers=tech[0], json={"paper_size": "A5", "probe_points": bad})
    assert r.status_code == 200 and not r.json()["ok"] and r.json()["suspect"] == "P3"
    r = client.post(f"{T}/robots/{robot}/paper-positions/check", headers=tech[0],
                    json={"paper_size": "A5", "probe_points": [hand[0], hand[2], hand[1], hand[3]]})
    assert r.status_code == 422 and _err(r) == "PROBE_ORDER_MIRRORED"


def test_saving_stores_the_fitted_rectangle_and_the_measured_corners(client, wcat, robot, tech):
    _give(robot, tech[1])
    hand = _nudge(_turned(148, 210, 0.6), [(0.9, -0.7), (-1.0, 0.4), (0.5, 1.0), (-0.4, -0.9)])
    r = _save_size(client, tech, robot, "A5", hand)
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["measured_points"] == hand and row["probe_points"] != hand
    assert row["fit"]["ok"] and row["fit"]["max_deviation_mm"] < 2
    listed = client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()["positions"][0]
    assert listed["probe_points"] == row["probe_points"] and listed["fit"] == row["fit"]
    one_off = _nudge(hand, [(0, 0), (0, 0), (6.5, -5.0), (0, 0)])
    r = _save_size(client, tech, robot, "A5", one_off)
    assert r.status_code == 422 and _err(r) == "CORNER_OFF_RECTANGLE", r.text
    assert r.json()["error"]["details"]["suspect"] == "P2" and "nghi đo sai nhất: P2" in r.json()["error"]["message"]
    assert [p["id"] for p in client.get(f"{T}/robots/{robot}/paper-positions", headers=tech[0]).json()["positions"]] == [row["id"]]
