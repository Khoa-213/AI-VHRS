"""Opening a gateway transaction for payment rows (deposit, or final = FINAL + SHIPPING paid together).

In PAYMENT_MODE=mock nothing leaves the server: the rows carry a mock transaction id and the customer's "checkout" button
replays a signed webhook. In sandbox/live the real adapter creates a payment link; it is stored with the rows (so the same
intent reuses it until it expires) and the customer is sent there.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.config import get_settings
from app.integrations import payment_gateway as gw
from app.models.ops import Payment, PaymentGateway, PaymentStatus
from app.models.order import Order


def begin(gateway: PaymentGateway) -> tuple[str, str]:
    """(transaction reference, mode label) for a new payment on `gateway`."""
    gw.require_switched_on(gateway)                               # the Admin took this gateway off the checkout (2026-11-30)
    adapter = gw.real_adapter(gateway)
    if adapter is None:
        mock = gw.get_gateway()
        gw.require_real_money(mock.mode)                          # D01: no mock payment where real orders are taken
        return mock.new_txn_id(gateway.value), mock.mode
    gw.require_real_money(adapter.mode)                           # D01: nor a gateway's sandbox (test cards)
    return adapter.new_txn_id(), adapter.mode


def group_ref(row: Payment) -> str:
    return (row.gateway_txn_id or "").split(":")[0]


def web_origin(origin: str | None) -> str | None:
    """The web app's address the request came from (its `Origin` header), when it is one of ours: listed in CORS_ORIGINS or
    matching CORS_ORIGIN_REGEX, exactly what the CORS layer lets through. Anything else (no header, a server-side caller, an
    address we do not serve) is None, so a payment link can never send a customer to a foreign site."""
    origin = (origin or "").strip().rstrip("/")
    if not origin or origin == "null":
        return None
    s = get_settings()
    if origin in {o.rstrip("/") for o in s.cors_origins}:
        return origin
    if s.cors_origin_regex and re.fullmatch(s.cors_origin_regex, origin):
        return origin
    return None


def return_base(origin: str | None) -> str:
    """PAYMENT_RETURN_URL, moved to the web address the customer is paying from when that is one of ours.

    The web app is served under more than one address (www.ai-vhrs.cloud and ai-vhrs.vercel.app) and the sign-in lives in the
    browser's storage of ONE address. Sent back to the other one after paying, the customer was shown "sign in" although
    the session was still good (2026-12-10: payments 12069 and 12073, a new login 31 s and 16 s after the deposit)."""
    base = get_settings().payment_return_url
    ours = web_origin(origin)
    if ours is None:
        return base
    there = urlsplit(ours)
    return urlunsplit(urlsplit(base)._replace(scheme=there.scheme, netloc=there.netloc))


def _origin_of(url: str) -> str:
    u = urlsplit(url)
    return f"{u.scheme}://{u.netloc}"


def attach(rows: list[Payment], gateway: PaymentGateway, order: Order, *, total: Decimal, ip: str | None,
           origin: str | None = None) -> None:
    """Create the payment link for the transaction that settles `rows` (no-op while payments are simulated). `origin`: the
    request's Origin header; the customer comes back to that address when it is one of ours (`return_base`)."""
    adapter = gw.real_adapter(gateway)
    if adapter is None or not rows:
        return
    s = get_settings()
    base = return_base(origin)
    link = adapter.create_payment(
        txn_ref=group_ref(rows[0]), amount=int(total), order_info=f"Thanh toan don {order.code}", client_ip=ip,
        return_url=return_url(base, order), ipn_url=gw.ipn_url(gateway.value), expire_minutes=s.payment_expire_minutes)
    for row in rows:
        row.gateway_payload = {**(row.gateway_payload or {}), "pay_url": link.url,
                               "pay_url_expires_at": link.expires_at.isoformat(), "return_origin": _origin_of(base),
                               "gateway_meta": {**link.meta, "transfer_amount": int(total)}}


def return_url(base: str, order: Order) -> str:
    """The page the customer lands on after paying, with the order id added so the web app knows which order to show."""
    parts = urlsplit(base)
    query = urlencode([*parse_qsl(parts.query), ("order_id", order.id)])
    return urlunsplit(parts._replace(query=query))


def close(row: Payment) -> None:
    """Best effort: close a payment link that is being replaced, so the customer cannot still pay the old one. Only payOS needs
    it (a bank transfer cannot be refused once the QR is scanned); the card gateways' links just expire."""
    if row.gateway != PaymentGateway.PAYOS or (row.gateway_payload or {}).get("mode") == "MOCK":
        return
    adapter = gw.real_adapter(row.gateway, strict=False)
    if adapter is not None:
        adapter.cancel(group_ref(row))


def usable(row: Payment, origin: str | None = None) -> bool:
    """A pending payment may be handed to the customer again: always for a mock, until its link expires for a real one.
    With `origin` (the Origin header of a request that starts a payment): a real link that would bring the customer back
    to another of our web addresses is not reused, a new one is made for the address they are on. A link made before
    `return_origin` was stored went back to PAYMENT_RETURN_URL."""
    if row.status != PaymentStatus.PENDING:
        return False
    payload = row.gateway_payload or {}
    if payload.get("mode") == "MOCK":
        return True
    try:
        if not payload.get("pay_url") or datetime.fromisoformat(payload["pay_url_expires_at"]) <= datetime.now(timezone.utc):
            return False
    except (KeyError, ValueError, TypeError):
        return False
    ours = web_origin(origin)
    if ours is None:
        return True
    return (payload.get("return_origin") or _origin_of(get_settings().payment_return_url)) == ours
