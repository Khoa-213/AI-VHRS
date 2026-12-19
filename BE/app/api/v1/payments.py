"""Deposit payment (FR-17..20, NFR-06). With PAYMENT_MODE=mock (default) nothing here moves money; with sandbox/live the
VNPay and MoMo adapters are used (see integrations/payment_gateway.py).

Flow: customer approves the quote -> POST /orders/{id}/payments/deposit (PENDING + mock transaction) ->
the gateway reports the result to POST /webhooks/payments/{gateway} (signed, idempotent). With the mock gateway the
customer presses pay / fail on POST /payments/{id}/mock-checkout, which posts that same signed webhook.
"""
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, Response, status

import json

from app.api.deps import RawBody, SessionDep, client_ip, require_roles
from app.api.ops_schemas import (GatewayInfo, MockCheckoutIn, PaymentOut, RefundAccount, RefundInfo, StartDepositIn, VnpayIpnAck,
                                 WebhookResult)
from app.api.schemas import ErrorOut
from app.core.errors import AppError
from app.core.ratelimit import rate_limit
from app.domain.refund_rules import mask_account
from app.integrations.payment_gateway import SIGNATURE_HEADER, get_gateway
from app.models.account import Account, RoleCode
from app.models.ops import Payment, PaymentGateway, PaymentStatus, PaymentType
from app.services import gateway_checkout as checkout
from app.services.payments import PaymentService

router = APIRouter(tags=["Payments"])
CustomerDep = Annotated[Account, Depends(require_roles(RoleCode.CUSTOMER.value))]


def payment_out(p: Payment, *, masked: bool = True) -> PaymentOut:
    """`masked`: the customer sees only the last digits of the refund account; Staff (refund list) sees all of it."""
    payload = p.gateway_payload or {}
    out = PaymentOut.model_validate(p)
    out.mode = payload.get("mode", get_gateway().mode)
    out.needs_refund = bool(payload.get("needs_refund"))
    if p.type == PaymentType.REFUND and p.refund_of_id is not None:
        account = payload.get("refund_account")
        if account and masked:
            account = {**account, "account_number": mask_account(account.get("account_number"))}
        out.refund = RefundInfo(kind=payload.get("refund_kind", "CANCELLATION"), refund_of_id=p.refund_of_id,
                                reason=p.refund_reason, rule=payload.get("rule"), deduction=int(payload.get("deduction") or 0),
                                account=RefundAccount.model_construct(**account) if account else None,
                                reference=payload.get("reference"), confirmed_at=p.confirmed_at)
        return out
    if p.status == PaymentStatus.PENDING:
        if out.mode == "MOCK":
            out.checkout_path = get_gateway().checkout_path(p.id)
        else:
            # A link past its time is dead at the gateway: it is not handed out any more (it used to be, with only
            # `pay_url_expires_at` to tell the client not to use it). The expiry itself is still told, so the page can say so.
            live = checkout.usable(p)
            out.pay_url = payload.get("pay_url") if live else None
            meta = payload.get("gateway_meta") or {}
            if live and meta.get("qr_code"):                         # payOS: the VietQR to draw, and who gets the money
                out.qr_code = meta.get("qr_code")
                out.bank = {"bin": meta.get("bin"), "account_number": meta.get("account_number"),
                            "account_name": meta.get("account_name"), "amount": int(meta.get("transfer_amount") or p.amount), "content": meta.get("description")}
            if payload.get("pay_url_expires_at"):
                out.pay_url_expires_at = datetime.fromisoformat(payload["pay_url_expires_at"])
    return out


