"""Switches the Admin changes at run time (owner request 2026-11-30).

Modes and on/off flags used to live in the server's environment only: turning the background jobs on, moving the carrier or
the payment gateways out of their mock mode, or choosing the SMS provider meant editing the environment on Render and
redeploying. Here each of them can be overridden from the Admin screen: the override is a row `runtime.<name>` of
`system_settings`, and `get_settings()` gives the overridden value to every existing reader (`apply`).

What does NOT move here: secrets and endpoints (gateway keys, URLs, tokens). They stay in the environment, never in the
database and never on a screen. A switch can therefore only choose among what the environment is set up for; the Admin
service refuses a mode whose keys are missing or whose endpoints belong to another mode (services/admin_runtime.py).

The overrides are read from the database at most every `TTL_S` seconds per process (one small query), and at once after a
change made through this process. When the database cannot be read the last known values stay; with none, the environment
decides, as before. The store is an object so that tests keep their overrides in memory: the test database may be the
shared one, and a test must never flip a switch of a running deployment.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

log = logging.getLogger("app.runtime")

PREFIX = "runtime."
TTL_S = 5.0                 # how stale another process's change may be
RETRY_AFTER_FAILURE_S = 60.0


def _provider_order(allowed: tuple[str, ...]) -> Callable[[str], str]:
    """'Anthropic, gemini' -> 'anthropic,gemini': names of `allowed`, each once, at least one."""
    def clean(value: str) -> str:
        names = [n.strip().lower() for n in value.split(",") if n.strip()]
        if not names or len(set(names)) != len(names) or any(n not in allowed for n in names):
            raise ValueError(f"phải là danh sách cách nhau bằng dấu phẩy, mỗi tên một lần, trong {list(allowed)}")
        return ",".join(names)
    return clean


_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")


def _model_name(value: str) -> str:
    value = value.strip()
    if not _MODEL_NAME.fullmatch(value):
        raise ValueError("phải là tên mô hình của nhà cung cấp: chữ, số và . _ : / -, tối đa 100 ký tự")
    return value


def _sentence(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("không được để trống (muốn bỏ thì bấm về giá trị máy chủ)")
    return value


@dataclass(frozen=True)
class Switch:
    name: str                       # the Settings attribute it overrides, or a name of its own when `env` is False
    label: str
    options: tuple[str, ...] = ()   # a choice among these; empty with no `span` = on / off
    sensitive: bool = False         # real money, paid messages or a protection taken away: needs the Admin's password and a reason
    env: bool = True                # False: no environment variable behind it, `default` is the value without an override
    default: Any = None
    group: str = "ops"              # where the Admin screen shows it: ops, security, otp, sms, carrier, payment, ai
    span: tuple[int, int] | None = None     # a whole number between these two (2026-11-30, second batch)
    unit: str | None = None         # of a number: minutes, days, seconds, times
    text: int | None = None         # a line of text of at most this many characters (2026-11-30, third batch)
    clean: Callable[[str], str] | None = None   # of a text: normalises it, raises ValueError when it is not acceptable

    @property
    def is_bool(self) -> bool:
        return not self.options and self.span is None and self.text is None

    @property
    def kind(self) -> str:
        return "text" if self.text is not None else "int" if self.span is not None else "choice" if self.options else "bool"

    def check(self, value: Any) -> Any:
        if self.text is not None:
            if not isinstance(value, str) or len(value) > self.text:
                raise ValueError(f"phải là chữ, tối đa {self.text} ký tự")
            return self.clean(value) if self.clean else value.strip()
        if self.span is not None:
            lo, hi = self.span
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                raise ValueError(f"phải là số nguyên từ {lo} đến {hi}")
            return value
        if self.is_bool:
            if not isinstance(value, bool):
                raise ValueError("phải là true hoặc false")
            return value
        if not isinstance(value, str) or value not in self.options:
            raise ValueError(f"phải là một trong {list(self.options)}")
        return value


SWITCHES: dict[str, Switch] = {s.name: s for s in (
    # ---- maintenance (third batch): who is kept out while the system is being worked on. Read at every signed-in request
    # (api/deps.py); robot agents, payment and carrier callbacks and signing in are never kept out.
    Switch("maintenance_mode", "Chế độ bảo trì", ("off", "customers", "all"), sensitive=True, env=False, default="off",
           group="maintenance"),
    Switch("maintenance_message", "Lời nhắn hiện cho người bị chặn khi bảo trì", env=False, default=None, group="maintenance",
           text=300, clean=_sentence),
    # ---- running the system: no money involved
    Switch("background_jobs_enabled", "Chạy tác vụ nền định kỳ (nhắc việc, đơn quá hạn, gửi lại email, dọn ảnh)"),
    Switch("background_jobs_interval_seconds", "Chu kỳ chạy tác vụ nền", span=(60, 86400), unit="seconds"),
    Switch("enable_docs", "Mở trang tài liệu API (/docs, /redoc, /openapi.json)"),
    Switch("phone_reminders_enabled", "Nhắc khách thêm và xác minh số điện thoại"),
    # audit FU-02 (2026-11-30): a switch that can take a protection away asks for the password and a reason like the others
    Switch("motion_validation_required", "Bắt buộc máy chủ tự kiểm quỹ đạo robot trước khi ghi mô phỏng đạt", sensitive=True),
    # ---- signing in (second batch, 2026-11-30): these lived in the environment only
    Switch("max_failed_logins", "Số lần nhập sai mật khẩu liên tiếp thì tạm khoá đăng nhập", group="security", span=(3, 20),
           unit="times", sensitive=True),
    Switch("lockout_minutes", "Thời gian tạm khoá đăng nhập sau khi nhập sai quá số lần", group="security", span=(1, 1440),
           unit="minutes", sensitive=True),
    Switch("access_token_ttl_min", "Thời hạn của access token (phiên tự gia hạn bằng refresh token)", group="security",
           span=(5, 240), unit="minutes", sensitive=True),
    Switch("refresh_token_ttl_days", "Thời hạn một lần đăng nhập (sau đó phải đăng nhập lại)", group="security", span=(1, 90),
           unit="days", sensitive=True),
    Switch("rate_limit_enabled", "Giới hạn tốc độ gọi API theo địa chỉ IP (chống dò mật khẩu, chống spam)", group="security",
           sensitive=True),
    # ---- one-time codes (phone verification, password reset by e-mail)
    Switch("otp_ttl_seconds", "Thời hạn của một mã OTP qua SMS", group="otp", span=(60, 1800), unit="seconds",
           sensitive=True),
    Switch("otp_max_attempts", "Số lần nhập sai một mã OTP thì mã bị huỷ", group="otp", span=(3, 10), unit="times", sensitive=True),
    Switch("otp_resend_seconds", "Thời gian chờ giữa hai lần gửi mã tới cùng một số", group="otp", span=(30, 600), unit="seconds",
           sensitive=True),
    Switch("otp_daily_limit", "Số mã tối đa một số nhận trong 24 giờ", group="otp", span=(1, 20), unit="times", sensitive=True),
    # ---- SMS: a real provider charges for every message
    Switch("sms_mode", "Nhà cung cấp SMS", ("mock", "esms", "speedsms", "speedsms2fa"), sensitive=True, group="sms"),
    Switch("esms_sandbox", "eSMS chạy ở chế độ sandbox (không gửi, không tính tiền)", sensitive=True, group="sms"),
    Switch("sms_text_notifications_enabled", "Gửi SMS văn bản cho khách (báo hạn chót nhận hàng)", sensitive=True, env=False,
           default=False, group="sms"),
    # ---- carrier and payments: real shipments, real money
    Switch("carrier_mode", "Chế độ vận chuyển GHN", ("mock", "sandbox", "live"), sensitive=True, group="carrier"),
    Switch("payment_mode", "Chế độ cổng thanh toán VNPay / MoMo", ("mock", "sandbox", "live"), sensitive=True, group="payment"),
    Switch("allow_test_payments", "Cho phép thanh toán thử (giả lập và sandbox xác nhận được đơn)", sensitive=True,
           group="payment"),
    Switch("payment_expire_minutes", "Thời hạn của một link thanh toán", group="payment", span=(5, 120), unit="minutes"),
    # one gateway taken off the checkout (it is down, or its account is being changed). Only NEW payments are refused:
    # callbacks and reconciliation of payments already started keep working (integrations/payment_gateway.py).
    Switch("gateway_vnpay_enabled", "Nhận thanh toán mới qua VNPay", sensitive=True, env=False, default=True, group="payment"),
    Switch("gateway_momo_enabled", "Nhận thanh toán mới qua MoMo", sensitive=True, env=False, default=True, group="payment"),
    Switch("gateway_payos_enabled", "Nhận thanh toán mới qua payOS (chuyển khoản VietQR)", sensitive=True, env=False,
           default=True, group="payment"),
    # ---- AI assistant: how much runs at once (the daily limits are system settings, the keys stay in the environment)
    Switch("ai_max_concurrent_turns", "Số lượt trợ lý AI chạy cùng lúc trên một tiến trình", group="ai", span=(1, 10),
           unit="times"),
    Switch("ai_turn_deadline_seconds", "Thời gian tối đa cho một lượt trả lời của trợ lý AI", group="ai", span=(30, 300),
           unit="seconds"),
    # which provider answers and with which model (third batch). The keys stay in the environment: a provider without a key
    # is skipped whatever the order says. A paid API: a dearer model costs more, hence the password.
    Switch("llm_provider_order", "Thứ tự nhà cung cấp cho trợ lý AI (thử lần lượt)", sensitive=True, group="ai", text=60,
           clean=_provider_order(("anthropic", "openai", "gemini"))),
    Switch("htr_provider_order", "Thứ tự nhà cung cấp đọc chữ trên ảnh thư", sensitive=True, group="ai", text=60,
           clean=_provider_order(("gemini", "anthropic"))),
    Switch("anthropic_model", "Mô hình Anthropic", sensitive=True, group="ai", text=100, clean=_model_name),
    Switch("openai_model", "Mô hình OpenAI", sensitive=True, group="ai", text=100, clean=_model_name),
    Switch("gemini_model", "Mô hình Gemini", sensitive=True, group="ai", text=100, clean=_model_name),
    # 2026-12-09: how much Gemini thinks before answering. Thinking tokens are billed as output tokens, so a higher level
    # costs more (hence the password). "default" = nothing is sent and the model's own default applies (Gemini 4 Hydrogen:
    # high); "minimal" exists on older Gemini models only (Gemini 4 refuses it and the next provider is tried).
    Switch("gemini_thinking_level_chat", "Mức suy nghĩ (thinking) của Gemini cho trợ lý chat",
           ("default", "minimal", "low", "medium", "high", "xhigh"), sensitive=True, group="ai"),
    Switch("gemini_thinking_level_htr", "Mức suy nghĩ (thinking) của Gemini khi đọc ảnh (đọc chữ, kiểm ảnh khách, kiểm ảnh QC)",
           ("default", "minimal", "low", "medium", "high", "xhigh"), sensitive=True, group="ai"),
    Switch("llm_timeout_seconds", "Thời gian chờ tối đa cho một lần gọi mô hình của trợ lý AI", group="ai", span=(10, 300),
           unit="seconds"),
)}


# ---------------------------------------------------------------------------------------------- where overrides are kept
class Store(Protocol):
    def load(self) -> dict[str, dict[str, Any]]: ...                    # name -> {"value", "updated_by", "updated_at"}
    def save(self, session: Any, name: str, value: Any, admin_id: int | None) -> None: ...
    def delete(self, session: Any, name: str) -> None: ...


class DbStore:
    """Rows `<prefix><name>` of system_settings. `load` uses a connection of its own: it is called outside any request."""

    def __init__(self, prefix: str = PREFIX):
        self.prefix = prefix

    def load(self) -> dict[str, dict[str, Any]]:
        from sqlalchemy import text

        from app.db.session import get_engine
        with get_engine().connect() as c:
            rows = c.execute(text("select key, value, updated_by, updated_at from system_settings where key like :p"),
                             {"p": self.prefix.replace("_", r"\_") + "%"}).all()
        return {r.key[len(self.prefix):]: {"value": r.value, "updated_by": r.updated_by, "updated_at": r.updated_at}
                for r in rows}

    def save(self, session: Any, name: str, value: Any, admin_id: int | None) -> None:
        import json

        from sqlalchemy import text
        label = SWITCHES[name].label if name in SWITCHES else None
        session.execute(text("""
            insert into system_settings (key, value, description, updated_by, updated_at)
            values (:k, cast(:v as jsonb), :d, :a, now())
            on conflict (key) do update set value = excluded.value, updated_by = excluded.updated_by, updated_at = now()"""),
            {"k": self.prefix + name, "v": json.dumps(value), "d": label, "a": admin_id})
        session.flush()

    def delete(self, session: Any, name: str) -> None:
        from sqlalchemy import text
        session.execute(text("delete from system_settings where key = :k"), {"k": self.prefix + name})
        session.flush()


class MemoryStore:
    """Tests: overrides that never reach a database another process may be reading."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    def load(self) -> dict[str, dict[str, Any]]:
        return {k: dict(v) for k, v in self.rows.items()}

    def save(self, session: Any, name: str, value: Any, admin_id: int | None) -> None:
        from datetime import datetime, timezone
        self.rows[name] = {"value": value, "updated_by": admin_id, "updated_at": datetime.now(timezone.utc)}

    def delete(self, session: Any, name: str) -> None:
        self.rows.pop(name, None)


