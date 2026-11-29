"""Saved paper positions (owner request 2026-11-29, migrations 0036 and 0037).

The corners of the sheet used to be measured again for every job, and nothing was kept. Here the technician of a robot
measures a paper SIZE once (A4, A5 or A6, 0037; 0036 keyed it by paper type): the four corners in the robot base frame,
with the motion / workspace block of the station. The job of any order whose paper has that size then takes the saved
coordinates as its calibration (`TechnicianJobService.calibrate_from_saved`); every other gate of the job stays
(checklist, simulation, rehearsal, authorisation), because saved coordinates are only right while the fixture has not
moved and the sheet is put against the same stops.

What is saved is checked harder than a job's own calibration, since it is reused: four points (three always fit a plane),
not mirrored, and the corners must span that size (`motion.frame.sheet_mismatch`).

0038 (owner 2026-11-29): corners measured by hand do not form a rectangle. What is saved as `probe_points` is the rectangle
of the sheet's real size that fits the four measured corners best (`motion.frame.fit_sheet`); a corner further than
`FrameChecks.max_corner_dev_mm` from it is refused (`CORNER_OFF_RECTANGLE`: measure that corner again). The measured corners
are kept in `measured_points`. `check()` gives the same answer without saving, for the measure dialog.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain import job_rules as jr
from app.models.account import Account, RoleCode
from app.models.catalog import PaperSize, PaperType
from app.models.ops import PaperPosition
from app.services import audit
from app.services.motion.frame import (FrameChecks, FrameError, SheetFit, build_frame, fit_sheet, sheet_mismatch,
                                       sheet_mismatch_text)
from app.services.robot_ops import RobotOpsService
from app.services.stroke_ai.trajectory import PAPER_MM

MIN_POINTS = 4                 # P0, P1, P2 and at least one check point: three points always lie on one plane
MOTION_SCHEMA = "vhrs-motion/1"
SIZES = ("A4", "A5", "A6")     # the order the lists show them in (largest first)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _size(value: Any) -> str | None:
    """'A4' from a PaperSize, a string or None."""
    if value is None:
        return None
    return value.value if isinstance(value, PaperSize) else str(value)


def active_position(session: Session, robot_id: int | None, paper_size: Any, *, lock: bool = False) -> PaperPosition | None:
    """The position in use on `robot_id` for sheets of `paper_size` (A4 / A5 / A6), or None."""
    size = _size(paper_size)
    if robot_id is None or size not in PAPER_MM:
        return None
    stmt = select(PaperPosition).where(PaperPosition.robot_id == robot_id, PaperPosition.paper_size == PaperSize(size),
                                       PaperPosition.is_active)
    return session.scalar(stmt.with_for_update() if lock else stmt)


def check_points(probe_points: list[Any], paper_size: Any, *, refuse_off: bool = True) -> SheetFit:
    """Everything a saved position must satisfy for a sheet of `paper_size`, then the sheet-sized rectangle fitted to the
    corners. Raises AppError (422); with `refuse_off` also when a corner is too far from that rectangle."""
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
    size = _size(paper_size)
    width, height = PAPER_MM[size]
    wrong = sheet_mismatch(probe_points, width, height)
    if wrong is not None:
        raise AppError(422, "SHEET_SIZE_MISMATCH", sheet_mismatch_text(wrong, size), wrong)
    try:
        fit = fit_sheet(probe_points, width, height)
    except FrameError as exc:
        raise AppError(422, exc.code, exc.message, exc.details) from exc
    if refuse_off and fit.off:
        listed = ", ".join(f"{c['corner']} lệch {c['deviation_mm']:g} mm" for c in fit.to_dict()["corners"] if not c["ok"])
        raise AppError(422, "CORNER_OFF_RECTANGLE", f"Góc đo chưa khớp tờ giấy {size}: {listed} so với hình chữ nhật {width:g} x "
                       f"{height:g} mm khớp nhất (cho phép {fit.limit_mm:g} mm). Một góc đặt sai làm lệch cả các góc khác; góc "
                       f"nghi đo sai nhất: {fit.suspect}. Đặt lại đầu bút đúng góc đó rồi đo lại.",
                       fit.to_dict())
    return fit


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
        type_ids = {r.paper_type_id for r in rows if r.paper_type_id}
        papers = {p.id: p for p in self.session.scalars(select(PaperType).where(PaperType.id.in_(type_ids)))} if type_ids else {}
        out = []
        for r in rows:
            paper = papers.get(r.paper_type_id or 0)
            size = _size(r.paper_size)
            fit = _fit_of(r.measured_points, size)
            out.append({"id": r.id, "robot_id": r.robot_id, "paper_size": size, "width_mm": PAPER_MM[size][0],
                        "height_mm": PAPER_MM[size][1], "paper_type_id": r.paper_type_id,
                        "paper_code": paper.code if paper else "", "paper_name": paper.name if paper else "",
                        "probe_points": r.probe_points, "measured_points": r.measured_points, "fit": fit,
                        "frame_transform": r.frame_transform,
                        "has_motion": _has_motion(r.frame_transform), "note": r.note, "is_active": r.is_active,
                        "measured_by": r.measured_by, "measured_by_name": names.get(r.measured_by or 0, ""),
                        "created_at": r.created_at, "retired_at": r.retired_at,
                        "retired_by_name": names.get(r.retired_by or 0, "")})
        return out

    def list(self, robot_id: int, *, include_retired: bool = False) -> dict[str, Any]:
        """The robot's saved positions (in use first, newest first), every size with whether it has one and the papers on
        sale of that size, and (kept for older clients) every paper on sale with whether its size has one."""
        robot = self._robots._robot(robot_id)
        stmt = select(PaperPosition).where(PaperPosition.robot_id == robot.id)
        if not include_retired:
            stmt = stmt.where(PaperPosition.is_active)
        rows = list(self.session.scalars(stmt.order_by(PaperPosition.is_active.desc(), PaperPosition.created_at.desc(),
                                                       PaperPosition.id.desc())))
        saved = {_size(r.paper_size) for r in rows if r.is_active}
        on_sale = list(self.session.scalars(select(PaperType).where(PaperType.is_active).order_by(PaperType.name)))
        papers = [{"id": p.id, "code": p.code, "name": p.name, "size": p.size.value, "width_mm": PAPER_MM[p.size.value][0],
                   "height_mm": PAPER_MM[p.size.value][1], "has_position": p.size.value in saved} for p in on_sale]
        sizes = [{"size": s, "width_mm": PAPER_MM[s][0], "height_mm": PAPER_MM[s][1], "has_position": s in saved,
                  "papers": [p.name for p in on_sale if p.size.value == s]} for s in SIZES if s in PAPER_MM]
        return {"robot_id": robot.id, "robot_code": robot.code, "positions": self.out(rows), "sizes": sizes, "papers": papers,
                "size_tolerance_mm": FrameChecks().max_sheet_size_dev_mm}

    def check(self, robot_id: int, *, probe_points: list[Any], paper_size: str) -> dict[str, Any]:
        """What saving these corners would store, without saving: the fitted corners and each corner's deviation. Errors
        other than a corner too far off (mirrored, wrong size, ...) are raised as on save."""
        self._robots._robot(robot_id, write=True)
        if paper_size not in PAPER_MM:
            raise AppError(422, "PAPER_SIZE_REQUIRED", f"Chọn khổ giấy cần đo ({', '.join(SIZES)}).", {"paper_size": paper_size})
        fit = check_points(probe_points, paper_size, refuse_off=False)
        return {"paper_size": paper_size, "width_mm": PAPER_MM[paper_size][0], "height_mm": PAPER_MM[paper_size][1],
                "probe_points": fit.points, "measured_points": probe_points, **fit.to_dict()}

    # ------------------------------------------------------------------ writes
    def save(self, robot_id: int, *, probe_points: list[Any], frame_transform: dict[str, Any] | None, note: str | None,
             paper_size: str | None = None, paper_type_id: int | None = None) -> PaperPosition:
        """Saves the corners of one size. The client sends `paper_size`, or (0036 clients) a `paper_type_id`, which stands
        for its size; when both are sent they must agree."""
        robot = self._robots._robot(robot_id, write=True)
        paper = None
        if paper_type_id is not None:
            paper = self.session.get(PaperType, paper_type_id)
            if paper is None or not paper.is_active:
                raise AppError(404, "PAPER_NOT_FOUND", "Không tìm thấy loại giấy, hoặc loại giấy đã ngừng dùng.")
        size = paper_size or (paper.size.value if paper else None)
        if size not in PAPER_MM:
            raise AppError(422, "PAPER_SIZE_REQUIRED", f"Chọn khổ giấy cần đo ({', '.join(SIZES)}).", {"paper_size": paper_size})
        if paper is not None and paper.size.value != size:
            raise AppError(422, "PAPER_SIZE_CONFLICT", f"Loại giấy {paper.name} là khổ {paper.size.value}, không phải {size}.",
                           {"paper_size": size, "paper_type_size": paper.size.value})
        fit = check_points(probe_points, size)
        if frame_transform is not None and frame_transform.get("schema") != MOTION_SCHEMA:
            raise AppError(422, "INVALID_CONFIG", f"Khối thông số chuyển động phải có schema = {MOTION_SCHEMA} "
                           "(khối frame_transform của calibration.json).")
        old = active_position(self.session, robot.id, size, lock=True)
        if old is not None:
            old.is_active, old.retired_at, old.retired_by = False, _now(), self.actor.id
            self.session.flush()                               # before the insert: one row in use per robot and size
        row = PaperPosition(robot_id=robot.id, paper_size=PaperSize(size), paper_type_id=paper.id if paper else None,
                            probe_points=fit.points, measured_points=probe_points, frame_transform=frame_transform,
                            note=(note or "").strip() or None,
                            is_active=True, measured_by=self.actor.id)
        self.session.add(row)
        self.session.flush()
        self.session.refresh(row)
        audit.record(self.session, actor_id=self.actor.id, action="PAPER_POSITION_SAVE", entity_type="paper_position",
                     entity_id=row.id, new={"robot_id": robot.id, "paper_size": size, "paper_type_id": row.paper_type_id,
                                            "probes": len(probe_points), "replaces": old.id if old else None,
                                            "max_corner_deviation_mm": round(fit.max_mm, 2),
                                            "has_motion": _has_motion(frame_transform)},
                     ip=self.ip)
        return row

    def retire(self, position_id: int, reason: str) -> PaperPosition:
        """Takes a saved position out of use (the fixture moved, the measurement was wrong). A job on a paper of that size
        then has to be measured again. Jobs already calibrated keep the copy they took."""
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
                     entity_id=row.id, new={"robot_id": row.robot_id, "paper_size": _size(row.paper_size),
                                            "paper_type_id": row.paper_type_id}, reason=reason,
                     ip=self.ip)
        return row


def _fit_of(measured: Any, size: str) -> dict[str, Any] | None:
    """The deviations a 0038 row was saved with (recomputed from its measured corners); None for older rows."""
    if not isinstance(measured, list) or len(measured) < 4:
        return None
    try:
        return fit_sheet(measured, *PAPER_MM[size]).to_dict()
    except FrameError:
        return None


def _has_motion(frame_transform: Any) -> bool:
    return isinstance(frame_transform, dict) and frame_transform.get("schema") == MOTION_SCHEMA
