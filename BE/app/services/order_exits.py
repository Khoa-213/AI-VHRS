"""Ways out for an order that is stuck after production (audit 2026-11-27, D08; state transitions: migration 0034).

Before this, an order whose product was written could only move forward: the customer pays the balance, the carrier
delivers, or the customer collects. When none of that happens the order stayed open for ever and the product sat in the
workshop. Three things are added, none of which moves money by itself:

* `switch_to_pickup`  the delivery failed or the parcel came back: the Staff in charge turn the order into a collection at
  the workshop (DELIVERING -> READY_TO_DELIVER). The shipping fee already paid is not given back here: the carrier did go.
* `close_by_manager`  a Manager ends an order that will not complete (unpaid balance, never collected, parcel lost) with a
  reason, and says how much of what was paid is to be given back. That opens an ordinary refund request (PENDING) which
  the Staff pay out by hand and confirm, like every other refund.
* `follow_up`         the background job: reminds the customer of an unpaid balance, and tells the Managers when an order
  has waited too long for the balance or for collection, so somebody decides instead of nobody noticing.

A collection nobody comes for (owner's rule, 2026-11-30). A failed delivery never comes back to the workshop by itself: the
Staff switch it to a collection (`switch_to_pickup`). After `pickup_overdue_days` (7) waiting for collection the Managers are
told, and told again every `pickup_overdue_remind_days` (1) until one of them records what came of calling the customer:

* `mark_pickup_contact`  CONTACTED: the customer was reached; the order is cancelled `pickup_cancel_after_contact_days` (7)
  later if it is still not collected. UNREACHABLE: nobody answered; it is cancelled `pickup_cancel_unreachable_days` (3)
  later. The countdown starts when the Manager records it, never before, and a new record starts it again. The customer is
  told the last day in the app, by e-mail and by SMS.
* the job cancels the order when that day has passed. Nothing is given back (owner's decision): the product was made and
  paid for, and the customer was told the last day.
The record is an audit row (`PICKUP_CONTACT`), like the job's own markers: no column was added for it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.session import set_actor
from app.integrations import payment_gateway as gw
from app.models.account import Account, AccountStatus, AuditLog, RoleCode
from app.models.ops import Payment, PaymentStatus, PaymentType, ShipmentStatus
from app.models.order import DeliveryMethod, Order, OrderStatus
from app.repositories.ops import PaymentRepository, ShipmentRepository
from app.repositories.orders import OrderRepository
from app.services import audit, gateway_checkout as checkout, notifications
from app.services.workshop_access import WorkshopAccess

CLOSABLE = (OrderStatus.AWAITING_FINAL_PAYMENT, OrderStatus.READY_TO_DELIVER, OrderStatus.DELIVERING)
NOT_MOVING = (ShipmentStatus.FAILED, ShipmentStatus.RETURNED, ShipmentStatus.CANCELLED)
# The refund a Manager's close opens is a CANCELLATION refund (the kinds the API and the web app know) with its own rule.
CLOSE_KIND, CLOSE_RULE = "CANCELLATION", "MANAGER_CLOSE"
DEFAULT_REMIND_DAYS = 3                 # system_settings.final_payment_remind_days
DEFAULT_OVERDUE_DAYS = 7                # system_settings.final_payment_overdue_days / pickup_overdue_days
DEFAULT_PICKUP_NAG_DAYS = 1             # system_settings.pickup_overdue_remind_days: the Managers are told again this often
DEFAULT_CONTACTED_DAYS = 7              # system_settings.pickup_cancel_after_contact_days
DEFAULT_UNREACHABLE_DAYS = 3            # system_settings.pickup_cancel_unreachable_days
CONTACT_ACTION = "PICKUP_CONTACT"       # audit_logs.action of the Manager's record of calling the customer
CONTACTED, UNREACHABLE = "CONTACTED", "UNREACHABLE"
PICKUP_EXPIRED_REASON = "Quá hạn nhận hàng tại xưởng: khách không đến nhận sau khi xưởng đã liên hệ và báo hạn chót."
BATCH = 200


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _latest_shipment(session: Session, order_id: int):
    rows = ShipmentRepository(session).for_order(order_id)
    return rows[-1] if rows else None


# ---------------------------------------------------------------------------------------------- a failed delivery
def switch_to_pickup(session: Session, staff: Account, order_id: int, reason: str, ip: str | None = None) -> Order:
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise AppError(422, "REASON_REQUIRED", "Vui lòng ghi rõ lý do chuyển sang nhận tại xưởng (ít nhất 5 ký tự).")
    order = WorkshopAccess(session, staff).order(order_id, write=True, lock=True)
    session.refresh(order)
    if order.order_status != OrderStatus.DELIVERING:
        raise AppError(409, "ORDER_NOT_DELIVERING", "Chỉ chuyển sang nhận tại xưởng khi đơn đang giao và giao không thành công.",
                       {"order_status": order.order_status.value})
    shipment = _latest_shipment(session, order.id)
    if shipment is None or shipment.status not in (ShipmentStatus.FAILED, ShipmentStatus.RETURNED):
        raise AppError(409, "SHIPMENT_NOT_FAILED", "Vận đơn mới nhất chưa báo giao thất bại hoặc hàng hoàn; chưa chuyển được.",
                       {"shipment_status": shipment.status.value if shipment else None})
    if not (order.delivery_address or {}).get("phone"):
        raise AppError(409, "PICKUP_CONTACT_MISSING", "Đơn chưa có số điện thoại người nhận để đối chiếu khi nhận tại xưởng.")
    order.delivery_method = DeliveryMethod.PICKUP                  # the address keeps the receiver and the phone checked at hand-over
    order.pickup_slot_start = order.pickup_slot_end = None         # agreed with the customer in the chat; none is booked
    set_actor(session, staff.id, f"Giao không thành công, chuyển sang nhận tại xưởng: {reason}"[:500])
    order.order_status = OrderStatus.READY_TO_DELIVER
    session.flush()
    session.refresh(order)
    audit.record(session, actor_id=staff.id, action="DELIVERY_TO_PICKUP", entity_type="order", entity_id=order.id,
                 new={"shipment_id": shipment.id, "shipment_status": shipment.status.value}, reason=reason, ip=ip)
    notifications.notify(session, account_id=order.customer_id, order_id=order.id, msg_code="DELIVERY_TO_PICKUP", code=order.code)
    return order


# ---------------------------------------------------------------------------------------------- a Manager closes it
def refundable(session: Session, order_id: int) -> Decimal:
    """What the customer paid for the order and has not been given back or promised back yet."""
    pays = PaymentRepository(session)
    paid = sum((p.amount for p in pays.paid_rows(order_id)), Decimal(0))
    back = sum((r.amount for r in pays.refunds(order_id=order_id)
                if r.status in (PaymentStatus.PENDING, PaymentStatus.SUCCESS)), Decimal(0))
    return max(paid - back, Decimal(0))


def _close_blocked(session: Session, order: Order) -> AppError | None:
    """Why a Manager cannot close this order now (None = it can be closed)."""
    if order.order_status not in CLOSABLE:
        return AppError(409, "ORDER_CLOSE_UNSUPPORTED",
                        "Quản lý chỉ đóng được đơn đang chờ thanh toán cuối, chờ nhận hàng hoặc đang giao mà không hoàn tất được.",
                        {"order_status": order.order_status.value})
    if order.order_status == OrderStatus.DELIVERING:
        shipment = _latest_shipment(session, order.id)
        if shipment is not None and shipment.status not in NOT_MOVING:
            return AppError(409, "SHIPMENT_IN_TRANSIT", "Hàng đang trên đường giao; chờ hãng báo kết quả rồi mới đóng đơn.",
                            {"shipment_status": shipment.status.value})
    return None


def close_preview(session: Session, order_id: int) -> dict[str, Any]:
    """What the Manager's screen shows before closing: may it be closed now, and how much could be given back. Reads only."""
    order = OrderRepository(session).get(order_id)
    if order is None or order.order_status == OrderStatus.DRAFT:
        raise AppError(404, "ORDER_NOT_FOUND", "Không tìm thấy đơn hàng.")
    blocked = _close_blocked(session, order)
    return {"order_id": order.id, "order_status": order.order_status.value, "allowed": blocked is None,
            "error_code": blocked.code if blocked else None, "message": blocked.message if blocked else None,
            "refundable": refundable(session, order.id)}