store: Store = DbStore()

_lock = threading.Lock()
_state: dict[str, Any] = {"rows": {}, "values": {}, "at": None, "busy": False, "retry_at": 0.0}


def use_store(new: Store) -> Store:
    """Swap the store (tests) and forget what was read from the old one. Returns the previous store."""
    global store
    old, store = store, new
    invalidate()
    return old


def remember(name: str, value: Any, admin_id: int | None) -> None:
    """A change made by this process is in force here at once (the database row is written in the caller's transaction)."""
    from datetime import datetime, timezone
    _state["rows"] = {**_state["rows"], name: {"value": value, "updated_by": admin_id, "updated_at": datetime.now(timezone.utc)}}
    _state["values"] = {**_state["values"], name: value}


def forget(name: str) -> None:
    _state["rows"] = {k: v for k, v in _state["rows"].items() if k != name}
    _state["values"] = {k: v for k, v in _state["values"].items() if k != name}


def invalidate() -> None:
    """The next reader loads the overrides again (after a change made in this process)."""
    _state["at"] = None
    _state["retry_at"] = 0.0


def _load() -> None:
    try:
        rows = store.load()
        values = {}
        for name, row in rows.items():
            spec = SWITCHES.get(name)
            if spec is None:
                continue
            try:
                values[name] = spec.check(row["value"])
            except ValueError:
                log.warning("runtime switch %s holds an invalid value and is ignored", name)
        _state["rows"], _state["values"], _state["at"] = rows, values, time.monotonic()
    except Exception as exc:                # noqa: BLE001 - no database (a script, a migration on an empty database): the environment decides
        _state["retry_at"] = time.monotonic() + RETRY_AFTER_FAILURE_S
        if _state["at"] is None:
            log.debug("runtime switches not loaded (%s): using the environment", type(exc).__name__)
        else:
            log.warning("runtime switches not refreshed (%s): keeping the last known values", type(exc).__name__)
    finally:
        _state["busy"] = False


