"""The slot is enforced (owner 2026-12-23): start window, order of the robot's jobs, missed and overrunning jobs, notices.

Real database. The watch is always limited to the test's own orders."""
from datetime import datetime, timedelta, timezone

from app.db.session import _factory
from app.services import slot_guard
from tests.test_api_orders import _sql
from tests.test_api_payments import _paid
from tests.test_api_scheduling import CAL, M, _at, _give, _iso, _prod, _robot, _sched, mgr, robot, tech  # noqa: F401
from tests.test_api_technician import T, _job, _post, _status
from tests.test_api_workshop import _err, _user, cust, policy, staff, store, wcat  # noqa: F401


def _now():
    return datetime.now(timezone.utc)


def _move(jid, start_min, length=60):
    """Put the slot `start_min` minutes from now, whatever the clock says (the booking checks are tested elsewhere)."""
    s = _now() + timedelta(minutes=start_min)
    _sql("update production_jobs set slot_start=:s, slot_end=:e where id=:j returning 1", s=s, e=s + timedelta(minutes=length), j=jid)


def _loaded(client, tech, jid):
    assert client.get(f"{T}/jobs/{jid}/package", headers=tech[0]).status_code == 200


def _prepare(client, tech, jid, reason=None):
    return client.post(f"{T}/jobs/{jid}/prepare", headers=tech[0], json={"reason": reason} if reason else None)


def _watch(*oids):
    with _factory()() as s:
        out = slot_guard.watch(s, order_ids=list(oids))
        s.commit()
    return out


def _notes(account_id, oid):
    n = _sql("select coalesce(json_agg(title order by id), '[]'::json) from notifications "
             "where account_id=:a and order_id=:o and channel='IN_APP'", a=account_id, o=oid)
    return n


def _titles(account_id, oid, start):
    return [t for t in _notes(account_id, oid) if t.startswith(start)]


def _second(client, cust, staff, mgr, wcat, robot_id, tech, start):
    oid, _, _ = _paid(client, cust, staff[0], wcat)
    r = _sched(client, mgr, oid, robot_id, tech[1], start)
    assert r.status_code == 201, r.text
    return oid, r.json()["id"]