def _cancel_stuck(session: Session, order: Order, *, actor_id: int | None, label: str, reason: str) -> OrderStatus:
    """The status change every close shares; returns the status the order was in. The caller holds the order's lock."""
    for stale in PaymentRepository(session).pending_final(order.id):   # an open payment link must not be payable after the close
        stale.status = PaymentStatus.CANCELLED
        checkout.close(stale)
    was = order.order_status
    set_actor(session, actor_id, f"{label}: {reason}"[:500])
    order.order_status = OrderStatus.CANCELLED                    # production_status stays FINISHED: the product exists
    order.cancel_reason = reason
    session.flush()
    return was


def close_by_manager(session: Session, manager: Account, order_id: int, reason: str, refund_amount: Decimal,
                     ip: str | None = None) -> tuple[Order, Payment | None]:
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise AppError(422, "REASON_REQUIRED", "Đóng đơn cần ghi rõ lý do (ít nhất 10 ký tự).")
    order = OrderRepository(session).get(order_id, lock=True)
    if order is None or order.order_status == OrderStatus.DRAFT:
        raise AppError(404, "ORDER_NOT_FOUND", "Không tìm thấy đơn hàng.")
    session.refresh(order)
    blocked = _close_blocked(session, order)
    if blocked is not None:
        raise blocked
    can_refund = refundable(session, order.id)
    refund_amount = Decimal(refund_amount)
    if refund_amount < 0 or refund_amount > can_refund:
        raise AppError(422, "REFUND_AMOUNT_INVALID", "Số tiền hoàn phải từ 0 tới số khách đã trả mà chưa được hoàn.",
                       {"refundable": str(can_refund)})
    pays = PaymentRepository(session)
    was = _cancel_stuck(session, order, actor_id=manager.id, label="Quản lý đóng đơn", reason=reason)

    refund = None
    source = pays.success(order.id, PaymentType.DEPOSIT)
    if refund_amount > 0 and source is not None:
        from app.services.refunds import _add_refund
        refund = _add_refund(session, Payment(
            order_id=order.id, type=PaymentType.REFUND, amount=refund_amount, gateway=source.gateway,
            status=PaymentStatus.PENDING, refund_of_id=source.id, refund_reason=f"MANAGER_CLOSE: {reason}"[:1000],
            gateway_payload={"refund_kind": CLOSE_KIND, "rule": CLOSE_RULE, "initiator": "MANAGER", "requested_by": manager.id,
                             "closed_from": was.value,
                             "mode": (source.gateway_payload or {}).get("mode", gw.get_gateway().mode)}))
    session.refresh(order)
    audit.record(session, actor_id=manager.id, action="ORDER_CLOSE", entity_type="order", entity_id=order.id,
                 new={"from": was.value, "refundable": str(can_refund), "refund_amount": str(refund_amount),
                      "refund_id": refund.id if refund else None}, reason=reason, ip=ip)
    notifications.notify(session, account_id=order.customer_id, order_id=order.id, msg_code="ORDER_CANCELLED", code=order.code,
                         refund_amount=str(refund_amount))
    if order.assigned_staff_id and refund is not None:
        notifications.notify(session, account_id=order.assigned_staff_id, order_id=order.id, msg_code="REFUND_TO_PROCESS",
                             code=order.code, amount=str(refund.amount))
    return order, refund


