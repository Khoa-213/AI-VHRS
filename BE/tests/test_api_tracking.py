"""The customer's tracking page (2026-12-08): `GET /orders/{id}/tracking` gives the order's moves and the waybill reports,
newest first, without who did them or internal notes. Real database and triggers; the simulated carrier."""
from tests.test_api_orders import API
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_shipments import _create, _event, _ready, carriers_on  # noqa: F401
from tests.test_api_workshop import _err, _user, cust, policy, staff, store, wcat  # noqa: F401

O = f"{API}/orders"


def _track(client, h, oid, expect=200):
    r = client.get(f"{O}/{oid}/tracking", headers=h)
    assert r.status_code == expect, r.text
    return r.json()


def test_the_customer_follows_the_order_and_its_parcel(client, cust, staff, mgr, wcat, robot, tech, store, carriers_on):
    oid, _ = _ready(client, cust, staff, mgr, wcat, robot, tech, store)
    first = _track(client, cust, oid)
    assert first["order_id"] == oid and first["order_status"] == "READY_TO_DELIVER"
    moves = [e["status"] for e in first["events"] if e["kind"] == "ORDER"]
    assert moves[0] == "READY_TO_DELIVER" and moves[-1] == "SUBMITTED" and "DRAFT" not in moves          # newest first
    assert all(set(e) == {"at", "kind", "status", "waybill_code", "carrier", "reason"} for e in first["events"])
    assert [e["at"] for e in first["events"]] == sorted((e["at"] for e in first["events"]), reverse=True)

    s = _create(client, staff, oid)
    _event(client, staff, s["id"], "PICKED_UP")
    _event(client, staff, s["id"], "FAILED", reason="Khách không nghe máy")
    events = _track(client, cust, oid)["events"]
    ship = [e for e in events if e["kind"] == "SHIPMENT"]
    assert [e["status"] for e in ship] == ["FAILED", "PICKED_UP", "CREATED"]
    assert all(e["waybill_code"] == s["waybill_code"] and e["carrier"] == "GHN" for e in ship)
    assert ship[0]["reason"] == "Khách không nghe máy" and ship[1]["reason"] is None               # only the carrier's reason of a failure
    assert "DELIVERING" in [e["status"] for e in events if e["kind"] == "ORDER"]                   # the pick-up moved the order

    again = _create(client, staff, oid)                                                           # ship again, then delivered
    _event(client, staff, again["id"], "DELIVERED")
    last = _track(client, cust, oid)
    assert last["order_status"] == "COMPLETED" and last["events"][0]["status"] in ("COMPLETED", "DELIVERED")
    assert {e["waybill_code"] for e in last["events"] if e["kind"] == "SHIPMENT"} == {s["waybill_code"], again["waybill_code"]}


def test_a_cancelled_waybill_shows_and_only_the_owner_may_read(client, cust, staff, mgr, wcat, robot, tech, store, carriers_on):
    oid, _ = _ready(client, cust, staff, mgr, wcat, robot, tech, store)
    s = _create(client, staff, oid)
    assert client.post(f"{API}/workshop/shipments/{s['id']}/cancel", headers=staff[0], json={"reason": "Sai địa chỉ"}).status_code == 200
    ship = [e for e in _track(client, cust, oid)["events"] if e["kind"] == "SHIPMENT"]
    assert [e["status"] for e in ship] == ["CANCELLED", "CREATED"] and ship[0]["reason"] is None      # the workshop's reason stays inside

    other, _ = _user(client, "CUSTOMER")
    assert _err(client.get(f"{O}/{oid}/tracking", headers=other)) == "ORDER_NOT_FOUND"
    assert client.get(f"{O}/{oid}/tracking", headers=staff[0]).status_code == 403
    assert client.get(f"{O}/{oid}/tracking").status_code == 401