def _refresh() -> None:
    """Load the overrides when they are unknown, and renew them in the background when they are older than `TTL_S`.

    Unknown (the first reader of the process, or right after `invalidate`): the caller waits for the load, so a change made
    here is seen by the very next reader. Merely old: a short-lived thread loads them and the caller goes on with what it
    has, because readers include the request middleware on the event loop, which must never wait for a database."""
    now = time.monotonic()
    known = _state["at"] is not None
    if _state["busy"] or now < _state["retry_at"] or (known and now - _state["at"] < TTL_S):
        return
    with _lock:
        if _state["busy"]:
            return
        _state["busy"] = True               # readers that arrive meanwhile (the engine itself calls get_settings) use the old values
    if known:
        threading.Thread(target=_load, name="runtime-switches", daemon=True).start()
    else:
        _load()


def overrides() -> dict[str, Any]:
    """name -> value of the switches that are overridden now."""
    _refresh()
    return _state["values"]


def rows() -> dict[str, dict[str, Any]]:
    """name -> {"value", "updated_by", "updated_at"} as stored (for the Admin screen)."""
    _refresh()
    return _state["rows"]


class _View:
    """The environment's settings with the overridden switches on top. Writing an attribute writes the settings underneath
    (tests patch the settings object), and anything that is not a switch is read from there untouched."""
    __slots__ = ("_base", "_over")

    def __init__(self, base: Any, over: dict[str, Any]):
        object.__setattr__(self, "_base", base)
        object.__setattr__(self, "_over", over)

    def __getattr__(self, name: str) -> Any:
        over = object.__getattribute__(self, "_over")
        if name in over:
            return over[name]
        return getattr(object.__getattribute__(self, "_base"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_base"), name, value)

    def __delattr__(self, name: str) -> None:
        delattr(object.__getattribute__(self, "_base"), name)


def apply(base: Any) -> Any:
    """What `get_settings()` returns: the environment's settings themselves while nothing is overridden."""
    over = {k: v for k, v in overrides().items() if SWITCHES[k].env}
    return _View(base, over) if over else base


def value(name: str) -> Any:
    """The value of a switch that has no environment variable behind it (`env=False`)."""
    spec = SWITCHES[name]
    return overrides().get(name, spec.default)
