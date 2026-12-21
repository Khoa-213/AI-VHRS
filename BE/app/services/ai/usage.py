"""What the outside AI providers cost, and the limits on it (owner 2026-12-09; about 30 USD on a paid Gemini account).

Four functions call an outside provider, and each already keeps a row per call:
  chat         the assistant of the studio / of an order      ai_messages (model_calls, tokens, cost_usd, attempts)
  htr_hints    reading the customer's OT-1 photos             htr_readings (tokens, attempts)
  photo_check  AI check of a customer's photo                 htr_readings (same table, attempts[].feature)
  qc_check     AI check of the technician's photo             quality_evaluations (metrics.usage, method ai-photo-check/1)
No schema change: tokens and the estimated cost of every call live in those rows (for the two photo tables in the JSON
they already had: each attempt carries input_tokens / output_tokens / cost_usd).

Every USD figure here is an ESTIMATE: tokens the provider reported times the price list of `llm.prices()`. It ignores the
discount on cached input, so it may be higher than the invoice; a call to a model without a price counts 0 USD and is
reported as `unpriced_calls`. The Billing page of Google AI Studio is the truth.

Limits (system_settings, Admin; 0 = not set):
  ai_budget_usd_total / ai_budget_since   the whole budget and the day it counts from. Spent >= budget: every outside AI
                                          call is refused (503 AI_BUDGET_EXHAUSTED); the forms keep working as when the
                                          AI is unavailable. 50 %, 80 % and 100 % are audited and the Admins notified, once
                                          per budget.
  ai_daily_cost_cap_cents                 the same per Vietnam day, for the four functions together.
The check runs before a call, so the call that crosses a limit still completes: the overshoot is one call at most.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.account import Account, AccountStatus, RoleCode
from app.repositories.catalog import CatalogRepository
from app.services import audit, notifications

log = logging.getLogger("app.ai.usage")

VN = ZoneInfo("Asia/Ho_Chi_Minh")
FEATURES = ("chat", "htr_hints", "photo_check", "qc_check")
THRESHOLDS = (50, 80, 100)
QC_METHOD = "ai-photo-check/1"                  # photo_check.METHOD (not imported: that module pulls in OpenCV)
PHOTO_CONSENT_PREFIX = "Để AI kiểm tra ảnh"     # rows written before attempts carried `feature` (photo_ai.consent_text)
DEFAULTS: dict[str, Any] = {"ai_budget_usd_total": 30, "ai_budget_since": "2026-12-09", "ai_daily_cost_cap_cents": 150}
MAX_REPORT_DAYS = 366
_LOCK_KEY = 0x41494255                          # "AIBU": one transaction at a time records a threshold


def _setting(session: Session, key: str) -> Any:
    return CatalogRepository(session).setting(key, DEFAULTS[key])


def _day_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=VN).astimezone(timezone.utc)


def _today() -> date:
    return datetime.now(VN).date()


def budget(session: Session) -> tuple[float, date]:
    """(budget in USD, 0 = none; the Vietnam day it counts from)."""
    try:
        total = max(0.0, float(_setting(session, "ai_budget_usd_total") or 0))
    except (TypeError, ValueError):
        total = 0.0
    try:
        since = date.fromisoformat(str(_setting(session, "ai_budget_since"))[:10])
    except ValueError:
        since = date.fromisoformat(DEFAULTS["ai_budget_since"])
    return total, since


_SPENT_SQL = text("""
    select coalesce(sum(cost) filter (where at >= :since), 0) as total,
           coalesce(sum(cost) filter (where at >= :today), 0) as today
    from (
        select m.created_at as at, m.cost_usd as cost
          from ai_messages m where m.role = 'ASSISTANT' and m.created_at >= :lo and m.cost_usd is not null
        union all
        select r.created_at, (a->>'cost_usd')::numeric
          from htr_readings r cross join lateral jsonb_array_elements(
                   case when jsonb_typeof(r.attempts) = 'array' then r.attempts else '[]'::jsonb end) a
         where r.created_at >= :lo and a->>'cost_usd' is not null
        union all
        select q.created_at, (q.metrics->'usage'->>'cost_usd')::numeric
          from quality_evaluations q
         where q.created_at >= :lo and q.method = :qc and q.metrics->'usage'->>'cost_usd' is not null
    ) calls""")


def spent(session: Session, since: date) -> tuple[float, float]:
    """(estimated USD since that day, estimated USD today) over the four functions."""
    session.flush()
    a, b = _day_start(since), _day_start(_today())
    row = session.execute(_SPENT_SQL, {"since": a, "today": b, "lo": min(a, b), "qc": QC_METHOD}).one()
    return float(row.total or 0), float(row.today or 0)


def state(session: Session) -> dict[str, Any]:
    total, since = budget(session)
    used, today = spent(session, since)
    try:
        cap = max(0, int(_setting(session, "ai_daily_cost_cap_cents") or 0)) / 100
    except (TypeError, ValueError):
        cap = 0.0
    exhausted = bool(total) and used >= total
    daily = bool(cap) and today >= cap
    return {"budget_usd": total, "since": since.isoformat(), "spent_usd": round(used, 6),
            "remaining_usd": round(max(0.0, total - used), 6) if total else None,
            "percent": round(100 * used / total, 1) if total else None, "exhausted": exhausted,
            "today_spent_usd": round(today, 6), "daily_cap_usd": cap or None, "daily_exhausted": daily,
            "blocked": "TOTAL" if exhausted else "DAILY" if daily else None}


def blocked(session: Session) -> str | None:
    """Why no outside AI call may be made now: "TOTAL" (the budget is spent), "DAILY" (today's cap), or None."""
    return state(session)["blocked"]


def guard(session: Session) -> None:
    """Before any call to an outside AI provider."""
    why = blocked(session)
    if why == "TOTAL":
        raise AppError(503, "AI_BUDGET_EXHAUSTED", "Tính năng AI tạm dừng vì đã dùng hết ngân sách AI. Mọi chức năng khác vẫn "
                       "dùng được bình thường.", {"scope": "TOTAL"})
    if why == "DAILY":
        raise AppError(503, "AI_BUDGET_EXHAUSTED", "Tính năng AI đã hết ngân sách của hôm nay, vui lòng thử lại vào ngày mai. "
                       "Mọi chức năng khác vẫn dùng được bình thường.", {"scope": "DAILY"})


# ------------------------------------------------------------------------------------------------ 50 / 80 / 100 %
def _admin_ids(session: Session) -> list[int]:
    """The active Admins. (Tests narrow this to their own accounts: the test database may hold real people.)"""
    return list(session.scalars(select(Account.id).where(Account.status == AccountStatus.ACTIVE,
                                                         Account.role.has(code=RoleCode.ADMIN.value))))


def _recorded(session: Session, key: dict[str, str]) -> set[int]:
    rows = session.execute(text("""select new_value->>'threshold' from audit_logs
                                   where action = 'AI_BUDGET_THRESHOLD' and new_value->>'since' = :since
                                     and new_value->>'budget_usd' = :budget"""), key).all()
    return {int(r[0]) for r in rows if r[0] is not None}


def thresholds_recorded(session: Session) -> list[int]:
    total, since = budget(session)
    return sorted(_recorded(session, {"since": since.isoformat(), "budget": repr(total)}))


def after_call(session: Session) -> list[int]:
    """After a call was stored: audit and tell the Admins when the spending passes 50 / 80 / 100 % of the budget. Once per
    threshold and budget (a new amount or start day arms them again). Never raises: the customer's answer comes first."""
    try:
        total, since = budget(session)
        if not total:
            return []
        used, _ = spent(session, since)
        due = [t for t in THRESHOLDS if used >= total * t / 100]
        key = {"since": since.isoformat(), "budget": repr(total)}
        if not due or set(due) <= _recorded(session, key):
            return []
        session.execute(text("select pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
        new = sorted(set(due) - _recorded(session, key))      # again under the lock: another request may have written them
        if not new:
            return []
        admins = _admin_ids(session)
        for t in new:
            audit.record(session, actor_id=None, action="AI_BUDGET_THRESHOLD", entity_type="ai_budget", entity_id=None,
                         new={"threshold": t, "since": key["since"], "budget_usd": key["budget"], "spent_usd": round(used, 6)},
                         reason="chi phí AI ước tính chạm ngưỡng ngân sách")
            log.warning("AI budget: %s%% reached (estimated %.4f of %.2f USD since %s)", t, used, total, key["since"])
        top = new[-1]                                         # one message for the highest threshold just passed
        for account_id in admins:
            notifications.notify(session, account_id=account_id, order_id=None, msg_code="AI_BUDGET_THRESHOLD",
                                 percent=top, spent=f"{used:.2f}", budget=f"{total:.2f}", since=key["since"])
        return new
    except Exception:                                         # noqa: BLE001
        log.exception("AI budget thresholds not checked")
        return []


# ---------------------------------------------------------------------------------------------------------- report
_REPORT_SQL = text("""
    with chat as (
        select (m.created_at at time zone 'Asia/Ho_Chi_Minh')::date as day, 'chat' as feature,
               coalesce(m.model_calls, 0) as calls,
               coalesce(m.input_tokens, 0) + coalesce(w.tin, 0) as tin,
               coalesce(m.output_tokens, 0) + coalesce(w.tout, 0) as tout,
               m.cost_usd as cost,
               case when m.cost_usd is null and coalesce(m.model_calls, 0) > 0 then m.model_calls else 0 end as unpriced
          from ai_messages m
          left join lateral (
               select sum((a->>'input_tokens')::bigint) as tin, sum((a->>'output_tokens')::bigint) as tout
                 from jsonb_array_elements(case when jsonb_typeof(m.attempts) = 'array' then m.attempts else '[]'::jsonb end) a
                where a->>'ok' = 'false') w on true
         where m.role = 'ASSISTANT' and m.created_at >= :lo and m.created_at < :hi
    ), photos as (
        select (r.created_at at time zone 'Asia/Ho_Chi_Minh')::date as day,
               coalesce(x.att->0->>'feature',
                        case when r.consent_text like :photo then 'photo_check' else 'htr_hints' end) as feature,
               greatest(jsonb_array_length(x.att), 1) as calls,
               coalesce(w.tin, r.input_tokens, 0) as tin, coalesce(w.tout, r.output_tokens, 0) as tout,
               w.cost as cost,
               case when w.cost is null then greatest(jsonb_array_length(x.att), 1) else 0 end as unpriced
          from htr_readings r
          cross join lateral (select case when jsonb_typeof(r.attempts) = 'array' then r.attempts else '[]'::jsonb end as att) x
          left join lateral (
               select sum((a->>'input_tokens')::bigint) as tin, sum((a->>'output_tokens')::bigint) as tout,
                      sum((a->>'cost_usd')::numeric) as cost
                 from jsonb_array_elements(x.att) a) w on true
         where r.created_at >= :lo and r.created_at < :hi
    ), qc as (
        select (q.created_at at time zone 'Asia/Ho_Chi_Minh')::date as day, 'qc_check' as feature,
               coalesce((q.metrics->'usage'->>'calls')::int, 1) as calls,
               coalesce((q.metrics->'usage'->>'input_tokens')::bigint, (q.metrics->>'input_tokens')::bigint, 0) as tin,
               coalesce((q.metrics->'usage'->>'output_tokens')::bigint, (q.metrics->>'output_tokens')::bigint, 0) as tout,
               (q.metrics->'usage'->>'cost_usd')::numeric as cost,
               case when q.metrics->'usage'->>'cost_usd' is null
                    then coalesce((q.metrics->'usage'->>'calls')::int, 1) else 0 end as unpriced
          from quality_evaluations q
         where q.method = :qc and q.created_at >= :lo and q.created_at < :hi
    )
    select day, feature, sum(calls) as calls, sum(tin) as tin, sum(tout) as tout, coalesce(sum(cost), 0) as cost,
           sum(unpriced) as unpriced
      from (select * from chat union all select * from photos union all select * from qc) u
     group by day, feature order by day, feature""")


def _empty() -> dict[str, Any]:
    return {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "unpriced_calls": 0}


def report(session: Session, date_from: date | None, date_to: date | None) -> dict[str, Any]:
    """Calls, tokens and estimated cost per Vietnam day and function, with the budget's standing. Read-only."""
    from app.services.ai import llm
    today = _today()
    total, since = budget(session)
    date_to = date_to or today
    if date_from is None:            # by default from the day the budget counts from (the last 30 days when that is far back)
        date_from = min(since, date_to) if (date_to - since).days < MAX_REPORT_DAYS else date_to - timedelta(days=29)
    if date_from > date_to:
        raise AppError(422, "INVALID_RANGE", "Ngày bắt đầu phải không sau ngày kết thúc.")
    if (date_to - date_from).days >= MAX_REPORT_DAYS:
        raise AppError(422, "RANGE_TOO_LONG", f"Khoảng xem tối đa {MAX_REPORT_DAYS} ngày.")
    rows = session.execute(_REPORT_SQL, {"lo": _day_start(date_from), "hi": _day_start(date_to + timedelta(days=1)),
                                         "qc": QC_METHOD, "photo": PHOTO_CONSENT_PREFIX + "%"}).all()
    days: list[dict[str, Any]] = []
    by_feature = {f: _empty() for f in FEATURES}
    grand = _empty()
    for r in rows:
        item = {"calls": int(r.calls or 0), "input_tokens": int(r.tin or 0), "output_tokens": int(r.tout or 0),
                "cost_usd": round(float(r.cost or 0), 6), "unpriced_calls": int(r.unpriced or 0)}
        days.append({"date": r.day.isoformat(), "feature": r.feature, **item})
        for acc in (by_feature.setdefault(r.feature, _empty()), grand):
            for k, v in item.items():
                acc[k] = round(acc[k] + v, 6) if k == "cost_usd" else acc[k] + v
    st = state(session)
    st.pop("blocked")
    return {"from": date_from.isoformat(), "to": date_to.isoformat(), "timezone": "Asia/Ho_Chi_Minh", "estimate": True,
            "note": ("Chi phí là ƯỚC TÍNH: số token nhà cung cấp báo nhân với bảng giá cấu hình, không tính giảm giá cache nên có "
                     "thể cao hơn hoá đơn; lần gọi tới mô hình chưa có giá được tính 0 USD và đếm ở unpriced_calls. Số chính "
                     "thức xem ở trang Billing của nhà cung cấp."),
            "prices_usd_per_1m_tokens": {m: {"input": p[0], "output": p[1]} for m, p in sorted(llm.prices().items())},
            "days": days, "totals": {**grand, "by_feature": by_feature},
            "budget": {**st, "thresholds_notified": thresholds_recorded(session)}}
