"""Data access for payments, robots and production jobs. No business rules."""
from __future__ import annotations  # methods named `list` would otherwise shadow the builtin in later annotations

from datetime import datetime, timezone

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.ops import (ACTIVE_JOB_STATUSES, LIVE_SHIPMENT_STATUSES, Calibration, Carrier, Incident, JobEvent, JobEventType, JobStatus,
                            Payment, PaymentGateway, PaymentStatus, PaymentType, ProductionJob, ProductPhoto, Robot, RobotStatus,
                            Shipment, TechnicianRobot)


class PaymentRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(self, row: Payment) -> Payment:
        self.s.add(row)
        self.s.flush()
        self.s.refresh(row)
        return row

    def get(self, payment_id: int, *, lock: bool = False) -> Payment | None:
        stmt = select(Payment).where(Payment.id == payment_id)
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def by_txn(self, gateway: PaymentGateway, txn_id: str, *, lock: bool = False) -> Payment | None:
        stmt = select(Payment).where(Payment.gateway == gateway, Payment.gateway_txn_id == txn_id)
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def for_order(self, order_id: int) -> list[Payment]:
        return list(self.s.scalars(select(Payment).where(Payment.order_id == order_id)
                                   .order_by(Payment.created_at, Payment.id)))

    def by_group(self, order_id: int, group_txn: str) -> list[Payment]:
        """Rows paid together in one gateway transaction (FINAL + SHIPPING share `gateway_payload.group_txn`)."""
        return list(self.s.scalars(select(Payment).where(
            Payment.order_id == order_id, Payment.gateway_payload["group_txn"].astext == group_txn).order_by(Payment.id)))

    def pending_final(self, order_id: int) -> list[Payment]:
        """Open FINAL / SHIPPING rows (the final payment is one transaction made of these two)."""
        return list(self.s.scalars(select(Payment).where(
            Payment.order_id == order_id, Payment.type.in_((PaymentType.FINAL, PaymentType.SHIPPING)),
            Payment.status == PaymentStatus.PENDING).order_by(Payment.id)))

    def pending(self, order_id: int, ptype: PaymentType) -> list[Payment]:
        return list(self.s.scalars(select(Payment).where(
            Payment.order_id == order_id, Payment.type == ptype, Payment.status == PaymentStatus.PENDING)
            .order_by(Payment.id)))

    def success(self, order_id: int, ptype: PaymentType) -> Payment | None:
        return self.s.scalar(select(Payment).where(
            Payment.order_id == order_id, Payment.type == ptype, Payment.status == PaymentStatus.SUCCESS))

    def paid_rows(self, order_id: int) -> list[Payment]:
        """Money received for the order through its normal payments (deposit, final, shipping)."""
        return list(self.s.scalars(select(Payment).where(
            Payment.order_id == order_id, Payment.type != PaymentType.REFUND, Payment.status == PaymentStatus.SUCCESS)
            .order_by(Payment.id)))

    def refunds(self, *, status: PaymentStatus | None = None, order_id: int | None = None,
                staff_id: int | None = None) -> list[Payment]:
        from app.models.order import Order
        stmt = select(Payment).where(Payment.type == PaymentType.REFUND)
        if status is not None:
            stmt = stmt.where(Payment.status == status)
        if order_id is not None:
            stmt = stmt.where(Payment.order_id == order_id)
        if staff_id is not None:
            stmt = stmt.join(Order, Order.id == Payment.order_id).where(Order.assigned_staff_id == staff_id)
        return list(self.s.scalars(stmt.order_by(Payment.created_at, Payment.id)))

    def live_refund(self, refund_of_id: int, kind: str) -> Payment | None:
        return self.s.scalar(select(Payment).where(
            Payment.type == PaymentType.REFUND, Payment.refund_of_id == refund_of_id,
            Payment.gateway_payload["refund_kind"].astext == kind,
            Payment.status.in_((PaymentStatus.PENDING, PaymentStatus.SUCCESS))))

    def flagged_orphans(self, *, order_id: int | None = None, staff_id: int | None = None) -> list[Payment]:
        """Rows flagged `needs_refund` (money that reached us for a payment that no longer counted)."""
        from app.models.order import Order
        stmt = select(Payment).where(Payment.type != PaymentType.REFUND,
                                     Payment.gateway_payload["needs_refund"].astext == "true")
        if order_id is not None:
            stmt = stmt.where(Payment.order_id == order_id)
        if staff_id is not None:
            stmt = stmt.join(Order, Order.id == Payment.order_id).where(Order.assigned_staff_id == staff_id)
        return list(self.s.scalars(stmt.order_by(Payment.id)))


class RobotRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(self, row: Robot) -> Robot:
        self.s.add(row)
        self.s.flush()
        self.s.refresh(row)
        return row

    def get(self, robot_id: int, *, lock: bool = False) -> Robot | None:
        stmt = select(Robot).where(Robot.id == robot_id)
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def by_code(self, code: str) -> Robot | None:
        return self.s.scalar(select(Robot).where(Robot.code == code))

    def list(self, status: RobotStatus | None = None) -> list[Robot]:
        stmt = select(Robot).order_by(Robot.code)
        if status is not None:
            stmt = stmt.where(Robot.status == status)
        return list(self.s.scalars(stmt))

    # ---- fixed assignment (migration 0032)
    def assignment(self, robot_id: int, *, lock: bool = False) -> TechnicianRobot | None:
        stmt = select(TechnicianRobot).where(TechnicianRobot.robot_id == robot_id)
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def owner_id(self, robot_id: int) -> int | None:
        return self.s.scalar(select(TechnicianRobot.technician_id).where(TechnicianRobot.robot_id == robot_id))

    def owners(self) -> dict[int, int]:
        """robot_id -> technician_id for every assigned robot."""
        return {r: t for r, t in self.s.execute(select(TechnicianRobot.robot_id, TechnicianRobot.technician_id)).all()}

    def of_technician(self, technician_id: int, status: RobotStatus | None = None) -> list[Robot]:
        stmt = (select(Robot).join(TechnicianRobot, TechnicianRobot.robot_id == Robot.id)
                .where(TechnicianRobot.technician_id == technician_id).order_by(Robot.code))
        if status is not None:
            stmt = stmt.where(Robot.status == status)
        return list(self.s.scalars(stmt))

    def assign(self, robot_id: int, technician_id: int, by: int) -> TechnicianRobot:
        row = self.assignment(robot_id, lock=True)
        if row is None:
            row = TechnicianRobot(robot_id=robot_id, technician_id=technician_id, assigned_by=by)
            self.s.add(row)
        else:
            row.technician_id, row.assigned_by, row.assigned_at = technician_id, by, datetime.now(timezone.utc)
        self.s.flush()
        self.s.refresh(row)
        return row

    def unassign(self, robot_id: int) -> bool:
        row = self.assignment(robot_id, lock=True)
        if row is None:
            return False
        self.s.delete(row)
        self.s.flush()
        return True


class JobRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(self, row: ProductionJob) -> ProductionJob:
        self.s.add(row)
        self.s.flush()
        self.s.refresh(row)
        return row

    def get(self, job_id: int, *, lock: bool = False) -> ProductionJob | None:
        stmt = select(ProductionJob).where(ProductionJob.id == job_id)
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def for_order(self, order_id: int) -> list[ProductionJob]:
        return list(self.s.scalars(select(ProductionJob).where(ProductionJob.order_id == order_id)
                                   .order_by(ProductionJob.id)))

    def written_pages(self, order_id: int) -> int | None:
        """Sheets per copy of the last finished job (recorded when it reached WRITTEN), for the parcel's weight."""
        payload = self.s.execute(select(JobEvent.payload).join(ProductionJob, ProductionJob.id == JobEvent.job_id).where(
            ProductionJob.order_id == order_id, JobEvent.event_type == JobEventType.WRITTEN)
            .order_by(JobEvent.id.desc()).limit(1)).scalar()
        try:
            return max(int(payload["stock"]["pages"]), 1)
        except (KeyError, TypeError, ValueError):
            return None

    def active_for_order(self, order_id: int) -> ProductionJob | None:
        return self.s.scalar(select(ProductionJob).where(ProductionJob.order_id == order_id,
                                                         ProductionJob.status.in_(ACTIVE_JOB_STATUSES)))

    def latest_in(self, order_id: int, statuses: tuple[JobStatus, ...], *, lock: bool = False) -> ProductionJob | None:
        stmt = (select(ProductionJob).where(ProductionJob.order_id == order_id, ProductionJob.status.in_(statuses))
                .order_by(ProductionJob.id.desc()).limit(1))
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def latest_not_cancelled(self, order_id: int) -> ProductionJob | None:
        return self.s.scalar(select(ProductionJob).where(
            ProductionJob.order_id == order_id, ProductionJob.status != JobStatus.CANCELLED)
            .order_by(ProductionJob.id.desc()).limit(1))

    def previous_outcomes(self, order_id: int) -> set[JobStatus]:
        return set(self.s.scalars(select(ProductionJob.status).where(ProductionJob.order_id == order_id)))

    @staticmethod
    def _occupies(since: datetime):
        """Planned after `since`, or in progress whatever its slot says: a job that runs over still holds its robot (2026-12-23)."""
        return or_(ProductionJob.status.in_((JobStatus.PREPARING, JobStatus.WRITING, JobStatus.PAUSED)),
                   and_(ProductionJob.status == JobStatus.SCHEDULED, ProductionJob.slot_end > since))

    def busy(self, *, since: datetime, exclude_job_id: int | None = None) -> list[ProductionJob]:
        """Active jobs that occupy their robot and technician after `since` (see `_occupies`)."""
        stmt = select(ProductionJob).where(self._occupies(since))
        if exclude_job_id is not None:
            stmt = stmt.where(ProductionJob.id != exclude_job_id)
        return list(self.s.scalars(stmt))

    def future_for_robot(self, robot_id: int, since: datetime) -> list[ProductionJob]:
        return list(self.s.scalars(select(ProductionJob).where(
            ProductionJob.robot_id == robot_id, self._occupies(since)).order_by(ProductionJob.slot_start)))

    def search(self, *, statuses: list[JobStatus] | None, robot_id: int | None, technician_id: int | None,
               start: datetime | None, end: datetime | None, offset: int, limit: int
               ) -> tuple[list[ProductionJob], int]:
        stmt = select(ProductionJob)
        if statuses:
            stmt = stmt.where(ProductionJob.status.in_(statuses))
        if robot_id is not None:
            stmt = stmt.where(ProductionJob.robot_id == robot_id)
        if technician_id is not None:
            stmt = stmt.where(ProductionJob.technician_id == technician_id)
        if start is not None:
            stmt = stmt.where(ProductionJob.slot_end > start)
        if end is not None:
            stmt = stmt.where(ProductionJob.slot_start < end)
        total = self.s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = list(self.s.scalars(stmt.order_by(ProductionJob.slot_start, ProductionJob.id)
                                   .offset(offset).limit(limit)))
        return rows, total

    def load_by_technician(self, since: datetime) -> dict[int, int]:
        rows = self.s.execute(select(ProductionJob.technician_id, func.count()).where(
            self._occupies(since)).group_by(ProductionJob.technician_id)).all()
        return {t: n for t, n in rows}


class CalibrationRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(self, row: Calibration) -> Calibration:
        self.s.add(row)
        self.s.flush()
        self.s.refresh(row)
        return row

    def invalidate_all(self, job_id: int) -> None:
        self.s.execute(update(Calibration).where(Calibration.job_id == job_id, Calibration.is_valid)
                       .values(is_valid=False))

    def latest(self, job_id: int) -> Calibration | None:
        return self.s.scalar(select(Calibration).where(Calibration.job_id == job_id)
                             .order_by(Calibration.id.desc()).limit(1))

    def valid(self, job_id: int) -> Calibration | None:
        return self.s.scalar(select(Calibration).where(Calibration.job_id == job_id, Calibration.is_valid)
                             .order_by(Calibration.id.desc()).limit(1))


class EventRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(self, row: JobEvent) -> JobEvent:
        self.s.add(row)
        self.s.flush()
        self.s.refresh(row)
        return row

    def for_job(self, job_id: int, *, offset: int, limit: int) -> tuple[list[JobEvent], int]:
        stmt = select(JobEvent).where(JobEvent.job_id == job_id)
        total = self.s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = list(self.s.scalars(stmt.order_by(JobEvent.id).offset(offset).limit(limit)))
        return rows, total


class IncidentRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(self, row: Incident) -> Incident:
        self.s.add(row)
        self.s.flush()
        self.s.refresh(row)
        return row

    def get(self, incident_id: int, *, lock: bool = False) -> Incident | None:
        stmt = select(Incident).where(Incident.id == incident_id)
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def for_job(self, job_id: int) -> list[Incident]:
        return list(self.s.scalars(select(Incident).where(Incident.job_id == job_id).order_by(Incident.id)))

    def search(self, *, resolved: bool | None, robot_id: int | None, offset: int, limit: int
               ) -> tuple[list[Incident], int]:
        stmt = select(Incident)
        if resolved is not None:
            stmt = stmt.where(Incident.resolved_at.is_not(None) if resolved else Incident.resolved_at.is_(None))
        if robot_id is not None:
            stmt = stmt.where(Incident.robot_id == robot_id)
        total = self.s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = list(self.s.scalars(stmt.order_by(Incident.created_at.desc(), Incident.id.desc())
                                   .offset(offset).limit(limit)))
        return rows, total


class PhotoRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(self, row: ProductPhoto) -> ProductPhoto:
        self.s.add(row)
        self.s.flush()
        self.s.refresh(row)
        return row

    def get(self, job_id: int, photo_id: int) -> ProductPhoto | None:
        return self.s.scalar(select(ProductPhoto).where(
            ProductPhoto.id == photo_id, ProductPhoto.job_id == job_id, ProductPhoto.deleted_at.is_(None)))

    def by_path(self, job_id: int, path: str) -> ProductPhoto | None:
        return self.s.scalar(select(ProductPhoto).where(ProductPhoto.job_id == job_id, ProductPhoto.url == path))

    def live(self, job_id: int) -> list[ProductPhoto]:
        return list(self.s.scalars(select(ProductPhoto).where(
            ProductPhoto.job_id == job_id, ProductPhoto.deleted_at.is_(None)).order_by(ProductPhoto.id)))

    def soft_delete(self, row: ProductPhoto) -> None:
        row.deleted_at = datetime.now(timezone.utc)
        self.s.flush()


class ShipmentRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(self, row: Shipment) -> Shipment:
        self.s.add(row)
        self.s.flush()
        self.s.refresh(row)
        return row

    def get(self, shipment_id: int, *, lock: bool = False) -> Shipment | None:
        stmt = select(Shipment).where(Shipment.id == shipment_id)
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def by_waybill(self, carrier: Carrier, waybill_code: str, *, lock: bool = False) -> Shipment | None:
        stmt = select(Shipment).where(Shipment.carrier == carrier, Shipment.waybill_code == waybill_code)
        return self.s.scalar(stmt.with_for_update() if lock else stmt)

    def for_order(self, order_id: int) -> list[Shipment]:
        return list(self.s.scalars(select(Shipment).where(Shipment.order_id == order_id).order_by(Shipment.id)))

    def live_for_order(self, order_id: int) -> Shipment | None:
        return self.s.scalar(select(Shipment).where(Shipment.order_id == order_id,
                                                    Shipment.status.in_(LIVE_SHIPMENT_STATUSES)).order_by(Shipment.id.desc()))
