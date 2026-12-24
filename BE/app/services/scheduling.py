"""Production scheduling for the Manager: FR-37 (schedule a job), FR-40 (duration), BR-18 (one job per robot at a
time, robot fits the pen), re-scheduling after a failure or a rewrite request.

Fixed robot assignment (migration 0032, owner decision 2026-11-26): each robot belongs to one technician. The Manager
schedules a job for a TECHNICIAN and a slot; the robot is optional (when given it must be one of that technician's robots),
otherwise the technician picks one of theirs before preparing (`TechnicianService.choose_robot`). A job is only accepted
when the technician has a suitable, available robot that is free in the slot.

The service SUGGESTS robot / technician / slot and lets the Manager confirm or choose differently. It only writes
the schedule (production_jobs + production_status); it never talks to the robot.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.session import set_actor
from app.domain import eta_rules as er
from app.domain import job_rules as jr
from app.domain import scheduling_rules as sr
from app.domain import slot_rules as sl
from app.models.account import Account, AccountStatus, RoleCode
from app.models.catalog import PenType
from app.models.ops import Incident, JobEvent, JobStatus, ProductionJob, Robot, RobotStatus
from app.models.order import Order, OrderStatus, ProductionStatus
from app.repositories.accounts import AccountRepository
from app.repositories.catalog import CatalogRepository
from app.repositories.ops import EventRepository, IncidentRepository, JobRepository, RobotRepository
from app.repositories.orders import OrderRepository
from app.repositories.workshop import SketchRepository
from app.services import audit, notifications
from app.services.eta import EtaService
from app.services.production_snapshot import SnapshotService
from app.services.slot_guard import SlotGuard
from app.services.stock import return_unprepared

SCHEDULABLE = (ProductionStatus.PENDING_SCHEDULE, ProductionStatus.FAILED, ProductionStatus.REWRITE_REQUIRED)
MAX_SUGGESTIONS = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SchedulingService:
    def __init__(self, session: Session, manager: Account, ip: str | None = None):
        self.session, self.manager, self.ip = session, manager, ip
        self.orders = OrderRepository(session)
        self.robots = RobotRepository(session)
        self.jobs = JobRepository(session)
        self.catalog = CatalogRepository(session)
        self.sketches = SketchRepository(session)
        self.accounts = AccountRepository(session)
        self.event_repo = EventRepository(session)
        self.incident_repo = IncidentRepository(session)

    # ------------------------------------------------------------------ configuration
    def _params(self) -> tuple[sr.WorkCalendar, dict[str, int]]:
        guard = SlotGuard(self.session)
        return guard.cal, guard.params

    def config(self) -> dict[str, Any]:
        guard = SlotGuard(self.session)
        cal, p, rules = guard.cal, guard.params, guard.rules
        return {"early_start_min": rules.early_min, "late_remind_min": rules.remind_min, "late_alert_min": rules.alert_min,
                "working_hours": {"days": sorted(cal.days), "start": cal.start.strftime("%H:%M"),
                                  "end": cal.end.strftime("%H:%M"),
                                  "utc_offset_min": int(cal.tz.utcoffset(None).total_seconds() // 60)},
                "eta_buffer_days": p["eta_buffer_days"], "eta_delivery_days": p["eta_delivery_days"], "lead_min": p["lead_min"],
                "slot_step_min": sr.SLOT_STEP_MIN}

    # ------------------------------------------------------------------ queue
    def queue(self, page: int, page_size: int):
        return self.orders.production_queue(production_statuses=list(SCHEDULABLE), offset=(page - 1) * page_size,
                                            limit=page_size)

    def copies_due(self, order: Order) -> int:
        """Copies the next job writes: the whole order, or only the ones that failed QC (0046)."""
        last = self.jobs.latest_not_cancelled(order.id)
        return jr.copies_due(order.quantity, last.status if last else None, last.copies if last else None,
                             last.copies_rejected if last else None)

    def duration_min(self, order: Order) -> int | None:
        sketch = self.sketches.final(order.id)
        if sketch is None or sketch.estimated_writing_sec is None:
            return None
        _, p = self._params()
        return sr.job_minutes(sketch.estimated_writing_sec, self.copies_due(order), p["prep_min"], p["photo_min"])

    # ------------------------------------------------------------------ checks
    def _schedulable_order(self, order_id: int, *, lock: bool = False) -> Order:
        order = self.orders.get(order_id, lock=lock)
        if order is None or order.order_status == OrderStatus.DRAFT:
            raise AppError(404, "ORDER_NOT_FOUND", "Không tìm thấy đơn hàng.")
        if order.order_status != OrderStatus.CONFIRMED or order.production_status not in SCHEDULABLE:
            raise AppError(409, "NOT_SCHEDULABLE", "Đơn không ở trạng thái chờ xếp lịch sản xuất.",
                           {"order_status": order.order_status.value, "production_status": order.production_status.value})
        return order

    def _sketch(self, order: Order):
        sketch = self.sketches.final(order.id)
        if sketch is None or sketch.estimated_writing_sec is None:
            raise AppError(409, "SKETCH_REQUIRED", "Đơn chưa có phác thảo chốt với thời gian viết ước tính.")
        return sketch

    def _pen_category(self, order: Order) -> str | None:
        pen = self.catalog.pen(order.pen_type_id) if order.pen_type_id else None
        return pen.category if pen else None

    def _robot_fits(self, robot: Robot, order: Order) -> bool:
        cats = robot.supported_pen_categories
        return not cats or (self._pen_category(order) in cats)       # no list = any pen (BR-18 assumption)

    def _technician(self, technician_id: int) -> Account:
        acc = self.accounts.get(technician_id)
        if acc is None or acc.role.code != RoleCode.TECHNICAL_STAFF.value or acc.status != AccountStatus.ACTIVE:
            raise AppError(422, "INVALID_TECHNICIAN", "Chỉ giao được cho Technical Staff đang hoạt động.")
        return acc

    def _busy(self, *, exclude_job_id: int | None = None):
        guard, now = SlotGuard(self.session), _now()
        robot_busy: dict[int, list[sr.Interval]] = {}
        tech_busy: dict[int, list[sr.Interval]] = {}
        for j in self.jobs.busy(since=now, exclude_job_id=exclude_job_id):
            slot = guard.interval(j, now)            # a job that runs over holds them until it is done, not until its slot ends
            if j.robot_id is not None:
                robot_busy.setdefault(j.robot_id, []).append(slot)
            tech_busy.setdefault(j.technician_id, []).append(slot)
        return robot_busy, tech_busy

    # ------------------------------------------------------------------ suggestion
    def suggest(self, order_id: int) -> dict[str, Any]:
        order = self._schedulable_order(order_id)
        sketch = self._sketch(order)
        cal, p = self._params()
        minutes = sr.job_minutes(sketch.estimated_writing_sec, self.copies_due(order), p["prep_min"], p["photo_min"])
        earliest = _now() + timedelta(minutes=p["lead_min"])
        robot_busy, tech_busy = self._busy()
        role = self.accounts.role_by_code(RoleCode.TECHNICAL_STAFF.value)
        techs, _ = self.accounts.search(role_id=role.id, status=AccountStatus.ACTIVE, q=None, offset=0, limit=200)
        load = self.jobs.load_by_technician(_now())
        by_id = {t.id: t for t in techs}
        owners = self.robots.owners()
        best: dict[int, tuple] = {}                     # one suggestion per technician: their earliest free, suitable robot
        for robot in self.robots.list(RobotStatus.AVAILABLE):
            t = by_id.get(owners.get(robot.id))         # only robots given to an active technician can be used
            if t is None or not self._robot_fits(robot, order):
                continue
            try:
                slot = sr.find_slot(cal, earliest, minutes, robot_busy.get(robot.id, []) + tech_busy.get(t.id, []))
            except sr.NoSlotError:
                continue
            key = (slot[0], robot.id)
            if t.id not in best or key < best[t.id][0]:
                best[t.id] = (key, slot, robot, t)
        candidates = [(slot, robot, t) for _, slot, robot, t in best.values()]
        candidates.sort(key=lambda c: (c[0][0], load.get(c[2].id, 0), c[1].id))
        eta_buffer = timedelta(days=p["eta_buffer_days"])
        out = []
        for (start, end), robot, tech in candidates[:MAX_SUGGESTIONS]:
            finish_by = (end + eta_buffer).astimezone(cal.tz).date()
            out.append({"robot_id": robot.id, "robot_code": robot.code, "is_simulated": robot.is_simulated,
                        "technician_id": tech.id, "technician_name": tech.full_name, "slot_start": start,
                        "slot_end": end, "finish_by": finish_by,
                        "eta_risk": bool(order.eta and er.eta_from(finish_by, p["eta_delivery_days"]) > order.eta)})
        return {"order_id": order.id, "duration_min": minutes, "writing_sec_per_copy": sketch.estimated_writing_sec,
                "quantity": order.quantity, "copies": self.copies_due(order), "eta": order.eta,
                "pen_category": self._pen_category(order), "stock_warnings": self._stock_warnings(order),
                "suggestions": out}

    def _stock_warnings(self, order: Order) -> list[str]:
        out = []
        paper = self.catalog.paper(order.paper_type_id) if order.paper_type_id else None
        pen = self.catalog.pen(order.pen_type_id) if order.pen_type_id else None
        ink = self.catalog.ink(order.ink_color_id) if order.ink_color_id else None
        if paper and paper.stock_qty < (need := self.copies_due(order)):
            out.append(f"Giấy '{paper.name}' còn {paper.stock_qty}, đơn cần ít nhất {need} tờ.")
        if pen and pen.stock_qty < 1:
            out.append(f"Bút '{pen.name}' đã hết hàng.")
        if ink and ink.stock_qty < 1:
            out.append(f"Mực '{ink.name}' đã hết hàng.")
        return out

    # ------------------------------------------------------------------ scheduling
    def _add_job(self, row: ProductionJob) -> ProductionJob:
        """Insert a job in a savepoint. Two concurrent bookings that collide on an exclusion constraint can deadlock while
        Postgres checks each other's row (V2 Phase I: one got a 500); the loser retries once, which then waits for the other
        and gets the plain overlap error (IntegrityError -> 409 SLOT_CONFLICT)."""
        fields = {c.key: getattr(row, c.key) for c in ProductionJob.__table__.columns if getattr(row, c.key) is not None}
        for attempt in (1, 2):
            sp = self.session.begin_nested()
            try:
                job = self.jobs.add(row if attempt == 1 else ProductionJob(**fields))
                sp.commit()
                return job
            except OperationalError as exc:
                sp.rollback()
                if attempt == 2 or getattr(exc.orig, "sqlstate", None) != "40P01":      # 40P01 = deadlock_detected
                    raise
            except IntegrityError:
                sp.rollback()
                raise
        raise AssertionError("unreachable")

    def _check_robot(self, robot: Robot, order: Order) -> None:
        if robot.status != RobotStatus.AVAILABLE:
            raise AppError(409, "ROBOT_UNAVAILABLE", f"Robot {robot.code} đang {robot.status.value}.")
        if not self._robot_fits(robot, order):
            raise AppError(422, "ROBOT_NOT_SUITABLE", f"Robot {robot.code} không phù hợp loại bút của đơn (BR-18).")

    def schedule(self, order_id: int, *, technician_id: int, slot_start: datetime, robot_id: int | None = None,
                 note: str | None = None, _replacing: ProductionJob | None = None) -> ProductionJob:
        order = self._schedulable_order(order_id, lock=True)
        sketch = self._sketch(order)
        robot = None
        if robot_id is not None:
            robot = self.robots.get(robot_id, lock=True)
            if robot is None:
                raise AppError(404, "ROBOT_NOT_FOUND", "Không tìm thấy robot.")
            self._check_robot(robot, order)
        tech = self._technician(technician_id)
        owned = self.robots.of_technician(tech.id)
        if robot is not None and robot.id not in {r.id for r in owned}:
            raise AppError(422, "ROBOT_NOT_ASSIGNED", f"Robot {robot.code} không được giao cho {tech.full_name}.",
                           {"robot_id": robot.id, "technician_id": tech.id})
        usable = [r for r in owned if r.status == RobotStatus.AVAILABLE and self._robot_fits(r, order)]
        if robot is None and not usable:
            raise AppError(422, "TECHNICIAN_HAS_NO_ROBOT",
                           f"{tech.full_name} chưa được giao robot nào sẵn sàng và phù hợp loại bút của đơn.",
                           {"technician_id": tech.id, "assigned_robots": len(owned)})
        cal, p = self._params()
        if slot_start.tzinfo is None:
            raise AppError(422, "INVALID_SLOT", "slot_start phải có múi giờ.")
        if slot_start < _now() - timedelta(minutes=1):
            raise AppError(422, "SLOT_IN_PAST", "Không thể xếp lịch vào thời điểm đã qua.")
        # The lead time of the suggestions binds a booking by hand too; a job that keeps its time (only its people change) is free
        kept = _replacing is not None and _replacing.slot_start == slot_start
        if not kept and slot_start < _now() + timedelta(minutes=p["lead_min"] - sl.LEAD_GRACE_MIN):
            raise AppError(422, "SLOT_TOO_SOON", f"Cần xếp trước ít nhất {p['lead_min']} phút để kỹ thuật viên kịp chuẩn bị.",
                           {"lead_min": p["lead_min"]})
        if cal.next_open(slot_start) != slot_start.astimezone(cal.tz):
            raise AppError(422, "OUTSIDE_WORKING_HOURS", "Giờ bắt đầu nằm ngoài giờ làm việc của xưởng.")
        copies = self.copies_due(order)
        minutes = sr.job_minutes(sketch.estimated_writing_sec, copies, p["prep_min"], p["photo_min"])
        slot_end = cal.add_working_minutes(slot_start, minutes)
        robot_busy, tech_busy = self._busy(exclude_job_id=_replacing.id if _replacing else None)
        slot = (slot_start, slot_end)
        if robot is not None and any(sr.overlaps(slot, b) for b in robot_busy.get(robot.id, [])):
            raise AppError(409, "SLOT_CONFLICT", f"Robot {robot.code} đã có job trong khung giờ này (BR-18).",
                           {"resource": "robot"})
        if any(sr.overlaps(slot, b) for b in tech_busy.get(tech.id, [])):
            raise AppError(409, "SLOT_CONFLICT", f"{tech.full_name} đã có job trong khung giờ này.",
                           {"resource": "technician"})
        if robot is None and not [r for r in usable if not any(sr.overlaps(slot, b) for b in robot_busy.get(r.id, []))]:
            raise AppError(409, "SLOT_CONFLICT", f"Không robot nào của {tech.full_name} rảnh trong khung giờ này (BR-18).",
                           {"resource": "robot"})

        was_failed = order.production_status == ProductionStatus.FAILED
        prior = self.jobs.previous_outcomes(order.id)
        rewrite = order.production_status == ProductionStatus.REWRITE_REQUIRED or (
            _replacing.is_rewrite if _replacing else JobStatus.REWRITE_REQUIRED in prior)
        if order.production_status in (ProductionStatus.FAILED, ProductionStatus.REWRITE_REQUIRED):
            set_actor(self.session, self.manager.id, "Xếp lại lịch sản xuất")
            order.production_status = ProductionStatus.PENDING_SCHEDULE
            self.session.flush()
        # U1: the job runs the signed snapshot of what the customer approved and paid for, never the live rows
        snapshot = SnapshotService(self.session).issue(order, actor_id=self.manager.id)
        tech_name, robot_code = tech.full_name, robot.code if robot else ""       # read now: after a failed flush the session cannot load anything
        try:
            job = self._add_job(ProductionJob(
                order_id=order.id, sketch_id=sketch.id, robot_id=robot.id if robot else None, technician_id=tech.id,
                scheduled_by=self.manager.id, status=JobStatus.SCHEDULED, is_rewrite=rewrite, copies=copies, slot_start=slot_start,
                slot_end=slot_end, estimated_duration_min=minutes, package_uri=sketch.trajectory_uri,
                package_hash=sketch.content_hash, packaged_at=_now(), snapshot_id=snapshot.id))   # FR-38: the job's package
        except IntegrityError as exc:
            # The checks above read the schedule without a lock on the technician, so a concurrent request can still slip a
            # booking in between; the database's exclusion constraints are the authority and decide here.
            text_ = str(exc.orig)
            if "ex_job_technician_overlap" in text_:
                raise AppError(409, "SLOT_CONFLICT", f"{tech_name} đã có job trong khung giờ này.",
                               {"resource": "technician"}) from exc
            if "ex_job_robot_overlap" in text_:
                raise AppError(409, "SLOT_CONFLICT", f"Robot {robot_code} đã có job trong khung giờ này (BR-18).",
                               {"resource": "robot"}) from exc
            raise
        set_actor(self.session, self.manager.id, note or "Xếp lịch sản xuất")
        order.production_status = ProductionStatus.SCHEDULED
        self.session.flush()
        # BR-15/16: the planned finish + delivery moves the ETA later when needed (a postponement with its reason).
        planned = er.eta_from(er.finish_date(slot_end, p["eta_buffer_days"], cal.tz), p["eta_delivery_days"])
        why = ("Viết lại" if rewrite else "Sự cố, xếp lại lịch" if was_failed else
               "Đổi lịch sản xuất" if _replacing else "Lịch sản xuất")
        EtaService(self.session, self.manager, self.ip).apply(order, planned,
                                                            f"{why}: dự kiến giao {planned.strftime('%d/%m/%Y')}")
        audit.record(self.session, actor_id=self.manager.id, action="JOB_SCHEDULE", entity_type="production_job",
                     entity_id=job.id, new={"order_id": order.id, "robot_id": robot.id if robot else None, "technician_id": tech.id,
                                            "slot_start": slot_start.isoformat(), "slot_end": slot_end.isoformat(),
                                            "is_rewrite": rewrite, "copies": copies}, reason=note, ip=self.ip)
        if _replacing is not None and _replacing.technician_id == tech.id:
            notifications.notify(self.session, account_id=tech.id, order_id=order.id, msg_code="JOB_RESCHEDULED", code=order.code,
                                 old_start=_replacing.slot_start.isoformat(), slot_start=slot_start.isoformat(), reason=note)
        else:
            notifications.notify(self.session, account_id=tech.id, order_id=order.id, msg_code="JOB_ASSIGNED", code=order.code,
                                 slot_start=slot_start.isoformat())
            if _replacing is not None:
                self._tell_removed(_replacing, order, note)
        return job

    def _tell_removed(self, job: ProductionJob, order: Order, reason: str | None) -> None:
        notifications.notify(self.session, account_id=job.technician_id, order_id=order.id, msg_code="JOB_UNSCHEDULED",
                             code=order.code, slot_start=job.slot_start.isoformat(), reason=reason)

    # ------------------------------------------------------------------ change / cancel a planned job
    def _planned_job(self, job_id: int) -> tuple[ProductionJob, Order]:
        job = self.jobs.get(job_id, lock=True)
        if job is None:
            raise AppError(404, "JOB_NOT_FOUND", "Không tìm thấy job.")
        order = self.orders.get(job.order_id, lock=True)
        if job.status != JobStatus.SCHEDULED or order.production_status != ProductionStatus.SCHEDULED:
            raise AppError(409, "JOB_ALREADY_STARTED", "Chỉ đổi được job đang ở trạng thái SCHEDULED, chưa chuẩn bị.")
        return job, order

    def unschedule(self, job_id: int, reason: str) -> ProductionJob:
        job, order = self._planned_job(job_id)
        job.status = JobStatus.CANCELLED
        set_actor(self.session, self.manager.id, reason)
        order.production_status = ProductionStatus.PENDING_SCHEDULE
        self.session.flush()
        return_unprepared(self.session, job, actor_id=self.manager.id, reason=f"huỷ lịch: {reason}", ip=self.ip)   # K1
        audit.record(self.session, actor_id=self.manager.id, action="JOB_UNSCHEDULE", entity_type="production_job",
                     entity_id=job.id, new={"order_id": order.id}, reason=reason, ip=self.ip)
        self._tell_removed(job, order, reason)
        return job

    def reschedule(self, job_id: int, *, robot_id: int | None, technician_id: int | None,
                   slot_start: datetime | None, reason: str) -> ProductionJob:
        old, order = self._planned_job(job_id)
        technician_id = technician_id or old.technician_id
        if robot_id is None and old.robot_id is not None and self.robots.owner_id(old.robot_id) == technician_id:
            robot_id = old.robot_id          # keep the robot already picked while it still belongs to the (new) technician
        slot_start = slot_start or old.slot_start
        old_slot = (old.robot_id, old.technician_id, old.slot_start)
        old.status = JobStatus.CANCELLED
        set_actor(self.session, self.manager.id, reason)
        order.production_status = ProductionStatus.PENDING_SCHEDULE
        self.session.flush()
        return_unprepared(self.session, old, actor_id=self.manager.id, reason=f"đổi lịch: {reason}", ip=self.ip)   # K1
        new = self.schedule(order.id, technician_id=technician_id, robot_id=robot_id, slot_start=slot_start,
                            note=reason, _replacing=old)
        audit.record(self.session, actor_id=self.manager.id, action="JOB_RESCHEDULE", entity_type="production_job",
                     entity_id=new.id, old={"job_id": old.id, "robot_id": old_slot[0],
                                            "technician_id": old_slot[1], "slot_start": old_slot[2].isoformat()},
                     new={"job_id": new.id}, reason=reason, ip=self.ip)
        return new

    # ------------------------------------------------------------------ reads
    def get(self, job_id: int) -> ProductionJob:
        job = self.jobs.get(job_id)
        if job is None:
            raise AppError(404, "JOB_NOT_FOUND", "Không tìm thấy job.")
        return job

    def search(self, **kw):
        return self.jobs.search(**kw)

    def technicians(self) -> list[dict[str, Any]]:
        role = self.accounts.role_by_code(RoleCode.TECHNICAL_STAFF.value)
        rows, _ = self.accounts.search(role_id=role.id, status=AccountStatus.ACTIVE, q=None, offset=0, limit=200)
        load = self.jobs.load_by_technician(_now())
        owners = self.robots.owners()
        robots = {r.id: r for r in self.robots.list()}
        mine: dict[int, list[dict[str, Any]]] = {}
        for rid, tid in owners.items():
            r = robots[rid]
            mine.setdefault(tid, []).append({"id": r.id, "code": r.code, "status": r.status.value,
                                             "supported_pen_categories": r.supported_pen_categories})
        return [{"id": a.id, "full_name": a.full_name, "email": a.email, "active_jobs": load.get(a.id, 0),
                 "robots": sorted(mine.get(a.id, []), key=lambda x: x["code"])} for a in rows]

    # ------------------------------------------------------------------ fixed robot assignment (0032)
    def _robot_jobs(self, robot_id: int, technician_id: int) -> list[int]:
        """Jobs of this technician still planned or running on the robot: a robot is not taken away from under them."""
        rows, _ = self.jobs.search(statuses=[JobStatus.SCHEDULED, JobStatus.PREPARING, JobStatus.WRITING, JobStatus.PAUSED],
                                   robot_id=robot_id, technician_id=technician_id, start=None, end=None, offset=0, limit=50)
        return [j.id for j in rows]

    def assign_robot(self, robot_id: int, technician_id: int) -> Robot:
        robot = self.robots.get(robot_id, lock=True)
        if robot is None:
            raise AppError(404, "ROBOT_NOT_FOUND", "Không tìm thấy robot.")
        tech = self._technician(technician_id)
        current = self.robots.assignment(robot.id, lock=True)
        if current is not None and current.technician_id == tech.id:
            return robot
        if current is not None and (busy := self._robot_jobs(robot.id, current.technician_id)):
            raise AppError(409, "ROBOT_HAS_ACTIVE_JOBS", "Robot đang có job chưa xong của kỹ thuật viên hiện tại; xếp lại các job "
                           "đó (hoặc chờ xong) rồi mới giao robot cho người khác.", {"job_ids": busy})
        old = current.technician_id if current else None
        self.robots.assign(robot.id, tech.id, self.manager.id)
        audit.record(self.session, actor_id=self.manager.id, action="ROBOT_ASSIGN", entity_type="robot", entity_id=robot.id,
                     old={"technician_id": old}, new={"technician_id": tech.id}, ip=self.ip)
        return robot

    def unassign_robot(self, robot_id: int) -> Robot:
        robot = self.robots.get(robot_id, lock=True)
        if robot is None:
            raise AppError(404, "ROBOT_NOT_FOUND", "Không tìm thấy robot.")
        current = self.robots.assignment(robot.id, lock=True)
        if current is None:
            return robot
        if busy := self._robot_jobs(robot.id, current.technician_id):
            raise AppError(409, "ROBOT_HAS_ACTIVE_JOBS", "Robot đang có job chưa xong của kỹ thuật viên; xếp lại các job đó trước.",
                           {"job_ids": busy})
        old = current.technician_id
        self.robots.unassign(robot.id)
        audit.record(self.session, actor_id=self.manager.id, action="ROBOT_UNASSIGN", entity_type="robot", entity_id=robot.id,
                     old={"technician_id": old}, ip=self.ip)
        return robot

    def labels(self, jobs: list[ProductionJob]) -> dict[str, dict[int, str]]:
        return job_labels(self.session, jobs)

    def order_facts(self, jobs: list[ProductionJob]) -> dict[int, tuple[str | None, date | None]]:
        """(pen category, ETA) of each job's order: the schedule screen checks a robot against the pen before booking."""
        rows = self.session.execute(select(Order.id, PenType.category, Order.eta).outerjoin(PenType, PenType.id == Order.pen_type_id)
                                    .where(Order.id.in_({j.order_id for j in jobs})))
        return {oid: (pen, eta) for oid, pen, eta in rows}

    # ------------------------------------------------------------------ job timeline and incidents (Phase 4a, read side)
    def events(self, job_id: int, page: int, page_size: int) -> tuple[list[JobEvent], int]:
        job = self.get(job_id)
        return self.event_repo.for_job(job.id, offset=(page - 1) * page_size, limit=page_size)

    def incident_page(self, *, resolved: bool | None, robot_id: int | None, page: int, page_size: int
                      ) -> tuple[list[Incident], int]:
        return self.incident_repo.search(resolved=resolved, robot_id=robot_id, offset=(page - 1) * page_size,
                                         limit=page_size)

    def resolve_incident(self, incident_id: int, note: str) -> Incident:
        """Close an incident once the cause is dealt with. The robot's status is changed through the robot API."""
        row = self.incident_repo.get(incident_id, lock=True)
        if row is None:
            raise AppError(404, "INCIDENT_NOT_FOUND", "Không tìm thấy sự cố.")
        if row.resolved_at is not None:
            raise AppError(409, "INCIDENT_ALREADY_RESOLVED", "Sự cố đã được đóng.")
        row.resolved_by, row.resolved_at, row.resolution_note = self.manager.id, _now(), note
        self.session.flush()
        audit.record(self.session, actor_id=self.manager.id, action="INCIDENT_RESOLVE", entity_type="incident",
                     entity_id=row.id, new={"robot_id": row.robot_id, "job_id": row.job_id}, reason=note, ip=self.ip)
        return row


def robot_owners(session: Session) -> dict[int, tuple[int, str]]:
    """robot_id -> (technician_id, technician name) for every assigned robot (0032)."""
    accounts = AccountRepository(session)
    out = {}
    for rid, tid in RobotRepository(session).owners().items():
        acc = accounts.get(tid)
        out[rid] = (tid, acc.full_name if acc else "")
    return out


def job_labels(session: Session, jobs: list[ProductionJob]) -> dict[str, dict[int, str]]:
    """Display names for a page of jobs (order code, robot code, technician name)."""
    orders, robots, accounts = OrderRepository(session), RobotRepository(session), AccountRepository(session)
    found = {j.order_id: orders.get(j.order_id) for j in jobs}
    return {"order": {i: o.code for i, o in found.items() if o},
            "robot": {r: robots.get(r).code for r in {j.robot_id for j in jobs} if r is not None},
            "tech": {t: accounts.get(t).full_name for t in {j.technician_id for j in jobs}}}