def refund_states(rows: list[Payment]) -> dict[int, str]:
    """For each row flagged `needs_refund` (money that reached us on a payment that no longer counted): has the workshop
    sent it back yet? The flag itself stays for ever, so without this a page cannot tell money still owed from money returned.
    A refund names the first row of the gateway transaction (FINAL + SHIPPING are paid together)."""
    refunds: dict[int, Payment] = {}
    for r in rows:
        if r.type == PaymentType.REFUND and r.refund_of_id is not None and r.status in (PaymentStatus.PENDING, PaymentStatus.SUCCESS):
            if r.refund_of_id not in refunds or r.status == PaymentStatus.SUCCESS:
                refunds[r.refund_of_id] = r
    out: dict[int, str] = {}
    for p in rows:
        payload = p.gateway_payload or {}
        if p.type == PaymentType.REFUND or not payload.get("needs_refund"):
            continue
        group = payload.get("group_txn")
        first = min((x.id for x in rows if group and (x.gateway_payload or {}).get("group_txn") == group), default=p.id)
        refund = refunds.get(first)
        out[p.id] = "DUE" if refund is None else "DONE" if refund.status == PaymentStatus.SUCCESS else "IN_PROGRESS"
    return out


@router.get("/orders/{order_id}/payments", response_model=list[PaymentOut],
            summary="Các giao dịch thanh toán của đơn (chỉ chủ đơn)")
def list_payments(order_id: int, session: SessionDep, customer: CustomerDep) -> list[PaymentOut]:
    rows = PaymentService(session, customer).list_for_order(order_id)
    states = refund_states(rows)
    out = []
    for p in rows:
        item = payment_out(p)
        item.refund_state = states.get(p.id)
        out.append(item)
    return out


@router.post("/orders/{order_id}/payments/deposit", response_model=PaymentOut, status_code=status.HTTP_201_CREATED,
             summary="FR-17 Bắt đầu đặt cọc (AWAITING_DEPOSIT). Giao dịch MOCK, không chuyển tiền thật",
             responses={409: {"model": ErrorOut, "description": "DEPOSIT_NOT_EXPECTED / DEPOSIT_ALREADY_PAID"}})
def start_deposit(order_id: int, body: StartDepositIn, session: SessionDep, customer: CustomerDep,
                  request: Request) -> PaymentOut:
    svc = PaymentService(session, customer, client_ip(request), request.headers.get("origin"))
    return payment_out(svc.start_deposit(order_id, body.gateway))


@router.post("/payments/{payment_id}/mock-checkout", response_model=WebhookResult,
             summary="Cổng thanh toán MOCK: bấm thanh toán thành công / thất bại (phát webhook có chữ ký)")
def mock_checkout(payment_id: int, body: MockCheckoutIn, session: SessionDep, customer: CustomerDep,
                  request: Request) -> WebhookResult:
    return WebhookResult(**PaymentService(session, customer, client_ip(request)).mock_checkout(payment_id, body.result))


def _json_object(raw: bytes, message: str) -> dict[str, Any]:
    """The JSON object a gateway posted (422 INVALID_WEBHOOK for anything else)."""
    try:
        body = json.loads(raw)
    except ValueError as exc:                       # UnicodeDecodeError is a ValueError too
        raise AppError(422, "INVALID_WEBHOOK", message) from exc
    if not isinstance(body, dict):
        raise AppError(422, "INVALID_WEBHOOK", message)
    return body


@router.post("/webhooks/payments/payos", status_code=status.HTTP_200_OK,
             dependencies=[Depends(rate_limit("payment_webhook", 120, 60))],
             summary="Webhook của payOS (POST JSON có `signature` HMAC-SHA256). Trả 200 cho mọi webhook hợp lệ, kể cả trùng lặp",
             responses={401: {"model": ErrorOut, "description": "INVALID_SIGNATURE"},
                        422: {"model": ErrorOut, "description": "INVALID_WEBHOOK"}})
def payos_webhook(request: Request, session: SessionDep, raw: RawBody) -> dict[str, Any]:
    body = _json_object(raw, "Nội dung webhook không hợp lệ.")
    out = PaymentService(session, None, client_ip(request)).handle_payos_webhook(body)
    return {"success": True, **out}


