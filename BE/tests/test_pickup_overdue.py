"""An order nobody comes to collect (owner's rule, 2026-11-30).

After 7 days waiting for collection the Managers are told, and told again every day until one of them records what came of
calling the customer. CONTACTED: the order is cancelled 7 days later if it is still there; UNREACHABLE: 3 days later. The
countdown starts when it is recorded. The customer is told the last moment in the app, by e-mail and by SMS, and nothing is
given back when the order is cancelled. Time is moved by back-dating the rows the rules read (status history, audit log).
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.core import runtime_switches as rs
from app.integrations import sms as sms_mod
from app.services import background_jobs
from tests.test_api_delivery_final import _final, _final_stage, _pickup, _put
from tests.test_api_orders import API, _sql
from tests.test_api_photos_acceptance import _ost
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_workshop import _err, cust, policy, staff, store, wcat  # noqa: F401

M = f"{API}/manager"


@pytest.fixture
def text_sms():
    """The Admin switched text SMS to customers on (it is off by default). Kept in memory: never a row of a shared database."""
    mem = rs.MemoryStore()
    old = rs.use_store(mem)
    mem.save(None, "sms_text_notifications_enabled", True, None)
    rs.invalidate()
    yield mem
    rs.use_store(old)
ZERO = {"balance_reminded": 0, "balance_overdue": 0, "pickup_overdue": 0, "pickup_reminded": 0, "pickup_cancelled": 0}


def _waiting(client, cust, staff, mgr, wcat, robot, tech, store):
    """An order paid in full and waiting to be collected at the workshop."""
    oid = _final_stage(client, cust, staff, mgr, wcat, robot, tech, store)
    _put(client, cust, oid, _pickup())
    pay = _final(client, cust, oid).json()
    assert client.post(f"{API}/payments/{pay['payments'][0]['id']}/mock-checkout", headers=cust, json={"result": "SUCCESS"}).status_code == 200
    assert _ost(oid) == "READY_TO_DELIVER"
    return oid


def _run(oid):
    return background_jobs.run_all(only=["stuck_orders"], order_ids=[oid])["results"]["stuck_orders"]


def _waited(oid, days):
    _sql("update status_histories set created_at = now() - make_interval(days => :d) where order_id=:o and to_status='READY_TO_DELIVER' returning 1",
         d=days, o=oid)


def _age(oid, action, days, hours=1):
    """Back-date the latest audit row of `action` of the order (a little more than `days`, so "N days ago" has passed)."""
    _sql("""update audit_logs set created_at = now() - make_interval(days => :d, hours => :h) where id = (
              select max(id) from audit_logs where entity_type='order' and entity_id=:o and action=:a) returning 1""",
         d=days, h=hours, o=oid, a=action)


def _notes(oid, code, channel="IN_APP", account=None):
    return _sql("""select count(*) from notifications where order_id=:o and msg_code=:c and channel = cast(:ch as notification_channel)
                   and (cast(:a as bigint) is null or account_id = :a)""", o=oid, c=code, ch=channel, a=account)


def _mark(client, mgr, oid, result="CONTACTED", note="Đã gọi, khách hẹn đến trong tuần"):
    return client.post(f"{M}/orders/{oid}/pickup-contact", headers=mgr, json={"result": result, "note": note})


def _state(client, mgr, oid):
    r = client.get(f"{M}/orders/{oid}/pickup-followup", headers=mgr)
    assert r.status_code == 200, r.text
    return r.json()


def _days_until(iso):
    return (datetime.fromisoformat(iso) - datetime.now(timezone.utc)) / timedelta(days=1)


def test_the_managers_are_told_and_told_again_until_the_contact_is_recorded(client, cust, staff, mgr, wcat, robot, tech, store):
    oid = _waiting(client, cust, staff, mgr, wcat, robot, tech, store)
    manager_id = client.get(f"{API}/me", headers=mgr).json()["id"]
    s = _state(client, mgr, oid)
    assert s["applies"] and not s["overdue"] and s["mark"] is None and (s["overdue_days"], s["contacted_days"], s["unreachable_days"]) == (7, 7, 3)
    r = _mark(client, mgr, oid)                                       # in its normal week nothing is recorded: no countdown by mistake
    assert r.status_code == 409 and _err(r) == "PICKUP_NOT_OVERDUE" and r.json()["error"]["details"] == {"waited_days": 0, "overdue_days": 7}
    assert _run(oid) == ZERO

    _waited(oid, 8)
    assert _run(oid) == {**ZERO, "pickup_overdue": 1} and _notes(oid, "PICK_LATE", account=manager_id) == 1
    assert _run(oid) == ZERO                                          # the same day: told once
    _age(oid, "PICKUP_OVERDUE", 1)
    assert _run(oid) == {**ZERO, "pickup_reminded": 1} and _notes(oid, "PICK_LATE", account=manager_id) == 2   # told again a day later
    assert _run(oid) == ZERO
    _age(oid, "PICKUP_OVERDUE_AGAIN", 1)
    assert _run(oid)["pickup_reminded"] == 1 and _notes(oid, "PICK_LATE", account=manager_id) == 3              # and the day after
    assert _ost(oid) == "READY_TO_DELIVER"                            # however long nobody records anything, nothing is cancelled
    _waited(oid, 60)
    _age(oid, "PICKUP_OVERDUE_AGAIN", 1)
    assert _run(oid) == {**ZERO, "pickup_reminded": 1} and _ost(oid) == "READY_TO_DELIVER"

    # once the contact is recorded the reminders stop
    assert _mark(client, mgr, oid).status_code == 200
    _age(oid, "PICKUP_OVERDUE_AGAIN", 2)
    assert _run(oid) == ZERO


def test_a_customer_who_was_reached_has_seven_days_then_the_order_is_cancelled_without_a_refund(
        client, cust, staff, mgr, wcat, robot, tech, store, mailbox, text_sms):
    oid = _waiting(client, cust, staff, mgr, wcat, robot, tech, store)
    me = client.get(f"{API}/me", headers=cust).json()
    manager_id = client.get(f"{API}/me", headers=mgr).json()["id"]
    code = _sql("select code from orders where id=:o", o=oid)
    _waited(oid, 8)
    _run(oid)
    assert client.get(f"{API}/orders/{oid}", headers=cust).json()["pickup_cancel_at"] is None      # nothing counts down yet

    assert client.post(f"{M}/orders/{oid}/pickup-contact", headers=staff[0], json={"result": "CONTACTED", "note": "gọi rồi nhé"}).status_code == 403
    assert _mark(client, mgr, oid, note="ok").status_code == 422      # what came of the call has to be written down
    texts = len(sms_mod.MockSms.outbox)
    r = _mark(client, mgr, oid)
    assert r.status_code == 200, r.text
    mark = r.json()["mark"]
    assert mark["result"] == "CONTACTED" and mark["cancel_after_days"] == 7 and 6.9 < _days_until(mark["cancel_at"]) <= 7
    assert mark["note"] == "Đã gọi, khách hẹn đến trong tuần" and mark["marked_by_name"] and r.json()["sms"] == "QUEUED"
    assert _state(client, mgr, oid)["mark"]["cancel_at"] == mark["cancel_at"]
    # the customer's own order page carries that moment too (the notification opens it)
    assert client.get(f"{API}/orders/{oid}", headers=cust).json()["pickup_cancel_at"] == mark["cancel_at"]

    # the customer is told the last moment: in the app, by e-mail and by SMS
    assert _notes(oid, "PICK_LAST") == 1 and _notes(oid, "PICK_LAST", "EMAIL") == 1
    body = _sql("select body from notifications where order_id=:o and msg_code='PICK_LAST' and channel='IN_APP'", o=oid)
    assert "Xưởng đã liên hệ với bạn" in body and "không hoàn tiền" in body
    assert any(to == me["email"] and "hạn chót nhận hàng" in subject for to, subject, _ in mailbox)
    sent = sms_mod.MockSms.outbox[texts:]
    assert len(sent) == 1 and sent[0][0] == _pickup()["contact_phone"] and code in sent[0][1] and "khong hoan tien" in sent[0][1]
    assert len(sent[0][1]) <= 160 and sent[0][1].isascii()            # one plain SMS

    assert _run(oid) == ZERO                                          # the countdown runs from the record, not from the 7 days before it
    _age(oid, "PICKUP_CONTACT", 6)
    assert _run(oid) == ZERO and _ost(oid) == "READY_TO_DELIVER"
    _age(oid, "PICKUP_CONTACT", 7)
    assert _run(oid) == {**ZERO, "pickup_cancelled": 1}
    assert _ost(oid) == "CANCELLED" and "Quá hạn nhận hàng tại xưởng" in _sql("select cancel_reason from orders where id=:o", o=oid)
    assert _sql("select count(*) from payments where order_id=:o and type='REFUND'", o=oid) == 0      # nothing is given back
    assert _sql("select new_value->>'refund_amount' from audit_logs where action='ORDER_PICKUP_EXPIRED' and entity_id=:o", o=oid) == "0"
    assert _notes(oid, "PICK_EXP") == 1 and _notes(oid, "PICK_EXP", "EMAIL") == 1
    assert _sql("""select count(*) from notifications where order_id=:o and account_id=:a and title like '%đã tự huỷ vì quá hạn nhận%'""",
                o=oid, a=manager_id) == 1
    assert _run(oid) == ZERO
    late = _mark(client, mgr, oid)
    assert late.status_code == 409 and _err(late) == "PICKUP_FOLLOWUP_UNSUPPORTED"


def test_an_unreachable_customer_has_three_days_and_a_new_record_starts_the_count_again(
        client, cust, staff, mgr, wcat, robot, tech, store, monkeypatch, text_sms):
    oid = _waiting(client, cust, staff, mgr, wcat, robot, tech, store)
    _waited(oid, 9)
    monkeypatch.setattr(sms_mod, "can_send_text", lambda: False)      # switched on, but the SMS route of this server only sends codes
    texts = len(sms_mod.MockSms.outbox)
    r = _mark(client, mgr, oid, "UNREACHABLE", "Gọi ba lần không ai nghe máy")
    assert r.status_code == 200 and r.json()["sms"] == "UNAVAILABLE" and len(sms_mod.MockSms.outbox) == texts
    assert r.json()["mark"]["result"] == "UNREACHABLE" and 2.9 < _days_until(r.json()["mark"]["cancel_at"]) <= 3
    assert "chưa liên lạc được" in _sql("select body from notifications where order_id=:o and msg_code='PICK_LAST' and channel='IN_APP'", o=oid)
    _age(oid, "PICKUP_CONTACT", 2)
    assert _run(oid)["pickup_cancelled"] == 0

    # the customer calls back on the third day: the Manager records it, and the seven days start now
    monkeypatch.undo()
    again = _mark(client, mgr, oid, "CONTACTED", "Khách gọi lại, hẹn cuối tuần sau")
    assert again.status_code == 200 and again.json()["mark"]["result"] == "CONTACTED" and 6.9 < _days_until(again.json()["mark"]["cancel_at"]) <= 7
    assert _notes(oid, "PICK_LAST") == 2
    _age(oid, "PICKUP_CONTACT", 4)                                     # past the three days of the earlier record
    assert _run(oid)["pickup_cancelled"] == 0 and _ost(oid) == "READY_TO_DELIVER"
    assert _mark(client, mgr, oid, "UNREACHABLE", "Hẹn rồi nhưng không đến, gọi không nghe").status_code == 200
    _age(oid, "PICKUP_CONTACT", 3)
    assert _run(oid)["pickup_cancelled"] == 1 and _ost(oid) == "CANCELLED"


def test_an_order_that_was_collected_or_waits_again_is_not_cancelled_by_an_old_record(
        client, cust, staff, mgr, wcat, robot, tech, store):
    oid = _waiting(client, cust, staff, mgr, wcat, robot, tech, store)
    _waited(oid, 8)
    assert _mark(client, mgr, oid).status_code == 200
    # the order came back to "ready for collection" after that record (a delivery that failed, switched to collection again)
    _age(oid, "PICKUP_CONTACT", 20)
    _waited(oid, 10)
    assert _state(client, mgr, oid)["mark"] is None                   # the old record belongs to the earlier wait
    out = _run(oid)
    assert out["pickup_cancelled"] == 0 and out["pickup_overdue"] == 1 and _ost(oid) == "READY_TO_DELIVER"

    # recorded again, and then the customer comes: a collected order is never cancelled
    assert _mark(client, mgr, oid).status_code == 200
    _sql("update orders set order_status='COMPLETED' where id=:o returning 1", o=oid)
    _age(oid, "PICKUP_CONTACT", 9)
    assert _run(oid) == ZERO and _ost(oid) == "COMPLETED"
    s = _state(client, mgr, oid)
    assert s["applies"] is False and s["mark"] is None


def test_text_sms_is_off_by_default_and_then_nothing_is_tried_or_reported(client, cust, staff, mgr, wcat, robot, tech, store, mailbox):
    oid = _waiting(client, cust, staff, mgr, wcat, robot, tech, store)
    _waited(oid, 8)
    assert _state(client, mgr, oid)["sms_enabled"] is False
    texts = len(sms_mod.MockSms.outbox)
    r = _mark(client, mgr, oid)
    assert r.status_code == 200 and r.json()["sms"] == "OFF" and r.json()["sms_enabled"] is False
    assert len(sms_mod.MockSms.outbox) == texts                       # no SMS, and no failure either
    assert _notes(oid, "PICK_LAST") == 1 and _notes(oid, "PICK_LAST", "EMAIL") == 1      # the app and the e-mail carry the message


def test_only_an_order_waiting_for_collection_is_followed_up(client, cust, staff, mgr, wcat, robot, tech, store):
    oid = _final_stage(client, cust, staff, mgr, wcat, robot, tech, store)           # still waiting for its balance
    assert _state(client, mgr, oid)["applies"] is False
    r = _mark(client, mgr, oid)
    assert r.status_code == 409 and _err(r) == "PICKUP_FOLLOWUP_UNSUPPORTED"
    assert client.get(f"{M}/orders/999999999/pickup-followup", headers=mgr).status_code == 404
    assert client.get(f"{M}/orders/{oid}/pickup-followup", headers=staff[0]).status_code == 403
