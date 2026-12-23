"""Technical Staff on the workshop floor (Phase 4a): UC-31..39, FR-43..49, BR-17, BR-19, BR-20.

The technician sees only the jobs assigned to them (BR-19: another technician's job answers 404). The server records and
guards the job's life: package download with hash check, preparation, calibration, simulation result, start, progress
and safety events, the end of writing (stock is deducted then, FR-41) and incidents.

This module does not move a robot. The workstation's Robot Agent (`robot_agent/`, see docs/ROBOT_INTEGRATION.md) does, and
reports through `services/robot_ops.py` (runs, alerts) and `services/robot_link.py` (commands). What arrives here is what the
technician or the agent reports (simulation result, progress, safety stops); the server records and guards it, and since the
2026-11 audit "written" needs the agent's finished runs, one per copy.
Every change of the job mirrors onto the order's production status in the same transaction (BR-17, FR-25); the database
trigger `fn_order_state_guard` has the last word.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import production_signing as ps
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import set_actor
from app.domain import job_rules as jr
from app.integrations.storage import ObjectStorage
from app.models.account import Account
from app.models.catalog import InkColor, PaperType, PenType
from app.models.ops import (Calibration, Incident, IncidentType, JobEvent, JobEventType, JobStatus, ProductionJob, Robot,
                            RobotRun, RobotStatus)
from app.models.order import Order, OrderStatus, ProductionStatus
from app.repositories.accounts import AccountRepository
from app.repositories.catalog import CatalogRepository
from app.repositories.ops import CalibrationRepository, EventRepository, IncidentRepository, JobRepository, RobotRepository
from app.repositories.orders import OrderRepository
from app.repositories.workshop import SketchRepository
from app.services import audit, notifications
from app.services.motion import plan as motion_plan
from app.services.slot_guard import check_start
from app.services.production_snapshot import SnapshotService, material_drift, materials_of
from app.services.stock import ENDED_UNFINISHED, UNIT, Ledger, list_movements, paper_held, settle_job, stock_settled
from app.services.motion import validate as motion_validate
from app.services.stroke_ai import physical_mark, trajectory as tj

PACKAGE_URL_TTL = 1800                      # seconds a signed trajectory link stays valid
RUNNABLE_ROBOT = (RobotStatus.AVAILABLE, RobotStatus.BUSY)
_RULE_STATUS = {"JOB_STATE_CONFLICT": 409}  # every other JobRuleError is a 422
_PEN_NUMBERS = ("stroke_width_mm", "f_target_n", "f_min_n", "f_max_n", "f_hard_n", "v_max_mm_s")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _rule_error(exc: jr.JobRuleError) -> AppError:
    return AppError(_RULE_STATUS.get(exc.code, 422), exc.code, exc.message, exc.details)


class TechnicianJobService:
    def __init__(self, session: Session, tech: Account, storage: ObjectStorage | None, ip: str | None = None):
        self.session, self.tech, self.storage, self.ip = session, tech, storage, ip
        self.jobs = JobRepository(session)
        self.orders = OrderRepository(session)
        self.robots = RobotRepository(session)
        self.catalog = CatalogRepository(session)
        self.sketches = SketchRepository(session)
        self.calibrations = CalibrationRepository(session)
        self.events = EventRepository(session)
        self.incidents = IncidentRepository(session)
        self.accounts = AccountRepository(session)

    # ------------------------------------------------------------------ access and guards
    def _job(self, job_id: int, *, lock: bool = False) -> ProductionJob:
        job = self.jobs.get(job_id, lock=lock)
        if job is None or job.technician_id != self.tech.id:          # BR-19: not yours = not found
            raise AppError(404, "JOB_NOT_FOUND", "Không tìm thấy job.")
        return job

    def _order(self, job: ProductionJob, *, lock: bool = True) -> Order:
        order = self.orders.get(job.order_id, lock=lock)
        if order is None:
            raise AppError(404, "ORDER_NOT_FOUND", "Không tìm thấy đơn hàng.")
        return order

    def _storage(self) -> ObjectStorage:
        if self.storage is None:
            raise AppError(503, "STORAGE_NOT_CONFIGURED", "Chưa cấu hình dịch vụ lưu trữ file.")
        return self.storage

    def _sheet_mismatch(self, job: ProductionJob, paper: PaperType | None) -> dict[str, Any] | None:
        """Owner 2026-12-06: the trajectory the robot gets names the sheet it was laid out for (each page's `paper_size`: the
        paper's sheet when the sketch was made), while the sheet the job calibrates is read from the catalogue now. A paper
        measured again after the sketch (148 x 210 became 130 x 170) would have the job calibrated on one sheet and written
        for another; the agent then stops with SHEET_SIZE_MISMATCH, after the corners were measured. The Manager is refused
        that change while such orders are open (manager_catalog.update_paper, PAPER_SHEET_IN_USE); this catches what slipped
        past it (a change before that rule, a change by SQL). None when they agree or the trajectory cannot be read."""
        if paper is None:
            return None
        try:
            raw = self._storage().read(job.package_uri or self.sketches.get_by_id(job.sketch_id).trajectory_uri)
            pages = tj.parse(json.loads(raw)) if raw is not None else []
        except (AppError, ValueError, AttributeError):
            return None
        sizes = sorted({p.paper_size for p in pages})
        if not sizes or sizes == [paper.sheet]:
            return None
        return {"sketch": sizes, "paper": paper.sheet, "paper_mm": paper.sheet_mm}

    def _require_sheet_match(self, job: ProductionJob, order: Order) -> None:
        """Refuse to calibrate a job whose trajectory and paper name different sheets (see _sheet_mismatch)."""
        paper = self.catalog.paper(order.paper_type_id) if order.paper_type_id else None
        wrong = self._sheet_mismatch(job, paper)
        if wrong is not None:
            raise AppError(409, "PAPER_SIZE_MISMATCH",
                           f"Phác thảo của đơn được dàn cho tờ {', '.join(wrong['sketch'])} nhưng giấy của đơn nay là tờ "
                           f"{wrong['paper']}. Không hiệu chuẩn được: báo Staff sinh lại phác thảo đúng tờ giấy, hoặc Manager "
                           "trả giấy về số đo cũ.", wrong)

    def _require_open(self, job: ProductionJob, order: Order) -> None:
        if job.status not in jr.OPEN_STATUSES:
            raise AppError(409, "JOB_NOT_ACTIVE", f"Job đã {job.status.value}, không còn thao tác được.",
                           {"job_status": job.status.value})
        if order.order_status != OrderStatus.CONFIRMED:               # e.g. the customer cancelled meanwhile (BR-17)
            raise AppError(409, "ORDER_NOT_ACTIVE", "Đơn không còn ở trạng thái sản xuất.",
                           {"order_status": order.order_status.value})

    def _require_status(self, job: ProductionJob, *allowed: JobStatus, what: str) -> None:
        if job.status not in allowed:
            raise AppError(409, "JOB_STATE_CONFLICT", f"{what} khi job đang {job.status.value}.",
                           {"job_status": job.status.value, "allowed": [s.value for s in allowed]})

    def _robot_runnable(self, job: ProductionJob) -> Robot:
        if job.robot_id is None:
            raise AppError(409, "ROBOT_NOT_SELECTED", "Hãy chọn một robot của bạn cho job trước khi chuẩn bị.")
        robot = self.robots.get(job.robot_id, lock=True)
        if robot is None or robot.status not in RUNNABLE_ROBOT:
            raise AppError(409, "ROBOT_UNAVAILABLE",
                           f"Robot {robot.code if robot else job.robot_id} đang {robot.status.value if robot else 'không rõ'}.")
        return robot

    def _event(self, job: ProductionJob, kind: JobEventType, *, stroke_index: int | None = None,
               force_summary: dict[str, Any] | None = None, payload: dict[str, Any] | None = None,
               incident_id: int | None = None) -> JobEvent:
        return self.events.add(JobEvent(job_id=job.id, event_type=kind, actor_id=self.tech.id, incident_id=incident_id,
                                        stroke_index=stroke_index, force_summary=force_summary, payload=payload))

    def _move(self, job: ProductionJob, order: Order, dst: JobStatus, reason: str) -> None:
        """Job and order production status change together (BR-17, FR-25)."""
        if not jr.can_move(job.status, dst):
            raise AppError(409, "JOB_STATE_CONFLICT", f"Không chuyển job từ {job.status.value} sang {dst.value}.",
                           {"job_status": job.status.value})
        expected = ProductionStatus(job.status.value)
        if order.production_status != expected:
            raise AppError(409, "STATE_CONFLICT", "Trạng thái sản xuất của đơn không khớp job.",
                           {"job": job.status.value, "order_production": order.production_status.value})
        job.status = dst
        self.session.flush()
        set_actor(self.session, self.tech.id, reason)
        order.production_status = ProductionStatus(dst.value)
        self.session.flush()

    def _hash_mismatch(self, job: ProductionJob, expected: str | None, actual: str | None) -> AppError:
        """MSG14. The event and the audit row must survive the failed request, so they are committed first (S03)."""
        self._event(job, JobEventType.HASH_MISMATCH, payload={"expected": expected, "actual": actual})
        audit.record(self.session, actor_id=self.tech.id, action="JOB_HASH_MISMATCH", entity_type="production_job",
                     entity_id=job.id, new={"expected": expected, "actual": actual}, ip=self.ip)
        self.session.commit()
        return AppError(409, "JOB_HASH_MISMATCH", "Gói job không khớp phác thảo đã duyệt. Không thể chạy.")

    def _signed(self, job: ProductionJob, trajectory_sha256: str | None,
                pages: list[tj.Page] | None = None) -> dict[str, Any] | None:
        """U1: verify the job's signed production snapshot. None = legacy job (created before U1, hash check only).
        With `pages`, U8: the physical watermark the snapshot declares must be in the trajectory (OT-1: mandatory).

        Any failure is evidence: job event + audit row + incident are COMMITTED before the 409, and nothing bypasses it."""
        if job.snapshot_id is None:
            return None
        snaps = SnapshotService(self.session)
        snap = snaps.get(job.snapshot_id)
        try:
            payload = snaps.check(snap, order_id=job.order_id, sketch_id=job.sketch_id, trajectory_sha256=trajectory_sha256)
            if pages is not None:
                physical_mark.check(payload, pages)
            return payload
        except ps.SignatureError as exc:
            incident = self.incidents.add(Incident(
                job_id=job.id, robot_id=job.robot_id, reported_by=self.tech.id, type=IncidentType.OTHER,
                description=f"Gói sản xuất không qua kiểm tra chữ ký ({exc.code}): {exc}. Không được chạy; cần Quản lý xử lý."))
            self._event(job, JobEventType.HASH_MISMATCH, payload={"reason": exc.code, "snapshot_id": job.snapshot_id,
                                                                 "incident_id": incident.id})
            audit.record(self.session, actor_id=self.tech.id, action="JOB_SIGNATURE_INVALID", entity_type="production_job",
                         entity_id=job.id, new={"reason": exc.code, "snapshot_id": job.snapshot_id}, ip=self.ip)
            self.session.commit()
            raise AppError(409, "PRODUCTION_PACKAGE_INVALID", "Gói sản xuất không khớp bản đã khoá và ký. Không thể chạy.",
                           {"reason": exc.code}) from exc

    def _locked_pen(self, job: ProductionJob, order: Order) -> dict[str, Any] | None:
        """Pen values of the job: the ones locked in the snapshot, or the catalog's for a legacy job."""
        if job.snapshot_id is not None:
            snap = SnapshotService(self.session).get(job.snapshot_id)
            pen = json.loads(snap.payload)["materials"]["pen"] if snap else None
            return {k: (float(v) if k in _PEN_NUMBERS and v is not None else v) for k, v in pen.items()} if pen else None
        pen = self.catalog.pen(order.pen_type_id) if order.pen_type_id else None
        return ({"name": pen.name, "category": pen.category, "stroke_width_mm": float(pen.stroke_width_mm),
                 "f_target_n": float(pen.f_target_n), "f_min_n": float(pen.f_min_n), "f_max_n": float(pen.f_max_n),
                 "f_hard_n": float(pen.f_hard_n), "v_max_mm_s": float(pen.v_max_mm_s)} if pen else None)

    # ------------------------------------------------------------------ reads
    def search(self, *, statuses: list[JobStatus] | None, start: datetime | None, end: datetime | None,
               page: int, page_size: int):
        return self.jobs.search(statuses=statuses, robot_id=None, technician_id=self.tech.id, start=start, end=end,
                                offset=(page - 1) * page_size, limit=page_size)

    def get(self, job_id: int) -> ProductionJob:
        return self._job(job_id)

    def detail(self, job_id: int) -> dict[str, Any]:
        job = self._job(job_id)
        order = self.orders.get(job.order_id)
        sketch = self.sketches.get_by_id(job.sketch_id)
        paper = self.catalog.paper(order.paper_type_id) if order.paper_type_id else None
        pen = self.catalog.pen(order.pen_type_id) if order.pen_type_id else None
        ink = self.catalog.ink(order.ink_color_id) if order.ink_color_id else None
        cal = self.calibrations.valid(job.id)
        from app.services.paper_positions import _has_motion, active_position, ruled_lines   # late: it imports robot_ops
        pos = active_position(self.session, job.robot_id, paper.sheet if paper else None)
        saved = None if pos is None else {
            "id": pos.id, "paper_size": pos.sheet, "paper_type_id": pos.paper_type_id,
            "probes": len(pos.probe_points or []),
            "has_motion": _has_motion(pos.frame_transform), "measured_at": pos.created_at,
            "measured_by_name": getattr(self.accounts.get(pos.measured_by), "full_name", "") if pos.measured_by else "",
            "note": pos.note}
        return {"order_type": order.order_type.value, "quantity": jr.job_copies(job.copies, order.quantity),
                "order_quantity": order.quantity, "eta": order.eta,
                "paper_type_id": order.paper_type_id, "paper_size": paper.sheet if paper else None,
                # 0041: the sheet the job calibrates and writes on, and on a ruled paper each printed line in robot coordinates
                # from this job's calibration
                "sheet": ({"sheet": paper.sheet, "size": paper.size.value,
                           "orientation": getattr(paper.orientation, "value", paper.orientation),
                           "width_mm": paper.sheet_mm[0], "height_mm": paper.sheet_mm[1], "measured": paper.sheet_measured}
                          if paper else None),
                "ruled_lines": ruled_lines(cal.probe_points, paper) if (cal and paper) else [],
                # owner 2026-12-06: the trajectory names another sheet than the paper (the paper was measured again after the
                # sketch): the job will not calibrate until the sketch is made again
                "sheet_mismatch": self._sheet_mismatch(job, paper),
                "saved_position": saved,
                "copies_written": len(self._written_runs(job.id)),
                "position_proven": self._position_proven(job.id, cal),
                "open_run": self._open_run_info(job.id),
                "paper_name": paper.name if paper else None, "pen_name": pen.name if pen else None,
                "ink_name": ink.name if ink else None, "approach_note": sketch.approach_note if sketch else None,
                "calibration": cal, "incidents": self.incidents.for_job(job.id),
                "can_start": bool(job.status == JobStatus.PREPARING and job.downloaded_at and cal
                                  and job.simulation_passed is True)}

    def _position_proven(self, job_id: int, cal: Calibration | None) -> bool:
        """owner 2026-12-21: the job's current calibration was taken from a saved paper position on which a REAL run (not a
        rehearsal) already wrote a whole copy after being calibrated from it. The DesktopApp then offers to skip the pen-up
        dry run by default; the operator still confirms it when turning REAL on."""
        if cal is None:
            return False
        pos_id = self.session.scalar(select(JobEvent.payload["paper_position_id"].astext).where(
            JobEvent.job_id == job_id, JobEvent.event_type == JobEventType.CALIBRATED,
            JobEvent.payload["calibration_id"].astext == str(cal.id)).order_by(JobEvent.id.desc()).limit(1))
        if not pos_id:
            return False
        ev = JobEvent
        return bool(self.session.scalar(select(func.count()).select_from(ev).join(RobotRun, RobotRun.job_id == ev.job_id).where(
            ev.event_type == JobEventType.CALIBRATED, ev.payload["paper_position_id"].astext == pos_id,
            RobotRun.mode == "REAL", RobotRun.dry_run.is_(False), RobotRun.result == "DONE",
            RobotRun.started_at > ev.occurred_at)))

    def reference(self, job_id: int) -> dict[str, Any]:
        """What the technician keeps beside the steps: the approved sketch, the materials with what this job uses up
        (the same `stock_use` that `finish` deducts) against the stock today, and the instructions. Read only: no
        DOWNLOADED event, unlike the package."""
        job = self._job(job_id)
        order = self.orders.get(job.order_id)
        sketch = self.sketches.get_by_id(job.sketch_id)
        pages, assumed = self._pages(job) if self.storage is not None else (1, True)
        copies = jr.job_copies(job.copies, order.quantity)
        use = jr.stock_use(copies, pages)
        paper = self.catalog.paper(order.paper_type_id) if order.paper_type_id else None
        pen = self.catalog.pen(order.pen_type_id) if order.pen_type_id else None
        ink = self.catalog.ink(order.ink_color_id) if order.ink_color_id else None
        preview = None
        if sketch is not None and sketch.preview_url and self.storage is not None:
            try:
                preview = self.storage.create_download_url(sketch.preview_url, PACKAGE_URL_TTL)
            except AppError:
                preview = None                                    # a preview is a convenience, the job does not need it
        return {
            "job_id": job.id, "order_code": order.code, "quantity": copies,
            "pages": pages, "pages_assumed": assumed,
            "preview_url": preview, "preview_url_expires_in": PACKAGE_URL_TTL if preview else None,
            "sketch_version": sketch.version if sketch is not None else None,
            "paper": ({"name": paper.name, "gsm": paper.gsm, "surface": paper.surface, "size": paper.size.value,
                       "need": use.paper, "stock": paper.stock_qty} if paper else None),
            # Q1 (0033): a pen and its ink are taken only when the pen on the robot is replaced, never per job
            "pen": ({"name": pen.name, "category": pen.category, "stroke_width_mm": float(pen.stroke_width_mm),
                     "need": 0, "stock": pen.stock_qty} if pen else None),
            "ink": ({"name": ink.name, "hex": ink.hex_code, "need": 0, "stock": ink.stock_qty} if ink else None),
            "approach_note": sketch.approach_note if sketch else None,
        }

    # ------------------------------------------------------------------ what the customer sent (read only)
    def customer_original(self, job_id: int) -> dict[str, Any]:
        """Beside the approved sketch: the sketch the customer sent with the order (drawn in the order's paper, pen and
        ink) and the photos they uploaded. Only the job's own order; nothing is recorded."""
        from app.models.order import OrderInputKind
        from app.services import sketch_geometry as geo
        from app.services.sketch_work import SketchWorkService
        job = self._job(job_id)
        order = self._order(job, lock=False)
        sketch = None
        if order.current_sketch_revision_id is not None:
            rev, doc = SketchWorkService(self.session, self.tech, self.storage).sent_sketch(order)
            sketch = {"revision_id": rev.id, "pages": len(geo.to_pages(doc)), "created_at": rev.created_at,
                      "preview_url": f"/api/v1/technician/jobs/{job.id}/customer-original/sketch"}
        photos = []
        for row in self.orders.inputs(order.id):
            if row.kind != OrderInputKind.ORIGINAL_IMAGE or not row.file_url:
                continue
            pdf = row.mime_type == "application/pdf"
            photos.append({"input_id": row.id, "mime_type": row.mime_type, "is_pdf": pdf,
                           "url": None if pdf else f"/api/v1/technician/jobs/{job.id}/customer-original/photos/{row.id}",
                           "file_url": (self._storage().create_download_url(row.file_url, 600) if pdf else None)})
        return {"job_id": job.id, "order_code": order.code, "sketch": sketch, "photos": photos}

    def customer_sketch_page(self, job_id: int, page: int) -> bytes:
        from app.services.sketch_work import SketchWorkService
        order = self._order(self._job(job_id), lock=False)
        work = SketchWorkService(self.session, self.tech, self.storage)
        sent = work.sent_sketch(order)
        if sent is None:
            raise AppError(404, "SKETCH_NOT_GENERATED", "Đơn được gửi không kèm phác thảo.")
        return work.render(order, sent[1], page)

    def customer_photo(self, job_id: int, input_id: int) -> bytes:
        from app.models.order import OrderInputKind
        from app.services.handwriting_image import oriented_jpeg
        order = self._order(self._job(job_id), lock=False)
        row = self.orders.input(order.id, input_id)
        if row is None or row.kind != OrderInputKind.ORIGINAL_IMAGE or not row.file_url or row.mime_type == "application/pdf":
            raise AppError(404, "INPUT_NOT_FOUND", "Không tìm thấy ảnh.")
        data = self._storage().read(row.file_url)
        if data is None:
            raise AppError(404, "INPUT_NOT_FOUND", "Không tìm thấy ảnh.")
        return oriented_jpeg(data, row.rotation_deg or 0, row.crop_box)

    def event_page(self, job_id: int, page: int, page_size: int) -> tuple[list[JobEvent], int]:
        job = self._job(job_id)
        return self.events.for_job(job.id, offset=(page - 1) * page_size, limit=page_size)

    # ------------------------------------------------------------------ UC-32: download the package
    def package(self, job_id: int) -> dict[str, Any]:
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        sketch = self.sketches.get_by_id(job.sketch_id)
        uri = job.package_uri or (sketch.trajectory_uri if sketch else None)
        if sketch is None or uri is None:
            raise AppError(409, "SKETCH_REQUIRED", "Job không có phác thảo để đóng gói.")
        store = self._storage()
        raw = store.read(uri)
        if raw is None:
            raise AppError(409, "FILE_MISSING", "Không đọc được gói quỹ đạo từ kho lưu trữ.")
        actual = tj.content_hash(raw)
        if job.package_hash is None or actual != job.package_hash or sketch.content_hash != job.package_hash:
            raise self._hash_mismatch(job, job.package_hash, actual)
        try:
            pages = tj.parse(json.loads(raw))
        except (ValueError, AppError) as exc:
            raise AppError(409, "JOB_PACKAGE_INVALID", "Quỹ đạo trong gói job không hợp lệ.") from exc
        signed = self._signed(job, actual, pages)

        if job.downloaded_at is None:
            job.downloaded_at = _now()
        self._event(job, JobEventType.DOWNLOADED, payload={"hash": actual, "pages": len(pages)})
        self.session.flush()
        paper = self.catalog.paper(order.paper_type_id) if order.paper_type_id else None
        ink = self.catalog.ink(order.ink_color_id) if order.ink_color_id else None
        pen = self._locked_pen(job, order)
        snapshot, drift = None, []
        if signed is not None:
            snapshot = SnapshotService.block(SnapshotService(self.session).get(job.snapshot_id))
            drift = material_drift(signed["materials"], materials_of(self.catalog, order))
        preview = None
        if sketch.preview_url:
            try:
                preview = store.create_download_url(sketch.preview_url, PACKAGE_URL_TTL)
            except AppError:
                preview = None                                    # a preview is a convenience, the job does not need it
        return {"job_id": job.id, "order_code": order.code, "order_type": order.order_type.value,
                "quantity": jr.job_copies(job.copies, order.quantity), "is_rewrite": job.is_rewrite,
                "estimated_duration_min": job.estimated_duration_min, "package_hash": actual,
                "trajectory_url": store.create_download_url(uri, PACKAGE_URL_TTL),
                "trajectory_url_expires_in": PACKAGE_URL_TTL, "trajectory_format": tj.FORMAT, "pages": len(pages),
                "paper": ({"name": paper.name, "gsm": paper.gsm, "surface": paper.surface, "size": paper.size.value}
                          if paper else None),
                "pen": ({k: pen.get(k) for k in ("name", "category", *_PEN_NUMBERS)} if pen else None),
                "ink_name": ink.name if ink else None, "ink_hex": ink.hex_code if ink else None,
                "approach_note": sketch.approach_note, "preview_url": preview,
                "snapshot": snapshot, "material_drift": drift}

    # ------------------------------------------------------------------ 0032: the technician picks one of their robots
    def choose_robot(self, job_id: int, robot_id: int) -> ProductionJob:
        """Pick (or change) the robot of a job that is still SCHEDULED: only a robot given to me, in service, that fits the
        order's pen and is free in the job's slot (the exclusion constraint decides races)."""
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        self._require_status(job, JobStatus.SCHEDULED, what="Chỉ chọn robot")
        if self.robots.owner_id(robot_id) != self.tech.id:
            raise AppError(404, "ROBOT_NOT_FOUND", "Không tìm thấy robot trong danh sách robot được giao cho bạn.")
        robot = self.robots.get(robot_id, lock=True)
        if robot.status not in RUNNABLE_ROBOT:
            raise AppError(409, "ROBOT_UNAVAILABLE", f"Robot {robot.code} đang {robot.status.value}.")
        pen = self.catalog.pen(order.pen_type_id) if order.pen_type_id else None
        if robot.supported_pen_categories and (pen.category if pen else None) not in robot.supported_pen_categories:
            raise AppError(422, "ROBOT_NOT_SUITABLE", f"Robot {robot.code} không phù hợp loại bút của đơn (BR-18).")
        if job.robot_id == robot.id:
            return job
        old = job.robot_id
        robot_code = robot.code
        sp = self.session.begin_nested()
        try:
            job.robot_id = robot.id
            self.session.flush()
            sp.commit()
        except IntegrityError as exc:
            sp.rollback()
            if "ex_job_robot_overlap" in str(exc.orig):
                raise AppError(409, "SLOT_CONFLICT", f"Robot {robot_code} đã có job khác trong khung giờ này (BR-18).",
                               {"resource": "robot"}) from exc
            raise
        audit.record(self.session, actor_id=self.tech.id, action="JOB_ROBOT_CHOOSE", entity_type="production_job",
                     entity_id=job.id, old={"robot_id": old}, new={"robot_id": robot.id}, ip=self.ip)
        return job

    # ------------------------------------------------------------------ UC-33: prepare and calibrate
    def prepare(self, job_id: int, reason: str | None = None) -> ProductionJob:
        """`reason`: why the job starts before its window or before an earlier job of the robot (services/slot_guard.py)."""
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        self._require_status(job, JobStatus.SCHEDULED, what="Chỉ bắt đầu chuẩn bị")
        if job.downloaded_at is None:
            raise AppError(409, "JOB_NOT_DOWNLOADED", "Hãy tải gói job và kiểm tra hash trước khi chuẩn bị (UC-32).")
        self._robot_runnable(job)
        # TP-08 (audit 2026-11-27): nothing stopped two jobs from being prepared and written on the same robot at once. The
        # robot row is locked by _robot_runnable, so two "prepare" calls for one robot are decided one after the other.
        busy = self.session.scalar(select(ProductionJob.id).where(
            ProductionJob.robot_id == job.robot_id, ProductionJob.id != job.id,
            ProductionJob.status.in_((JobStatus.PREPARING, JobStatus.WRITING, JobStatus.PAUSED))).limit(1))
        if busy is not None:
            raise AppError(409, "ROBOT_HAS_ACTIVE_JOB", f"Robot đang làm job #{busy}. Hoàn tất hoặc báo sự cố job đó trước khi "
                           "chuẩn bị job này.", {"job_id": busy})
        check_start(self.session, job, reason, tech=self.tech, ip=self.ip)
        # owner 2026-12-21: materials are managed by people, outside the app: Prepare no longer waits for a stock issue
        # (0033 Q3 dropped). The DesktopApp calls this only on "Begin preparation" (owner 2026-12-23), never on opening a job.
        self._move(job, order, JobStatus.PREPARING, "Technical Staff bắt đầu chuẩn bị")
        audit.record(self.session, actor_id=self.tech.id, action="JOB_PREPARE", entity_type="production_job",
                     entity_id=job.id, new={"order_id": order.id}, ip=self.ip)
        return job

    def calibrate(self, job_id: int, *, checklist: dict[str, bool], force_zero_offset: float,
                  probe_points: list[dict[str, float]], frame_transform: dict[str, Any] | None,
                  height_map: Any, force_curve: Any, saved_position_id: int | None = None,
                  save_position: bool = False) -> Calibration:
        """FR-44. 0041 (owner 2026-11-30): with `save_position` the points are the four CORNERS of the order's sheet (P0
        top-left, P1 top-right, P2 bottom-left, P3 bottom-right, then any extra points): they are checked against the paper's
        real sheet, the calibration takes the sheet-sized rectangle fitted to them, and they are saved as the robot's position
        for that sheet (the next job on it calibrates from it). A paper without a position is measured like this."""
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        self._require_status(job, JobStatus.PREPARING, JobStatus.PAUSED, what="Chỉ hiệu chuẩn")   # PAUSED: the gripper/paper changed after an abort
        self._require_sheet_match(job, order)
        try:
            jr.check_checklist(checklist)
            jr.check_probe_points(probe_points)
        except jr.JobRuleError as exc:
            raise _rule_error(exc) from exc
        if save_position:
            from app.services.paper_positions import PaperPositionService, check_points   # late: it imports robot_ops
            paper = self.catalog.paper(order.paper_type_id) if order.paper_type_id else None
            if paper is None:
                raise AppError(422, "PAPER_REQUIRED", "Đơn chưa có loại giấy nên không lưu được toạ độ của tờ giấy.")
            measured = probe_points
            probe_points = check_points(measured, paper.sheet).points
            pos = PaperPositionService(self.session, self.tech, self.ip).save(
                job.robot_id, probe_points=measured, frame_transform=frame_transform, paper_type_id=paper.id,
                note=f"Đo khi hiệu chuẩn job {job.id}", from_job=job.id)
            saved_position_id = pos.id
        self.calibrations.invalidate_all(job.id)
        row = self.calibrations.add(Calibration(
            job_id=job.id, robot_id=job.robot_id, technician_id=self.tech.id, paper_type_id=order.paper_type_id,
            pen_type_id=order.pen_type_id, checklist=checklist, force_zero_offset=force_zero_offset,
            probe_points=probe_points, frame_transform=frame_transform, height_map=height_map,
            force_curve=force_curve, is_valid=True))
        # A new paper plane changes the robot-frame path, so an older simulation no longer proves anything.
        if job.status == JobStatus.PAUSED:
            # The database requires a passed simulation on a job that has started writing (chk_job_run_requires_sim): keep
            # the flag, mark the report stale, and let the next simulation result replace it.
            job.simulation_report = {**(job.simulation_report or {}), "stale_after_recalibration": True,
                                     "calibration_id": row.id}
        else:
            job.simulation_passed, job.simulation_report = None, None
        self._event(job, JobEventType.CALIBRATED, payload={"calibration_id": row.id, "probe_points": len(probe_points),
                                                           "paper_position_id": saved_position_id})
        audit.record(self.session, actor_id=self.tech.id, action="JOB_CALIBRATE", entity_type="production_job",
                     entity_id=job.id, new={"calibration_id": row.id, "paper_position_id": saved_position_id}, ip=self.ip)
        self.session.flush()
        return row

    def calibrate_from_saved(self, job_id: int, *, checklist: dict[str, bool], force_zero_offset: float) -> Calibration:
        """0036/0037: the job takes the saved position of its paper's size on its robot as its calibration, instead of being measured
        again. Only the coordinates are reused. The checklist is this job's own (the sheet is clamped, the pen is in), and
        everything after it is unchanged: simulation, rehearsal and the operator's authorisation are done again."""
        from app.services.paper_positions import active_position, fit_for_job        # late: it imports robot_ops
        job = self._job(job_id)
        order = self.orders.get(job.order_id)
        paper = self.catalog.paper(order.paper_type_id) if order and order.paper_type_id else None
        if order is not None:
            self._require_sheet_match(job, order)      # before the position is looked up: the sheet itself is the problem
        pos = active_position(self.session, job.robot_id, paper.sheet if paper else None)
        if pos is None:
            raise AppError(409, "PAPER_POSITION_MISSING", f"Robot này chưa có toạ độ đã lưu cho khổ "
                           f"{paper.sheet if paper else 'giấy của đơn'}. Đo các góc giấy rồi lưu toạ độ, hoặc hiệu chuẩn riêng cho job.",
                           {"robot_id": job.robot_id, "paper_type_id": order.paper_type_id if order else None,
                            "paper_size": paper.sheet if paper else None})
        # 0041: the saved corners (as measured, 0038; the stored ones before) are fitted again to THIS paper's real sheet, so
        # the job's writing area is the sheet on the table; corners that do not fit it (a sheet of another size, a corner set
        # down wrong before 0038 checked them) are refused and measured for the job
        fit = fit_for_job(pos, paper.sheet)
        return self.calibrate(job_id, checklist=checklist, force_zero_offset=force_zero_offset,
                              probe_points=fit.points, frame_transform=pos.frame_transform, height_map=None,
                              force_curve=None, saved_position_id=pos.id)

    # ------------------------------------------------------------------ UC-34: simulation result
    def record_simulation(self, job_id: int, *, passed: bool, errors: list[str], report: dict[str, Any] | None
                          ) -> ProductionJob:
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        self._require_status(job, JobStatus.PREPARING, JobStatus.PAUSED, what="Chỉ ghi kết quả mô phỏng")
        cal = self.calibrations.valid(job.id)
        if cal is None:
            raise AppError(409, "CALIBRATION_REQUIRED", "Cần hiệu chuẩn trước khi mô phỏng (BR-19).")
        try:
            jr.check_simulation(passed, errors)
        except jr.JobRuleError as exc:
            raise _rule_error(exc) from exc
        server = self._server_validation(job, order, cal)
        if server is not None and not server["passed"]:       # the server does not take the client's word for it
            passed, errors = False, errors + [f"SERVER {t}" for t in server["error_texts"]]
        if job.status != JobStatus.PREPARING and not passed:
            raise AppError(409, "SIMULATION_NOT_PASSED", "Job đã bắt đầu viết nên không thể ghi mô phỏng không đạt; "
                           "sửa hiệu chuẩn rồi mô phỏng lại.", {"errors": errors})
        job.simulation_passed = passed
        job.simulation_report = {"errors": errors, "report": report, "calibration_id": cal.id,
                                 "reported_at": _now().isoformat(),
                                 "server_validation": server if server is not None else {"status": "NOT_RUN"}}
        self._event(job, JobEventType.SIMULATED, payload={"passed": passed, "errors": len(errors),
                                                          "server_validation": (server or {}).get("status", "NOT_RUN")})
        self.session.flush()
        return job

    def _server_validation(self, job: ProductionJob, order: Order, cal: Calibration) -> dict[str, Any] | None:
        """Deterministic re-validation of the trajectory against the calibration (Service F). None = not run.

        Runs when the calibration carries the measured motion block; with MOTION_VALIDATION_REQUIRED it must."""
        block = cal.frame_transform if isinstance(cal.frame_transform, dict) else {}
        required = get_settings().motion_validation_required
        if block.get("schema") != "vhrs-motion/1":
            if not required:
                return None
            return {"status": "FAIL", "passed": False, "error_texts": ["MOTION_BLOCK_MISSING: hiệu chuẩn chưa có khối "
                    "thông số chuyển động (frame_transform.schema = vhrs-motion/1)"], "errors": []}
        pen = self._locked_pen(job, order)
        raw_cfg = dict(block.get("motion") or {})
        if pen is not None:                                    # the locked pen profile is authoritative (U1)
            raw_cfg["f_target_n"], raw_cfg["v_max_mm_s"] = pen["f_target_n"], pen["v_max_mm_s"]
        try:
            cfg = motion_plan.MotionConfig.from_dict(raw_cfg)
            ws = motion_validate.Workspace.from_dict(block.get("workspace"))
        except (TypeError, ValueError):
            return {"status": "FAIL", "passed": False, "errors": [],
                    "error_texts": ["INVALID_CONFIG: khối thông số chuyển động không đọc được"]}
        try:
            uri = job.package_uri or self.sketches.get_by_id(job.sketch_id).trajectory_uri
            raw = self._storage().read(uri)
            pages = tj.parse(json.loads(raw)) if raw is not None else None
        except (AppError, ValueError, AttributeError):
            pages = None
        if pages is None:
            return {"status": "FAIL", "passed": False, "errors": [],
                    "error_texts": ["PACKAGE_UNREADABLE: không đọc được quỹ đạo để kiểm tra"]}
        from app.services import paper_look
        paper = self.catalog.paper(order.paper_type_id) if order.paper_type_id else None
        grid = paper_look.grid_of(paper)                       # 0040: stay off the paper's printed decoration
        rep, _ = motion_validate.validate(pages, cal.probe_points, cfg, ws, require_box=True,
                                          writing_area=grid.safe if grid is not None else None)
        out = rep.as_dict()
        out.update({"status": "PASS" if rep.passed else "FAIL", "error_texts": rep.error_texts()})
        return out

    # ------------------------------------------------------------------ UC-35: start writing
    def start(self, job_id: int) -> ProductionJob:
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        self._require_status(job, JobStatus.PREPARING, what="Chỉ chạy viết")
        sketch = self.sketches.get_by_id(job.sketch_id)
        if job.package_hash is None or sketch is None or sketch.content_hash != job.package_hash:
            raise self._hash_mismatch(job, job.package_hash, sketch.content_hash if sketch else None)   # MSG14
        if job.downloaded_at is None:
            raise AppError(409, "JOB_NOT_DOWNLOADED", "Hãy tải gói job và kiểm tra hash trước khi chạy (UC-32).")
        self._signed(job, sketch.content_hash)                      # U1: the signed snapshot, checked again right before writing
        if self.calibrations.valid(job.id) is None:
            raise AppError(409, "CALIBRATION_REQUIRED", "Cần hiệu chuẩn mặt giấy và lực trước khi chạy (BR-19).")
        if job.simulation_passed is not True:
            raise AppError(409, "SIMULATION_REQUIRED" if job.simulation_passed is None else "SIMULATION_FAILED",
                           "Chưa có kết quả mô phỏng đạt; không cho chạy khi còn lỗi khả thi (FR-45).")
        self._robot_runnable(job)
        job.started_at, job.progress_pct = _now(), 0
        self._move(job, order, JobStatus.WRITING, "Bắt đầu viết")
        self._event(job, JobEventType.START)
        audit.record(self.session, actor_id=self.tech.id, action="JOB_START", entity_type="production_job",
                     entity_id=job.id, new={"order_id": order.id}, ip=self.ip)
        return job

    # ------------------------------------------------------------------ UC-36: monitor, pause, safety stops
    def record_event(self, job_id: int, kind: JobEventType, *, stroke_index: int | None, progress_pct: float | None,
                     force_summary: dict[str, Any] | None, payload: dict[str, Any] | None) -> JobEvent:
        job = self._job(job_id, lock=True)
        order = self._order(job)
        if job.status != JobStatus.WRITTEN:        # after WRITTEN only a closing force summary may still arrive
            self._require_open(job, order)
        if kind == JobEventType.RESUME and jr.simulation_stale(job.simulation_report):
            raise AppError(409, *jr.STALE_SIMULATION, {"calibration_id": job.simulation_report.get("calibration_id")})
        try:
            dst = jr.event_effect(kind, job.status)
            if kind == JobEventType.FORCE_SUMMARY:
                jr.check_force_summary(force_summary or {})
        except jr.JobRuleError as exc:
            raise _rule_error(exc) from exc
        if kind == JobEventType.PROGRESS:
            if progress_pct is None:
                raise AppError(422, "PROGRESS_REQUIRED", "PROGRESS cần progress_pct (0..100).")
            job.progress_pct = max(float(job.progress_pct or 0), progress_pct)   # never goes backwards
        if dst is not None:
            self._move(job, order, dst, f"Máy trạm báo {kind.value}")
        event = self._event(job, kind, stroke_index=stroke_index,
                            force_summary=force_summary if kind == JobEventType.FORCE_SUMMARY else None, payload=payload)
        if kind in (JobEventType.ESTOP, JobEventType.OVER_FORCE):
            audit.record(self.session, actor_id=self.tech.id, action=f"JOB_{kind.value}", entity_type="production_job",
                         entity_id=job.id, new=payload, ip=self.ip)
            notifications.notify(self.session, account_id=job.scheduled_by, order_id=order.id, msg_code="JOB_SAFETY_STOP",
                                 code=order.code, event=kind.value)
        return event

    # ------------------------------------------------------------------ UC-39: writing finished, stock deducted
    def _pages(self, job: ProductionJob) -> tuple[int, bool]:
        """Sheets per copy from the stored trajectory. When storage cannot answer: the pages of the sketch (one customer
        picture per page), flagged as assumed (K3, stock audit 2026-11-28: it used to fall back to 1 whatever the document)."""
        try:
            raw = self._storage().read(job.package_uri or self.sketches.get_by_id(job.sketch_id).trajectory_uri)
            if raw is not None:
                return len(tj.parse(json.loads(raw))), False
        except (AppError, ValueError, AttributeError):
            pass
        sketch = self.sketches.get_by_id(job.sketch_id)
        return max(len(sketch.image_urls or []) if sketch is not None else 1, 1), True

    def _open_run_info(self, job_id: int) -> dict[str, Any] | None:
        return open_run_info(self.session, job_id)

    def _written_runs(self, job_id: int) -> list[str]:
        return written_runs(self.session, job_id)

    def finish(self, job_id: int, *, waste: int = 0, override_by: Account | None = None,
               override_reason: str | None = None) -> ProductionJob:
        """UC-36 / UC-39: the job is written.

        D06 (audit 2026-11-27): that needs a robot run of this job that ended DONE, one per copy of the order (A02: a run
        writes one copy). On a real robot only a REAL run counts (L1, 2026-11-28); on a robot marked simulated every finished
        run does (`written_runs`). Before, "start" then "finish" was enough. A Manager may record it without that evidence
        (`override_by`, with a reason): for a station whose agent could not report.

        Stock: people manage materials outside the app (owner 2026-12-21), so a job that took nothing deducts nothing. A job
        that still took paper through the old issue (0033) gives back what it did not use (RETURN); more than it took is
        recorded as an extra ISSUE that never blocks the finish (stock floors at 0, the shortfall is kept)."""
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        self._require_status(job, JobStatus.WRITING, what="Chỉ kết thúc viết")
        open_run = self.session.scalar(select(RobotRun).where(RobotRun.job_id == job.id, RobotRun.ended_at.is_(None))
                                       .with_for_update().limit(1))
        if open_run is not None:
            from app.services.robot_link import close_orphan, run_orphaned     # late import: robot_link pulls in the live hub
            orphan = run_orphaned(self.session, open_run)
            if orphan and override_by is not None:
                # A06: the agent is gone or idle and never closed this run. The Manager's override, with its reason, closes it.
                close_orphan(self.session, open_run, by=override_by.id, reason=override_reason or "", ip=self.ip)
            else:
                # TP-01: "written" while the agent still has a run open would say the job is over with the arm possibly moving
                raise AppError(409, "RUN_OPEN", "Robot còn một lần chạy chưa kết thúc cho job này. Chờ robot viết xong (hoặc dừng "
                               "robot) rồi mới ghi nhận viết xong. Nếu robot đã dừng mà lần chạy vẫn mở (máy trạm mất kết nối "
                               "lúc kết thúc), hãy đóng lần chạy đó kèm lý do rồi thử lại.",
                               {"open_run_id": open_run.run_id, "orphan": orphan})
        copies = jr.job_copies(job.copies, order.quantity)
        done_runs = self._written_runs(job.id)
        written_run = done_runs[-1] if done_runs else None
        if len(done_runs) < copies and override_by is None:
            ignored = simulated_runs_not_counted(self.session, job.id)
            sim_note = (f" Có {ignored} lần chạy mô phỏng (SIM / MOCK) đã xong nhưng không được tính: trên robot thật chỉ lần "
                        "chạy REAL mới là một bản đã viết.") if ignored else ""
            details = {"written": len(done_runs), "quantity": copies, "simulated_runs_not_counted": ignored}
            if not done_runs:
                raise AppError(409, "RUN_EVIDENCE_REQUIRED",
                               "Chưa có lần chạy robot nào của job này kết thúc thành công, nên chưa thể ghi nhận viết xong."
                               + sim_note + " Nếu robot đã viết xong mà máy trạm không báo về được, nhờ Quản lý ghi nhận thay kèm "
                               "lý do.", details)
            # A02 (cross-check 2026-11-28): one run writes one copy; the agent never repeats a job by itself
            raise AppError(409, "COPIES_MISSING",
                           f"Job cần viết {copies} bản, robot mới viết xong {len(done_runs)} bản." + sim_note + " Đặt tờ giấy "
                           "mới, xác nhận giấy mới ở máy trạm rồi cho robot viết bản tiếp theo. Nếu đã đủ bản mà máy trạm không "
                           "báo về được, nhờ Quản lý ghi nhận thay kèm lý do.", details)
        pages, assumed = self._pages(job)
        written = jr.stock_use(copies, pages).paper
        stock: dict[str, Any] = {"pages": pages, "pages_assumed": assumed}
        if order.paper_type_id:
            ledger = Ledger(self.session, self.tech.id)
            moves = ledger.job_moves(job.id)
            taken = ledger.job_net(job.id)["PAPER"].get(order.paper_type_id, 0)
            # owner 2026-12-21: people manage the stock themselves, so a job that took nothing from the shelf deducts nothing
            # here either (before: its sheets were deducted at the finish). Only a job that still took paper through the old
            # issue gives back what it did not use, so that paper is not left counted as out.
            legacy = not any(m.kind == "ISSUE" for m in moves)
            used = written + waste
            back = 0 if legacy else taken - used
            last = None
            if not legacy and back > 0:
                last = ledger.move("RETURN", "PAPER", order.paper_type_id, back, job_id=job.id,
                                   reason=f"Trả giấy thừa khi viết xong (hỏng {waste})")
            elif not legacy and back < 0:
                last = ledger.move("ISSUE", "PAPER", order.paper_type_id, back, job_id=job.id, floor=True,
                                   reason=f"Dùng thêm khi viết (hỏng {waste})")
            row = self.catalog.paper(order.paper_type_id)
            stock["paper"] = {"id": order.paper_type_id, "used": written, "waste": waste, "taken": taken,
                              "returned": max(back, 0), "extra": max(-back, 0) if not legacy else 0,
                              "left": last.stock_after if last else row.stock_qty,
                              "shortfall": last.shortfall if last else 0, "legacy": legacy}
        job.finished_at, job.progress_pct = _now(), 100
        self._move(job, order, JobStatus.WRITTEN, "Robot viết xong")
        self._event(job, JobEventType.WRITTEN, payload={"stock": stock, **({"override_by": override_by.id} if override_by else {})})
        audit.record(self.session, actor_id=self.tech.id, action="JOB_WRITTEN", entity_type="production_job",
                     entity_id=job.id, new={"order_id": order.id, "stock": stock, "run_id": written_run,
                                            "copies_written": len(done_runs), "quantity": copies}, ip=self.ip)
        if override_by is not None:
            audit.record(self.session, actor_id=override_by.id, action="JOB_FINISH_OVERRIDE", entity_type="production_job",
                         entity_id=job.id, new={"order_id": order.id, "had_done_run": written_run is not None,
                                                  "copies_written": len(done_runs), "quantity": copies},
                         reason=override_reason, ip=self.ip)
        return job

    # ------------------------------------------------------------------ 0033: taking materials for a job
    def stock_status(self, job_id: int, *, job: ProductionJob | None = None, order: Order | None = None) -> dict[str, Any]:
        job = job or self._job(job_id)
        order = order or self.orders.get(job.order_id)
        pages, assumed = self._pages(job) if self.storage is not None else (1, True)
        need = jr.stock_use(jr.job_copies(job.copies, order.quantity), pages).paper
        ledger = Ledger(self.session, self.tech.id)
        net = ledger.job_net(job.id)
        lines = []
        paper = self.catalog.paper(order.paper_type_id) if order.paper_type_id else None
        pen = self.catalog.pen(order.pen_type_id) if order.pen_type_id else None
        ink = self.catalog.ink(order.ink_color_id) if order.ink_color_id else None
        if paper:
            lines.append({"item_kind": "PAPER", "item_id": paper.id, "name": paper.name,
                          "spec": f"{paper.size.value} · {paper.gsm} gsm", "unit": UNIT["PAPER"], "need": need,
                          "issued": net["PAPER"].get(paper.id, 0), "stock": paper.stock_qty})
        if pen:
            lines.append({"item_kind": "PEN", "item_id": pen.id, "name": pen.name,
                          "spec": f"{pen.category} · {pen.stroke_width_mm} mm", "unit": UNIT["PEN"], "need": 0,
                          "issued": net["PEN"].get(pen.id, 0), "stock": pen.stock_qty})
        if ink:
            lines.append({"item_kind": "INK", "item_id": ink.id, "name": ink.name, "spec": ink.hex_code or "",
                          "hex_code": ink.hex_code, "unit": UNIT["INK"], "need": 0,
                          "issued": net["INK"].get(ink.id, 0), "stock": ink.stock_qty})
        issued = paper is None or net["PAPER"].get(paper.id, 0) >= need
        rows, _ = list_movements(self.session, job_id=job.id, page_size=200)
        held = sum(paper_held(self.session, job.id).values())
        settled = stock_settled(self.session, job.id)
        return {"job_id": job.id, "pages": pages, "pages_assumed": assumed, "issued": issued,
                "can_issue": job.status in jr.OPEN_STATUSES, "lines": lines, "movements": rows,
                # K1: a job that ended without "written" still holds its sheets until they are settled (once)
                "paper_held": held, "settled": settled,
                "can_settle": job.status in ENDED_UNFINISHED and held > 0 and not settled}

    def settle_stock(self, job_id: int, waste: int) -> dict[str, Any]:
        """K1: my job failed or was cancelled after I had taken its paper. I count the spoiled sheets; the rest goes back."""
        job = self._job(job_id, lock=True)
        settle_job(self.session, job, actor_id=self.tech.id, waste=waste, ip=self.ip)
        return self.stock_status(job.id, job=job)

    def issue(self, job_id: int, *, paper: int, new_pen: bool, seen_issued: int) -> dict[str, Any]:
        """Take materials for the job from the shelf: sheets of the order's paper, and a new pen with its ink only when
        the pen on the robot is replaced (Q1). Refused when the stock is short (409 STOCK_SHORT) or when someone else
        took stock for this job since the screen was drawn (409 STOCK_CHANGED, a double submit lands here)."""
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        if paper == 0 and not new_pen:
            raise AppError(422, "NOTHING_TO_ISSUE", "Chưa chọn vật tư nào để xuất.")
        if paper and not order.paper_type_id:
            raise AppError(422, "NO_PAPER_ON_ORDER", "Đơn này chưa chọn loại giấy.")
        if new_pen and not order.pen_type_id:
            raise AppError(422, "NO_PEN_ON_ORDER", "Đơn này chưa chọn loại bút.")
        ledger = Ledger(self.session, self.tech.id)
        current = ledger.job_net(job.id)["PAPER"].get(order.paper_type_id, 0) if order.paper_type_id else 0
        if current != seen_issued:
            raise AppError(409, "STOCK_CHANGED", f"Job này đã được xuất {current} tờ (màn hình đang thấy {seen_issued}). "
                           "Tải lại rồi thử lại.", {"issued": current})
        moves = []
        if paper:
            moves.append(("PAPER", order.paper_type_id, -paper))
        if new_pen:
            moves.append(("PEN", order.pen_type_id, -1))
            if order.ink_color_id:
                moves.append(("INK", order.ink_color_id, -1))
        for item_kind, item_id, qty in sorted(moves, key=lambda m: (m[0], m[1])):     # one lock order everywhere
            ledger.move("ISSUE", item_kind, item_id, qty, job_id=job.id,
                        reason="Thay bút trên robot" if item_kind != "PAPER" else "Lấy giấy cho job")
        audit.record(self.session, actor_id=self.tech.id, action="STOCK_ISSUE", entity_type="production_job",
                     entity_id=job.id, new={"paper": paper, "new_pen": new_pen}, ip=self.ip)
        return self.stock_status(job.id, job=job, order=order)

    # ------------------------------------------------------------------ UC-37: incident
    def report_incident(self, job_id: int, *, kind: IncidentType, description: str, robot_status_after: str | None) -> Incident:
        job = self._job(job_id, lock=True)
        order = self._order(job)
        self._require_open(job, order)
        self._require_status(job, *jr.INCIDENT_FROM, what="Chỉ báo sự cố")
        incident = self.incidents.add(Incident(
            job_id=job.id, robot_id=job.robot_id, reported_by=self.tech.id, type=kind, description=description,
            photo_urls=[], robot_status_after=RobotStatus(robot_status_after) if robot_status_after else None))
        if robot_status_after:
            robot = self.robots.get(job.robot_id, lock=True)
            robot.status = RobotStatus(robot_status_after)
        job.finished_at = _now()
        from app.services.robot_link import halt_job            # late import: robot_link pulls in the live hub
        halt_job(self.session, job, by=self.tech.id, reason=f"Sự cố: {description}", ip=self.ip)   # TP-01: stop the arm too
        self._move(job, order, JobStatus.FAILED, f"Sự cố: {description}"[:200])   # order -> FAILED, back to the Manager's queue
        self._event(job, JobEventType.INCIDENT, incident_id=incident.id, payload={"type": kind.value})
        audit.record(self.session, actor_id=self.tech.id, action="INCIDENT_REPORT", entity_type="incident",
                     entity_id=incident.id, new={"job_id": job.id, "type": kind.value,
                                                 "robot_status_after": robot_status_after}, reason=description, ip=self.ip)
        notifications.notify(self.session, account_id=job.scheduled_by, order_id=order.id, msg_code="INCIDENT_REPORTED",
                             code=order.code, robot_id=job.robot_id)
        return incident


def fail_by_manager(session: Session, manager: Account, job_id: int, reason: str, ip: str | None = None) -> Incident:
    """TP-06 (audit 2026-11-27): a job that was started stayed with its technician whatever happened: only that technician
    could report the incident that sends it back to planning, so a job was stuck when they were away. A Manager ends it
    here with a reason. The same steps as an incident (the robot is told to stop, the job fails, the order goes back to the
    planning queue to be scheduled for somebody else), recorded under the Manager's name."""
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise AppError(422, "REASON_REQUIRED", "Tiếp quản job cần lý do (ít nhất 10 ký tự).")
    job = session.get(ProductionJob, job_id)
    tech = session.get(Account, job.technician_id) if job is not None else None
    if job is None or tech is None:
        raise AppError(404, "JOB_NOT_FOUND", "Không tìm thấy job.")
    incident = TechnicianJobService(session, tech, None, ip).report_incident(
        job_id, kind=IncidentType.OTHER, description=f"Quản lý tiếp quản: {reason}"[:1000], robot_status_after=None)
    incident.reported_by = manager.id
    session.flush()
    audit.record(session, actor_id=manager.id, action="JOB_FAIL_BY_MANAGER", entity_type="production_job", entity_id=job_id,
                 new={"incident_id": incident.id, "technician_id": tech.id}, reason=reason, ip=ip)
    return incident


def open_run_info(session: Session, job_id: int) -> dict[str, Any] | None:
    """The run of this job the server still holds open, and whether anyone is executing it (A06)."""
    run = session.scalar(select(RobotRun).where(RobotRun.job_id == job_id, RobotRun.ended_at.is_(None)).limit(1))
    if run is None:
        return None
    from app.services.robot_link import run_orphaned                       # late import: robot_link pulls in the live hub
    return {"run_id": run.run_id, "mode": run.mode, "dry_run": run.dry_run, "started_at": run.started_at,
            "orphan": run_orphaned(session, run)}


def written_runs(session: Session, job_id: int) -> list[str]:
    """The robot runs of this job that wrote a whole copy, oldest first: not a rehearsal, ended DONE, and REAL.

    L1 (owner decision 2026-11-28): on a real robot a SIM or MOCK run puts nothing on the paper, so it is not a written copy.
    Before, any DONE run counted and "written" could be recorded although the real arm had never touched the sheet. A robot
    the Manager marked as simulated (`robots.is_simulated`) has no real arm: there every finished run counts, as before."""
    return list(session.scalars(select(RobotRun.run_id).join(Robot, Robot.id == RobotRun.robot_id).where(
        RobotRun.job_id == job_id, RobotRun.dry_run.is_(False), RobotRun.result == "DONE",
        # 2026-11-30: a run sent later from the workstation's log is history, not the evidence a copy was written
        RobotRun.summary["backfilled"].astext.is_(None),
        or_(RobotRun.mode == "REAL", Robot.is_simulated.is_(True))).order_by(RobotRun.id)))


def simulated_runs_not_counted(session: Session, job_id: int) -> int:
    """Finished SIM / MOCK runs of this job on a real robot: they ended DONE but wrote nothing (shown with the refusal)."""
    return int(session.scalar(select(func.count()).select_from(RobotRun).join(Robot, Robot.id == RobotRun.robot_id).where(
        RobotRun.job_id == job_id, RobotRun.dry_run.is_(False), RobotRun.result == "DONE",
        RobotRun.mode != "REAL", Robot.is_simulated.is_(False))) or 0)


def finish_by_manager(session: Session, manager: Account, job_id: int, reason: str, ip: str | None = None,
                      storage: ObjectStorage | None = None) -> ProductionJob:
    """D06: a Manager records "written" for a job whose robot run was not reported. Same steps as the technician's finish
    (stock, state, event), without the run evidence, with a reason, audited under the Manager's name."""
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise AppError(422, "REASON_REQUIRED", "Ghi nhận viết xong thay kỹ thuật viên cần lý do (ít nhất 10 ký tự).")
    job = session.get(ProductionJob, job_id)
    tech = session.get(Account, job.technician_id) if job is not None else None
    if job is None or tech is None:
        raise AppError(404, "JOB_NOT_FOUND", "Không tìm thấy job.")
    # with the storage the sheets per copy are read from the package, as in the technician's own finish (without it: assumed 1)
    return TechnicianJobService(session, tech, storage, ip).finish(job_id, override_by=manager, override_reason=reason)
