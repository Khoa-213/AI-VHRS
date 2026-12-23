"""What each notification says (FR-27, Report 3 section 5.3). Pure, no database.

Callers pass an internal code (the SRS's `MSGxx`, or a name for events the SRS does not number) and its parameters; this module
turns it into the stored title / body, the `notification_type` of the database, whether an e-mail goes out as well (only the
messages the SRS marks "Email + in-app": MSG07, 08, 10, 11, 12, 15) and the SRS code kept in `notifications.msg_code`.
Texts are Vietnamese, as the SRS gives them; the app's other languages are not stored.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

VN = timezone(timedelta(hours=7))


@dataclass(frozen=True)
class Message:
    type: str                 # notification_type enum value
    title: str
    body: str
    email: bool               # also send an e-mail (SRS: "Email + in-app")
    msg_code: str | None      # SRS code stored in notifications.msg_code (<= 10 chars)
    collapse: bool = False    # do not stack: skip when the account already has an unread one of this type for the order


def money(v: Any) -> str:
    try:
        n = int(Decimal(str(v)))
    except (InvalidOperation, ValueError, TypeError):
        return str(v)
    return f"{n:,}".replace(",", ".") + "đ"


def day(v: Any) -> str:
    try:
        return date.fromisoformat(str(v)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(v)


def moment(v: Any) -> str:
    try:
        d = datetime.fromisoformat(str(v))
    except ValueError:
        return str(v)
    if d.tzinfo is not None:
        d = d.astimezone(VN)
    return d.strftime("%H:%M %d/%m/%Y")


def _why(p: dict) -> str:
    return f" Lý do: {p['reason']}." if p.get("reason") else ""


_EVENT = {"FORCE_LIMIT": "quá lực", "EMERGENCY_STOP": "dừng khẩn cấp", "SAFETY_STOP": "dừng an toàn"}
_SHIP = {"FAILED": "giao không thành công", "RETURNED": "bị hoàn về", "RETURNING": "đang hoàn về", "LOST": "thất lạc",
         "CANCELLED": "bị huỷ"}

# code -> (type, msg_code, email, collapse, title(p), body(p)); `p` holds the caller's parameters, always with `code`.
_T = tuple[str, str | None, bool, bool, Callable[[dict], str], Callable[[dict], str]]
CATALOG: dict[str, _T] = {
    # ---- customer, SRS 5.3
    "MSG07": ("ORDER_REJECTED", "MSG07", True, False, lambda p: f"Đơn {p['code']} chưa được nhận",
              lambda p: f"Rất tiếc, xưởng chưa thể nhận đơn {p['code']}: {p.get('reason') or 'không có lý do'}."),
    "MSG08": ("QUOTATION_EXPIRED", "MSG08", True, False, lambda p: f"Báo giá đơn {p['code']} đã hết hạn",
              lambda p: f"Báo giá cho đơn {p['code']} đã hết hạn và đơn được hủy."),
    "MSG10": ("QUOTATION_AVAILABLE", "MSG10", True, False, lambda p: f"Đơn {p['code']} đã có báo giá",
              lambda p: f"Đơn {p['code']} đã có phác thảo và báo giá {money(p.get('total'))} (chưa gồm phí giao hàng)."),
    "ETA_POSTPONED": ("ETA_POSTPONED", "MSG11", True, False, lambda p: f"Đơn {p['code']} dời ngày giao",
                      lambda p: f"Thời gian giao dự kiến của đơn {p['code']} được dời sang {day(p.get('eta'))}. "
                                f"Lý do: {p.get('reason') or 'không có'}."),
    "MSG12": ("PRODUCT_COMPLETED", "MSG12", True, False, lambda p: f"Sản phẩm đơn {p['code']} đã hoàn thành",
              lambda p: f"Sản phẩm của đơn {p['code']} đã hoàn thành. Vui lòng xem ảnh và nghiệm thu."),
    "MSG15": ("DELIVERING", "MSG15", True, False, lambda p: f"Đơn {p['code']} đang được giao",
              lambda p: f"Đơn {p['code']} đang được giao. Mã vận đơn: {p.get('waybill') or '-'}."),
    # ---- customer, not numbered by the SRS (in-app only)
    "ETA_CHANGED": ("ETA_POSTPONED", None, False, False, lambda p: f"Đơn {p['code']} đổi ngày giao",
                    lambda p: f"Thời gian giao dự kiến của đơn {p['code']} đổi thành {day(p.get('eta'))}. "
                              f"Lý do: {p.get('reason') or 'không có'}."),
    "DEPOSIT_PAID": ("PAYMENT", None, False, False, lambda p: f"Đã nhận tiền cọc đơn {p['code']}",
                     lambda p: f"Xưởng đã nhận {money(p.get('amount'))} tiền cọc cho đơn {p['code']} và sẽ xếp lịch sản xuất."),
    "FINAL_PAID": ("PAYMENT", None, False, False, lambda p: f"Đã thanh toán đơn {p['code']}",
                   lambda p: f"Xưởng đã nhận khoản thanh toán cuối của đơn {p['code']}."),
    "ORDER_CANCELLED": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Đơn {p['code']} đã huỷ",
                        lambda p: f"Đơn {p['code']} đã được huỷ."
                                  + (f" Số tiền được hoàn: {money(p['refund_amount'])}."
                                     if p.get("refund_amount") not in (None, "0", "0.00", 0) else "")),
    # Money reached us on a payment that no longer counted (a closed link, an order that stopped waiting, a second payment):
    # it is not on the order and will be sent back. E-mailed too: the customer has just paid and may not be in the app.
    "PAYMENT_NOT_APPLIED": ("PAYMENT", "PAY_BACK", True, False, lambda p: f"Khoản tiền của đơn {p['code']} sẽ được hoàn lại",
                            lambda p: f"Xưởng đã nhận {money(p.get('amount'))} cho đơn {p['code']} qua một giao dịch không còn hiệu "
                                      "lực (giao dịch đã đóng, sai số tiền, hoặc đơn không còn chờ khoản này). Khoản tiền này không được tính vào "
                                      "đơn và xưởng sẽ hoàn lại cho bạn. Xưởng có thể liên hệ để xin thông tin tài khoản nhận hoàn."),
    "REFUND_REQUESTED": ("PAYMENT", None, False, False, lambda p: f"Đang hoàn tiền đơn {p['code']}",
                         lambda p: f"Xưởng đang xử lý hoàn {money(p.get('amount'))} cho đơn {p['code']}."),
    "REFUND_SENT": ("PAYMENT", None, False, False, lambda p: f"Đã hoàn tiền đơn {p['code']}",
                    lambda p: f"Xưởng đã hoàn {money(p.get('amount'))} cho đơn {p['code']}."),
    "SHIPMENT_CREATED": ("DELIVERING", None, False, False, lambda p: f"Đơn {p['code']} đã có vận đơn",
                         lambda p: f"Đơn {p['code']} đã được tạo vận đơn {p.get('waybill') or '-'} và chờ hãng tới lấy."),
    "ORDER_COMPLETED": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Đơn {p['code']} đã hoàn tất",
                        lambda p: f"Đơn {p['code']} đã hoàn tất. Cảm ơn bạn đã sử dụng dịch vụ."),
    "DEPOSIT_OVERDUE": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Đơn {p['code']} đã huỷ do quá hạn cọc",
                        lambda p: f"Đơn {p['code']} đã được huỷ vì chưa đặt cọc trong {p.get('days')} ngày sau khi duyệt báo giá."),
    "ACCEPT_REMINDER": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Nhắc nghiệm thu đơn {p['code']}",
                        lambda p: f"Sản phẩm của đơn {p['code']} đang chờ bạn nghiệm thu. Đơn sẽ tự nghiệm thu lúc "
                                  f"{moment(p.get('due_at'))} nếu bạn không phản hồi."),
    # ---- D08 (audit 2026-11-27): an order that waits too long after production
    "FINAL_PAYMENT_REMINDER": ("PAYMENT", None, True, False, lambda p: f"Nhắc thanh toán phần còn lại của đơn {p['code']}",
                               lambda p: f"Sản phẩm của đơn {p['code']} đã xong và đang chờ bạn thanh toán phần còn lại "
                                         f"(đã {p.get('days')} ngày). Vui lòng thanh toán để xưởng giao hàng."),
    "DELIVERY_TO_PICKUP": ("ORDER_STATUS_CHANGED", None, True, False, lambda p: f"Đơn {p['code']}: nhận hàng tại xưởng",
                           lambda p: f"Hãng vận chuyển giao đơn {p['code']} không thành công. Xưởng đang giữ sản phẩm; bạn "
                                     f"vui lòng nhắn xưởng để hẹn giờ đến nhận."),
    "FINAL_PAYMENT_OVERDUE": ("PAYMENT", "PAY_LATE", False, False, lambda p: f"Đơn {p['code']} chờ thanh toán cuối quá lâu",
                              lambda p: f"Đơn {p['code']} đã chờ khách thanh toán phần còn lại {p.get('days')} ngày. Cần "
                                        f"Quản lý quyết định: liên hệ khách hoặc đóng đơn."),
    "PICKUP_OVERDUE": ("ORDER_STATUS_CHANGED", "PICK_LATE", False, False, lambda p: f"Đơn {p['code']} chưa được nhận tại xưởng",
                       lambda p: f"Đơn {p['code']} đã chờ khách đến nhận {p.get('days')} ngày. Quản lý hãy liên hệ khách để xác "
                                 f"minh lại đơn, rồi ghi kết quả liên lạc ở trang đơn."),
    # Told again every `pickup_overdue_remind_days` until a Manager records the contact: a new notification each time, so it
    # comes back to the top of the list (the owner asked to be reminded, not to keep one unread row).
    "PICKUP_OVERDUE_AGAIN": ("ORDER_STATUS_CHANGED", "PICK_LATE", False, False,
                             lambda p: f"Nhắc lại: đơn {p['code']} chưa được nhận tại xưởng",
                             lambda p: f"Đơn {p['code']} đã chờ khách đến nhận {p.get('days')} ngày và chưa có kết quả liên lạc. "
                                       f"Quản lý hãy liên hệ khách rồi ghi kết quả ở trang đơn."),
    # The last day to collect, told to the customer when the Manager records the contact (app + e-mail; an SMS goes with it).
    "PICKUP_LAST_CALL": ("ORDER_STATUS_CHANGED", "PICK_LAST", True, False, lambda p: f"Đơn {p['code']}: hạn chót nhận hàng {moment(p.get('last_day'))}",
                         lambda p: f"Xưởng đã liên hệ với bạn về đơn {p['code']} đang chờ nhận tại xưởng. Vui lòng đến nhận trước "
                                   f"{moment(p.get('last_day'))}. Sau thời điểm này đơn sẽ bị huỷ và không hoàn tiền."),
    "PICKUP_LAST_CALL_UNREACHED": ("ORDER_STATUS_CHANGED", "PICK_LAST", True, False,
                                   lambda p: f"Đơn {p['code']}: hạn chót nhận hàng {moment(p.get('last_day'))}",
                                   lambda p: f"Xưởng đã gọi nhưng chưa liên lạc được với bạn về đơn {p['code']} đang chờ nhận tại "
                                             f"xưởng. Vui lòng đến nhận hoặc liên hệ xưởng trước {moment(p.get('last_day'))}. "
                                             f"Sau thời điểm này đơn sẽ bị huỷ và không hoàn tiền."),
    "PICKUP_EXPIRED": ("ORDER_STATUS_CHANGED", "PICK_EXP", True, False, lambda p: f"Đơn {p['code']} đã huỷ vì quá hạn nhận hàng",
                       lambda p: f"Đơn {p['code']} đã bị huỷ vì không được nhận tại xưởng trước hạn chót xưởng đã thông báo. "
                                 f"Khoản đã thanh toán không được hoàn. Liên hệ xưởng nếu bạn cần hỗ trợ."),
    "PICKUP_EXPIRED_WORKSHOP": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Đơn {p['code']} đã tự huỷ vì quá hạn nhận",
                                lambda p: f"Đơn {p['code']} đã tự huỷ: khách không đến nhận tại xưởng trước hạn chót. Không có khoản "
                                          f"hoàn nào được mở; sản phẩm còn ở xưởng."),
    # An Admin changed a run-time switch that touches real money or paid messages: the other Admins are told.
    "SWITCH_CHANGED": ("SYSTEM", None, False, False, lambda p: f"Cấu hình hệ thống đã đổi: {p.get('label')}",
                       lambda p: f"{p.get('by')} đã đổi \"{p.get('label')}\" thành {p.get('value')}. Lý do: {p.get('reason') or 'không ghi'}."),
    # 2026-12-09: the estimated cost of the outside AI providers passed 50 / 80 / 100 % of the budget (services/ai/usage.py)
    "AI_BUDGET_THRESHOLD": ("SYSTEM", None, False, False,
                            lambda p: (f"Ngân sách AI đã hết ({p.get('percent')}%)" if int(p.get("percent") or 0) >= 100
                                       else f"Chi phí AI đã chạm {p.get('percent')}% ngân sách"),
                            lambda p: (f"Chi phí AI ước tính từ {p.get('since')} là {p.get('spent')} USD trên ngân sách "
                                       f"{p.get('budget')} USD. "
                                       + ("Mọi lần gọi AI ngoài (trợ lý chat, đọc chữ, kiểm ảnh) đang bị chặn cho tới khi tăng "
                                          "ngân sách hoặc đổi ngày bắt đầu tính trong Tham số hệ thống. "
                                          if int(p.get("percent") or 0) >= 100 else "")
                                       + "Đây là số ước tính, hãy đối chiếu với trang Billing của nhà cung cấp.")),
    "MESSAGE": ("NEW_MESSAGE", None, False, True, lambda p: f"Tin nhắn mới về đơn {p['code']}",
                lambda p: f"Bạn có tin nhắn mới về đơn {p['code']}."),
    # ---- OT-2 handwriting styles (2026-12-05): no order; msg_code tells the FE to open My handwriting / the review
    "STYLE_APPROVED": ("SYSTEM", "STYLE_OK", True, False, lambda p: f"Bộ nét \"{p.get('name')}\" đã được duyệt",
                       lambda p: f"Xưởng đã duyệt bộ nét \"{p.get('name')}\" ({p.get('coverage')}% chữ). Khi tạo đơn, chọn nó ở mục "
                                 f"\"Viết bằng\" để robot viết bằng chính nét chữ của bạn."),
    "STYLE_REJECTED": ("SYSTEM", "STYLE_NO", True, False, lambda p: f"Bộ nét \"{p.get('name')}\" cần viết lại",
                       lambda p: f"Xưởng chưa nhận bộ nét \"{p.get('name')}\": {p.get('reason')}. Mở bộ nét để sửa các ô "
                                 f"được nêu rồi gửi lại."),
    # ---- workshop staff (in-app only)
    "MESSAGE_UNCLAIMED": ("NEW_MESSAGE", None, False, True, lambda p: f"Tin nhắn ở đơn chưa có Staff: {p['code']}",
                          lambda p: f"Khách của đơn {p['code']} nhắn tin nhưng đơn chưa có Staff phụ trách."),
    "STYLE_SUBMITTED": ("SYSTEM", "STYLE_SUB", False, False, lambda p: f"Bộ nét mới chờ duyệt: {p.get('name')}",
                        lambda p: f"Khách vừa gửi bộ nét \"{p.get('name')}\" ({p.get('coverage')}% chữ). Xem ở Danh mục > Bộ nét."),
    # msg_code REFUND_DUE: the one workshop notification that opens the refunds desk; every other one opens the order
    "ORPHAN_TO_REFUND": ("PAYMENT", "REFUND_DUE", False, False, lambda p: f"Cần hoàn tiền đơn {p['code']}",
                         lambda p: f"Đơn {p['code']} nhận {money(p.get('amount'))} qua một giao dịch không còn hiệu lực. Khoản này "
                                   "không tính vào đơn: mở trang Hoàn tiền để hoàn cho khách."),
    "REFUND_TO_PROCESS": ("PAYMENT", "REFUND_DUE", False, False, lambda p: f"Cần hoàn tiền đơn {p['code']}",
                          lambda p: f"Đơn {p['code']} đã huỷ, cần hoàn {money(p.get('amount'))} cho khách."),
    "ORDER_READY_TO_DELIVER": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Đơn {p['code']} sẵn sàng giao",
                               lambda p: f"Khách đã thanh toán đủ, đơn {p['code']} sẵn sàng giao."),
    "PRODUCT_ACCEPTED": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Khách nghiệm thu đơn {p['code']}",
                         lambda p: f"Khách đã nghiệm thu sản phẩm của đơn {p['code']}."),
    "PRODUCT_AUTO_ACCEPTED": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Đơn {p['code']} tự nghiệm thu",
                              lambda p: f"Đơn {p['code']} được tự nghiệm thu do khách không phản hồi đúng hạn."),
    "REWRITE_REQUESTED": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Khách yêu cầu viết lại đơn {p['code']}",
                          lambda p: f"Khách yêu cầu viết lại đơn {p['code']} ({p.get('reason_code') or '-'}). Cần xếp lịch lại."),
    "SHIPMENT_PROBLEM": ("SYSTEM", None, False, False, lambda p: f"Vận đơn đơn {p['code']} gặp sự cố",
                         lambda p: f"Vận đơn của đơn {p['code']} {_SHIP.get(str(p.get('status')), str(p.get('status')))}."
                                   + (f" Lý do: {p['reason']}." if p.get("reason") else "")),
    "QC_FAILED": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"QC không đạt: đơn {p['code']}",
                  lambda p: f"Sản phẩm của đơn {p['code']} không đạt QC, cần xếp lịch viết lại."),
    "JOB_ASSIGNED": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Việc mới: đơn {p['code']}",
                     lambda p: f"Bạn được giao viết đơn {p['code']} lúc {moment(p.get('slot_start'))}."),
    "JOB_CANCELLED": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Huỷ việc: đơn {p['code']}",
                      lambda p: f"Đơn {p['code']} đã huỷ, job sản xuất của bạn cho đơn này cũng được huỷ."),
    # 2026-12-23: the slot is enforced (services/slot_guard.py)
    "JOB_UNSCHEDULED": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Gỡ việc: đơn {p['code']}",
                        lambda p: f"Đơn {p['code']} lúc {moment(p.get('slot_start'))} không còn trong lịch của bạn." + _why(p)),
    "JOB_RESCHEDULED": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Đổi lịch: đơn {p['code']}",
                        lambda p: (f"Đơn {p['code']} chuyển từ {moment(p.get('old_start'))} sang {moment(p.get('slot_start'))}."
                                   if p.get("old_start") != p.get("slot_start") else
                                   f"Lịch viết đơn {p['code']} lúc {moment(p.get('slot_start'))} đã được cập nhật.") + _why(p)),
    "JOB_START_LATE": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Trễ giờ bắt đầu: đơn {p['code']}",
                       lambda p: f"Đơn {p['code']} hẹn bắt đầu lúc {moment(p.get('slot_start'))} mà chưa chuẩn bị. Hãy bắt đầu hoặc "
                                 "báo Quản lý."),
    "JOB_START_LATE_MANAGER": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Chưa bắt đầu: đơn {p['code']}",
                               lambda p: f"{p.get('tech')} chưa bắt đầu đơn {p['code']}, hẹn lúc {moment(p.get('slot_start'))}."),
    "JOB_SLOT_MISSED": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Lỡ lịch: đơn {p['code']}",
                        lambda p: f"Đơn {p['code']} của {p.get('tech')}, hẹn lúc {moment(p.get('slot_start'))}, đã lỡ khung giờ. "
                                  "Cần xếp lại lịch."),
    "JOB_SLOT_MISSED_TECH": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Lỡ lịch: đơn {p['code']}",
                             lambda p: f"Khung giờ của đơn {p['code']} ({moment(p.get('slot_start'))}) đã qua. Chờ Quản lý xếp lại lịch."),
    "JOB_OVERRUN": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Quá giờ: đơn {p['code']}",
                    lambda p: f"Robot {p.get('robot')} dự kiến xong đơn {p['code']} khoảng {moment(p.get('expected_end'))}, lịch là "
                              f"{moment(p.get('slot_end'))}."
                              + "".join(f" Đơn {a['code']} ({moment(a['slot_start'])}) bị ảnh hưởng"
                                        + (f", có thể dời sang {moment(a['suggest'])}." if a.get("suggest") else ".")
                                        for a in p.get("affected") or [])),
    "JOB_OFF_SCHEDULE": ("PRODUCTION_STATUS_CHANGED", None, False, False, lambda p: f"Làm ngoài lịch: đơn {p['code']}",
                         lambda p: f"{p.get('tech')} bắt đầu đơn {p['code']} (hẹn {moment(p.get('slot_start'))}) "
                                   + ("sớm hơn lịch." if p.get("early") else "trước một job đến lượt trước.") + _why(p)),
    "JOB_SAFETY_STOP": ("SYSTEM", None, False, False, lambda p: f"Robot dừng an toàn: đơn {p['code']}",
                        lambda p: f"Job của đơn {p['code']} dừng vì {_EVENT.get(str(p.get('event')), str(p.get('event')))}."),
    "RED_ALERT_CLEARED_BY_TECH": ("SYSTEM", None, True, False,
                                  lambda p: f"Kỹ thuật viên đã tự đóng cảnh báo đỏ: robot {p.get('robot')}",
                                  lambda p: f"{p.get('tech')} đã đóng cảnh báo đỏ {p.get('alert_code')} ({p.get('title')}) của robot "
                                            f"{p.get('robot')} lúc {moment(p.get('at'))}"
                                            + (f", job của đơn {p['code']}" if p.get('code') else "")
                                            + f". Ghi chú: {p.get('note')}. Robot được phép chạy lại; kiểm tra lại khi cần."),
    "REVIEW_POSTED": ("SYSTEM", None, False, False, lambda p: f"Khách đánh giá đơn {p['code']}",
                      lambda p: f"Khách đã đánh giá đơn {p['code']}: {p.get('rating')}/5 sao."),
    "ORDER_ASSIGNED": ("ORDER_STATUS_CHANGED", None, False, False, lambda p: f"Bạn được giao đơn {p['code']}",
                       lambda p: f"Quản lý đã giao đơn {p['code']} cho bạn phụ trách."),
    "SNAPSHOT_FAILED": ("SYSTEM", "SNAP_FAIL", False, False, lambda p: f"Đơn {p['code']} đã cọc nhưng chưa khoá được gói sản xuất",
                        lambda p: f"Khách đã đặt cọc đơn {p['code']} nhưng hệ thống không khoá được gói sản xuất "
                                  f"({p.get('reason')}). Đơn chưa xếp lịch được cho tới khi xử lý: kiểm tra phác thảo chốt, "
                                  f"dòng xác thực và khoá ký, rồi xếp lịch lại."),
    "INCIDENT_REPORTED": ("SYSTEM", None, False, False, lambda p: f"Sự cố: đơn {p['code']}",
                          lambda p: f"Kỹ thuật viên báo sự cố khi viết đơn {p['code']}."),
    # Account reminders (services/phone_reminders.py, owner request 2026-11-26); not tied to an order.
    "ADD_PHONE": ("SYSTEM", "PHONE_ADD", False, False, lambda p: "Thêm số điện thoại cho tài khoản",
                  lambda p: "Tài khoản của bạn chưa có số điện thoại. Hãy thêm số ở Tài khoản > Hồ sơ rồi xác minh bằng mã "
                            "SMS, để xưởng liên hệ khi cần và để bạn lấy lại mật khẩu bằng SMS khi quên."),
    "VERIFY_PHONE": ("SYSTEM", "PHONE_VER", False, False, lambda p: "Xác minh số điện thoại",
                     lambda p: f"Số điện thoại {p.get('phone') or 'của bạn'} chưa được xác minh. Vào Tài khoản > Hồ sơ, bấm "
                               "Xác minh và nhập mã 6 số gửi qua SMS. Chỉ số đã xác minh mới dùng được để lấy lại mật khẩu."),
}


def render(code: str, params: dict[str, Any]) -> Message:
    p = {"code": "", **params}
    entry = CATALOG.get(code)
    if entry is None:                                      # an event without a text yet: still reaches the person
        return Message("SYSTEM", f"Cập nhật đơn {p['code']}".strip(), f"Đơn {p['code']} có cập nhật mới ({code}).", False,
                       None)
    type_, msg_code, email, collapse, title, body = entry
    return Message(type_, title(p)[:200], body(p), email, msg_code, collapse)