# ---------------------------------------------------------------------------------------------- a collection nobody comes for
def _setting_days(session: Session, key: str, default: int) -> int:
    from app.repositories.catalog import CatalogRepository
    try:
        return max(int(CatalogRepository(session).setting(key, default)), 0)
    except (TypeError, ValueError):
        return default


def pickup_days(session: Session) -> dict[str, int]:
    """The four waits of an uncollected order, from system_settings (code defaults when there is no row)."""
    return {"pickup": _setting_days(session, "pickup_overdue_days", DEFAULT_OVERDUE_DAYS),
            "nag": _setting_days(session, "pickup_overdue_remind_days", DEFAULT_PICKUP_NAG_DAYS),
            CONTACTED: _setting_days(session, "pickup_cancel_after_contact_days", DEFAULT_CONTACTED_DAYS),
            UNREACHABLE: _setting_days(session, "pickup_cancel_unreachable_days", DEFAULT_UNREACHABLE_DAYS)}


def _waits_for_pickup(order: Order) -> bool:
    return order.order_status == OrderStatus.READY_TO_DELIVER and order.delivery_method == DeliveryMethod.PICKUP


def _contact_mark(session: Session, order_id: int, since: datetime) -> AuditLog | None:
    """What the Manager last recorded about calling the customer, in this stay of the order at "ready for collection"."""
    return session.scalar(select(AuditLog).where(
        AuditLog.action == CONTACT_ACTION, AuditLog.entity_type == "order", AuditLog.entity_id == order_id,
        AuditLog.created_at >= since).order_by(AuditLog.id.desc()).limit(1))      # the last one written, whatever the clocks say


