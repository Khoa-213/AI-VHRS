"""Money that reached the workshop on a payment that no longer counted (review 2026-11-29).

Until now such money was flagged for the Staff refund list and nothing else: the customer was told nothing, the customer's
pages could not tell money still owed from money already returned, and a payment link past its time was still handed out.
All payments here are the MOCK gateway's: a signed webhook, no money.
"""
from datetime import datetime, timedelta, timezone

from tests.test_api_orders import API, _sql
from tests.test_api_payments import _approved, _code, _deposit, _hook, _signed
from tests.test_api_workshop import W, cust, policy, staff, store, wcat  # noqa: F401

PAID_BACK = "PAY_BACK"                    # notifications.msg_code of "your money is not on the order and comes back"


def _report(client, oid, p, result="SUCCESS"):
    body, sig = _signed(p["gateway_txn_id"], _code(oid), int(float(p["amount"])), result)
    return _hook(client, p["gateway"], body, sig)


def _notes(oid, code, channel="IN_APP"):
    return _sql("""select count(*) from notifications where order_id=:o and msg_code=:c
                   and channel = cast(:ch as notification_channel)""", o=oid, c=code, ch=channel)


def _payments(client, cust, oid):
    return {p["id"]: p for p in client.get(f"{API}/orders/{oid}/payments", headers=cust).json()}


def _staff_sees(client, staff, oid):
    r = client.get(f"{W}/orders/{oid}/payments", headers=staff[0])
    assert r.status_code == 200, r.text
    return {p["id"]: p["refund_state"] for p in r.json()}


def test_money_on_an_order_that_stopped_waiting_is_told_to_the_customer_and_the_staff(client, cust, staff, wcat, mailbox):
    oid, _, _ = _approved(client, cust, staff[0], wcat)
    p = _deposit(client, cust, oid)
    _sql("update orders set order_status='CANCELLED', cancel_reason='huỷ bởi xưởng' where id=:o returning 1", o=oid)
    assert _notes(oid, PAID_BACK) == 0
    r = _report(client, oid, p)
    assert r.status_code == 200 and r.json()["needs_refund"] is True

    assert _notes(oid, PAID_BACK) == 1 and _notes(oid, PAID_BACK, "EMAIL") == 1        # in the app and by e-mail
    body = _sql("select body from notifications where order_id=:o and msg_code=:c and channel='IN_APP'", o=oid, c=PAID_BACK)
    amount = f"{int(float(p['amount'])):,}".replace(",", ".") + "đ"
    assert amount in body and "không được tính vào đơn" in body and "hoàn lại" in body
    me = client.get(f"{API}/me", headers=cust).json()["email"]
    assert any(to == me and "hoàn lại" in subject for to, subject, _ in mailbox)
    # the Staff in charge is sent to the refunds desk (REFUND_DUE), where the money is listed
    staff_id = _sql("select assigned_staff_id from orders where id=:o", o=oid)
    assert _sql("""select count(*) from notifications where order_id=:o and account_id=:a and msg_code='REFUND_DUE'
                   and body like '%không còn hiệu lực%'""", o=oid, a=staff_id) == 1
    assert any(x["payment_id"] == p["id"] for x in client.get(f"{W}/refunds", headers=staff[0]).json()["orphans"])
    # reported again by the gateway: nothing is said twice
    assert _report(client, oid, p).json()["result"] == "ALREADY_PROCESSED" and _notes(oid, PAID_BACK) == 1


def test_money_on_a_closed_link_while_a_newer_payment_is_open_does_not_pay_the_order(client, cust, staff, wcat):
    oid, _, _ = _approved(client, cust, staff[0], wcat)
    old = _deposit(client, cust, oid, "VNPAY")
    new = _deposit(client, cust, oid, "MOMO")                      # the customer started again: the first link is closed
    assert new["id"] != old["id"] and _payments(client, cust, oid)[old["id"]]["status"] == "CANCELLED"

    r = _report(client, oid, old)                                    # ... and then paid the first one after all
    assert r.status_code == 200 and r.json()["result"] == "IGNORED"
    assert _sql("select order_status::text from orders where id=:o", o=oid) == "AWAITING_DEPOSIT"   # the order is NOT paid
    pays = _payments(client, cust, oid)
    assert pays[old["id"]]["needs_refund"] is True and pays[old["id"]]["refund_state"] == "DUE"
    assert pays[new["id"]]["needs_refund"] is False and pays[new["id"]]["refund_state"] is None and pays[new["id"]]["status"] == "PENDING"
    assert _notes(oid, PAID_BACK) == 1                               # the customer is told the money is not on the order
    _report(client, oid, old)
    assert _notes(oid, PAID_BACK) == 1                               # once

    # the newer payment still pays the order; the money of the old link stays owed
    assert _report(client, oid, new).json()["order_status"] == "CONFIRMED"
    assert _payments(client, cust, oid)[old["id"]]["refund_state"] == "DUE"


def test_the_customer_can_follow_the_refund_of_such_money(client, cust, staff, wcat):
    oid, _, _ = _approved(client, cust, staff[0], wcat)
    p = _deposit(client, cust, oid)
    _sql("update orders set order_status='CANCELLED', cancel_reason='huỷ bởi xưởng' where id=:o returning 1", o=oid)
    _report(client, oid, p)
    assert _payments(client, cust, oid)[p["id"]]["refund_state"] == "DUE"
    assert _staff_sees(client, staff, oid)[p["id"]] == "DUE"                       # the workshop's own list says the same
    refund = client.post(f"{W}/payments/{p['id']}/refund", headers=staff[0], json={"reason": "tiền về sau khi huỷ"})
    assert refund.status_code == 201, refund.text
    pays = _payments(client, cust, oid)
    assert pays[p["id"]]["refund_state"] == "IN_PROGRESS" and pays[refund.json()["id"]]["refund_state"] is None
    done = client.post(f"{W}/refunds/{refund.json()['id']}/confirm", headers=staff[0], json={
        "reference": "FT-TEST-1", "refund_account": {"bank_name": "Vietcombank", "account_number": "0123456789",
                                                     "account_name": "NGUYEN VAN A"}})
    assert done.status_code == 200, done.text
    after = _payments(client, cust, oid)[p["id"]]
    assert after["refund_state"] == "DONE" and after["needs_refund"] is True      # the flag stays; the state says it is settled
    assert _staff_sees(client, staff, oid)[p["id"]] == "DONE"


def test_a_payment_link_past_its_time_is_not_handed_out(client, cust, staff, wcat):
    oid, _, _ = _approved(client, cust, staff[0], wcat)
    p = _deposit(client, cust, oid)

    def link(expires: datetime):
        _sql("""update payments set gateway_payload = cast(:j as jsonb) where id=:p returning 1""", p=p["id"],
             j='{"mode": "SANDBOX", "pay_url": "https://gateway.test/pay/abc", "pay_url_expires_at": "%s", '
               '"gateway_meta": {"qr_code": "000201TEST", "bin": "970422", "account_number": "1", "account_name": "X"}}'
               % expires.isoformat())
        return _payments(client, cust, oid)[p["id"]]

    live = link(datetime.now(timezone.utc) + timedelta(minutes=10))
    assert live["pay_url"] == "https://gateway.test/pay/abc" and live["qr_code"] == "000201TEST" and live["bank"]
    dead = link(datetime.now(timezone.utc) - timedelta(minutes=1))
    assert dead["status"] == "PENDING" and dead["pay_url"] is None and dead["qr_code"] is None and dead["bank"] is None
    assert dead["pay_url_expires_at"] is not None                   # the page can still say that it expired
