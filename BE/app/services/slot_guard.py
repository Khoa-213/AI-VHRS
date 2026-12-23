"""The schedule is binding (owner 2026-12-23). Two parts, on the pure rules of domain/slot_rules.py:

* `check_start`: called by TechnicianJobService.prepare. A job starts inside its window and in the order of its robot's
  schedule; otherwise the technician gives a reason, and an early start must not touch another booking. A missed slot is not
  started at all: the Manager reschedules it.
* `watch`: background job. Reminds the technician of a late job, tells the Manager about a late, a missed and an overrunning one
  (with the jobs it pushes back and a free time for each). It never stops a robot and never moves a job by itself.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain import eta_rules as er
from app.domain import scheduling_rules as sr
from app.domain import slot_rules as sl
from app.models.account import Account
from app.models.ops import ACTIVE_JOB_STATUSES, JobStatus, ProductionJob, Robot
from app.models.order import Order
from app.repositories.catalog import CatalogRepository
from app.repositories.ops import JobRepository
from app.services import audit, notifications

DEFAULT_LEAD_MIN = 60            # earliest start = now + lead (time to prepare paper/pen)
DEFAULT_ETA_BUFFER_DAYS = 2      # finish -> photo -> acceptance -> hand-over margin
MAX_AFFECTED = 3                 # jobs named in one overrun notice


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SlotGuard:
    """The settings read once, and the answers that need them."""

    def __init__(self, session: Session):
        self.session = session
        catalog = CatalogRepository(session)
        try:
            self.cal = sr.WorkCalendar.from_setting(catalog.setting("working_hours"))
        except (ValueError, KeyError, TypeError) as exc:
            raise AppError(503, "WORKING_HOURS_INVALID", "Cấu hình giờ làm việc (working_hours) không hợp lệ.") from exc
        raw = catalog.setting("schedule_params") or {}
        self.params = {"prep_min": sr.DEFAULT_PREP_MIN, "photo_min": sr.DEFAULT_PHOTO_MIN, "lead_min": DEFAULT_LEAD_MIN,
                       "eta_buffer_days": DEFAULT_ETA_BUFFER_DAYS, "eta_delivery_days": er.DEFAULT_DELIVERY_DAYS}
        self.params.update({k: int(v) for k, v in raw.items() if k in self.params})
        d = sl.SlotRules()
        self.rules = sl.SlotRules(early_min=int(catalog.setting("schedule_early_start_min", d.early_min)),
                                  remind_min=int(catalog.setting("schedule_late_remind_min", d.remind_min)),
                                  alert_min=int(catalog.setting("schedule_late_alert_min", d.alert_min)))

    def state(self, job: ProductionJob, now: datetime | None = None) -> str:
        return sl.slot_state(self.rules, now or _now(), status=job.status.value, slot_start=job.slot_start,
                             slot_end=job.slot_end, missed=job.missed_at is not None)

    def expected_end(self, job: ProductionJob, now: datetime | None = None) -> datetime:
        return sl.expected_end(self.cal, now or _now(), status=job.status.value, slot_end=job.slot_end,
                               estimated_min=job.estimated_duration_min, prep_min=self.params["prep_min"],
                               started_at=job.started_at)

    def interval(self, job: ProductionJob, now: datetime | None = None) -> sr.Interval:
        return job.slot_start, self.expected_end(job, now)

    def view(self, job: ProductionJob) -> dict[str, Any]:
        """What the screens show beside a job (JobOut)."""
        now = _now()
        return {"slot_state": self.state(job, now), "expected_end": self.expected_end(job, now),
                "opens_at": self.rules.opens_at(job.slot_start)}


def _code(session: Session, job: ProductionJob) -> str:
    return session.scalar(select(Order.code).where(Order.id == job.order_id)) or ""


# ------------------------------------------------------------------------------------------------ starting a job
def _earlier_waiting(session: Session, guard: SlotGuard, job: ProductionJob, now: datetime) -> list[ProductionJob]:
    """Jobs of the same robot booked before this one and still not started. A missed one waits for the Manager, not for us."""
    rows = session.scalars(select(ProductionJob).where(
        ProductionJob.robot_id == job.robot_id, ProductionJob.id != job.id, ProductionJob.status == JobStatus.SCHEDULED,
        ProductionJob.slot_start < job.slot_start).order_by(ProductionJob.slot_start))
    return [j for j in rows if guard.state(j, now) != "MISSED"]


def check_start(session: Session, job: ProductionJob, reason: str | None, *, tech: Account, ip: str | None = None) -> None:
    """May this SCHEDULED job be prepared now? Raises, or records the exception (and moves the slot of an early start to now, so
    the calendar shows the robot busy while it really is). The caller holds the job's and the robot's row locks."""
    guard, now = SlotGuard(session), _now()
    state = guard.state(job, now)
    if state == "MISSED":
        raise AppError(409, "SLOT_MISSED", "Khung giờ của job đã qua mà chưa bắt đầu. Báo Quản lý xếp lại lịch cho job này.",
                       {"slot_start": job.slot_start.isoformat(), "slot_end": job.slot_end.isoformat()})
    earlier = _earlier_waiting(session, guard, job, now)
    kinds = (["EARLY"] if state == "WAITING" else []) + (["OUT_OF_ORDER"] if earlier else [])
    if not kinds:
        return
    detail = {"kinds": kinds, "slot_start": job.slot_start.isoformat(),
              "opens_at": guard.rules.opens_at(job.slot_start).isoformat(),
              "earlier_jobs": [{"id": j.id, "order_code": _code(session, j), "slot_start": j.slot_start.isoformat()}
                               for j in earlier]}
    new_slot = None
    if "EARLY" in kinds:
        new_slot = (now, sl.after(guard.cal, now, job.estimated_duration_min))
        # told before the reason is asked for: no reason makes room for a job where another one is booked
        for other in session.scalars(select(ProductionJob).where(
                ProductionJob.id != job.id, ProductionJob.status.in_(ACTIVE_JOB_STATUSES),
                or_(ProductionJob.robot_id == job.robot_id, ProductionJob.technician_id == job.technician_id))
                .order_by(ProductionJob.slot_start)):
            if guard.state(other, now) != "MISSED" and sr.overlaps(new_slot, guard.interval(other, now)):
                raise _early_conflict(_code(session, other), other.slot_start)
    if reason is None:
        raise AppError(409, "START_REASON_REQUIRED", "Job này chưa đến giờ hoặc chưa đến lượt. Ghi lý do nếu vẫn cần làm ngay.", detail)
    planned = (job.slot_start, job.slot_end)
    if new_slot is not None:
        sp = session.begin_nested()
        try:
            job.slot_start, job.slot_end = new_slot
            session.flush()
            sp.commit()
        except IntegrityError as exc:                        # the exclusion constraints decide a race with a booking
            sp.rollback()
            if "ex_job_" in str(exc.orig):
                raise _early_conflict("", None) from exc
            raise
    job.start_exception = {"kinds": kinds, "reason": reason, "at": now.isoformat(), "planned_start": planned[0].isoformat(),
                           "planned_end": planned[1].isoformat(), "skipped_job_ids": [j.id for j in earlier]}
    session.flush()
    audit.record(session, actor_id=tech.id, action="JOB_START_OFF_SCHEDULE", entity_type="production_job", entity_id=job.id,
                 old={"slot_start": planned[0].isoformat(), "slot_end": planned[1].isoformat()}, new=job.start_exception,
                 reason=reason, ip=ip)
    notifications.notify(session, account_id=job.scheduled_by, order_id=job.order_id, msg_code="JOB_OFF_SCHEDULE",
                         code=_code(session, job), tech=tech.full_name, early="EARLY" in kinds, reason=reason,
                         slot_start=planned[0].isoformat())


def _early_conflict(code: str, start: datetime | None) -> AppError:
    return AppError(409, "EARLY_START_CONFLICT", "Làm sớm lúc này sẽ lấn vào một job khác của robot hoặc của bạn"
                    + (f" (đơn {code})" if code else "") + ". Làm theo lịch, hoặc nhờ Quản lý đổi lịch.",
                    {"order_code": code, "slot_start": start.isoformat() if start else None})


# ------------------------------------------------------------------------------------------------ the clock
def _affected(session: Session, guard: SlotGuard, job: ProductionJob, now: datetime) -> list[dict[str, Any]]:
    """Waiting jobs of the same robot or technician that this running job pushes back, each with the next free time."""
    end = guard.expected_end(job, now)
    late = timedelta(minutes=guard.rules.remind_min)         # a few minutes are absorbed, nobody is told about them
    waiting = [j for j in session.scalars(select(ProductionJob).where(
        ProductionJob.id != job.id, ProductionJob.status == JobStatus.SCHEDULED, ProductionJob.slot_start < end - late,
        ProductionJob.slot_end > now,
        or_(ProductionJob.robot_id == job.robot_id, ProductionJob.technician_id == job.technician_id))
        .order_by(ProductionJob.slot_start)) if guard.state(j, now) != "MISSED"]
    if not waiting:
        return []
    moved = {j.id for j in waiting}
    others = [j for j in JobRepository(session).busy(since=now) if j.id not in moved]
    placed: list[tuple[ProductionJob, sr.Interval]] = []
    out = []
    for j in waiting[:MAX_AFFECTED]:
        busy = [guard.interval(o, now) for o in others
                if o.technician_id == j.technician_id or (o.robot_id is not None and o.robot_id == j.robot_id)]
        busy += [slot for p, slot in placed if p.technician_id == j.technician_id or p.robot_id == j.robot_id]
        try:
            slot = sr.find_slot(guard.cal, end, j.estimated_duration_min, busy)
        except sr.NoSlotError:
            slot = None
        if slot is not None:
            placed.append((j, slot))
        out.append({"code": _code(session, j), "slot_start": j.slot_start.isoformat(),
                    "suggest": slot[0].isoformat() if slot else None})
    return out


def watch(session: Session, *, order_ids: list[int] | None = None) -> dict[str, int]:
    """Each notice is sent once per job (its timestamp column). Rows held by a request are left for the next turn."""
    guard, now = SlotGuard(session), _now()
    n = {"reminded": 0, "late": 0, "missed": 0, "overrun": 0}
    stmt = select(ProductionJob).where(ProductionJob.status.in_(ACTIVE_JOB_STATUSES), ProductionJob.slot_start < now,
                                       ProductionJob.missed_at.is_(None), ProductionJob.overrun_alerted_at.is_(None))
    if order_ids is not None:
        stmt = stmt.where(ProductionJob.order_id.in_(order_ids or [-1]))
    for job in session.scalars(stmt.order_by(ProductionJob.id).with_for_update(skip_locked=True)).all():
        state, code = guard.state(job, now), _code(session, job)
        tech = session.get(Account, job.technician_id)
        common = {"order_id": job.order_id, "code": code, "tech": tech.full_name if tech else "",
                  "slot_start": job.slot_start.isoformat()}
        if state == "MISSED":
            job.missed_at = now
            notifications.notify(session, account_id=job.scheduled_by, msg_code="JOB_SLOT_MISSED", **common)
            notifications.notify(session, account_id=job.technician_id, msg_code="JOB_SLOT_MISSED_TECH", **common)
            audit.record(session, actor_id=None, action="JOB_SLOT_MISSED", entity_type="production_job", entity_id=job.id,
                         new={"slot_start": job.slot_start.isoformat(), "slot_end": job.slot_end.isoformat()})
            n["missed"] += 1
        elif state == "LATE":
            if job.late_reminded_at is None:
                job.late_reminded_at = now
                notifications.notify(session, account_id=job.technician_id, msg_code="JOB_START_LATE", **common)
                n["reminded"] += 1
            if job.late_alerted_at is None and now >= job.slot_start + timedelta(minutes=guard.rules.alert_min):
                job.late_alerted_at = now
                notifications.notify(session, account_id=job.scheduled_by, msg_code="JOB_START_LATE_MANAGER", **common)
                n["late"] += 1
        elif state in ("RUNNING", "OVERRUN"):
            affected = _affected(session, guard, job, now)
            if state == "OVERRUN" or affected:
                job.overrun_alerted_at = now
                robot = session.get(Robot, job.robot_id) if job.robot_id else None
                notifications.notify(session, account_id=job.scheduled_by, msg_code="JOB_OVERRUN", robot=robot.code if robot else "",
                                     slot_end=job.slot_end.isoformat(), expected_end=guard.expected_end(job, now).isoformat(),
                                     affected=affected, **common)
                n["overrun"] += 1
    return n
