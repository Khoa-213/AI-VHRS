"""Saved paper positions (owner request 2026-11-29, migration 0036).

The corners of the sheet used to be measured again for every job, and nothing was kept per paper. Here the technician of
a robot measures a paper type once: the four corners in the robot base frame, with the motion / workspace block of the
station. The job of any order on that paper then takes the saved coordinates as its calibration
(`TechnicianJobService.calibrate_from_saved`); every other gate of the job stays (checklist, simulation, rehearsal,
authorisation), because saved coordinates are only right while the fixture has not moved and the sheet is put against the
same stops.

What is saved is checked harder than a job's own calibration, since it is reused: four points (three always fit a plane),
not mirrored, and the corners must span the size of that paper (`motion.frame.sheet_mismatch`).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain import job_rules as jr
from app.models.account import Account, RoleCode
from app.models.catalog import PaperType
from app.models.ops import PaperPosition
from app.services import audit
from app.services.motion.frame import FrameChecks, FrameError, build_frame, sheet_mismatch, sheet_mismatch_text
from app.services.robot_ops import RobotOpsService
from app.services.stroke_ai.trajectory import PAPER_MM

MIN_POINTS = 4                 # P0, P1, P2 and at least one check point: three points always lie on one plane
MOTION_SCHEMA = "vhrs-motion/1"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def active_position(session: Session, robot_id: int | None, paper_type_id: int | None, *, lock: bool = False) -> PaperPosition | None:
    if robot_id is None or paper_type_id is None:
        return None
    stmt = select(PaperPosition).where(PaperPosition.robot_id == robot_id, PaperPosition.paper_type_id == paper_type_id,
                                       PaperPosition.is_active)
    return session.scalar(stmt.with_for_update() if lock else stmt)


def check_points(probe_points: list[Any], paper: PaperType) -> None:
    """Everything a saved position must satisfy. Raises AppError (422)."""
    try:
        jr.check_probe_points(probe_points)
    except jr.JobRuleError as exc:
        raise AppError(422, exc.code, exc.message, exc.details) from exc
    if len(probe_points) < MIN_POINTS:
        raise AppError(422, "PROBE_CHECK_POINT_REQUIRED", "Toạ độ giấy cần ít nhất 4 điểm: ba góc P0, P1, P2 và một điểm kiểm tra "
                       "(ví dụ góc dưới-phải). Ba điểm luôn nằm trên một mặt phẳng nên không phát hiện được điểm đo sai.",
                       {"probes": len(probe_points)})
    try:
        frame = build_frame(probe_points)
    except FrameError as exc:
        raise AppError(422, exc.code, exc.message, exc.details) from exc
    if frame.mirrored:
        raise AppError(422, "PROBE_ORDER_MIRRORED", "P0, P1, P2 quay ngược chiều: chữ viết ra sẽ bị soi gương. P0 là góc trên-trái, "
                       "P1 góc trên-phải, P2 góc dưới-trái, nhìn như người đọc tờ giấy.")
    width, height = PAPER_MM[paper.size.value]
    wrong = sheet_mismatch(probe_points, width, height)
    if wrong is not None:
        raise AppError(422, "SHEET_SIZE_MISMATCH", sheet_mismatch_text(wrong, paper.size.value), wrong)


class PaperPositionService:
    def __init__(self, session: Session, actor: Account, ip: str | None = None):
        self.session, self.actor, self.ip = session, actor, ip
        self.is_manager = actor.role.code == RoleCode.MANAGER.value
        self._robots = RobotOpsService(session, actor, ip)

    # ------------------------------------------------------------------ reads
    def _names(self, rows: list[PaperPosition]) -> dict[int, str]:
        ids = {i for r in rows for i in (r.measured_by, r.retired_by) if i}
        if not ids:
            return {}
        return {a.id: a.full_name for a in self.session.scalars(select(Account).where(Account.id.in_(ids)))}

    def out(self, rows: list[PaperPosition]) -> list[dict[str, Any]]:
        names = self._names(rows)
        papers = {p.id: p for p in self.session.scalars(select(PaperType).where(
            PaperType.id.in_({r.paper_type_id for r in rows})))} if rows else {}
        out = []
        for r in rows:
            paper = papers.get(r.paper_type_id)
            out.append({"id": r.id, "robot_id": r.robot_id, "paper_type_id": r.paper_type_id,
                        "paper_code": paper.code if paper else "", "paper_name": paper.name if paper else "",
                        "paper_size": paper.size.value if paper else "", "probe_points": r.probe_points,
                        "frame_transform": r.frame_transform, "has_motion": _has_motion(r.frame_transform), "note": r.note,
                        "is_active": r.is_active, "measured_by": r.measured_by,
                        "measured_by_name": names.get(r.measured_by or 0, ""), "created_at": r.created_at,
                        "retired_at": r.retired_at, "retired_by_name": names.get(r.retired_by or 0, "")})
        return out

    def list(self, robot_id: int, *, include_retired: bool = False) -> dict[str, Any]:
        """The robot's saved positions (in use first, newest first) and every paper on sale with whether it has one."""
        robot = self._robots._robot(robot_id)
        stmt = select(PaperPosition).where(PaperPosition.robot_id == robot.id)
        if not include_retired:
            stmt = stmt.where(PaperPosition.is_active)
        rows = list(self.session.scalars(stmt.order_by(PaperPosition.is_active.desc(), PaperPosition.created_at.desc(),
                                                       PaperPosition.id.desc())))
        saved = {r.paper_type_id for r in rows if r.is_active}
        papers = [{"id": p.id, "code": p.code, "name": p.name, "size": p.size.value, "width_mm": PAPER_MM[p.size.value][0],
                   "height_mm": PAPER_MM[p.size.value][1], "has_position": p.id in saved}
                  for p in self.session.scalars(select(PaperType).where(PaperType.is_active).order_by(PaperType.name))]
        return {"robot_id": robot.id, "robot_code": robot.code, "positions": self.out(rows), "papers": papers,
                "size_tolerance_mm": FrameChecks().max_sheet_size_dev_mm}

    # ------------------------------------------------------------------ writes
    def save(self, robot_id: int, *, paper_type_id: int, probe_points: list[Any], frame_transform: dict[str, Any] | None,
             note: str | None) -> PaperPosition:
        robot = self._robots._robot(robot_id, write=True)
        paper = self.session.get(PaperType, paper_type_id)
        if paper is None or not paper.is_active:
            raise AppError(404, "PAPER_NOT_FOUND", "Không tìm thấy loại giấy, hoặc loại giấy đã ngừng dùng.")
        check_points(probe_points, paper)
        if frame_transform is not None and frame_transform.get("schema") != MOTION_SCHEMA:
            raise AppError(422, "INVALID_CONFIG", f"Khối thông số chuyển động phải có schema = {MOTION_SCHEMA} "
                           "(khối frame_transform của calibration.json).")
        old = active_position(self.session, robot.id, paper.id, lock=True)
        if old is not None:
            old.is_active, old.retired_at, old.retired_by = False, _now(), self.actor.id
            self.session.flush()                               # before the insert: one row in use per robot and paper
        row = PaperPosition(robot_id=robot.id, paper_type_id=paper.id, probe_points=probe_points,
                            frame_transform=frame_transform, note=(note or "").strip() or None, is_active=True,
                            measured_by=self.actor.id)
        self.session.add(row)
        self.session.flush()
        self.session.refresh(row)
        audit.record(self.session, actor_id=self.actor.id, action="PAPER_POSITION_SAVE", entity_type="paper_position",
                     entity_id=row.id, new={"robot_id": robot.id, "paper_type_id": paper.id, "probes": len(probe_points),
                                            "replaces": old.id if old else None, "has_motion": _has_motion(frame_transform)},
                     ip=self.ip)
        return row

    def retire(self, position_id: int, reason: str) -> PaperPosition:
        """Takes a saved position out of use (the fixture moved, the measurement was wrong). A job on that paper then has to
        be measured again. Jobs already calibrated keep the copy they took."""
        reason = (reason or "").strip()
        if len(reason) < 5:
            raise AppError(422, "REASON_REQUIRED", "Ngừng dùng một toạ độ giấy cần ghi lý do (ít nhất 5 ký tự).")
        row = self.session.scalar(select(PaperPosition).where(PaperPosition.id == position_id).with_for_update())
        if row is None:
            raise AppError(404, "PAPER_POSITION_NOT_FOUND", "Không tìm thấy toạ độ giấy.")
        self._robots._robot(row.robot_id, write=True)
        if not row.is_active:
            raise AppError(409, "PAPER_POSITION_RETIRED", "Toạ độ giấy này đã ngừng dùng.")
        row.is_active, row.retired_at, row.retired_by = False, _now(), self.actor.id
        self.session.flush()
        audit.record(self.session, actor_id=self.actor.id, action="PAPER_POSITION_RETIRE", entity_type="paper_position",
                     entity_id=row.id, new={"robot_id": row.robot_id, "paper_type_id": row.paper_type_id}, reason=reason,
                     ip=self.ip)
        return row


def _has_motion(frame_transform: Any) -> bool:
    return isinstance(frame_transform, dict) and frame_transform.get("schema") == MOTION_SCHEMA