@router.post("/webhooks/payments/{gateway}", response_model=WebhookResult,
             dependencies=[Depends(rate_limit("payment_webhook", 120, 60))],
             summary="Webhook của cổng thanh toán (xác thực HMAC, idempotent theo txn_id)",
             description="Body JSON do cổng ký; header `X-Signature` = HMAC-SHA256(body). Gửi lại cùng giao dịch "
                         "trả `ALREADY_PROCESSED` và không đổi dữ liệu.",
             responses={401: {"model": ErrorOut, "description": "INVALID_SIGNATURE"},
                        422: {"model": ErrorOut, "description": "PAYMENT_MISMATCH / INVALID_WEBHOOK"}})
def payment_webhook(gateway: PaymentGateway, request: Request, session: SessionDep, body: RawBody,
                    x_signature: Annotated[str | None, Header(alias=SIGNATURE_HEADER)] = None) -> WebhookResult:
    return WebhookResult(**PaymentService(session, None, client_ip(request)).handle_webhook(gateway, body, x_signature))


@router.get("/payments/gateways", response_model=list[GatewayInfo],
            summary="Cổng thanh toán đang dùng được (mode MOCK / SANDBOX / LIVE) để màn thanh toán chỉ hiện cổng đã cấu hình")
def gateways(customer: CustomerDep) -> list[GatewayInfo]:
    return [GatewayInfo(**g) for g in PaymentService.gateways()]


@router.post("/payments/{payment_id}/refresh", response_model=WebhookResult,
             summary="Hỏi cổng thanh toán (VNPay/MoMo) kết quả giao dịch đang PENDING, dùng khi IPN đến trễ hoặc bị mất",
             description="Idempotent. Giao dịch đã xong trả `ALREADY_PROCESSED`; cổng chưa có kết quả cuối trả `IGNORED` + `PENDING`. "
                         "Không dùng cho giao dịch MOCK (409 `NOT_A_REAL_PAYMENT`).",
             responses={409: {"model": ErrorOut, "description": "NOT_A_REAL_PAYMENT"},
                        502: {"model": ErrorOut, "description": "GATEWAY_UNAVAILABLE"}})
def refresh_payment(payment_id: int, session: SessionDep, customer: CustomerDep, request: Request) -> WebhookResult:
    return WebhookResult(**PaymentService(session, customer, client_ip(request)).refresh(payment_id))


@router.get("/webhooks/payments/vnpay/ipn", response_model=VnpayIpnAck,
            dependencies=[Depends(rate_limit("payment_webhook", 120, 60))],
            summary="IPN của VNPay (VNPay gọi GET, query `vnp_*` ký HMAC-SHA512). Luôn trả HTTP 200 + {RspCode, Message}",
            description="`00` thành công · `02` đã xác nhận trước đó · `01` không thấy giao dịch · `04` sai số tiền · "
                        "`97` sai chữ ký (hoặc cổng chưa cấu hình) · `99` dữ liệu không hợp lệ. Đây là nơi duy nhất VNPay cập nhật đơn; "
                        "Return URL chỉ để hiển thị.")
def vnpay_ipn(request: Request, session: SessionDep) -> VnpayIpnAck:
    return VnpayIpnAck(**PaymentService(session, None, client_ip(request)).handle_vnpay_ipn(dict(request.query_params)))


@router.post("/webhooks/payments/momo/ipn", status_code=status.HTTP_204_NO_CONTENT, response_class=Response,
             dependencies=[Depends(rate_limit("payment_webhook", 120, 60))],
             summary="IPN của MoMo (POST JSON có `signature` HMAC-SHA256). Trả 204 khi đã xử lý (kể cả trùng lặp)",
             responses={401: {"model": ErrorOut, "description": "INVALID_SIGNATURE"},
                        422: {"model": ErrorOut, "description": "PAYMENT_MISMATCH / INVALID_WEBHOOK"}})
def momo_ipn(request: Request, session: SessionDep, raw: RawBody) -> Response:
    body = _json_object(raw, "Nội dung IPN không hợp lệ.")
    PaymentService(session, None, client_ip(request)).handle_momo_ipn(body)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
