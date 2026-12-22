"""Manager-side catalog and pricing administration: FR-30 (versioned prices), FR-39 (robots), FR-41 (materials,
compatibility, stock), FR-42 (templates, handwriting styles).

Every change is audited with its old and new values. Codes are immutable once created. Rows are switched off with
is_active rather than deleted (orders and quotations reference them); only a row nothing points at yet may be deleted
(owner, 2026-12-05: a material or template added by mistake).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable

from sqlalchemy import delete, event, func, select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain import catalog_codes, pricing_config_rules
from app.models.account import Account
from app.models.catalog import InkColor, PaperPenCompat, PaperType, PenType, PricingConfig, Template
from app.models.ops import ACTIVE_JOB_STATUSES, Robot, RobotStatus
from app.models.order import HandwritingStyle, StyleStatus
from app.repositories.catalog import CatalogRepository
from app.services import handwriting_styles as styles_svc
from app.repositories.ops import JobRepository, RobotRepository
from app.domain import material_specs
from app.services import audit, catalog_media, notifications, paper_sheet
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

# 2026-11-30: force band (N) and top speed (mm/s) a pen gets when the Manager leaves them out: the values the workshop's seed
# pens of the same category carry (database/AI-VHRS_database_full.sql, pen_types), F_min = 0.6 x F_target, F_max = 1.4 x.
# They are presets, not measurements of the new pen: the pen is marked `specs.force_profile = PRESET` until its own values
# are typed. BRUSH and MARKER have no seed pen, so no preset: their values must be typed.
PEN_PRESETS: dict[str, dict[str, Decimal]] = {
    "BALLPOINT": {"f_target_n": Decimal("1.00"), "f_min_n": Decimal("0.60"), "f_max_n": Decimal("1.40"),
                  "f_hard_n": Decimal("4.00"), "v_max_mm_s": Decimal("40")},
    "GEL": {"f_target_n": Decimal("0.60"), "f_min_n": Decimal("0.36"), "f_max_n": Decimal("0.84"),
            "f_hard_n": Decimal("3.00"), "v_max_mm_s": Decimal("30")},
    "FINELINER": {"f_target_n": Decimal("0.40"), "f_min_n": Decimal("0.24"), "f_max_n": Decimal("0.56"),
                  "f_hard_n": Decimal("2.00"), "v_max_mm_s": Decimal("25")},
    "FOUNTAIN": {"f_target_n": Decimal("0.30"), "f_min_n": Decimal("0.18"), "f_max_n": Decimal("0.42"),
                 "f_hard_n": Decimal("2.00"), "v_max_mm_s": Decimal("20")},
}
FORCE_FIELDS = ("f_target_n", "f_min_n", "f_max_n", "f_hard_n", "v_max_mm_s")
PRESET_NOTE = "Mẫu của loại bút (giá trị của bút mẫu cùng loại), chưa đo trên bút này."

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

    def _give_code(self, model: Any, prefix: str) -> str:
        """2026-11-30: the next free code of a group (domain/catalog_codes.py). Two Managers adding to the same group at once
        wait for each other here (a lock held until the end of the transaction), so they never get the same number."""
        self.session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"catalog-code:{prefix}"})
        taken = self.session.scalars(select(model.code).where(func.upper(model.code).like(prefix.upper() + "%")))
        return catalog_codes.next_code(prefix, taken)

    # ------------------------------------------------------------------ the sheet as measured (0040 / 0041)
    WRITING_NOTE = "Manager nhập khi thêm / sửa loại giấy (đo trên tờ thật)."

    @staticmethod
    def _sheet_after(size: Any, orientation: Any, width: Any, height: Any) -> None:
        """A measured size must suit the class and orientation it is filed under (trajectory.class_mismatch) and be a sheet the
        robot can write on (trajectory.sheet_key: 30 mm a side or more, inside an A4)."""
        from app.services.stroke_ai.trajectory import class_mismatch, sheet_key
        if width is None or height is None:
            return
        size = size.value if hasattr(size, "value") else str(size)
        orient = orientation.value if hasattr(orientation, "value") else str(orientation or "PORTRAIT")
        why = class_mismatch(size, float(width), float(height), orient)
        if why is None:
            try:
                sheet_key(float(width), float(height))
            except ValueError as exc:
                why = str(exc)
        if why is not None:
            raise AppError(422, "SHEET_SIZE_NOT_IN_CLASS", f"Số đo không khớp khổ đã chọn: {why}. Kiểm tra lại khổ, chiều "
                           "giấy (ngang / dọc) và số đo.", {"size": size, "orientation": orient,
                                                             "width_mm": float(width), "height_mm": float(height)})

    def _put_writing(self, row: PaperType, writing: dict[str, Any] | None) -> dict[str, Any]:
        """The Manager's measurements of the printed sheet (margins, first line, line spacing) into the paper's specs, with
        source MEASURED. A value left out is not touched. Checked against the sheet's real size. Returns what changed."""
        from app.services.stroke_ai.trajectory import sheet_mm
        if not writing:
            return {}
        given = {k: float(v) for k, v in writing.items() if v is not None}
        if not given:
            return {}
        specs = dict(row.specs or {})
        for key, value in given.items():
            specs[key] = {"value": value, "source": "MEASURED", "unit": "mm", "note": self.WRITING_NOTE}
        width_mm, height_mm = sheet_mm(row.sheet)
        num = {k: float(v["value"]) for k, v in specs.items() if isinstance(v, dict) and k in material_specs.FIELDS["paper"]
               and k.endswith("_mm") and isinstance(v.get("value"), (int, float))}
        if num.get("margin_top_mm", 0) + num.get("margin_bottom_mm", 0) > height_mm - 10 or \
                num.get("margin_left_mm", 0) + num.get("margin_right_mm", 0) > width_mm - 10:
            raise AppError(422, "MARGINS_TOO_LARGE", f"Lề để lại dưới 10 mm để viết trên tờ {width_mm:g} × "
                           f"{height_mm:g} mm.", {"sheet": [width_mm, height_mm]})
        if "first_line_mm" in num and num["first_line_mm"] >= height_mm:
            raise AppError(422, "RULING_OFF_SHEET", f"Dòng kẻ đầu ({num['first_line_mm']:g} mm) nằm ngoài tờ cao "
                           f"{height_mm:g} mm.")
        try:
            row.specs = material_specs.validate("paper", specs)
        except material_specs.SpecError as exc:
            raise AppError(422, "INVALID_SPECS", exc.message, {"key": exc.key}) from exc
        return given

    # ------------------------------------------------------------------ papers
    def create_paper(self, data: dict[str, Any]) -> PaperType:
        """0041: the Manager files the paper under a size class and orientation and types the sheet's measured size; the
        printed margins and ruling (`writing`) go into the specs as MEASURED. No code: the system gives one."""
        data = {k: v for k, v in data.items() if not (k == "min_qty" and v is None)}     # null: the column default
        writing = data.pop("writing", None)
        self._sheet_after(data["size"], data.get("orientation"), data.get("sheet_width_mm"), data.get("sheet_height_mm"))
        if data.get("code"):
            self._new_code(PaperType, data["code"])
        else:
            data["code"] = self._give_code(PaperType, catalog_codes.paper_prefix(_plain(data["size"])))
        row = self.catalog.add(PaperType(**data))
        filled = self._put_writing(row, writing)
        if filled:
            self.session.flush()
        self._audit("CATALOG_PAPER_CREATE", "paper_type", row.id, new={**_snapshot(row, list(data)), "writing": filled})
        self._opening_stock("PAPER", row)
        return row

    def update_paper(self, paper_id: int, changes: dict[str, Any]) -> PaperType:
        """0041: also the size class, orientation, measured size (or `clear_measured_size`) and the printed sheet's
        measurements (`writing`, a value left out is kept). The measured size is checked against the class it ends up in.

        Owner 2026-12-06: the sheet (`PaperType.sheet`: the measured size, else the class lying as chosen) cannot change while
        open orders are written on it (`409 PAPER_SHEET_IN_USE`, services/paper_sheet.py). The class alone may change while
        the measured size stays: the robot writes the sheet, the class only files the paper."""
        row = self._locked(PaperType, paper_id, "Không tìm thấy loại giấy.")
        sheet_before = row.sheet
        writing = changes.pop("writing", None)
        clear = changes.pop("clear_measured_size", False)
        fields = ("name", "gsm", "surface", "size", "orientation", "sheet_width_mm", "sheet_height_mm", "unit_price", "is_active",
                  "min_qty")
        old, new = {}, {}
        for f in fields:
            if changes.get(f) is not None and changes[f] != getattr(row, f):      # null = field not provided
                old[f], new[f] = _snapshot(row, [f])[f], _plain(changes[f])
                setattr(row, f, changes[f])
        if clear and row.sheet_width_mm is not None and "sheet_width_mm" not in new:
            old.update(_snapshot(row, ["sheet_width_mm", "sheet_height_mm"]))
            new.update({"sheet_width_mm": None, "sheet_height_mm": None})
            row.sheet_width_mm = row.sheet_height_mm = None
        self._sheet_after(row.size, row.orientation, row.sheet_width_mm, row.sheet_height_mm)
        paper_sheet.require_sheet_free(self.session, row, sheet_before, row.sheet)
        filled = self._put_writing(row, writing)
        if filled:
            new["writing"] = filled
        if not new:
            raise AppError(422, "NO_CHANGES", "Không có thay đổi nào để lưu.")
        self.session.flush()
        self.session.refresh(row)
        self._audit("CATALOG_PAPER_UPDATE", "paper_type", row.id, old, new)
        return row

    # ------------------------------------------------------------------ pens / inks
    def create_pen(self, data: dict[str, Any]) -> PenType:
        data = {k: v for k, v in data.items() if not (k == "min_qty" and v is None)}     # null: the column default
        preset = all(data.get(f) is None for f in FORCE_FIELDS[:4])
        if preset:
            values = PEN_PRESETS.get(data["category"])
            if values is None:
                raise AppError(422, "PEN_PRESET_MISSING", f"Chưa có mẫu lực ấn cho loại bút {data['category']}: nhập 4 mức lực "
                               "và tốc độ tối đa của bút.", {"category": data["category"]})
            data.update(values)
        elif data.get("v_max_mm_s") is None:
            values = PEN_PRESETS.get(data["category"])
            if values is None:
                raise AppError(422, "PEN_PRESET_MISSING", "Nhập tốc độ tối đa của bút (chưa có mẫu cho loại này).")
            data["v_max_mm_s"] = values["v_max_mm_s"]
        if data.get("code"):
            self._new_code(PenType, data["code"])
        else:
            data["code"] = self._give_code(PenType, catalog_codes.pen_prefix(_plain(data["category"])))
        row = self.catalog.add(PenType(**data))
        row.specs = {**(row.specs or {}), "force_profile": {
            "value": "PRESET" if preset else "MEASURED", "source": "ASSUMED" if preset else "MEASURED",
            "note": PRESET_NOTE if preset else "Manager nhập khi thêm bút."}}
        self.session.flush()
        self._audit("CATALOG_PEN_CREATE", "pen_type", row.id, new={**_snapshot(row, list(data)), "force_preset": preset})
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
        if any(f in new for f in FORCE_FIELDS) and (row.specs or {}).get("force_profile", {}).get("value") == "PRESET":
            # the pen's own values were typed: no longer the category's preset
            row.specs = {**row.specs, "force_profile": {"value": "MEASURED", "source": "MEASURED",
                                                        "note": "Manager nhập giá trị của chính bút này."}}
            self.session.flush()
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
        found = sheet_reading.read(face, row.sheet)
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
        needs nothing but this upload to appear in the sketch with the text on its lines (`_specs_from_face`). Before that
        (owner 2026-12-21) its printed lines are made straight and level (`sheet_reading.flatten`): a photographed sheet is
        never flat, and both the reading and the sketch drawn on the picture need straight lines. What is stored is the
        straightened picture."""
        from app.services import paper_look
        from app.services.stroke_ai.trajectory import sheet_mm
        row = self._locked(PaperType, paper_id, "Không tìm thấy loại giấy.")
        if media is None:
            raise AppError(503, "STORAGE_NOT_CONFIGURED", "Chưa cấu hình dịch vụ lưu trữ file.")
        stored, width, height = catalog_media.normalise(data, max_side=paper_look.FACE_MAX_SIDE)
        straightened = self._flatten_face(stored) if read else None
        if straightened is not None:
            stored, moved = straightened
        sheet_w, sheet_h = sheet_mm(row.sheet)
        off = abs(width / height - sheet_w / sheet_h) / (sheet_w / sheet_h)
        if off > FACE_ASPECT_TOLERANCE:
            raise AppError(422, "FACE_WRONG_SHAPE",
                           f"Ảnh mặt giấy phải là cả tờ {row.sheet} theo chiều viết ({sheet_w:g} × {sheet_h:g} mm, tỉ lệ "
                           f"{sheet_w / sheet_h:.3f}); ảnh này {width} × {height} (tỉ lệ {width / height:.3f}). Hãy cắt ảnh "
                           "sát bốn mép tờ giấy.", {"width": width, "height": height, "paper_size": row.sheet})
        path = catalog_media.object_path("paper", row.id, stored, prefix="face-")
        old = row.face_path
        media.write(path, stored, catalog_media.CONTENT_TYPE, max_age=IMAGE_MAX_AGE)
        row.face_path, row.face_updated_at = path, datetime.now(timezone.utc)
        filled = self._specs_from_face(row, stored) if read else {}
        self.session.flush()
        self.session.refresh(row)
        self._audit("CATALOG_FACE_SET", "paper_type", row.id, {"face_path": old},
                    {"face_path": path, "width": width, "height": height, "bytes": len(stored), "specs_read": filled,
                     "straightened_px": moved if straightened is not None else 0})
        if old and old != path:
            self._after_commit(lambda: media.delete(old))
        return row

    @staticmethod
    def _flatten_face(stored: bytes) -> tuple[bytes, float] | None:
        """The stored picture with its printed lines straightened, and how far the most bent one moved (px); None when
        there is nothing to straighten (no evenly spaced lines, or they are straight already)."""
        import cv2
        import numpy as np

        from app.services.stroke_ai import sheet_reading
        img = cv2.imdecode(np.frombuffer(stored, np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None:
            return None
        flat, moved = sheet_reading.flatten(img)
        if not moved:
            return None
        ok, out = cv2.imencode(".webp", flat, [cv2.IMWRITE_WEBP_QUALITY, catalog_media.WEBP_QUALITY])
        return (out.tobytes(), moved) if ok else None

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

    # ------------------------------------------------------------------ deleting a row added by mistake (2026-12-05)
    # Owner's rule: a material or template may be deleted only while nothing points at it: no order (so no quotation
    # either), no goods receipt or issue in the stock ledger, no measured profile / calibration / paper position, no open
    # studio draft. Anything else is switched off with is_active. The item's own ADJUST rows in the ledger (opening stock,
    # counts) go with it; the audit log keeps who created, counted and deleted it.
    def _uses(self, kind: str, row_id: int) -> dict[str, int]:
        col = {"paper": "paper_type_id", "pen": "pen_type_id", "ink": "ink_color_id"}[kind]
        q = {"id": row_id, "k": kind.upper()}
        checks = {
            "orders": f"select count(*) from orders where {col} = :id",
            "stock": "select count(*) from stock_movements where item_kind = :k and item_id = :id "
                     "and (kind <> 'ADJUST' or receipt_id is not null or job_id is not null)",
            "profiles": f"select count(*) from material_profiles where {col} = :id",
            "drafts": f"select count(*) from studio_revisions r join studio_drafts d on d.id = r.draft_id "
                      f"where d.status = 'OPEN' and r.content->>'{col}' = cast(:id as text)",
        }
        if kind in ("paper", "pen"):
            checks["calibrations"] = f"select count(*) from calibrations where {col} = :id"
        if kind == "paper":
            checks["paper_positions"] = "select count(*) from paper_positions where paper_type_id = :id"
        uses = {name: int(self.session.execute(text(sql), q).scalar() or 0) for name, sql in checks.items()}
        return {k: v for k, v in uses.items() if v}

    def _in_use(self, what: str, uses: dict[str, int]) -> AppError:
        return AppError(409, "IN_USE", f"{what} đã được dùng (đơn, phiếu kho, hồ sơ đo...), không xoá được; hãy tắt (ngừng dùng) thay vì xoá.",
                        {"uses": uses})

    def _drop_row(self, row: Any, files: list[str | None], media: Any) -> None:
        """Delete the row inside a savepoint: a reference this service does not know of surfaces as 409 IN_USE, not 500."""
        from sqlalchemy.exc import IntegrityError
        try:
            with self.session.begin_nested():
                self.session.delete(row)
                self.session.flush()
        except IntegrityError as exc:
            raise self._in_use("Mục này", {"other": 1}) from exc
        paths = [p for p in files if p and not p.startswith(("http://", "https://"))]
        if media is not None and paths:
            self._after_commit(lambda: [media.delete(p) for p in paths])

    def _drop_ledger(self, kind: str, row_id: int) -> None:
        from app.models.stock import StockMovement
        self.session.execute(delete(StockMovement).where(StockMovement.item_kind == kind.upper(),
                                                         StockMovement.item_id == row_id))

    def delete_material(self, kind: str, row_id: int, media: Any) -> None:
        model, entity, missing = IMAGE_OF[kind]
        row = self._locked(model, row_id, missing)
        what = {"paper": "Loại giấy", "pen": "Loại bút", "ink": "Màu mực"}[kind]
        uses = self._uses(kind, row.id)
        inks = self.catalog.all_inks(row.id) if kind == "pen" else []
        for ink in inks:                                        # a pen goes with its inks, so each ink must be free too
            for name, n in self._uses("ink", ink.id).items():
                uses[f"ink_{name}"] = uses.get(f"ink_{name}", 0) + n
        if uses:
            raise self._in_use(what, uses)
        old = _snapshot(row, ["code", "name"])
        files: list[str | None] = [row.image_path, getattr(row, "face_path", None)]
        for ink in inks:
            self._audit("CATALOG_INK_DELETE", "ink_color", ink.id, old=_snapshot(ink, ["name", "pen_type_id"]),
                        reason=f"Xoá cùng bút {row.code}")
            self._drop_ledger("ink", ink.id)
            files.append(ink.image_path)
            self.session.delete(ink)
        if kind in ("paper", "pen"):
            self.session.execute(delete(PaperPenCompat).where(
                (PaperPenCompat.paper_type_id if kind == "paper" else PaperPenCompat.pen_type_id) == row.id))
        self._drop_ledger(kind, row.id)
        self._audit(f"CATALOG_{kind.upper()}_DELETE", entity, row.id, old=old)
        self._drop_row(row, files, media)

    def delete_template(self, template_id: int, media: Any) -> None:
        row = self._locked(Template, template_id, "Không tìm thấy mẫu chữ.")
        n_orders = int(self.session.execute(text("select count(*) from order_inputs where template_id = :id"), {"id": row.id}).scalar() or 0)
        n_drafts = int(self.session.execute(text(
            "select count(*) from studio_revisions r join studio_drafts d on d.id = r.draft_id "
            "where d.status = 'OPEN' and r.content->>'template_id' = cast(:id as text)"), {"id": row.id}).scalar() or 0)
        uses = {k: v for k, v in {"orders": n_orders, "drafts": n_drafts}.items() if v}
        if uses:
            raise self._in_use("Mẫu chữ", uses)
        self._audit("TEMPLATE_DELETE", "template", row.id, old=_snapshot(row, ["code", "name", "kind", "font_uri"]))
        self._drop_row(row, [row.preview_url], media)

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
        if data.get("code"):
            self._new_code(Template, data["code"])
        else:
            data["code"] = self._give_code(Template, catalog_codes.TEMPLATE_PREFIX)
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

    def style_preview(self, style_id: int, text: str | None) -> dict[str, Any]:
        """A sentence written with the style as it stands (2026-12-05), to judge it before approving."""
        row = self.session.get(HandwritingStyle, style_id)
        if row is None or row.status in (StyleStatus.DRAFT, StyleStatus.DELETED):
            raise AppError(404, "STYLE_NOT_FOUND", "Không tìm thấy bộ nét.")
        return styles_svc.preview(self.session, row, text)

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
        notifications.notify(self.session, account_id=row.owner_id, order_id=None, msg_code="STYLE_APPROVED", name=row.name,
                             coverage=round(float(row.coverage_pct or 0)))
        return row

    def reject_style(self, style_id: int, reason: str) -> HandwritingStyle:
        row = self._style(style_id)
        row.status, row.approved_by, row.approved_at = StyleStatus.REJECTED, self.manager.id, datetime.now(timezone.utc)
        row.review_note, row.updated_at = reason, row.approved_at
        self.session.flush()
        self._audit("STYLE_REJECT", "handwriting_style", row.id, {"status": "PENDING_REVIEW"}, {"status": "REJECTED"},
                    reason=reason)
        notifications.notify(self.session, account_id=row.owner_id, order_id=None, msg_code="STYLE_REJECTED", name=row.name,
                             reason=reason)
        return row

    # ------------------------------------------------------------------ robots (FR-39)
    def create_robot(self, data: dict[str, Any]) -> Robot:
        if not data.get("code"):
            data["code"] = self._give_code(Robot, catalog_codes.ROBOT_PREFIX)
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

