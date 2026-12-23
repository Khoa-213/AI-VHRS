"""Admin (Phase 5b): system parameters (UC-50), integrations (UC-49), system dashboard (UC-52). FR-51: every change is audited.

Only keys the code actually reads can be edited, each with its own check (a typo'd or out-of-range value would otherwise reach
the business rules). Secrets (gateway keys, SMTP password, GHN token) are NEVER stored in the database nor shown: they stay in
the server's environment; the integrations view only tells whether each one is configured and in which mode.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.account import Account, AuthSession, Role
from app.models.notification import Notification, NotificationChannel
from app.models.ops import Robot
from app.models.order import OrderType
from app.services import audit, writing_order


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SettingError(ValueError):
    pass


def _int(lo: int, hi: int) -> Callable[[Any], int]:
    def check(v: Any) -> int:
        if isinstance(v, bool) or not isinstance(v, int):
            raise SettingError("phải là số nguyên")
        if not lo <= v <= hi:
            raise SettingError(f"phải từ {lo} đến {hi}")
        return v
    check.meta = {"type": "int", "min": lo, "max": hi}      # what the Admin screen needs to draw the right editor
    return check


def _bool(v: Any) -> bool:
    if not isinstance(v, bool):
        raise SettingError("phải là true hoặc false")
    return v


_bool.meta = {"type": "bool"}


def _choice(*options: str) -> Callable[[Any], str]:
    def check(v: Any) -> str:
        if not isinstance(v, str) or v not in options:
            raise SettingError(f"phải là một trong {list(options)}")
        return v
    check.meta = {"type": "choice", "options": list(options)}
    return check


def _day(v: Any) -> str:
    from datetime import date
    try:
        if not isinstance(v, str):
            raise ValueError
        return date.fromisoformat(v.strip()).isoformat()
    except ValueError:
        raise SettingError("phải là ngày dạng YYYY-MM-DD") from None


_day.meta = {"type": "date"}


def _order_types(v: Any) -> list[str]:
    allowed = {t.value for t in OrderType}      # OT-2 unlocked 2026-12-05 (owner; docs/OT2_LEARNED_STYLE_PLAN.md O4)
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise SettingError("phải là danh sách mã loại đơn")
    bad = [x for x in v if x not in allowed]
    if bad:
        raise SettingError(f"chỉ được {sorted(allowed)}; không nhận {bad}")
    return sorted(set(v))


_order_types.meta = {"type": "order_types"}


def _fees(v: Any) -> dict[str, int]:
    keys = {"FLAT_BOX_A5", "FLAT_BOX_A4", "TUBE"}
    if not isinstance(v, dict) or set(v) != keys:
        raise SettingError(f"phải có đủ và chỉ các khoá {sorted(keys)}")
    return {k: _int(0, 1_000_000)(x) for k, x in v.items()}


_fees.meta = {"type": "fees"}


@dataclass(frozen=True)
class Spec:
    check: Callable[[Any], Any]
    default: Any
    label: str


SPECS: dict[str, Spec] = {
    "quotation_valid_days": Spec(_int(1, 60), 7, "Hiệu lực báo giá (ngày, BR-08)"),
    "deposit_deadline_days": Spec(_int(1, 30), 3, "Hạn đặt cọc sau khi duyệt báo giá (ngày)"),
    "accept_reminder_days": Spec(_int(1, 30), 3, "Nhắc nghiệm thu sau (ngày)"),
    "auto_accept_days": Spec(_int(2, 60), 7, "Tự nghiệm thu sau (ngày, FR-28)"),
    "final_payment_remind_days": Spec(_int(1, 60), 3, "Nhắc khách thanh toán phần còn lại sau (ngày)"),
    "final_payment_overdue_days": Spec(_int(1, 180), 7, "Báo Quản lý khi đơn chờ thanh toán cuối quá (ngày)"),
    "pickup_overdue_days": Spec(_int(1, 180), 7, "Báo Quản lý khi đơn chờ khách đến nhận tại xưởng quá (ngày)"),
    "pickup_overdue_remind_days": Spec(_int(1, 30), 1, "Nhắc lại Quản lý khi đơn quá hạn nhận chưa có kết quả liên lạc, mỗi (ngày)"),
    "pickup_cancel_after_contact_days": Spec(_int(1, 180), 7, "Tự huỷ đơn chờ nhận sau khi đã liên lạc được với khách (ngày)"),
    "pickup_cancel_unreachable_days": Spec(_int(1, 180), 3, "Tự huỷ đơn chờ nhận khi không liên lạc được với khách (ngày)"),
    "schedule_early_start_min": Spec(_int(0, 480), 30, "Kỹ thuật viên được chuẩn bị job trước giờ hẹn tối đa (phút)"),
    "schedule_late_remind_min": Spec(_int(5, 240), 15, "Nhắc kỹ thuật viên khi job trễ giờ bắt đầu quá (phút)"),
    "schedule_late_alert_min": Spec(_int(10, 480), 60, "Báo Quản lý khi job trễ giờ bắt đầu quá (phút)"),
    "eta_cancel_threshold_days": Spec(_int(1, 60), 7, "Ngưỡng dời ETA cho huỷ hoàn 100% (ngày, BR-16)"),
    "max_upload_mb": Spec(_int(1, 20), 20, "Dung lượng tối đa mỗi file (MB)"),
    "max_pages_per_order": Spec(_int(1, 50), 10, "Số trang tối đa mỗi đơn"),
    "order_types_enabled": Spec(_order_types, ["OT1_COPY_RESTORE", "OT3_TEMPLATE"], "Loại đơn đang nhận (MSG03)"),
    "fallback_shipping_fees": Spec(_fees, {"FLAT_BOX_A5": 25000, "FLAT_BOX_A4": 30000, "TUBE": 45000},
                                   "Phí ship dự phòng theo kiện (đ)"),
    "image_retention_days": Spec(_int(30, 3650), 90, "Giữ ảnh khách sau khi đơn xong (ngày, BR-23)"),
    "photo_purge_enabled": Spec(_bool, False, "Bật xoá thật ảnh khách quá hạn (BR-23)"),
    # U5: AI assistant of the studio (the provider keys stay in the environment)
    "ai_assistant_enabled": Spec(_bool, True, "Bật trợ lý AI trong studio"),
    "ai_daily_messages_per_customer": Spec(_int(0, 1000), 20, "Số tin nhắn trợ lý AI mỗi khách mỗi ngày"),
    "ai_daily_model_calls": Spec(_int(0, 1_000_000), 300, "Số lần gọi mô hình AI của trợ lý chat mỗi ngày (toàn hệ thống)"),
    "ai_max_tool_calls": Spec(_int(1, 20), 12, "Số thao tác tối đa của trợ lý AI trong một lượt"),
    # 2026-12-09: cost limits on the ESTIMATED cost of every outside AI call (chat, reading photos, photo checks;
    # services/ai/usage.py). The defaults are usage.DEFAULTS.
    "ai_daily_cost_cap_cents": Spec(_int(0, 10_000_000), 150,
                                    "Trần chi phí AI ước tính mỗi ngày cho mọi chức năng AI (cent USD, 0 = không đặt)"),
    "ai_budget_usd_total": Spec(_int(0, 100_000), 30,
                                "Ngân sách AI tổng (USD, 0 = không đặt): chi phí ước tính vượt mức này thì chặn mọi lần gọi AI ngoài"),
    "ai_budget_since": Spec(_day, "2026-12-09", "Ngày bắt đầu tính ngân sách AI (YYYY-MM-DD, giờ Việt Nam)"),
    # V2 Phase E2b: AI reads the customer's OT-1 photos (with consent each time) for the word-region text hints
    # OT-1 v2 (docs/OT1_RECOVERY_V2_PLAN.md, R4): which recovery draws OT-1 sketches; "v2" by default since 2026-11-22
    # (owner), "v1" = the old recovery, kept for rollback
    "ot1_recovery_engine": Spec(_choice("v1", "v2"), "v2",
                                "Bộ phục dựng ảnh OT-1 (v1: cũ; v2: tìm tờ giấy, bỏ dòng kẻ / nếp gấp / mép giấy)"),
    # owner 2026-12-01: an OT-1 photo the recovery cannot restore faithfully (too small, blurred, shaken, pixelated, no
    # writing; app/services/photo_gate.py) stops the order at the order step; off = the reasons are only measured
    # 2026-12-19: what the AI said about a customer's OT-1 photo (the consented check at the upload) steers the recovery
    # (stroke_ai/ai_guide.py). Only for photos checked by the AI, so it does nothing while `photo_ai_check_enabled` is off
    "ot1_ai_guide_enabled": Spec(_bool, True, "Dùng nhận xét của AI về ảnh để chọn cách phục dựng OT-1 (chỉ với ảnh khách đã "
                                              "đồng ý gửi cho AI)"),
    # 2026-12-19: one more call per OT-1 photo, to the provider's IMAGE model (GEMINI_IMAGE_MODEL), which costs several
    # times a reading: a clean picture of the writing, kept beside the photo and used as a map of where strokes are
    # (stroke_ai/ink_hint.py). Does nothing while GEMINI_IMAGE_MODEL is empty or `photo_ai_check_enabled` is off
    "ot1_ai_ink_enabled": Spec(_bool, True, "Nhờ AI vẽ bản mực sạch của ảnh OT-1 để chỉ chỗ có nét nhạt (tốn thêm một lượt "
                                            "gọi model ảnh cho mỗi ảnh; nét chữ vẫn lấy từ ảnh của khách)"),
    "ot1_photo_gate": Spec(_bool, True, "Chặn ảnh không phục dựng được ngay khi khách đặt đơn chép lại (OT-1)"),
    "htr_enabled": Spec(_bool, False, "Bật đọc chữ trên ảnh thư (OT-1) bằng AI để gợi ý chữ cho từng vùng"),
    "htr_daily_pages": Spec(_int(0, 100_000), 50, "Số trang ảnh AI đọc tối đa mỗi ngày (toàn hệ thống)"),
    # owner 2026-12-03: AI looks at photos (services/photo_ai.py, services/quality_ai.py); suggestions only, both count
    # against htr_daily_pages
    "photo_ai_check_enabled": Spec(_bool, False, "Bật AI kiểm tra ảnh khách tải lên (chất lượng ảnh; OT-2: chữ cái và dấu còn thiếu trong mẫu)"),
    "qc_ai_enabled": Spec(_bool, False, "Bật AI kiểm tra ảnh thành phẩm của kỹ thuật viên (chất lượng ảnh, nhãn ảnh, chữ so với nội dung đơn)"),
    # owner 2026-12-23: the order a person writes the strokes in, found by InkSight on the GPU machine (writing_order.py).
    # shadow = jobs run and are recorded, sketches keep their order
    "stroke_order_engine": Spec(_choice("inksight", "shadow", "off"), writing_order.SETTINGS_DEFAULTS["stroke_order_engine"],
                                "Xếp thứ tự nét giống người viết bằng InkSight (inksight: dùng; shadow: chỉ chạy thử và ghi lại; "
                                "off: tắt)"),
    "stroke_order_types": Spec(_order_types, writing_order.SETTINGS_DEFAULTS["stroke_order_types"],
                               "Loại đơn được xếp lại thứ tự nét"),
    "stroke_order_wait_seconds": Spec(_int(0, 600), writing_order.SETTINGS_DEFAULTS["stroke_order_wait_seconds"],
                                      "Chờ máy GPU xếp thứ tự nét tối đa khi chốt phác thảo (giây, tính từ lúc tạo việc)"),
}
TOGGLEABLE_INTEGRATIONS = ("GHN",)        # the only flag of integrations_enabled the code reads


class AdminSystemService:
    def __init__(self, session: Session, admin: Account, ip: str | None = None):
        self.session, self.admin, self.ip = session, admin, ip

    # ---- UC-50 ----
    def _rows(self) -> dict[str, dict[str, Any]]:
        rows = self.session.execute(text("select key, value, updated_by, updated_at from system_settings"))
        return {r.key: {"value": r.value, "updated_by": r.updated_by, "updated_at": r.updated_at} for r in rows}

    def settings(self) -> list[dict[str, Any]]:
        rows = self._rows()
        out = []
        for key, spec in SPECS.items():
            row = rows.get(key)
            out.append({"key": key, "label": spec.label, **getattr(spec.check, "meta", {}),
                        "value": row["value"] if row else spec.default,
                        "is_default": row is None, "updated_by": row["updated_by"] if row else None,
                        "updated_at": row["updated_at"] if row else None})
        return out

    def _current(self, key: str) -> Any:
        row = self._rows().get(key)
        return row["value"] if row else SPECS[key].default

    def set_setting(self, key: str, value: Any, reason: str | None) -> dict[str, Any]:
        spec = SPECS.get(key)
        if spec is None:
            raise AppError(404, "SETTING_NOT_EDITABLE", "Tham số không tồn tại hoặc không được sửa qua API.")
        try:
            value = spec.check(value)
        except SettingError as exc:
            raise AppError(422, "INVALID_SETTING", f"{spec.label}: {exc}.", {"key": key}) from exc
        if key == "accept_reminder_days" and value >= self._current("auto_accept_days"):
            raise AppError(422, "INVALID_SETTING", "Ngày nhắc nghiệm thu phải nhỏ hơn ngày tự nghiệm thu.", {"key": key})
        if key == "auto_accept_days" and value <= self._current("accept_reminder_days"):
            raise AppError(422, "INVALID_SETTING", "Ngày tự nghiệm thu phải lớn hơn ngày nhắc nghiệm thu.", {"key": key})
        old = self._rows().get(key)
        self._write(key, value)
        audit.record(self.session, actor_id=self.admin.id, action="SETTING_UPDATE", entity_type="system_setting",
                     old={"key": key, "value": old["value"] if old else None}, new={"key": key, "value": value},
                     reason=reason, ip=self.ip)
        return next(s for s in self.settings() if s["key"] == key)

    def _write(self, key: str, value: Any) -> None:
        self.session.execute(text("""
            insert into system_settings (key, value, description, updated_by, updated_at)
            values (:k, cast(:v as jsonb), :d, :a, now())
            on conflict (key) do update set value = excluded.value, updated_by = excluded.updated_by, updated_at = now()"""),
            {"k": key, "v": _json(value), "d": SPECS[key].label if key in SPECS else None, "a": self.admin.id})
        self.session.flush()

    # ---- UC-49 ----
    def integrations(self) -> list[dict[str, Any]]:
        from app.integrations import payment_gateway as pg
        s = get_settings()
        flags = self._rows().get("integrations_enabled", {}).get("value") or {}
        # `enabled`: offered to customers now. The Admin's own switch of a gateway is a run-time switch (gateway_*_enabled).
        out = [{"name": g["gateway"], "kind": "PAYMENT", "mode": g["mode"], "configured": g["available"], "toggleable": False,
                "enabled": g["available"] and g["switched_on"]} for g in pg.gateway_availability()]
        out.append({"name": "GHN", "kind": "CARRIER", "mode": s.carrier_mode.upper(),
                    "configured": bool(s.ghn_token and s.ghn_shop_id) or s.carrier_mode == "mock", "toggleable": True,
                    "enabled": bool(flags.get("GHN")) if isinstance(flags, dict) else False})
        out.append({"name": "SMTP", "kind": "EMAIL", "mode": "LIVE" if s.smtp_host else "CONSOLE",
                    "configured": bool(s.smtp_host and (s.smtp_from or s.smtp_user)), "toggleable": False,
                    "enabled": bool(s.smtp_host)})
        out.append({"name": "STORAGE", "kind": "STORAGE", "mode": "SUPABASE",
                    "configured": bool(s.supabase_url and s.supabase_service_key), "toggleable": False,
                    "enabled": bool(s.supabase_url and s.supabase_service_key)})
        from app.integrations.sms import sms_configured, sms_mode_label
        sms_ok = sms_configured()
        out.append({"name": "SMS", "kind": "SMS", "mode": sms_mode_label(), "configured": sms_ok,
                    "toggleable": False, "enabled": sms_ok})               # FR-53 OTP; SMS_MODE + provider keys
        fb = bool((s.firebase_project_id or "").strip())
        out.append({"name": "FIREBASE_PHONE", "kind": "AUTH", "mode": "LIVE", "configured": fb, "toggleable": False,
                    "enabled": fb})                                        # phone proof by Firebase sign-in (2026-11-27)
        out.append({"name": "GOOGLE_LOGIN", "kind": "AUTH", "mode": "LIVE", "configured": bool(s.google_client_id),
                    "toggleable": False, "enabled": bool(s.google_client_id)})
        return out

    # ---- announcements (2026-11-30, third batch)
    ANNOUNCE_ROLES = ("CUSTOMER", "STAFF", "TECHNICAL_STAFF", "MANAGER", "ADMIN")
    # Audit FU-06 (2026-11-30): the e-mails of one announcement go out one after another through the workshop's SMTP account,
    # and a mailbox provider caps a day's mail (a Gmail account: about 500). Above this the announcement is sent in the app
    # only; a chosen limit, not a measured one.
    ANNOUNCE_EMAIL_MAX = 300

    def announce(self, *, title: str, body: str, roles: list[str], email: bool, password: str | None) -> dict[str, Any]:
        """One message from the Admin to every active account of the chosen roles: in the app, and by e-mail when asked.
        It reaches people outside the workshop, so the Admin's own password is typed again (a stolen session must not be able
        to write to every customer)."""
        from app.core.security import verify_password
        from app.models.account import AccountStatus
        from app.services import notifications
        title, body = " ".join(title.split()), body.strip()
        roles = list(dict.fromkeys(r.upper() for r in roles))
        if not roles or any(r not in self.ANNOUNCE_ROLES for r in roles):
            raise AppError(422, "INVALID_AUDIENCE", f"Chọn ít nhất một vai trò nhận trong {list(self.ANNOUNCE_ROLES)}.")
        if len(title) < 3 or len(body) < 5:
            raise AppError(422, "ANNOUNCEMENT_EMPTY", "Thông báo cần tiêu đề (ít nhất 3 ký tự) và nội dung (ít nhất 5 ký tự).")
        if not password or not verify_password(password, self.admin.password_hash):
            audit.record(self.session, actor_id=self.admin.id, action="ANNOUNCEMENT_DENIED", entity_type="system", entity_id=None,
                         reason="sai mật khẩu xác nhận", ip=self.ip)
            self.session.commit()               # keep the trail although the request fails
            raise AppError(403, "PASSWORD_INCORRECT", "Mật khẩu xác nhận không đúng.")
        audience = self._audience(roles)
        if email and len(audience) > self.ANNOUNCE_EMAIL_MAX:
            raise AppError(422, "TOO_MANY_EMAIL_RECIPIENTS", f"Gửi email cho {len(audience)} người vượt giới hạn "
                           f"{self.ANNOUNCE_EMAIL_MAX} email mỗi lần (hộp thư gửi đi bị giới hạn số thư mỗi ngày). Bỏ chọn "
                           "gửi email để chỉ thông báo trong ứng dụng, hoặc chọn ít vai trò hơn.",
                           {"recipients": len(audience), "email_max": self.ANNOUNCE_EMAIL_MAX})
        sent = notifications.broadcast(self.session, audience, title=title, body=body, email=email)
        audit.record(self.session, actor_id=self.admin.id, action="ANNOUNCEMENT_SEND", entity_type="system", entity_id=None,
                     new={"title": title, "body": body, "roles": roles, "email": email, "recipients": sent}, ip=self.ip)
        return {"recipients": sent, "email": email, "roles": roles}

    def _audience(self, roles: list[str]) -> list[int]:
        """The active accounts of these roles. (Tests narrow this to their own accounts: the test database may be the shared
        one, and a test must never write to a real person.)"""
        from app.models.account import AccountStatus
        return list(self.session.scalars(select(Account.id).join(Role, Role.id == Account.role_id).where(
            Account.status == AccountStatus.ACTIVE, Role.code.in_(roles)).order_by(Account.id)))

    def announcement_audience(self, roles: list[str]) -> dict[str, int]:
        """How many active accounts each role has (what the form shows before sending)."""
        from app.models.account import AccountStatus
        rows = self.session.execute(select(Role.code, func.count()).join(Account, Account.role_id == Role.id).where(
            Account.status == AccountStatus.ACTIVE).group_by(Role.code)).all()
        counts = {code: n for code, n in rows}
        return {r: counts.get(r, 0) for r in (roles or self.ANNOUNCE_ROLES)}

    def announcements(self, limit: int = 20) -> list[dict[str, Any]]:
        """What was announced, newest first (read from the audit log: nothing else keeps an announcement as one thing)."""
        from app.models.account import AuditLog
        rows = self.session.execute(select(AuditLog, Account.full_name).outerjoin(Account, Account.id == AuditLog.actor_id)
                                    .where(AuditLog.action == "ANNOUNCEMENT_SEND").order_by(AuditLog.id.desc()).limit(limit)).all()
        return [{"id": log.id, "sent_at": log.created_at, "by_name": name, **{k: (log.new_value or {}).get(k) for k in
                 ("title", "body", "roles", "email", "recipients")}} for log, name in rows]

    def mail_test(self, mailer: Any) -> dict[str, Any]:
        """One test e-mail to the Admin's own address, sent now so that the answer says whether the mail server took it."""
        s = get_settings()
        mode = "LIVE" if s.smtp_host and (s.smtp_from or s.smtp_user) else "CONSOLE"
        error = None
        try:
            mailer.send(self.admin.email, "Email thử từ AI-VHRS",
                        "Xin chào,\n\nĐây là email thử do Admin gửi từ trang Cài đặt để kiểm tra cấu hình gửi thư của hệ thống. "
                        "Bạn không cần làm gì thêm.\n\nXưởng Nét Việt")
        except Exception as exc:                # noqa: BLE001 - the mail server's refusal is the answer
            error = f"{type(exc).__name__}: {exc}"[:300]
        audit.record(self.session, actor_id=self.admin.id, action="MAIL_TEST", entity_type="system", entity_id=None,
                     new={"mode": mode, "sent": error is None, "error": error}, ip=self.ip)
        return {"sent": error is None, "mode": mode, "to": self.admin.email, "error": error}

    def set_integration(self, name: str, enabled: bool, reason: str | None) -> dict[str, Any]:
        name = name.upper()
        if name not in TOGGLEABLE_INTEGRATIONS:
            raise AppError(422, "INTEGRATION_NOT_TOGGLEABLE",
                           "Tích hợp này bật/tắt bằng cấu hình server (khoá, chế độ), không bằng API.", {"name": name})
        row = self.session.execute(text("select value from system_settings where key='integrations_enabled' for update")).first()
        old = dict(row.value) if row and isinstance(row.value, dict) else {}
        new = {**old, name: bool(enabled)}
        self._write("integrations_enabled", new)
        audit.record(self.session, actor_id=self.admin.id, action="INTEGRATION_TOGGLE", entity_type="system_setting",
                     old={"key": "integrations_enabled", name: old.get(name)}, new={"key": "integrations_enabled", name: enabled},
                     reason=reason, ip=self.ip)
        return next(i for i in self.integrations() if i["name"] == name)

    # ---- UC-52 ----
    def dashboard(self) -> dict[str, Any]:
        from app.services import background_jobs
        from app.services.robot_link import hub
        t0 = time.perf_counter()
        self.session.execute(text("select 1"))
        db_ms = round((time.perf_counter() - t0) * 1000, 1)
        now = _now()
        by_role = self.session.execute(select(Role.code, Account.status, func.count()).join(Role, Role.id == Account.role_id)
                                       .group_by(Role.code, Account.status)).all()
        accounts: dict[str, dict[str, int]] = {}
        for role, status, n in by_role:
            accounts.setdefault(role, {})[getattr(status, "value", str(status))] = n
        new_7d = self.session.scalar(select(func.count()).select_from(Account).where(Account.created_at > now - timedelta(days=7)))
        sessions = self.session.scalar(select(func.count()).select_from(AuthSession).where(
            AuthSession.revoked_at.is_(None), AuthSession.expires_at > now))
        robots = self.session.execute(select(Robot.id, Robot.status)).all()
        failed_mail = self.session.scalar(select(func.count()).select_from(Notification).where(
            Notification.channel == NotificationChannel.EMAIL, Notification.sent_at.is_(None),
            Notification.created_at < now - timedelta(minutes=2), Notification.created_at > now - timedelta(days=1)))
        s = get_settings()
        return {
            "generated_at": now, "database_ms": db_ms,
            "accounts": {"by_role": accounts, "new_last_7_days": new_7d or 0, "active_sessions": sessions or 0},
            "robots": {"total": len(robots), "online": sum(1 for r in robots if hub.online(r.id)),
                       "by_status": _count(getattr(r.status, "value", str(r.status)) for r in robots)},
            "integrations": self.integrations(),
            "background_jobs": {"enabled": s.background_jobs_enabled, "interval_seconds": s.background_jobs_interval_seconds,
                                "last_run": background_jobs.last_run(self.session)},
            "notifications": {"emails_failed_last_24h": failed_mail or 0},
            "maintenance": self._maintenance(),
        }

    @staticmethod
    def _maintenance() -> dict[str, Any]:
        from app.core import runtime_switches
        return {"mode": runtime_switches.value("maintenance_mode"), "message": runtime_switches.value("maintenance_message")}


def _count(items) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in items:
        out[x] = out.get(x, 0) + 1
    return out


def _json(v: Any) -> str:
    import json
    return json.dumps(v, ensure_ascii=False)
