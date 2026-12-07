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

0040 (owner 2026-11-30): a paper may be a sheet of any size (a small letter, a card: `PaperType.sheet_width_mm` /
`sheet_height_mm`). A position belongs to a SHEET, "A4" / "A5" / "A6" or "WxH" in mm (`trajectory.sheet_key`): two papers
of the same real size share one. The list offers A4, A5, A6 and the sheet of every paper entered in the catalogue.
`set_writing_area` lets the technician, who holds the sheet and a ruler, enter its real size, the margins that keep the
pen off the printed decoration and the printed ruling; they go to the paper's `specs` with source MEASURED (the keys the
sketch layout already reads, services/paper_look.py).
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
from app.domain import material_specs
from app.services.stroke_ai.trajectory import PAPER_MM, class_mismatch, is_sheet, nominal_mm, sheet_key, sheet_mm

MIN_POINTS = 4                 # P0, P1, P2 and at least one check point: three points always lie on one plane
MOTION_SCHEMA = "vhrs-motion/1"
SIZES = ("A4", "A5", "A6")     # the order the lists show them in (largest first)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _size(value: Any) -> str | None:
    """'A4' / '112x165' from a PaperSize, a string or None."""
    if value is None:
        return None
    return value.value if isinstance(value, PaperSize) else str(value)


def holding_size(sheet: str) -> str:
    """The smallest standard size (A6, A5, A4) that holds the sheet, either way round."""
    dims = sorted(sheet_mm(sheet))
    for name in ("A6", "A5", "A4"):
        std = sorted(PAPER_MM[name])
        if dims[0] <= std[0] + 1e-6 and dims[1] <= std[1] + 1e-6:
            return name
    raise KeyError(sheet)


AREA_SPECS = ("margin_top_mm", "margin_bottom_mm", "margin_left_mm", "margin_right_mm", "line_pitch_mm", "first_line_mm")
MIN_WRITING_MM = 10.0          # the writing area left inside the margins, each way
AREA_NOTE = "Kỹ thuật viên đo trên tờ giấy thật (trang Vị trí giấy)"


def writing_area(paper: PaperType) -> dict[str, Any]:
    """The sheet's real size (null = its whole standard size), its margins and its printed ruling, each spec with its
    source, as the technician's form shows them."""
    specs = paper.specs or {}
    out: dict[str, Any] = {
        "sheet_width_mm": float(paper.sheet_width_mm) if paper.sheet_width_mm is not None else None,
        "sheet_height_mm": float(paper.sheet_height_mm) if paper.sheet_height_mm is not None else None,
        "sources": {}}
    for key in AREA_SPECS:
        item = specs.get(key)
        out[key] = item.get("value") if isinstance(item, dict) else None
        if isinstance(item, dict):
            out["sources"][key] = item.get("source")
    return out


def _fits(sheet: str, size: str) -> bool:
    dims, std = sorted(sheet_mm(sheet)), sorted(PAPER_MM[size])
    return dims[0] <= std[0] + 1e-6 and dims[1] <= std[1] + 1e-6


SHEETS_TEXT = "A4, A5, A6 hoặc RỘNGxCAO (mm, ví dụ 112x165)"


