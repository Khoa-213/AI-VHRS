"""Robot charts (owner request 2026-11-27): Manager "Biểu đồ robot" and the technician's own charts.

Real database. The agent is simulated by the test (same HTTP routes the real agent calls); no robot is involved. Every
assertion filters on a robot created by the test, because the shared database also holds other robots' history.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.services.robot_link import hub
from tests.conftest import agent_h
from tests.test_api_orders import API
from tests.test_api_robot_link import key_for, sync
from tests.test_api_robot_ops import open_run, raise_alert
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_technician import T, _err, _post, _running
from tests.test_api_workshop import _user, cust, policy, staff, store, wcat  # noqa: F401

M = f"{API}/manager"
TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def _cmd(client, tech, ah, jid, kind, ok):
    sync(client, ah)                                                              # the agent is online before a command is sent
    r = client.post(f"{T}/robot-commands", headers=tech[0], json={"kind": kind, "job_id": jid, "params": {"mode": "SIM"}})
    assert r.status_code == 201, r.text
    sync(client, ah)
    body = {"ok": True, "result": {}} if ok else {"ok": False, "error_code": "BUSY", "message": "x"}
    assert client.post(f"{API}/agent/commands/{r.json()['id']}/result", headers=ah, json=body).status_code == 200


def _activity(client, cust, staff, mgr, wcat, robot, tech):
    """One running job on `robot`: a stopped run, a refused run, 3 strokes, 3 commands (1 failed), 2 alerts (1 resolved)."""
    hub.reset()
    oid, jid = _running(client, cust, staff, mgr, wcat, robot, tech)
    r, k = open_run(client, tech, jid)
    assert r.status_code == 201
    for i in (1, 2, 3):
        _post(client, tech, jid, "events", {"event_type": "PROGRESS", "stroke_index": i, "progress_pct": i * 10}, status=201)
    assert client.patch(f"{T}/runs/{k}", headers=agent_h(run=k), json={"result": "STOPPED", "completed_strokes": 3,
                                                                 "total_strokes": 10}).status_code == 200
    assert open_run(client, tech, jid, mode="REAL", refused_reason="Chưa hiệu chuẩn")[0].json()["result"] == "REFUSED"
    _, ah = key_for(client, mgr, robot)
    _cmd(client, tech, ah, jid, "PREFLIGHT", True)
    _cmd(client, tech, ah, jid, "PREFLIGHT", False)
    _cmd(client, tech, ah, jid, "LOAD", True)
    a1 = raise_alert(client, tech, robot, "OVER_FORCE", job_id=jid).json()
    raise_alert(client, tech, robot, "STOP_NOT_EFFECTIVE", job_id=jid)
    assert client.post(f"{T}/alerts/{a1['id']}/resolve", headers=tech[0], json={"note": "Đã kiểm tra"}).status_code == 200
    hub.reset()
    return jid


def test_manager_charts_count_what_the_agent_logged(client, cust, staff, mgr, wcat, robot, tech):
    _activity(client, cust, staff, mgr, wcat, robot, tech)
    r = client.get(f"{M}/robot-charts", headers=mgr, params={"robot_id": robot, "days": 7})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["scope"] == "ALL" and c["days"] == 7 and len(c["daily"]) == 7 and c["tz"] == "Asia/Ho_Chi_Minh"
    assert c["runs"] == {"total": 2, "done": 0, "by_result": {"STOPPED": 1, "REFUSED": 1}}
    assert c["strokes"] == {"written": 3, "completed": 3, "planned": 20}      # both real attempts count their plan (10 each)
    assert (c["commands"]["total"], c["commands"]["done"], c["commands"]["failed"]) == (3, 2, 1)
    assert c["commands"]["by_kind"][0] == {"kind": "PREFLIGHT", "done": 1, "failed": 1, "total": 2}   # most failures first
    al = c["alerts"]
    assert (al["total"], al["open"], al["resolved"]) == (2, 1, 1) and al["by_level"] == {"3": 1, "4": 1}
    assert {x["code"] for x in al["top_codes"]} == {"OVER_FORCE", "STOP_NOT_EFFECTIVE"}
    assert al["top_codes"][0]["level"] == 4                                      # same count: the more serious first
    assert al["items"][0]["code"] == "STOP_NOT_EFFECTIVE" and al["items"][0]["resolved"] is False   # newest first
    assert all(x["robot_id"] == robot and x["robot_code"] for x in al["items"])

    today = datetime.now(timezone.utc).astimezone(TZ).date().isoformat()
    assert c["today"] == today and c["daily"][-1]["date"] == today
    last = c["daily"][-1]
    assert last["runs"] == {"STOPPED": 1, "REFUSED": 1} and last["strokes"] == 3 and last["alerts"] == {"3": 1, "4": 1}
    assert all(d["runs"] == {} and d["strokes"] == 0 for d in c["daily"][:-1])
    slots = c["today_slots"]
    assert all(len(v) == 144 for v in slots.values())
    assert sum(slots["strokes"]) == 3 and sum(slots["commands_done"]) == 2 and sum(slots["commands_failed"]) == 1
    assert max(i for i, v in enumerate(slots["strokes"]) if v) <= c["now_slot"]


def test_manager_chart_rules(client, mgr, tech, robot):
    assert client.get(f"{M}/robot-charts", headers=mgr, params={"robot_id": 999999999}).status_code == 404
    assert client.get(f"{M}/robot-charts", headers=mgr, params={"days": 91}).status_code == 422
    assert client.get(f"{M}/robot-charts", headers=tech[0]).status_code == 403
    empty = client.get(f"{M}/robot-charts", headers=mgr, params={"robot_id": robot, "days": 90}).json()
    assert empty["runs"]["total"] == 0 and empty["alerts"]["items"] == [] and len(empty["daily"]) == 90
    assert sum(empty["today_slots"]["strokes"]) == 0
    whole = client.get(f"{M}/robot-charts", headers=mgr).json()                  # every robot, 30 days by default
    assert whole["robot_id"] is None and whole["days"] == 30


def test_a_technician_sees_only_their_own_work(client, cust, staff, mgr, wcat, robot, tech):
    _activity(client, cust, staff, mgr, wcat, robot, tech)
    mine = client.get(f"{T}/robot-charts", headers=tech[0]).json()
    assert mine["scope"] == "MINE" and mine["days"] == 7
    assert mine["runs"]["by_result"].get("STOPPED", 0) >= 1 and mine["strokes"]["written"] >= 3
    one = client.get(f"{T}/robot-charts", headers=tech[0], params={"robot_id": robot}).json()
    assert one["runs"]["total"] == 2 and one["commands"]["total"] == 3 and one["alerts"]["total"] == 2

    other = _user(client, "TECHNICAL_STAFF")
    r = client.get(f"{T}/robot-charts", headers=other[0], params={"robot_id": robot})
    assert r.status_code == 404 and _err(r) == "ROBOT_NOT_FOUND"                 # not their robot
    theirs = client.get(f"{T}/robot-charts", headers=other[0]).json()
    assert theirs["runs"]["total"] == 0 and theirs["commands"]["total"] == 0 and theirs["alerts"]["total"] == 0
    assert theirs["strokes"]["written"] == 0
    assert client.get(f"{T}/robot-charts", headers=tech[0], params={"days": 32}).status_code == 422
    assert client.get(f"{T}/robot-charts", headers=mgr).status_code == 403