def test_a_job_starts_in_its_window_and_early_only_with_a_reason(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    _loaded(client, tech, jid)
    d = client.get(f"{T}/jobs/{jid}", headers=tech[0]).json()
    assert d["slot_state"] == "WAITING" and d["start_exception"] is None
    assert datetime.fromisoformat(d["slot_start"]) - datetime.fromisoformat(d["opens_at"]) == timedelta(minutes=30)
    r = _prepare(client, tech, jid)
    assert r.status_code == 409 and _err(r) == "START_REASON_REQUIRED"
    assert r.json()["error"]["details"]["kinds"] == ["EARLY"] and _status(jid) == "SCHEDULED"
    assert _prepare(client, tech, jid, "x").status_code == 422                                  # not a reason

    r = _prepare(client, tech, jid, "Khách cần gấp")
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["status"] == "PREPARING" and job["slot_state"] == "RUNNING"
    assert abs((datetime.fromisoformat(job["slot_start"]) - _now()).total_seconds()) < 60          # the calendar shows it now
    ex = job["start_exception"]
    assert ex["kinds"] == ["EARLY"] and ex["reason"] == "Khách cần gấp"
    assert datetime.fromisoformat(ex["planned_start"]) == datetime.fromisoformat(d["slot_start"])
    by = _sql("select scheduled_by from production_jobs where id=:j", j=jid)
    assert len(_titles(by, oid, "Làm ngoài lịch")) == 1
    assert _sql("select reason from audit_logs where action='JOB_START_OFF_SCHEDULE' and entity_id=:j", j=jid) == "Khách cần gấp"


def test_inside_the_window_no_reason_is_asked(client, cust, staff, mgr, wcat, robot, tech):
    _, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    _loaded(client, tech, jid)
    _move(jid, 20)
    r = _prepare(client, tech, jid)
    assert r.status_code == 200 and r.json()["start_exception"] is None


def test_jobs_of_a_robot_go_in_order_and_early_never_takes_a_booking(client, cust, staff, mgr, wcat, robot, tech):
    o1, j1 = _job(client, cust, staff, mgr, wcat, robot, tech)
    o2, j2 = _second(client, cust, staff, mgr, wcat, robot, tech, _at(2, 9))
    _loaded(client, tech, j2)
    # j1 waits 20 minutes from now: j2 (tomorrow or later) would run into it, with or without a reason
    _move(j1, 20)
    for reason in (None, "Muốn làm trước"):
        r = _prepare(client, tech, j2, reason)
        assert r.status_code == 409 and _err(r) == "EARLY_START_CONFLICT", r.text
    # both due: j1 came first, so j2 needs a reason, which names what is skipped
    _move(j1, -20, 15)
    _move(j2, 0)
    r = _prepare(client, tech, j2)
    assert _err(r) == "START_REASON_REQUIRED"
    det = r.json()["error"]["details"]
    assert det["kinds"] == ["OUT_OF_ORDER"] and [j["id"] for j in det["earlier_jobs"]] == [j1]
    r = _prepare(client, tech, j2, "Giấy của đơn trước chưa về")
    assert r.status_code == 200 and r.json()["start_exception"]["skipped_job_ids"] == [j1]


def test_a_missed_slot_is_not_started_and_waits_for_the_manager(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    _loaded(client, tech, jid)
    by = _sql("select scheduled_by from production_jobs where id=:j", j=jid)
    _move(jid, -20)
    assert _watch(oid) == {"reminded": 1, "late": 0, "missed": 0, "overrun": 0}
    assert _watch(oid)["reminded"] == 0                                                          # once
    assert len(_titles(tech[1], oid, "Trễ giờ bắt đầu")) == 1 and not _titles(by, oid, "Chưa bắt đầu")
    _move(jid, -61, 120)
    assert _watch(oid)["late"] == 1 and len(_titles(by, oid, "Chưa bắt đầu")) == 1
    _move(jid, -130, 120)
    r = _prepare(client, tech, jid, "Làm bù")                                                     # before the watch ran, too
    assert r.status_code == 409 and _err(r) == "SLOT_MISSED"
    assert _watch(oid)["missed"] == 1 and _watch(oid)["missed"] == 0
    assert len(_titles(by, oid, "Lỡ lịch")) == 1 and len(_titles(tech[1], oid, "Lỡ lịch")) == 1
    assert client.get(f"{M}/jobs/{jid}", headers=mgr).json()["slot_state"] == "MISSED"
    r = client.post(f"{M}/jobs/{jid}/reschedule", headers=mgr, json={"slot_start": _iso(_at(1, 9)), "reason": "Lỡ lịch"})
    assert r.status_code == 200 and r.json()["slot_state"] == "WAITING" and _prod(oid) == "SCHEDULED"


def test_a_job_that_runs_over_keeps_its_robot_and_the_manager_hears_of_the_next(client, cust, staff, mgr, wcat, robot, tech):
    o1, j1 = _job(client, cust, staff, mgr, wcat, robot, tech)
    o2, j2 = _second(client, cust, staff, mgr, wcat, robot, tech, _at(2, 9))
    _loaded(client, tech, j1)
    assert _prepare(client, tech, j1, "Làm sớm").status_code == 200
    _sql("update production_jobs set estimated_duration_min=215 where id=:j returning 1", j=j1)     # 200 minutes still ahead
    _move(j1, -65, 60)
    _move(j2, 5)
    d = client.get(f"{M}/jobs/{j1}", headers=mgr).json()
    assert d["slot_state"] == "OVERRUN" and datetime.fromisoformat(d["expected_end"]) > _now() + timedelta(minutes=190)
    assert _watch(o1)["overrun"] == 1 and _watch(o1)["overrun"] == 0
    by = _sql("select scheduled_by from production_jobs where id=:j", j=j1)
    body = _sql("select body from notifications where account_id=:a and order_id=:o and title like 'Quá giờ%' and channel='IN_APP'",
                a=by, o=o1)
    assert _sql("select code from orders where id=:o", o=o2) in body and "dời sang" in body
    # the booking sees the robot as busy although the slot of j1 is over
    with _factory()() as s:
        from app.services.scheduling import SchedulingService
        busy, _ = SchedulingService(s, None)._busy(exclude_job_id=j2)
    assert any(b[1] > _now() + timedelta(minutes=190) for b in busy[robot])


def test_a_booking_by_hand_needs_the_lead_time(client, cust, staff, mgr, wcat, robot, tech, monkeypatch):
    oid, _, _ = _paid(client, cust, staff[0], wcat)
    now = _at(3, 10)
    monkeypatch.setattr("app.services.scheduling._now", lambda: now)
    r = _sched(client, mgr, oid, robot, tech[1], now + timedelta(minutes=10))
    assert r.status_code == 422 and _err(r) == "SLOT_TOO_SOON", r.text
    r = _sched(client, mgr, oid, robot, tech[1], now + timedelta(minutes=50))                      # a suggestion shown 10 minutes ago
    assert r.status_code == 201, r.text


def test_the_technician_hears_of_every_change_of_the_plan(client, cust, staff, mgr, wcat, robot, tech):
    oid, jid = _job(client, cust, staff, mgr, wcat, robot, tech)
    r = client.post(f"{M}/jobs/{jid}/reschedule", headers=mgr, json={"slot_start": _iso(_at(2, 9)), "reason": "Dời ngày"})
    assert r.status_code == 200 and len(_titles(tech[1], oid, "Đổi lịch")) == 1
    other = _user(client, "TECHNICAL_STAFF")
    _give(_robot(), other[1])
    r = client.post(f"{M}/jobs/{r.json()['id']}/reschedule", headers=mgr, json={"technician_id": other[1], "reason": "Nghỉ ốm"})
    assert r.status_code == 200, r.text
    assert len(_titles(tech[1], oid, "Gỡ việc")) == 1 and len(_titles(other[1], oid, "Việc mới")) == 1
    r = client.post(f"{M}/jobs/{r.json()['id']}/unschedule", headers=mgr, json={"reason": "Hoãn"})
    assert r.status_code == 200 and len(_titles(other[1], oid, "Gỡ việc")) == 1
