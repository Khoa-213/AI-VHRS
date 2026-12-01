"""What the robots really did (owner 2026-11-30): one timeline of runs, pen moves and refused commands, and runs the agent sends
later from the workstation's log. Real database; the agent is played by the test, no robot is involved."""
import json
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import agent_h
from tests.test_api_orders import _sql, issue_paper
from tests.test_api_robot_ops import M, open_run, rid
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_technician import CAL_MOTION, T, _err, _job, _post
from tests.test_api_workshop import _user, cust, policy, staff, store, wcat  # noqa: F401


def _ready_to_write(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    assert client.get(f"{T}/jobs/{jid}/package", headers=tech[0]).status_code == 200
    issue_paper(client, tech[0], jid)
    _post(client, tech, jid, "prepare", status=200)
    _post(client, tech, jid, "calibration", CAL_MOTION, status=201)
    _post(client, tech, jid, "simulation", {"passed": True}, status=200)
    return oid, jid


def _command(robot_id, jid, who, kind, status, params, result=None, error=None):
    _sql("""insert into robot_commands (id, robot_id, job_id, kind, params, status, result, error_code, error_message, created_by,
                                        expires_at, delivered_at, finished_at)
            values (:i, :r, :j, :k, cast(:p as jsonb), :s, cast(:res as jsonb), :ec, :em, :w, now() + interval '1 hour',
                    now(), now() + interval '3 seconds') returning 1""",
         i=str(uuid.uuid4()), r=robot_id, j=jid, k=kind, p=json.dumps(params), s=status,
         res=json.dumps(result) if result is not None else None, ec=error, em="đã viết dở" if error else None, w=who)


def test_the_timeline_has_runs_pen_moves_and_refused_commands_with_a_real_only_summary(client, cust, staff, mgr, wcat,
                                                                                         robot, tech):
    oid, jid = _ready_to_write(client, cust, staff, mgr, wcat, robot, tech)
    r, dry = open_run(client, tech, jid, mode="REAL", dry_run=True, authorized=True)
    assert r.status_code == 201, r.text
    client.patch(f"{T}/runs/{dry}", headers=agent_h(run=dry), json={"result": "DRY_RUN_DONE", "completed_strokes": 10})
    _post(client, tech, jid, "start", status=200)
    r, real = open_run(client, tech, jid, mode="REAL", authorized=True, plan_digest="a" * 64)
    assert r.status_code == 201, r.text
    client.patch(f"{T}/runs/{real}", headers=agent_h(run=real), json={"result": "STOPPED", "completed_strokes": 4,
                                                                       "summary": {"reason": "operator STOP", "duration_s": 12.5}})
    _command(robot, jid, tech[1], "ALIGN_START", "DONE", {"mode": "REAL", "corner": "TL"},
             {"mode": "real", "moved": True, "corner": "TL", "distance_mm": 10.46})
    _command(robot, jid, tech[1], "ALIGN_START", "DONE", {"mode": "REAL"}, {"mode": "real", "moved": True, "distance_mm": 221.26})
    _command(robot, jid, tech[1], "RUN", "FAILED", {"mode": "REAL"}, {"details": {}}, error="PARTIAL_JOB_EXISTS")
    _command(robot, jid, tech[1], "RUN", "DONE", {"mode": "REAL"}, {"started": True})        # its run is the timeline entry

    out = client.get(f"{T}/robot-activity", headers=tech[0], params={"job_id": jid})
    assert out.status_code == 200, out.text
    body = out.json()
    kinds = sorted(it["kind"] for it in body["items"])
    assert kinds == ["COMMAND_REFUSED", "DRY_RUN", "PEN_TO_CORNER", "PEN_TO_START", "WRITE"]
    write = next(it for it in body["items"] if it["kind"] == "WRITE")
    assert (write["result"], write["completed_strokes"], write["total_strokes"], write["duration_s"], write["reason"]) == \
        ("STOPPED", 4, 10, 12.5, "operator STOP")
    assert write["order_code"] and write["robot_code"] and write["by"] and write["backfilled"] is False
    corner = next(it for it in body["items"] if it["kind"] == "PEN_TO_CORNER")
    assert (corner["corner"], corner["distance_mm"], corner["result"]) == ("TL", 10.5, "DONE")
    refused = next(it for it in body["items"] if it["kind"] == "COMMAND_REFUSED")
    assert refused["kind_detail"] == "RUN" and refused["reason"].startswith("PARTIAL_JOB_EXISTS")
    real_total = body["summary"]["real"]
    assert (real_total["write_runs"], real_total["strokes_written"], real_total["dry_runs"], real_total["pen_moves"],
            real_total["refused"]) == (1, 4, 1, 2, 1)
    assert body["summary"]["by_day"][0]["strokes_written"] == 4
    assert [it["at"] for it in body["items"]] == sorted((it["at"] for it in body["items"]), reverse=True)

    page = client.get(f"{M}/robot-activity", headers=mgr, params={"job_id": jid, "page_size": 2}).json()
    assert len(page["items"]) == 2 and page["total"] == 5 and page["summary"]["real"]["strokes_written"] == 4
    other = _user(client, "TECHNICAL_STAFF")[0]                                        # not their robot, not their job
    assert client.get(f"{T}/robot-activity", headers=other, params={"job_id": jid}).json()["total"] == 0
    bad = client.get(f"{T}/robot-activity", headers=tech[0], params={"since": "2026-12-02", "until": "2026-12-01"})
    assert bad.status_code == 422 and _err(bad) == "DATE_RANGE_INVALID"


def test_a_run_kept_only_on_the_workstation_is_sent_later_as_history(client, cust, staff, mgr, wcat, robot, tech):
    from app.db.session import get_engine
    from app.services.technician import written_runs
    from sqlalchemy.orm import Session
    oid, jid = _ready_to_write(client, cust, staff, mgr, wcat, robot, tech)
    started = datetime.now(timezone.utc) - timedelta(hours=3)
    key = rid()
    body = {"run_id": key, "mode": "REAL", "dry_run": False, "started_at": started.isoformat(),
            "ended_at": (started + timedelta(minutes=9)).isoformat(), "result": "DONE", "completed_strokes": 10,
            "total_strokes": 10, "summary": {"duration_s": 540.0}}
    url = f"{T}/jobs/{jid}/runs/backfill"
    r = client.post(url, headers=tech[0], json=body)
    assert r.status_code == 403 and _err(r) == "RUN_REPORT_AGENT_ONLY"                   # evidence comes from the agent only
    r = client.post(url, headers=agent_h(jid), json=body)
    assert r.status_code == 200 and r.json()["created"] is True, r.text
    run = r.json()["run"]
    assert run["summary"]["backfilled"] is True and run["started_at"].startswith(started.isoformat()[:16])
    again = client.post(url, headers=agent_h(jid), json={**body, "result": "STOPPED", "completed_strokes": 3})
    assert again.json()["created"] is False and again.json()["run"]["result"] == "DONE"     # sent twice: the first is kept

    with Session(get_engine()) as s:
        assert key not in written_runs(s, jid)                                             # history, not a written copy
    item = next(it for it in client.get(f"{T}/robot-activity", headers=tech[0], params={"job_id": jid}).json()["items"]
                if it["run_id"] == key)
    assert item["backfilled"] is True and item["duration_s"] == 540.0

    for wrong, code in (({"ended_at": (started - timedelta(minutes=1)).isoformat()}, "BACKFILL_TIME_INVALID"),
                        ({"started_at": (started - timedelta(days=120)).isoformat()}, "BACKFILL_TIME_INVALID"),
                        ({"completed_strokes": 4}, "RESULT_INVALID"),
                        ({"dry_run": True}, "RESULT_INVALID")):
        r = client.post(url, headers=agent_h(jid), json={**body, "run_id": rid(), **wrong})
        assert r.status_code == 422 and _err(r) == code, (wrong, r.text)


def test_a_pen_move_made_from_the_workstation_console_is_sent_later(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _ready_to_write(client, cust, staff, mgr, wcat, robot, tech)
    started = datetime.now(timezone.utc) - timedelta(minutes=30)
    body = {"move_id": "mv-" + uuid.uuid4().hex[:12], "mode": "REAL", "corner": "BR", "started_at": started.isoformat(),
            "ended_at": (started + timedelta(seconds=8)).isoformat(), "ok": True, "distance_mm": 10.5}
    url = f"{T}/jobs/{jid}/pen-moves/backfill"
    assert _err(client.post(url, headers=tech[0], json=body)) == "RUN_REPORT_AGENT_ONLY"
    first = client.post(url, headers=agent_h(jid), json=body)
    assert first.status_code == 200 and first.json()["created"] is True, first.text
    again = client.post(url, headers=agent_h(jid), json=body)
    assert again.json() == {"command_id": first.json()["command_id"], "created": False}
    failed = client.post(url, headers=agent_h(jid), json={**body, "move_id": "mv-" + uuid.uuid4().hex[:12], "corner": None,
                                                           "ok": False, "error_code": "START_POSE_UNSAFE",
                                                           "error_message": "Bút thấp hơn độ cao nâng"})
    assert failed.status_code == 200, failed.text
    items = client.get(f"{T}/robot-activity", headers=tech[0], params={"job_id": jid}).json()["items"]
    corner = next(it for it in items if it["kind"] == "PEN_TO_CORNER")
    assert corner["backfilled"] is True and corner["result"] == "DONE" and corner["distance_mm"] == 10.5
    start = next(it for it in items if it["kind"] == "PEN_TO_START")
    assert start["result"] == "FAILED" and start["reason"].startswith("START_POSE_UNSAFE")
    # a finished record is never handed to an agent as a command to run
    assert client.get(f"{T}/robots/{robot}/live", headers=tech[0]).status_code == 200
    from tests.test_api_orders import _sql as sql
    assert sql("select count(*) from robot_commands where id = :i and status in ('PENDING', 'DELIVERED')",
               i=first.json()["command_id"]) == 0


def test_the_writing_time_of_a_job_counts_only_its_writing_runs(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _ready_to_write(client, cust, staff, mgr, wcat, robot, tech)
    r, dry = open_run(client, tech, jid, mode="REAL", dry_run=True, authorized=True)
    client.patch(f"{T}/runs/{dry}", headers=agent_h(run=dry), json={"result": "DRY_RUN_DONE", "completed_strokes": 10,
                                                                     "summary": {"duration_s": 60.0, "pen_up_s": 55.0}})
    _post(client, tech, jid, "start", status=200)
    r, first = open_run(client, tech, jid, mode="REAL", authorized=True)                   # reported before the agent measured
    client.patch(f"{T}/runs/{first}", headers=agent_h(run=first), json={"result": "STOPPED", "completed_strokes": 4,
                                                                         "summary": {"duration_s": 40.0}})
    r, second = open_run(client, tech, jid, mode="REAL", authorized=True)
    soon = datetime.now(timezone.utc) + timedelta(minutes=2)                            # after the first run ended
    times = {"duration_s": 130.0, "writing_s": 90.5, "pen_up_s": 31.0, "wait_s": 8.5,
             "first_write_at": (soon - timedelta(seconds=120)).isoformat(), "last_write_at": soon.isoformat()}
    client.patch(f"{T}/runs/{second}", headers=agent_h(run=second), json={"result": "DONE", "completed_strokes": 10,
                                                                           "total_strokes": 10, "summary": times})
    out = client.get(f"{T}/jobs/{jid}/writing-time", headers=tech[0])
    assert out.status_code == 200, out.text
    body = out.json()
    assert [r["run_id"] for r in body["runs"]] == [first, second]                         # no rehearsal
    old, new = body["runs"]
    assert old["measured"] is False and old["writing_s"] is None and old["duration_s"] == 40.0
    assert (new["writing_s"], new["pen_up_s"], new["wait_s"], new["duration_s"]) == (90.5, 31.0, 8.5, 130.0)
    tot = body["total"]
    assert (tot["runs"], tot["measured_runs"], tot["strokes_written"], tot["writing_s"], tot["duration_s"]) == (2, 1, 14, 90.5, 170.0)
    assert tot["strokes_per_min"] == round(14 / (90.5 / 60), 1)
    assert body["last_write_at"] == soon.isoformat()
    assert client.get(f"{M}/jobs/{jid}/writing-time", headers=mgr).json()["total"]["writing_s"] == 90.5
    other = _user(client, "TECHNICAL_STAFF")[0]
    assert client.get(f"{T}/jobs/{jid}/writing-time", headers=other).status_code == 404
    item = next(it for it in client.get(f"{T}/robot-activity", headers=tech[0], params={"job_id": jid}).json()["items"]
                if it["run_id"] == second)
    assert item["writing_s"] == 90.5