def active_position(session: Session, robot_id: int | None, paper_size: Any, *, lock: bool = False) -> PaperPosition | None:
    """The position in use on `robot_id` for the sheet `paper_size` ("A4" / "A5" / "A6" / "WxH": give `paper.sheet`), or
    None."""
    size = _size(paper_size)
    if robot_id is None or not is_sheet(size):
        return None
    stmt = select(PaperPosition).where(PaperPosition.robot_id == robot_id, PaperPosition.sheet == size,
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
    width, height = sheet_mm(size)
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
            size = r.sheet or _size(r.paper_size)
            fit = _fit_of(r.measured_points, size)
            out.append({"id": r.id, "robot_id": r.robot_id, "paper_size": size, "standard_size": _size(r.paper_size),
                        "width_mm": sheet_mm(size)[0], "height_mm": sheet_mm(size)[1], "paper_type_id": r.paper_type_id,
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
        saved = {r.sheet for r in rows if r.is_active}
        # 0040: every paper entered in the catalogue (on sale or not), so any sheet can be measured before it is sold
        entered = list(self.session.scalars(select(PaperType).order_by(PaperType.is_active.desc(), PaperType.name)))
        papers = [{"id": p.id, "code": p.code, "name": p.name, "size": p.sheet, "standard_size": p.size.value,
                   "orientation": getattr(p.orientation, "value", p.orientation) or "PORTRAIT",
                   "width_mm": sheet_mm(p.sheet)[0], "height_mm": sheet_mm(p.sheet)[1], "has_position": p.sheet in saved,
                   "is_active": p.is_active, "writing_area": writing_area(p)} for p in entered]
        extra = {p.sheet for p in entered} - set(SIZES)
        sheets = list(SIZES) + sorted(extra, key=lambda k: (-sheet_mm(k)[0] * sheet_mm(k)[1], k))
        sizes = [{"size": s, "standard_size": holding_size(s), "custom": s not in PAPER_MM, "width_mm": sheet_mm(s)[0],
                  "height_mm": sheet_mm(s)[1], "has_position": s in saved,
                  "papers": [p.name for p in entered if p.sheet == s and p.is_active],
                  "paper_ids": [p.id for p in entered if p.sheet == s]} for s in sheets]
        return {"robot_id": robot.id, "robot_code": robot.code, "positions": self.out(rows), "sizes": sizes, "papers": papers,
                "size_tolerance_mm": FrameChecks().max_sheet_size_dev_mm}

    def check(self, robot_id: int, *, probe_points: list[Any], paper_size: str) -> dict[str, Any]:
        """What saving these corners would store, without saving: the fitted corners and each corner's deviation. Errors
        other than a corner too far off (mirrored, wrong size, ...) are raised as on save."""
        self._robots._robot(robot_id, write=True)
        if not is_sheet(paper_size):
            raise AppError(422, "PAPER_SIZE_REQUIRED", f"Chọn khổ giấy cần đo ({SHEETS_TEXT}).", {"paper_size": paper_size})
        fit = check_points(probe_points, paper_size, refuse_off=False)
        return {"paper_size": paper_size, "width_mm": sheet_mm(paper_size)[0], "height_mm": sheet_mm(paper_size)[1],
                "probe_points": fit.points, "measured_points": probe_points, **fit.to_dict()}

    # ------------------------------------------------------------------ writes
    def save(self, robot_id: int, *, probe_points: list[Any], frame_transform: dict[str, Any] | None, note: str | None,
             paper_size: str | None = None, paper_type_id: int | None = None, from_job: int | None = None) -> PaperPosition:
        """Saves the corners of one size. The client sends `paper_size`, or (0036 clients) a `paper_type_id`, which stands
        for its size; when both are sent they must agree."""
        robot = self._robots._robot(robot_id, write=True)
        paper = None
        if paper_type_id is not None:
            paper = self.session.get(PaperType, paper_type_id)
            if paper is None:
                raise AppError(404, "PAPER_NOT_FOUND", "Không tìm thấy loại giấy.")
        size = paper_size or (paper.sheet if paper else None)
        if not is_sheet(size):
            raise AppError(422, "PAPER_SIZE_REQUIRED", f"Chọn khổ giấy cần đo ({SHEETS_TEXT}).", {"paper_size": paper_size})
        if paper is not None and paper.sheet != size:
            raise AppError(422, "PAPER_SIZE_CONFLICT", f"Loại giấy {paper.name} là khổ {paper.sheet}, không phải {size}.",
                           {"paper_size": size, "paper_type_size": paper.sheet})
        fit = check_points(probe_points, size)
        if frame_transform is not None and frame_transform.get("schema") != MOTION_SCHEMA:
            raise AppError(422, "INVALID_CONFIG", f"Khối thông số chuyển động phải có schema = {MOTION_SCHEMA} "
                           "(khối frame_transform của calibration.json).")
        old = active_position(self.session, robot.id, size, lock=True)
        if old is not None:
            old.is_active, old.retired_at, old.retired_by = False, _now(), self.actor.id
            self.session.flush()                               # before the insert: one row in use per robot and size
        row = PaperPosition(robot_id=robot.id, paper_size=PaperSize(holding_size(size)), sheet=size, paper_type_id=paper.id if paper else None,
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
                                            "has_motion": _has_motion(frame_transform), "from_job": from_job},
                     ip=self.ip)
        return row

    def set_writing_area(self, paper_id: int, area: dict[str, Any]) -> PaperType:
        """0040: the real sheet, its margins and its printed ruling, as the technician measured them on the sheet. The form
        is sent whole: a field left null is removed (a margin nobody gives keeps the layout's smallest margin, no ruling
        = a plain sheet). Values are stored in the paper's specs with source MEASURED; other specs stay as they are."""
        paper = self.session.scalar(select(PaperType).where(PaperType.id == paper_id).with_for_update())
        if paper is None:
            raise AppError(404, "PAPER_NOT_FOUND", "Không tìm thấy loại giấy.")

        def bad(code: str, message: str, **details: Any) -> AppError:
            return AppError(422, code, message, details or None)

        w, h = area.get("sheet_width_mm"), area.get("sheet_height_mm")
        if (w is None) != (h is None):
            raise bad("SHEET_SIZE_INCOMPLETE", "Nhập cả chiều rộng và chiều cao tờ giấy, hoặc bỏ trống cả hai (cả khổ "
                      f"{paper.size.value}).")
        if w is not None:
            try:
                sheet = sheet_key(w, h)
            except ValueError as exc:
                raise bad("SHEET_SIZE_INVALID", f"Kích thước tờ giấy không dùng được: {exc}.", sheet_width_mm=w,
                          sheet_height_mm=h) from None
            # 0041: the class and the way the sheet lies are the Manager's; the measured sheet must suit them
            orient = getattr(paper.orientation, "value", paper.orientation) or "PORTRAIT"
            why = class_mismatch(paper.size, float(w), float(h), orient)
            if why is not None:
                raise bad("SHEET_LARGER_THAN_SIZE", f"Tờ {w:g} × {h:g} mm không hợp với khổ {paper.size.value} "
                          f"({'ngang' if orient == 'LANDSCAPE' else 'dọc'}) của loại giấy {paper.name}: {why}. Manager đổi "
                          "khổ hoặc chiều của loại giấy trước.", sheet=sheet, paper_size=paper.size.value, orientation=orient)
        else:
            orient = getattr(paper.orientation, "value", paper.orientation) or "PORTRAIT"
            sheet = sheet_key(*nominal_mm(paper.size, orient))
        # owner 2026-12-06: the sheet itself cannot change while open orders are written on it (the margins and ruling can)
        from app.services.paper_sheet import require_sheet_free    # late: this module is imported by the catalogue service
        require_sheet_free(self.session, paper, paper.sheet, sheet)
        width, height = sheet_mm(sheet)

        vals = {k: area.get(k) for k in AREA_SPECS}
        if (vals["line_pitch_mm"] is None) != (vals["first_line_mm"] is None):
            raise bad("RULING_INCOMPLETE", "Dòng kẻ cần cả khoảng cách giữa hai dòng và vị trí dòng đầu tiên; giấy trơn thì "
                      "bỏ trống cả hai.")
        m = {s_: float(vals[f"margin_{s_}_mm"] or 0) for s_ in ("top", "bottom", "left", "right")}
        if width - m["left"] - m["right"] < MIN_WRITING_MM or height - m["top"] - m["bottom"] < MIN_WRITING_MM:
            raise bad("WRITING_AREA_TOO_SMALL", f"Lề quá lớn: vùng viết còn lại phải ít nhất {MIN_WRITING_MM:g} mm mỗi chiều "
                      f"(tờ {width:g} × {height:g} mm).", margins=m, width_mm=width, height_mm=height)
        if vals["first_line_mm"] is not None:
            first = float(vals["first_line_mm"])
            if not m["top"] < first <= height - m["bottom"]:
                raise bad("RULING_OUTSIDE_AREA", f"Dòng kẻ đầu tiên ({first:g} mm từ mép trên) phải nằm dưới lề trên "
                          f"({m['top']:g} mm) và trên lề dưới ({height - m['bottom']:g} mm).", first_line_mm=first)

        specs = {k: v for k, v in (paper.specs or {}).items() if k not in AREA_SPECS}
        for key, value in vals.items():
            if value is not None:
                specs[key] = {"value": value, "source": "MEASURED", "note": AREA_NOTE}
        try:
            specs = material_specs.validate("paper", specs)
        except material_specs.SpecError as exc:
            raise AppError(422, "INVALID_SPECS", exc.message, {"key": exc.key}) from None
        old = writing_area(paper)
        paper.sheet_width_mm, paper.sheet_height_mm = w, h
        paper.specs = specs
        self.session.flush()
        new = writing_area(paper)
        audit.record(self.session, actor_id=self.actor.id, action="PAPER_WRITING_AREA_SET", entity_type="paper_type",
                     entity_id=paper.id, old=old, new={**new, "sheet": sheet}, ip=self.ip)
        return paper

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
                     entity_id=row.id, new={"robot_id": row.robot_id, "paper_size": row.sheet,
                                            "paper_type_id": row.paper_type_id}, reason=reason,
                     ip=self.ip)
        return row


def _fit_of(measured: Any, size: str) -> dict[str, Any] | None:
    """The deviations a 0038 row was saved with (recomputed from its measured corners); None for older rows."""
    if not isinstance(measured, list) or len(measured) < 4:
        return None
    try:
        return fit_sheet(measured, *sheet_mm(size)).to_dict()
    except FrameError:
        return None


def fit_for_job(pos: PaperPosition, sheet: str) -> SheetFit:
    """0041 (owner 2026-11-30): a job always calibrates on the real sheet of ITS paper. The saved corners (as measured) are
    fitted again to that sheet; refused (409 SAVED_POSITION_MISFIT) when they do not fit it: measure the corners for the job."""
    corners = pos.measured_points if isinstance(pos.measured_points, list) and len(pos.measured_points) >= 4 else pos.probe_points
    try:
        return check_points(corners, sheet)
    except AppError as exc:
        if exc.code not in ("SHEET_SIZE_MISMATCH", "CORNER_OFF_RECTANGLE"):
            raise
        w, h = sheet_mm(sheet)
        raise AppError(409, "SAVED_POSITION_MISFIT", f"Toạ độ đã lưu không khớp tờ giấy của đơn này ({w:g} × {h:g} mm): "
                       f"{exc.message} Đo 4 góc tờ giấy cho job này (và lưu lại toạ độ).",
                       {"position_id": pos.id, "sheet": sheet, "cause": exc.code, "details": exc.details}) from exc


def ruled_lines(probe_points: list[Any], paper: Any) -> list[dict[str, Any]]:
    """0041 (owner 2026-11-30): every printed line of a ruled paper in robot base coordinates, from the job's calibration:
    where the pen tip meets the start and the end of each line (inside the printed decoration's margins), so the
    technician can check line 1 on the real sheet before writing. Empty for a plain sheet or corners that make no frame."""
    from app.services import paper_look
    grid = paper_look.grid_of(paper)
    if grid is None or not grid.ruled or not probe_points or len(probe_points) < 3:
        return []
    width, height = sheet_mm(paper.sheet)
    try:
        frame = build_frame(probe_points)
    except FrameError:
        return []
    safe = grid.safe
    left, right = (safe.left if safe else 0.0), width - (safe.right if safe else 0.0)
    bottom = height - (safe.bottom if safe else 0.0)
    out, y, n = [], float(grid.first_line_mm), 1
    while y <= bottom + 1e-6 and n <= 200:
        a, b = frame.to_base([[left, y], [right, y]])
        out.append({"no": n, "y_mm": round(y, 2), "x_from_mm": round(left, 2), "x_to_mm": round(right, 2),
                    "start": {k: round(float(v), 3) for k, v in zip("xyz", a)},
                    "end": {k: round(float(v), 3) for k, v in zip("xyz", b)}})
        y, n = y + float(grid.line_pitch_mm), n + 1
    return out


def _has_motion(frame_transform: Any) -> bool:
    return isinstance(frame_transform, dict) and frame_transform.get("schema") == MOTION_SCHEMA
