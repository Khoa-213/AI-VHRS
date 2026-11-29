"""The Admin's run-time switches (owner request 2026-11-30): see core/runtime_switches.py for what they are.

This is the part that decides who may change one and to what:
* a switch that touches real money or paid messages (`sensitive`) is changed only with the Admin's own password, typed
  again, and a reason of ten characters or more. A stolen session alone cannot move the payment gateways to "mock" and
  confirm orders that were never paid. The other Admins are notified;
* a mode is refused when the environment is not set up for it: its keys are missing, or its endpoints belong to another
  mode. Keys and endpoints stay in the environment, so "live" with the sandbox URL still configured would label test
  payments as real money, the one mistake this screen must not allow;
* every change is an audit row (`RUNTIME_SWITCH_UPDATE` / `RUNTIME_SWITCH_RESET`) with the value before and after.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core import runtime_switches as rs
from app.core.config import env_settings, get_settings
from app.core.errors import AppError
from app.core.security import verify_password
from app.models.account import Account, AccountStatus, RoleCode
from app.services import audit, notifications

REASON_MIN = 10


def _shown(value: Any) -> str:
    return ("bật" if value else "tắt") if isinstance(value, bool) else str(value)


_AI_KEYS = {"anthropic": "anthropic_api_key", "openai": "openai_api_key", "gemini": "gemini_api_key"}


def _keyed(names: list[str]) -> list[str]:
    s = env_settings()
    return [n for n in names if getattr(s, _AI_KEYS[n], None)]


def note(name: str) -> str | None:
    """A line the Admin screen shows under a switch: what the server has for it (never a key itself)."""
    if name in ("llm_provider_order", "htr_provider_order"):
        allowed = ["gemini", "anthropic"] if name == "htr_provider_order" else list(_AI_KEYS)
        have = _keyed(allowed)
        lack = [n for n in allowed if n not in have]
        return (f"Có khoá trên máy chủ: {', '.join(have) or 'chưa có nhà cung cấp nào'}."
                + (f" Chưa có khoá: {', '.join(lack)} (bị bỏ qua dù có trong danh sách)." if lack else ""))
    if name.endswith("_model") and name[:-6] in _AI_KEYS:
        return None if _keyed([name[:-6]]) else "Máy chủ chưa có khoá của nhà cung cấp này: đổi mô hình chưa có tác dụng."
    return None


def unavailable(name: str, value: Any) -> str | None:
    """Why this server cannot run `name` = `value` (None = it can). Read from the environment, never from an override."""
    s = env_settings()
    if name in ("llm_provider_order", "htr_provider_order") and not _keyed(str(value).split(",")):
        return "Không nhà cung cấp nào trong danh sách có khoá trên máy chủ: trợ lý AI sẽ ngừng chạy."
    if name == "sms_mode":
        if value == "esms" and not (s.esms_api_key and s.esms_secret_key and s.esms_brandname):
            return "Chưa có khoá eSMS trong cấu hình máy chủ (ESMS_API_KEY, ESMS_SECRET_KEY, ESMS_BRANDNAME)."
        if value == "speedsms" and not (s.speedsms_access_token and (s.speedsms_sms_type not in (3, 5) or s.speedsms_sender)):
            return "Chưa có khoá SpeedSMS trong cấu hình máy chủ (SPEEDSMS_ACCESS_TOKEN, và SPEEDSMS_SENDER với loại 3 hoặc 5)."
        if value == "speedsms2fa" and not ((s.speedsms_access_token or "").strip() and (s.speedsms_2fa_app_id or "").strip()):
            return "Chưa có khoá SpeedSMS 2FA trong cấu hình máy chủ (SPEEDSMS_ACCESS_TOKEN, SPEEDSMS_2FA_APP_ID)."
    if name == "carrier_mode" and value != "mock":
        if not (s.ghn_token and s.ghn_shop_id):
            return "Chưa có khoá GHN trong cấu hình máy chủ (GHN_TOKEN, GHN_SHOP_ID)."
        test_host = "dev-online-gateway" in (s.ghn_base_url or "")
        if value == "live" and test_host:
            return "Địa chỉ GHN trong cấu hình máy chủ (GHN_BASE_URL) đang là môi trường thử: chưa thể chạy thật."
        if value == "sandbox" and not test_host:
            return "Địa chỉ GHN trong cấu hình máy chủ (GHN_BASE_URL) là môi trường thật: không chạy sandbox trên đó."
    if name == "payment_mode" and value != "mock":
        gateways = []                                   # (name, the endpoint is a test one)
        if s.vnpay_tmn_code and s.vnpay_hash_secret:
            gateways.append(("VNPay", "sandbox" in (s.vnpay_pay_url or "")))
        if s.momo_partner_code and s.momo_access_key and s.momo_secret_key:
            gateways.append(("MoMo", "test-payment" in (s.momo_endpoint or "")))
        if not gateways:
            return "Chưa có khoá VNPay hoặc MoMo trong cấu hình máy chủ. (payOS không phụ thuộc chế độ này.)"
        if value == "live":
            test = [n for n, is_test in gateways if is_test]
            if test:
                return (f"Địa chỉ cổng {', '.join(test)} trong cấu hình máy chủ đang là môi trường thử: chuyển sang tiền thật sẽ "
                        "coi giao dịch thử là tiền thật. Hãy đặt địa chỉ và khoá thật trong cấu hình máy chủ trước.")
        if value == "sandbox":
            real = [n for n, is_test in gateways if not is_test]
            if real:
                return f"Địa chỉ cổng {', '.join(real)} trong cấu hình máy chủ là môi trường thật: không chạy sandbox trên đó."
    return None


class RuntimeSwitchService:
    def __init__(self, session: Session, admin: Account, ip: str | None = None):
        self.session, self.admin, self.ip = session, admin, ip

    # ---- reading
    def _value(self, spec: rs.Switch) -> Any:
        return getattr(get_settings(), spec.name) if spec.env else rs.value(spec.name)

    def _env_value(self, spec: rs.Switch) -> Any:
        return getattr(env_settings(), spec.name) if spec.env else spec.default

    def _item(self, spec: rs.Switch, names: dict[int, str] | None = None) -> dict[str, Any]:
        row = rs.rows().get(spec.name)
        overridden = spec.name in rs.overrides()
        by = row.get("updated_by") if row and overridden else None
        who = (names or {}).get(by) if by else None
        if by and who is None:
            acc = self.session.get(Account, by)
            who = acc.full_name if acc else None
        options = [{"value": o, "available": (why := unavailable(spec.name, o)) is None, "why": why} for o in spec.options]
        span = {"min": spec.span[0], "max": spec.span[1], "unit": spec.unit} if spec.span else {}
        if spec.text is not None:
            span = {"max_length": spec.text, "note": note(spec.name)}
        return {"key": spec.name, "label": spec.label, "group": spec.group, "kind": spec.kind, "options": options, **span,
                "value": self._value(spec), "server_value": self._env_value(spec), "overridden": overridden,
                "sensitive": spec.sensitive, "updated_by_name": who, "updated_at": row.get("updated_at") if row and overridden else None}

    def list(self) -> list[dict[str, Any]]:
        return [self._item(spec) for spec in rs.SWITCHES.values()]

    # ---- changing
    def _spec(self, name: str) -> rs.Switch:
        spec = rs.SWITCHES.get(name)
        if spec is None:
            raise AppError(404, "SWITCH_NOT_FOUND", "Không có công tắc này.")
        return spec

    def _authorise(self, spec: rs.Switch, reason: str | None, password: str | None) -> str | None:
        reason = (reason or "").strip() or None
        if not spec.sensitive:
            return reason
        if reason is None or len(reason) < REASON_MIN:
            raise AppError(422, "REASON_REQUIRED", "Công tắc này liên quan tới tiền thật, tin nhắn tính phí hoặc lớp bảo vệ của "
                           f"hệ thống: hãy ghi lý do (ít nhất {REASON_MIN} ký tự).")
        if not password or not verify_password(password, self.admin.password_hash):
            audit.record(self.session, actor_id=self.admin.id, action="RUNTIME_SWITCH_DENIED", entity_type="system_setting",
                         new={"key": spec.name}, reason="sai mật khẩu xác nhận", ip=self.ip)
            self.session.commit()                       # keep the trail although the request fails
            raise AppError(403, "PASSWORD_INCORRECT", "Mật khẩu xác nhận không đúng.")
        return reason

    def _after(self, spec: rs.Switch, action: str, old: Any, new: Any, reason: str | None) -> dict[str, Any]:
        audit.record(self.session, actor_id=self.admin.id, action=action, entity_type="system_setting",
                     old={"key": spec.name, "value": old}, new={"key": spec.name, "value": new}, reason=reason, ip=self.ip)
        if spec.sensitive:
            others = self.session.scalars(select(Account.id).where(
                Account.status == AccountStatus.ACTIVE, Account.role.has(code=RoleCode.ADMIN.value), Account.id != self.admin.id))
            for account_id in others:
                notifications.notify(self.session, account_id=account_id, order_id=None, msg_code="SWITCH_CHANGED",
                                     label=spec.label, value=_shown(new), by=self.admin.full_name, reason=reason or "")
        event.listen(self.session, "after_commit", lambda _s: rs.invalidate(), once=True)     # re-read what was committed
        return self._item(spec)

    def set(self, name: str, value: Any, reason: str | None, password: str | None) -> dict[str, Any]:
        spec = self._spec(name)
        try:
            value = spec.check(value)
        except ValueError as exc:
            raise AppError(422, "INVALID_SWITCH_VALUE", f"{spec.label}: {exc}.", {"key": name}) from exc
        reason = self._authorise(spec, reason, password)
        why = unavailable(name, value)
        if why is not None:
            raise AppError(409, "SWITCH_NOT_AVAILABLE", why, {"key": name, "value": value})
        old = self._value(spec)
        rs.store.save(self.session, name, value, self.admin.id)
        rs.remember(name, value, self.admin.id)         # this process sees it now; the commit hook re-reads the database
        return self._after(spec, "RUNTIME_SWITCH_UPDATE", old, value, reason)

    def reset(self, name: str, reason: str | None, password: str | None) -> dict[str, Any]:
        """Drop the override: the server's own configuration decides again."""
        spec = self._spec(name)
        reason = self._authorise(spec, reason, password)
        old = self._value(spec)
        rs.store.delete(self.session, name)
        rs.forget(name)
        return self._after(spec, "RUNTIME_SWITCH_RESET", old, self._env_value(spec), reason)
