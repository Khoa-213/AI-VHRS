"""Manager-side catalog and pricing administration: FR-30 (versioned prices), FR-39 (robots), FR-41 (materials,
compatibility, stock), FR-42 (templates, handwriting styles).

Every change is audited with its old and new values. Codes are immutable once created. Rows are never deleted
(orders and quotations reference them); they are switched off with is_active instead.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain import pricing_config_rules
from app.models.account import Account
from app.models.catalog import InkColor, PaperPenCompat, PaperType, PenType, PricingConfig, Template
from app.models.ops import ACTIVE_JOB_STATUSES, Robot, RobotStatus
from app.models.order import HandwritingStyle, StyleStatus
from app.repositories.catalog import CatalogRepository
from app.services import handwriting_styles as styles_svc
from app.repositories.ops import JobRepository, RobotRepository
from app.domain import material_specs
from app.services import audit, catalog_media
from app.services.stock import Ledger
from app.services.stroke_ai.outline_font import OUTLINE_PREFIX
from app.services.stroke_ai.text_to_stroke import FONT_PREFIX, SUPPORTED_FONTS

log = logging.getLogger(__name__)

# 0030, product photos: material -> (model, audit entity, message when the row does not exist)
IMAGE_OF = {"paper": (PaperType, "paper_type", "Không tìm thấy loại giấy."),
            "pen": (PenType, "pen_type", "Không tìm thấy loại bút."),
            "ink": (InkColor, "ink_color", "Không tìm thấy màu mực.")}
IMAGE_MAX_AGE = 86400            # seconds a served photo may stay cached; a removed photo is gone everywhere within a day
FACE_ASPECT_TOLERANCE = 0.06     # a sheet picture may be this far (relative) from the proportion of the paper's size
# What a sheet picture says about the paper is written into its specs as an estimate. These notes mark such values: a later
# picture replaces them, while a value a person entered (any other note, or MEASURED / SUPPLIER) is never touched.
FACE_READ_NOTE = "Tự lấy từ ảnh mặt giấy đã tải lên, chưa đo trên giấy thật."
READ_NOTES = ("Tự lấy từ ảnh mặt giấy", "Lấy từ ảnh của nhà bán")
FACE_READ_KEYS = ("tone_hex", "line_pitch_mm", "first_line_mm", "margin_top_mm", "margin_bottom_mm", "margin_left_mm",
                  "margin_right_mm")

PRICING_FIELDS = ("u_ot1", "u_ot2", "u_ot3", "w_min", "s_ot1", "s_ot2", "s_ot3", "k_simple", "k_medium", "k_complex",
                  "discount_tiers", "p_min_pct", "adjust_threshold_pct", "canvas_mm_per_char")


def _plain(v: Any) -> Any:
    """JSON-safe form of a value for the audit log."""
    return str(v) if isinstance(v, Decimal) else (v.value if hasattr(v, "value") else v)


def _snapshot(row: Any, fields: tuple[str, ...] | list[str]) -> dict[str, Any]:
    return {f: _plain(getattr(row, f)) for f in fields}


class ManagerCatalogService:
    def __init__(self, session: Session, manager: Account, ip: str | None = None):
        self.session, self.manager, self.ip = session, manager, ip
        self.catalog = CatalogRepository(session)
        self.robots = RobotRepository(session)
        self.jobs = JobRepository(session)

    def _audit(self, action: str, entity: str, entity_id: int, old: dict | None = None, new: dict | None = None,
               reason: str | None = None) -> None:
        audit.record(self.session, actor_id=self.manager.id, action=action, entity_type=entity, entity_id=entity_id,
                     old=old, new=new, reason=reason, ip=self.ip)

    def _apply(self, row: Any, changes: dict[str, Any], fields: tuple[str, ...]) -> tuple[dict, dict]:
        old, new = {}, {}
        for f in fields:
            if changes.get(f) is not None and changes[f] != getattr(row, f):      # null = field not provided
                old[f], new[f] = _snapshot(row, [f])[f], _plain(changes[f])
                setattr(row, f, changes[f])
        if not new:
            raise AppError(422, "NO_CHANGES", "Không có thay đổi nào để lưu.")
        self.session.flush()
        self.session.refresh(row)
        return old, new

    def _new_code(self, model: Any, code: str) -> None:
        if self.catalog.code_taken(model, code):
            raise AppError(409, "CODE_TAKEN", f"Mã '{code}' đã tồn tại.")

    # ------------------------------------------------------------------ papers
    def create_paper(self, data: dict[str, Any]) -> PaperType:
        data = {k: v for k, v in data.items() if not (k == "min_qty" and v is None)}     # null: the column default
        self._new_code(PaperType, data["code"])
        row = self.catalog.add(PaperType(**data))
        self._audit("CATALOG_PAPER_CREATE", "paper_type", row.id, new=_snapshot(row, list(data)))
        self._opening_stock("PAPER", row)
        return row

    def update_paper(self, paper_id: int, changes: dict[str, Any]) -> PaperType:
        row = self._locked(PaperType, paper_id, "Không tìm thấy loại giấy.")
        old, new = self._apply(row, changes, ("name", "gsm", "surface", "size", "unit_price", "is_active", "min_qty"))
        self._audit("CATALOG_PAPER_UPDATE", "paper_type", row.id, old, new)
        return row

    # ------------------------------------------------------------------ pens / inks
    def create_pen(self, data: dict[str, Any]) -> PenType:
        data = {k: v for k, v in data.items() if not (k == "min_qty" and v is None)}     # null: the column default
        self._new_code(PenType, data["code"])
        row = self.catalog.add(PenType(**data))
        self._audit("CATALOG_PEN_CREATE", "pen_type", row.id, new=_snapshot(row, list(data)))
        self._opening_stock("PEN", row)
        return row

    def update_pen(self, pen_id: int, changes: dict[str, Any]) -> PenType:
        row = self._locked(PenType, pen_id, "Không tìm thấy loại bút.")
        merged = {f: changes[f] if changes.get(f) is not None else getattr(row, f)
                  for f in ("f_min_n", "f_target_n", "f_max_n", "f_hard_n")}
        if not (0 < merged["f_min_n"] < merged["f_target_n"] < merged["f_max_n"] < merged["f_hard_n"]):
            raise AppError(422, "INVALID_FORCE_PROFILE", "Cần 0 < F_min < F_target < F_max < F_hard.")
        old, new = self._apply(row, changes, ("name", "category", "stroke_width_mm", "f_target_n", "f_min_n", "f_max_n",
                                              "f_hard_n", "v_max_mm_s", "surcharge", "is_active", "min_qty"))
        self._audit("CATALOG_PEN_UPDATE", "pen_type", row.id, old, new)
        return row

    def create_ink(self, pen_id: int, data: dict[str, Any]) -> InkColor:
        data = {k: v for k, v in data.items() if not (k == "min_qty" and v is None)}     # null: the column default
        if self.catalog.pen(pen_id) is None:
            raise AppError(404, "PEN_NOT_FOUND", "Không tìm thấy loại bút.")
        if any(i.name.lower() == data["name"].lower() for i in self.catalog.all_inks(pen_id)):
            raise AppError(409, "NAME_TAKEN", "Bút này đã có màu mực cùng tên.")
        row = self.catalog.add(InkColor(pen_type_id=pen_id, **data))
        self._audit("CATALOG_INK_CREATE", "ink_color", row.id, new=_snapshot(row, ["pen_type_id", *data]))
        self._opening_stock("INK", row)
        return row

    def update_ink(self, ink_id: int, changes: dict[str, Any]) -> InkColor:
        row = self._locked(InkColor, ink_id, "Không tìm thấy màu mực.")
        old, new = self._apply(row, changes, ("name", "hex_code", "unit_price", "is_active", "min_qty"))
        self._audit("CATALOG_INK_UPDATE", "ink_color", row.id, old, new)
        return row

    # ------------------------------------------------------------------ product photos (migration 0030)
    def _after_commit(self, fn: Callable[[], None]) -> None:
        """Run `fn` once this request's transaction is committed (never when it is rolled back). A failure is logged:
        the database is already right, only an unused file stays behind."""
        done = []

        def run(session: Session) -> None:
            # AR-08 (audit 2026-11-27): "after_commit" also fires when a SAVEPOINT is released. Deleting the old file then
            # would lose it for good if the request is rolled back afterwards; wait for the real commit, then run once.
            # (The listener stays on this request's session; removing it from inside its own event is not allowed.)
            if done or session.in_nested_transaction():
                return
            done.append(True)
            try:
                fn()
            except Exception:
                log.warning("catalog media: clean-up after commit failed", exc_info=True)

        def cancel(_session: Session, previous_transaction: Any) -> None:
            if previous_transaction.parent is None:              # the whole transaction was rolled back: keep the file
                done.append(True)
        event.listen(self.session, "after_commit", run)
        event.listen(self.session, "after_soft_rollback", cancel)

    def set_image(self, material: str, row_id: int, data: bytes, media: Any) -> Any:
        """Store the workshop's photo of a paper / pen / ink and point the row to it. The upload is normalised first
        (services.catalog_media: real type, size limits, upright, at most 800 px, WebP, no EXIF). The previous photo is
        deleted from storage once the change is committed."""
        model, entity, missing = IMAGE_OF[material]
        row = self._locked(model, row_id, missing)
        if media is None:
            raise AppError(503, "STORAGE_NOT_CONFIGURED", "Chưa cấu hình dịch vụ lưu trữ file.")
        stored, width, height = catalog_media.normalise(data)
        path = catalog_media.object_path(material, row.id, stored)
        old = row.image_path
        media.write(path, stored, catalog_media.CONTENT_TYPE, max_age=IMAGE_MAX_AGE)
        row.image_path, row.image_updated_at = path, datetime.now(timezone.utc)
        self.session.flush()
        self.session.refresh(row)
        self._audit("CATALOG_IMAGE_SET", entity, row.id, {"image_path": old},
                    {"image_path": path, "width": width, "height": height, "bytes": len(stored)})
        if old and old != path:
            self._after_commit(lambda: media.delete(old))
        return row

    @staticmethod
    def _read_from_picture(key: str, specs: dict[str, Any]) -> bool:
        """This spec may be written from a sheet picture: nobody gave it, or it came from a picture before."""
        item = specs.get(key)
        if not isinstance(item, dict):
            return True
        return item.get("source") == "ASSUMED" and str(item.get("note") or "").startswith(READ_NOTES)

    def _specs_from_face(self, row: Any, stored: bytes) -> dict[str, Any]:
        """The paper's specs after its sheet picture was read: the sheet's colour, and for a ruled sheet the place of its
        printed lines. Estimates (source ASSUMED, `FACE_READ_NOTE`); values from an earlier picture that this picture does
        not show any more (it has no lines) are taken out with it. Returns {key: value} of what changed."""
        import cv2
        import numpy as np

        from app.services.stroke_ai import sheet_reading
        face = cv2.imdecode(np.frombuffer(stored, np.uint8), cv2.IMREAD_COLOR)
        if face is None:
            return {}
        found = sheet_reading.read(face, row.size.value)
        specs = dict(row.specs or {})
        changed: dict[str, Any] = {}
        for key in FACE_READ_KEYS:
            if not self._read_from_picture(key, specs):
                continue                                  # somebody's own value: kept
            if key in found:
                item = {"value": found[key], "source": "ASSUMED", "note": FACE_READ_NOTE}
                if specs.get(key, {}).get("value") != found[key] or specs.get(key, {}).get("note") != FACE_READ_NOTE:
                    changed[key] = found[key]
                specs[key] = item
            elif key in specs:
                del specs[key]
                changed[key] = None
        if changed:
            row.specs = material_specs.validate("paper", specs)
        return changed

    def set_face(self, paper_id: int, data: bytes, media: Any, *, read: bool = True) -> Any:
        """Store the flat picture of one sheet of a paper (migration 0039): the sketch is drawn on it. It must show the
        WHOLE sheet upright and nothing else: a different proportion than the paper's size is refused, because a picture
        of part of the sheet (or of a stack seen from the side) would put the printed lines in the wrong place.

        With `read` (the default) the picture is also read for the paper's colour and printed ruling, so that a new paper
        needs nothing but this upload to appear in the sketch with the text on its lines (`_specs_from_face`)."""
        from app.services import paper_look
        from app.services.stroke_ai.trajectory import PAPER_MM
        row = self._locked(PaperType, paper_id, "Không tìm thấy loại giấy.")
        if media is None:
            raise AppError(503, "STORAGE_NOT_CONFIGURED", "Chưa cấu hình dịch vụ lưu trữ file.")
        stored, width, height = catalog_media.normalise(data, max_side=paper_look.FACE_MAX_SIDE)
        sheet_w, sheet_h = PAPER_MM[row.size.value]
        off = abs(width / height - sheet_w / sheet_h) / (sheet_w / sheet_h)
        if off > FACE_ASPECT_TOLERANCE:
            raise AppError(422, "FACE_WRONG_SHAPE",
                           f"Ảnh mặt giấy phải là cả tờ {row.size.value} đặt đứng ({sheet_w:g} × {sheet_h:g} mm, tỉ lệ "
                           f"{sheet_w / sheet_h:.3f}); ảnh này {width} × {height} (tỉ lệ {width / height:.3f}). Hãy cắt ảnh "
                           "sát bốn mép tờ giấy.", {"width": width, "height": height, "paper_size": row.size.value})
        path = catalog_media.object_path("paper", row.id, stored, prefix="face-")
        old = row.face_path
        media.write(path, stored, catalog_media.CONTENT_TYPE, max_age=IMAGE_MAX_AGE)
        row.face_path, row.face_updated_at = path, datetime.now(timezone.utc)
        filled = self._specs_from_face(row, stored) if read else {}
        self.session.flush()
        self.session.refresh(row)
        self._audit("CATALOG_FACE_SET", "paper_type", row.id, {"face_path": old},
                    {"face_path": path, "width": width, "height": height, "bytes": len(stored), "specs_read": filled})
        if old and old != path:
            self._after_commit(lambda: media.delete(old))
        return row

    def remove_face(self, paper_id: int, media: Any) -> Any:
        """Take the sheet picture off a paper: its sketches are drawn on the paper's colour again."""
        row = self._locked(PaperType, paper_id, "Không tìm thấy loại giấy.")
        old = row.face_path
        if old is None:
            return row
        row.face_path, row.face_updated_at = None, None
        self.session.flush()
        self.session.refresh(row)
        self._audit("CATALOG_FACE_REMOVE", "paper_type", row.id, {"face_path": old}, {"face_path": None})
        if media is not None:
            self._after_commit(lambda: media.delete(old))
        return row

    def remove_image(self, material: str, row_id: int, media: Any) -> Any:
        """Take the photo off a paper / pen / ink (asked twice: nothing more to do). The file is deleted after the commit."""
        model, entity, missing = IMAGE_OF[material]
        row = self._locked(model, row_id, missing)
        old = row.image_path
        if old is None:
            return row
        row.image_path, row.image_updated_at = None, datetime.now(timezone.utc)
        self.session.flush()
        self.session.refresh(row)
        self._audit("CATALOG_IMAGE_REMOVE", entity, row.id, {"image_path": old}, {"image_path": None})
        if media is not None:
            self._after_commit(lambda: media.delete(old))
        return row

    # ------------------------------------------------------------------ stock (FR-41)
    def adjust_stock(self, kind: str, row_id: int, mode: str, quantity: int, reason: str) -> Any:
        """The Manager's count (Kiểm kê) or a manual change: one ADJUST row in the stock ledger (migration 0033)."""
        model = {"paper": PaperType, "pen": PenType, "ink": InkColor}[kind]
        row = self._locked(model, row_id, "Không tìm thấy vật tư.")
        before = row.stock_qty
        after = quantity if mode == "SET" else before + quantity
        if after < 0:
            raise AppError(422, "STOCK_NEGATIVE", "Tồn kho không được âm.", {"current": before})
        if after != before:
            Ledger(self.session, self.manager.id).move("ADJUST", kind.upper(), row.id, after - before, reason=reason)
        self.session.flush()
        self.session.refresh(row)
        self._audit("STOCK_ADJUST", {"paper": "paper_type", "pen": "pen_type", "ink": "ink_color"}[kind], row.id,
                    {"stock_qty": before}, {"stock_qty": after}, reason=reason)
        return row

    def _opening_stock(self, item_kind: str, row: Any) -> None:
        """A material created with stock: the ledger starts with that level, so the ledger always adds up to stock_qty."""
        if row.stock_qty:
            qty, row.stock_qty = row.stock_qty, 0
            self.session.flush()
            Ledger(self.session, self.manager.id).move("ADJUST", item_kind, row.id, qty, reason="Tồn đầu khi tạo vật tư")
            self.session.refresh(row)

    # ------------------------------------------------------------------ compatibility (BR-05, BR-06)
    def set_compat(self, paper_id: int, pen_id: int, compatible: bool, note: str | None) -> PaperPenCompat:
        if self.catalog.paper(paper_id) is None or self.catalog.pen(pen_id) is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy loại giấy hoặc loại bút.")
        row = self.catalog.compat(paper_id, pen_id)
        old = None if row is None else {"is_compatible": row.is_compatible, "note": row.note}
        if row is None:
            row = self.catalog.add(PaperPenCompat(paper_type_id=paper_id, pen_type_id=pen_id, is_compatible=compatible,
                                                  note=note, updated_by=self.manager.id))
        else:
            row.is_compatible, row.note, row.updated_by = compatible, note, self.manager.id
            self.session.flush()
        self._audit("CATALOG_COMPAT_SET", "paper_pen_compat", paper_id, old,
                    {"pen_type_id": pen_id, "is_compatible": compatible, "note": note})
        return row

    # ------------------------------------------------------------------ templates (FR-42)
    @staticmethod
    def _check_font(font_uri: str) -> None:
        if font_uri.startswith(OUTLINE_PREFIX):
            path = font_uri[len(OUTLINE_PREFIX):]
            if not (path.startswith("fonts/") and path.lower().endswith((".ttf", ".otf")) and ".." not in path):
                raise AppError(422, "UNSUPPORTED_FONT", "font_uri dạng 'outline:fonts/<tên>/<file>.ttf|otf'.")
            return
        if not font_uri.startswith(FONT_PREFIX) or font_uri[len(FONT_PREFIX):] not in SUPPORTED_FONTS:
            raise AppError(422, "UNSUPPORTED_FONT", "font_uri phải có dạng 'hershey:<tên>' (font được hỗ trợ) hoặc "
                           "'outline:fonts/<tên>/<file>.ttf'.", {"supported": sorted(SUPPORTED_FONTS)})

    def create_template(self, data: dict[str, Any]) -> Template:
        self._new_code(Template, data["code"])
        self._check_font(data["font_uri"])
        row = self.catalog.add(Template(created_by=self.manager.id, **data))
        self._audit("TEMPLATE_CREATE", "template", row.id, new=_snapshot(row, ["code", "name", "kind", "font_uri",
                                                                              "is_active"]))
        return row

    def update_template(self, template_id: int, changes: dict[str, Any]) -> Template:
        row = self._locked(Template, template_id, "Không tìm thấy mẫu chữ.")
        if changes.get("font_uri") is not None:
            self._check_font(changes["font_uri"])
        old, new = self._apply(row, changes, ("name", "kind", "font_uri", "is_active"))
        self._audit("TEMPLATE_UPDATE", "template", row.id, old, new)
        return row

    # ------------------------------------------------------------------ handwriting styles (FR-42)
    def styles(self, status: StyleStatus | None) -> list[HandwritingStyle]:
        stmt = select(HandwritingStyle).order_by(HandwritingStyle.created_at.desc(), HandwritingStyle.id.desc())
        if status is not None:
            stmt = stmt.where(HandwritingStyle.status == status)
        return list(self.session.scalars(stmt))

    def _style(self, style_id: int) -> HandwritingStyle:
        row = self.catalog.lock(HandwritingStyle, style_id)
        if row is None:
            raise AppError(404, "STYLE_NOT_FOUND", "Không tìm thấy bộ nét.")
        if row.status != StyleStatus.PENDING_REVIEW:
            raise AppError(409, "STYLE_NOT_PENDING", "Bộ nét không ở trạng thái chờ duyệt.")
        return row

    def style_detail(self, style_id: int) -> dict[str, Any]:
        """OT-2 O2: a style with every box of its sample sheet (status, traced strokes, rejected or not)."""
        row = self.session.get(HandwritingStyle, style_id)
        if row is None or row.status in (StyleStatus.DRAFT, StyleStatus.DELETED):
            raise AppError(404, "STYLE_NOT_FOUND", "Không tìm thấy bộ nét.")
        return styles_svc.describe(self.session, row, with_strokes=True)

    def set_sample(self, style_id: int, sample_id: str, rejected: bool) -> dict[str, Any]:
        """OT-2 O2: drop (or take back) one sample before approving; `sample_id` is a box ("p1c07") or a mark of a carrier box
        ("p3c32:acute")."""
        row = self._style(style_id)
        before = list(row.rejected_samples or [])
        styles_svc.toggle_sample(self.session, row, sample_id, rejected)
        self.session.flush()
        self._audit("STYLE_SAMPLE_REJECT" if rejected else "STYLE_SAMPLE_RESTORE", "handwriting_style", row.id,
                    {"rejected_samples": before}, {"rejected_samples": row.rejected_samples})
        return styles_svc.describe(self.session, row, with_strokes=True)

    def style_cell_image(self, style_id: int, cell_id: str, storage) -> bytes:
        row = self.session.get(HandwritingStyle, style_id)
        if row is None or row.status in (StyleStatus.DRAFT, StyleStatus.DELETED):
            raise AppError(404, "STYLE_NOT_FOUND", "Không tìm thấy bộ nét.")
        return styles_svc.cell_image(self.session, storage, row, cell_id)

    def approve_style(self, style_id: int, storage=None) -> HandwritingStyle:
        row = self._style(style_id)
        if not row.right_to_use_confirmed:                           # FR-07 / BR-23
            raise AppError(409, "RIGHT_TO_USE_NOT_CONFIRMED", "Khách chưa xác nhận quyền sử dụng nét chữ này.")
        gs = styles_svc.write_glyph_set(self.session, row, storage)     # OT-2 O2: sheet styles get their glyph set
        row.status, row.approved_by, row.approved_at = StyleStatus.APPROVED, self.manager.id, datetime.now(timezone.utc)
        row.updated_at = row.approved_at
        self.session.flush()
        self._audit("STYLE_APPROVE", "handwriting_style", row.id, {"status": "PENDING_REVIEW"},
                    {"status": "APPROVED", **({"coverage_pct": gs["coverage_pct"], "missing": gs["missing"]} if gs else {})})
        return row

    def reject_style(self, style_id: int, reason: str) -> HandwritingStyle:
        row = self._style(style_id)
        row.status, row.approved_by, row.approved_at = StyleStatus.REJECTED, self.manager.id, datetime.now(timezone.utc)
        row.review_note, row.updated_at = reason, row.approved_at
        self.session.flush()
        self._audit("STYLE_REJECT", "handwriting_style", row.id, {"status": "PENDING_REVIEW"}, {"status": "REJECTED"},
                    reason=reason)
        return row

    # ------------------------------------------------------------------ robots (FR-39)
    def create_robot(self, data: dict[str, Any]) -> Robot:
        if self.robots.by_code(data["code"]) is not None:
            raise AppError(409, "CODE_TAKEN", f"Mã robot '{data['code']}' đã tồn tại.")
        if data.get("status") == RobotStatus.BUSY:
            raise AppError(422, "STATUS_NOT_SETTABLE", "BUSY do hệ thống đặt khi robot có job đang chạy.")
        row = self.robots.add(Robot(**data))
        self._audit("ROBOT_CREATE", "robot", row.id, new=_snapshot(row, ["code", "robot_type", "station", "status",
                                                                        "is_simulated"]))
        return row

    def update_robot(self, robot_id: int, changes: dict[str, Any]) -> tuple[Robot, list[int]]:
        row = self.robots.get(robot_id, lock=True)
        if row is None:
            raise AppError(404, "ROBOT_NOT_FOUND", "Không tìm thấy robot.")
        if changes.get("status") == RobotStatus.BUSY:
            raise AppError(422, "STATUS_NOT_SETTABLE", "BUSY do hệ thống đặt khi robot có job đang chạy.")
        old, new = self._apply(row, changes, ("robot_type", "station", "status", "is_simulated",
                                              "supported_pen_categories", "note"))
        self._audit("ROBOT_UPDATE", "robot", row.id, old, new)
        affected: list[int] = []
        if row.status in (RobotStatus.MAINTENANCE, RobotStatus.BROKEN):
            if "status" in new:
                # TP-01: taking a robot out of service must also stop it; until now only the row changed
                from app.services.robot_link import halt_robot  # late import: robot_link pulls in the live hub
                halt_robot(self.session, row.id, by=self.manager.id, reason=f"Robot chuyển sang {row.status.value}", ip=self.ip)
            # Jobs already planned on this robot must be moved by the Manager (reschedule); list them.
            affected = [j.id for j in self.jobs.future_for_robot(row.id, datetime.now(timezone.utc))
                        if j.status in ACTIVE_JOB_STATUSES]
        return row, affected

    # ------------------------------------------------------------------ pricing versions (FR-30)
    def pricing_current(self) -> PricingConfig:
        cfg = self.catalog.active_pricing()
        if cfg is None:
            raise AppError(404, "PRICING_NOT_CONFIGURED", "Chưa có bảng giá đang áp dụng.")
        return cfg

    def pricing_versions(self) -> list[PricingConfig]:
        return self.catalog.pricing_versions()

    def save_pricing(self, changes: dict[str, Any], note: str | None) -> PricingConfig:
        """Each save creates a NEW version and makes it the active one; old versions and the quotations that
        used them stay untouched (a quotation keeps its own price snapshot, BR-08)."""
        base = self.catalog.lock_active_pricing()
        values = {f: (changes[f] if f in changes else (getattr(base, f) if base else None)) for f in PRICING_FIELDS}
        missing = [f for f, v in values.items() if v is None]
        if missing:
            raise AppError(422, "PRICING_INCOMPLETE", "Chưa có bảng giá hiện hành; cần nhập đủ mọi tham số.",
                           {"missing": missing})
        if base is not None and all(self._same(values[f], getattr(base, f)) for f in PRICING_FIELDS):
            raise AppError(422, "NO_CHANGES", "Không có thay đổi nào so với bảng giá hiện hành.")
        problems = pricing_config_rules.validate(values)
        if problems:
            raise AppError(422, "INVALID_PRICING", "Tham số bảng giá không hợp lệ.", problems)
        self.catalog.deactivate_pricing()
        row = self.catalog.add(PricingConfig(version=self.catalog.next_pricing_version(), is_active=True,
                                             note=note, created_by=self.manager.id, **values))
        diff_old = {} if base is None else {f: _snapshot(base, [f])[f] for f in PRICING_FIELDS
                                            if not self._same(values[f], getattr(base, f))}
        diff_new = {f: _snapshot(row, [f])[f] for f in diff_old} if base else _snapshot(row, list(PRICING_FIELDS))
        self._audit("PRICING_CONFIG_SAVE", "pricing_config", row.id, diff_old or None,
                    {"version": row.version, **diff_new}, reason=note)
        return row

    @staticmethod
    def _same(a: Any, b: Any) -> bool:
        if isinstance(b, list):
            return a == b
        return Decimal(str(a)) == Decimal(str(b))

    # ------------------------------------------------------------------ helpers
    def set_specs(self, material: str, pk: int, specs: dict[str, Any]) -> Any:
        """U6: replace the extended specs of a paper / pen / ink; every value must carry its source."""
        model, label = {"paper": (PaperType, "loại giấy"), "pen": (PenType, "loại bút"), "ink": (InkColor, "màu mực")}[material]
        row = self._locked(model, pk, f"Không tìm thấy {label}.")
        try:
            clean = material_specs.validate(material, specs)
        except material_specs.SpecError as exc:
            raise AppError(422, "INVALID_SPECS", exc.message, {"key": exc.key}) from None
        old = dict(row.specs or {})
        if clean == old:
            return row
        row.specs = clean
        self.session.flush()
        self._audit(f"CATALOG_{material.upper()}_SPECS", {"paper": "paper_type", "pen": "pen_type", "ink": "ink_color"}[material],
                    row.id, {"specs": old}, {"specs": clean})
        return row

    def _locked(self, model: Any, pk: int, message: str) -> Any:
        row = self.catalog.lock(model, pk)
        if row is None:
            raise AppError(404, "NOT_FOUND", message)
        return row