def _mark_out(session: Session, mark: AuditLog | None) -> dict[str, Any] | None:
    if mark is None:
        return None
    data = mark.new_value or {}
    days = int(data.get("cancel_after_days") or 0)
    by = session.get(Account, mark.actor_id) if mark.actor_id else None
    return {"result": data.get("result"), "note": mark.reason, "marked_at": mark.created_at,
            "marked_by_name": by.full_name if by else "", "cancel_after_days": days,
            "cancel_at": mark.created_at + timedelta(days=days)}


def pickup_followup(session: Session, order_id: int) -> dict[str, Any]:
    """What the Manager's screen shows for an order waiting to be collected: how long it has waited, whether it is overdue
    (only then may the contact be recorded), and the record made so far with the day the order will be cancelled. Reads only."""
    order = OrderRepository(session).get(order_id)
    if order is None or order.order_status == OrderStatus.DRAFT:
        raise AppError(404, "ORDER_NOT_FOUND", "Không tìm thấy đơn hàng.")
    days = pickup_days(session)
    from app.integrations import sms
    out: dict[str, Any] = {"order_id": order.id, "applies": _waits_for_pickup(order), "waiting_since": None, "waited_days": 0,
                           "sms_enabled": sms.text_notifications_on(),
                           "overdue_days": days["pickup"], "overdue": False, "contacted_days": days[CONTACTED],
                           "unreachable_days": days[UNREACHABLE], "mark": None}
    if not out["applies"]:
        return out
    since = _entered(session, order.id, OrderStatus.READY_TO_DELIVER)
    if since is None:
        return out
    waited = _now() - since
    out.update({"waiting_since": since, "waited_days": waited.days, "overdue": waited >= timedelta(days=days["pickup"]),
                "mark": _mark_out(session, _contact_mark(session, order.id, since))})
    return out


def pickup_cancel_at(session: Session, order: Order) -> datetime | None:
    """For the customer's own order page: the moment after which an uncollected order is cancelled, once a Manager has
    recorded the call. One small query, and only for an order that waits to be collected."""
    if not _waits_for_pickup(order):
        return None
    since = _entered(session, order.id, OrderStatus.READY_TO_DELIVER)
    mark = _mark_out(session, _contact_mark(session, order.id, since)) if since is not None else None
    return mark["cancel_at"] if mark else None


def _sms_text(code: str, last_day: datetime) -> str:
    """Plain ASCII and one SMS long, like the OTP texts: providers and handsets differ on Vietnamese letters."""
    from app.domain.notification_messages import VN
    return (f"AI-VHRS: don {code} dang cho nhan tai xuong. Vui long den nhan truoc "
            f"{last_day.astimezone(VN).strftime('%H:%M %d/%m/%Y')}. Sau thoi diem nay don se bi huy va khong hoan tien.")


def mark_pickup_contact(session: Session, manager: Account, order_id: int, result: str, note: str,
                        ip: str | None = None) -> dict[str, Any]:
    note = (note or "").strip()
    if result not in (CONTACTED, UNREACHABLE):
        raise AppError(422, "INVALID_CONTACT_RESULT", "Kết quả liên lạc phải là CONTACTED hoặc UNREACHABLE.")
    if len(note) < 5:
        raise AppError(422, "REASON_REQUIRED", "Hãy ghi lại kết quả liên lạc với khách (ít nhất 5 ký tự).")
    order = OrderRepository(session).get(order_id, lock=True)
    if order is None or order.order_status == OrderStatus.DRAFT:
        raise AppError(404, "ORDER_NOT_FOUND", "Không tìm thấy đơn hàng.")
    session.refresh(order)
    if not _waits_for_pickup(order):
        raise AppError(409, "PICKUP_FOLLOWUP_UNSUPPORTED", "Chỉ ghi kết quả liên lạc cho đơn đang chờ khách đến nhận tại xưởng.",
                       {"order_status": order.order_status.value,
                        "delivery_method": order.delivery_method.value if order.delivery_method else None})
    days = pickup_days(session)
    since = _entered(session, order.id, OrderStatus.READY_TO_DELIVER)
    waited = (_now() - since) if since is not None else timedelta(0)
    if since is None or waited < timedelta(days=days["pickup"]):
        raise AppError(409, "PICKUP_NOT_OVERDUE", f"Đơn mới chờ nhận {waited.days} ngày, chưa quá hạn {days['pickup']} ngày: "
                       "chưa cần ghi kết quả liên lạc.", {"waited_days": waited.days, "overdue_days": days["pickup"]})
    after = days[result]
    row = audit.record(session, actor_id=manager.id, action=CONTACT_ACTION, entity_type="order", entity_id=order.id,
                       new={"result": result, "cancel_after_days": after, "waited_days": waited.days}, reason=note, ip=ip)
    session.flush()
    session.refresh(row)
    last_day = row.created_at + timedelta(days=after)
    # The customer is told the last day in the app, by e-mail and by SMS: it is the notice the cancellation rests on.
    phone = (order.delivery_address or {}).get("phone") or (session.get(Account, order.customer_id).phone or None)
    from app.integrations import sms
    can_text = sms.can_send_text()
    notifications.notify(session, account_id=order.customer_id, order_id=order.id,
                         msg_code="PICKUP_LAST_CALL" if result == CONTACTED else "PICKUP_LAST_CALL_UNREACHED",
                         code=order.code, last_day=last_day.isoformat(),
                         sms_to=phone if can_text else None, sms_text=_sms_text(order.code, last_day))
    # What the Manager is told about the SMS: it is sent after the commit and best effort, so this says whether one was
    # handed to the provider at all, not that it arrived. OFF: the Admin has not switched text SMS on (the default), nothing
    # is tried and nothing is said. NO_PHONE: the order has no number. UNAVAILABLE: text SMS is switched on but this
    # server's SMS setup cannot send a free text (it only sends verification codes, or is not configured).
    status = "OFF" if not sms.text_notifications_on() else "NO_PHONE" if not phone else "QUEUED" if can_text else "UNAVAILABLE"
    return {**pickup_followup(session, order.id), "sms": status}


def _expire_pickup(session: Session, order: Order, mark: AuditLog) -> None:
    """The last day the customer was told has passed and the order is still here: it is cancelled, nothing is given back."""
    data = mark.new_value or {}
    was = _cancel_stuck(session, order, actor_id=None, label="Tự huỷ", reason=PICKUP_EXPIRED_REASON)
    session.refresh(order)
    audit.record(session, actor_id=None, action="ORDER_PICKUP_EXPIRED", entity_type="order", entity_id=order.id,
                 new={"from": was.value, "contact": data.get("result"), "cancel_after_days": data.get("cancel_after_days"),
                      "contact_audit_id": mark.id, "refund_amount": "0"}, reason=PICKUP_EXPIRED_REASON)
    notifications.notify(session, account_id=order.customer_id, order_id=order.id, msg_code="PICKUP_EXPIRED", code=order.code)
    for account_id in {*_managers(session), *([order.assigned_staff_id] if order.assigned_staff_id else [])}:
        notifications.notify(session, account_id=account_id, order_id=order.id, msg_code="PICKUP_EXPIRED_WORKSHOP",
                             code=order.code)


# ---------------------------------------------------------------------------------------------- the background job
def _managers(session: Session) -> list[int]:
    return list(session.scalars(select(Account.id).where(Account.status == AccountStatus.ACTIVE,
                                                         Account.role.has(code=RoleCode.MANAGER.value))))


def _entered(session: Session, order_id: int, status: OrderStatus) -> datetime | None:
    """When the order last entered `status` (the trigger writes status_histories)."""
    return session.execute(text("select max(created_at) from status_histories where order_id = :o and state_type = 'ORDER' "
                                "and to_status = :s"), {"o": order_id, "s": status.value}).scalar()


def follow_up(session: Session, *, order_ids: list[int] | None = None, settings: dict[str, int] | None = None,
              **_: Any) -> dict[str, Any]:
    """One pass. Each order is told about once per stay in the state (the audit log is the marker, as for the acceptance
    reminder): a second stay (delivery failed, switched to collection) is followed up again."""
    cfg = {"remind": DEFAULT_REMIND_DAYS, "overdue": DEFAULT_OVERDUE_DAYS, "pickup": DEFAULT_OVERDUE_DAYS, **(settings or {})}
    now = _now()
    out = {"balance_reminded": 0, "balance_overdue": 0, "pickup_overdue": 0, "pickup_reminded": 0, "pickup_cancelled": 0}
    plan = ((OrderStatus.AWAITING_FINAL_PAYMENT, cfg["remind"], "FINAL_PAYMENT_REMINDER", "balance_reminded", "customer"),
            (OrderStatus.AWAITING_FINAL_PAYMENT, cfg["overdue"], "FINAL_PAYMENT_OVERDUE", "balance_overdue", "managers"),
            (OrderStatus.READY_TO_DELIVER, cfg["pickup"], "PICKUP_OVERDUE", "pickup_overdue", "managers"))
    for status, days, action, counter, who in plan:
        q = select(Order.id).where(Order.order_status == status)
        if status == OrderStatus.READY_TO_DELIVER:
            q = q.where(Order.delivery_method == DeliveryMethod.PICKUP)
        if order_ids is not None:
            q = q.where(Order.id.in_(order_ids or [-1]))
        for oid in session.scalars(q.limit(BATCH)).all():
            order = session.get(Order, oid, with_for_update=True)
            session.refresh(order)
            since = _entered(session, oid, status)
            if order.order_status != status or since is None or since > now - timedelta(days=days):
                session.rollback()
                continue
            if session.scalar(select(AuditLog.id).where(AuditLog.action == action, AuditLog.entity_type == "order",
                                                        AuditLog.entity_id == oid, AuditLog.created_at >= since).limit(1)):
                session.rollback()
                continue
            waited = (now - since).days
            audit.record(session, actor_id=None, action=action, entity_type="order", entity_id=oid, new={"waited_days": waited})
            targets = [order.customer_id] if who == "customer" else _managers(session)
            for account_id in targets:
                notifications.notify(session, account_id=account_id, order_id=oid, msg_code=action, code=order.code, days=waited)
            session.commit()
            out[counter] += 1
    _pickup_follow_up(session, order_ids, now, out)
    return out


def _pickup_follow_up(session: Session, order_ids: list[int] | None, now: datetime, out: dict[str, Any]) -> None:
    """An order that is overdue for collection (the Managers were told once, above). Until a Manager records what came of
    calling the customer they are told again every `pickup_overdue_remind_days`; once it is recorded the order is cancelled
    when the last day the customer was given has passed."""
    days = pickup_days(session)
    q = select(Order.id).where(Order.order_status == OrderStatus.READY_TO_DELIVER, Order.delivery_method == DeliveryMethod.PICKUP)
    if order_ids is not None:
        q = q.where(Order.id.in_(order_ids or [-1]))
    for oid in session.scalars(q.limit(BATCH)).all():
        order = session.get(Order, oid, with_for_update=True)
        session.refresh(order)
        since = _entered(session, oid, OrderStatus.READY_TO_DELIVER)
        if not _waits_for_pickup(order) or since is None or since > now - timedelta(days=days["pickup"]):
            session.rollback()
            continue
        mark = _contact_mark(session, oid, since)
        if mark is not None:
            after = int((mark.new_value or {}).get("cancel_after_days") or 0)
            if now < mark.created_at + timedelta(days=after):
                session.rollback()
                continue
            _expire_pickup(session, order, mark)
            session.commit()
            out["pickup_cancelled"] += 1
            continue
        told = session.scalar(select(AuditLog.created_at).where(
            AuditLog.action.in_(("PICKUP_OVERDUE", "PICKUP_OVERDUE_AGAIN")), AuditLog.entity_type == "order",
            AuditLog.entity_id == oid, AuditLog.created_at >= since).order_by(AuditLog.created_at.desc()).limit(1))
        if told is None or days["nag"] <= 0 or now < told + timedelta(days=days["nag"]):
            session.rollback()
            continue
        waited = (now - since).days
        audit.record(session, actor_id=None, action="PICKUP_OVERDUE_AGAIN", entity_type="order", entity_id=oid,
                     new={"waited_days": waited})
        for account_id in _managers(session):
            notifications.notify(session, account_id=account_id, order_id=oid, msg_code="PICKUP_OVERDUE_AGAIN", code=order.code,
                                 days=waited)
        session.commit()
        out["pickup_reminded"] += 1
