"""OT-2 Phase O2 (owner approved 2026-11-20, docs/OT2_LEARNED_STYLE_PLAN.md section 9): a customer's handwriting style built
from the fixed sample sheet (`stroke_ai/sample_sheet.py`).

Customer: create a style (name, right to use the handwriting confirmed: BR-23, keep consent: NFR-12) -> DRAFT; download the
sheet; upload a photo of each page (signed upload URL, then confirm: the page is read on the server, the photo never goes to
an AI provider) -> coverage and the boxes with problems; submit -> PENDING_REVIEW. A page can be photographed again while the
style is DRAFT (its row is replaced, the old photo deleted). Deleting a style marks it DELETED and removes its photos.
Manager (FR-42, the existing review of styles): sees every box (traced strokes, its photo on request), drops bad samples,
approves (the glyph set is written to storage: `glyph_set_uri`, `coverage_pct`) or rejects with a reason.
The style API stays open while OT-2 is switched off (O2-c): it only stores the person's own handwriting; an OT-2 order is still
refused until the owner turns the order type on.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.integrations.storage import ObjectStorage
from app.models.account import Account, AccountStatus, RoleCode
from app.models.order import HandwritingStyle, HandwritingStylePage, StyleStatus
from app.repositories.catalog import CatalogRepository
from app.services import audit, notifications
from app.services.handwriting_image import sniff_mime
from app.services.stroke_ai import sample_sheet as sheet

_EXT = {"image/jpeg": "jpg", "image/png": "png"}
_UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
MAX_STYLES_IN_PROGRESS = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _path(style_id: int, page_no: int, upload_id: str, mime: str) -> str:
    return f"styles/{style_id}/p{page_no}-{upload_id}.{_EXT[mime]}"


def _same(a: list, b: list, tol: float = 0.02) -> bool:
    """Two boxes hold the same strokes (x-height units), allowing for the rounding of a box sent back from the screen."""
    return len(a) == len(b) and all(len(sa) == len(sb) and all(abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol
                                                               for p, q in zip(sa, sb)) for sa, sb in zip(a, b))


def page_results(session: Session, style_id: int) -> list[HandwritingStylePage]:
    return list(session.scalars(select(HandwritingStylePage).where(HandwritingStylePage.style_id == style_id)
                                .order_by(HandwritingStylePage.page_no)))


def describe(session: Session, row: HandwritingStyle, *, with_strokes: bool = False) -> dict[str, Any]:
    pages = page_results(session, row.id)
    rejected = set(row.rejected_samples or [])
    s = sheet.summary([p.read_result for p in pages], rejected)
    like = sheet.misplaced([p.read_result for p in pages], rejected)
    page_of = {c["cell"]: (p.page_no, c["char"], bool(c.get("writer_confirmed"))) for p in pages for c in p.read_result["cells"]}
    out = {"id": row.id, "owner_id": row.owner_id, "name": row.name, "status": row.status, "sheet_version": row.sheet_version,
           "right_to_use_confirmed": row.right_to_use_confirmed, "keep_consent": row.keep_consent,
           "coverage_pct": float(row.coverage_pct) if row.coverage_pct is not None else s["coverage_pct"],
           "missing": s["missing"], "issues": s["issues"], "review_note": row.review_note,
           "rejected_samples": sorted(rejected),
           # boxes that look written for the character next to them (a slip along the sheet): a warning, not blocking
           # `confirmed`: the customer said it is written right after writing it again (`confirm_slip`): the Manager looks
           "suspects": [{"cell": k, "page_no": page_of[k][0], "char": page_of[k][1], "like": v, "confirmed": page_of[k][2]}
                        for k, v in sorted(like.items())], "submitted_at": row.submitted_at, "approved_at": row.approved_at,
           "created_at": row.created_at, "pages_total": sheet.pages(),
           "pages": [{"page_no": p.page_no, "uploaded_at": p.uploaded_at,
                      "cells": {k: sum(1 for c in p.read_result["cells"] if c["status"] == k)
                                for k in ("OK", "EMPTY", "OVERFLOW", "NOISY", "MARKS_UNCLEAR", "INCOMPLETE")}} for p in pages]}
    if with_strokes:
        out["cells"] = [{**{k: v for k, v in c.items()}, "page_no": p.page_no, "rejected": c["cell"] in rejected,
                         "like": like.get(c["cell"])}
                        for p in pages for c in p.read_result["cells"]]
        # the box the strokes sit in (x-height units from the baseline): what a reviewer needs to draw them to scale
        out["box"] = {"box_mm": sheet.BOX, "baseline_mm": sheet.BASELINE, "x_height_mm": sheet.XH_MM}
    return out


class StyleService:
    def __init__(self, session: Session, customer: Account, storage: ObjectStorage | None, ip: str | None = None):
        self.s, self.customer, self.storage, self.ip = session, customer, storage, ip
        self.catalog = CatalogRepository(session)

    def _audit(self, action: str, style_id: int, old: dict | None = None, new: dict | None = None) -> None:
        audit.record(self.s, actor_id=self.customer.id, action=action, entity_type="handwriting_style", entity_id=style_id,
                     old=old, new=new, ip=self.ip)

    def _store(self) -> ObjectStorage:
        if self.storage is None:
            raise AppError(503, "STORAGE_NOT_CONFIGURED", "Chưa cấu hình dịch vụ lưu trữ file.")
        return self.storage

    def _own(self, style_id: int, *, lock: bool = False) -> HandwritingStyle:
        q = select(HandwritingStyle).where(HandwritingStyle.id == style_id, HandwritingStyle.owner_id == self.customer.id,
                                           HandwritingStyle.status != StyleStatus.DELETED)
        row = self.s.scalar(q.with_for_update() if lock else q)
        if row is None:
            raise AppError(404, "STYLE_NOT_FOUND", "Không tìm thấy bộ nét.")
        return row

    def _draft(self, style_id: int) -> HandwritingStyle:
        row = self._own(style_id, lock=True)
        if row.status != StyleStatus.DRAFT:
            raise AppError(409, "STYLE_NOT_DRAFT", "Bộ nét đã gửi duyệt; không sửa được nữa.")
        return row

    # ---------------------------------------------------------------------------------------------------------------
    def create(self, name: str, right_to_use_confirmed: bool, keep_consent: bool) -> HandwritingStyle:
        if not right_to_use_confirmed:                                                    # BR-23
            raise AppError(422, "RIGHT_TO_USE_REQUIRED", "Cần xác nhận bạn có quyền sử dụng nét chữ này.")
        drafts = self.s.scalar(select(func.count()).select_from(HandwritingStyle).where(
            HandwritingStyle.owner_id == self.customer.id, HandwritingStyle.status == StyleStatus.DRAFT))
        if (drafts or 0) >= MAX_STYLES_IN_PROGRESS:
            raise AppError(422, "TOO_MANY_DRAFT_STYLES", f"Đã có {MAX_STYLES_IN_PROGRESS} bộ nét đang làm dở.")
        row = HandwritingStyle(owner_id=self.customer.id, name=name.strip(), status=StyleStatus.DRAFT,
                               right_to_use_confirmed=True, keep_consent=keep_consent, sheet_version=sheet.SHEET_VERSION,
                               rejected_samples=[])
        self.s.add(row)
        self.s.flush()
        self._audit("STYLE_CREATE", row.id, new={"name": row.name, "keep_consent": keep_consent})
        return row

    def mine(self) -> list[HandwritingStyle]:
        return list(self.s.scalars(select(HandwritingStyle).where(
            HandwritingStyle.owner_id == self.customer.id, HandwritingStyle.status != StyleStatus.DELETED)
            .order_by(HandwritingStyle.created_at.desc(), HandwritingStyle.id.desc())))

    def get(self, style_id: int) -> HandwritingStyle:
        return self._own(style_id)

    def request_upload(self, style_id: int, page_no: int, mime_type: str, size_bytes: int) -> tuple[str, Any]:
        row = self._draft(style_id)
        if not 1 <= page_no <= sheet.pages():
            raise AppError(422, "SHEET_PAGE_INVALID", f"Phiếu có {sheet.pages()} trang.")
        if mime_type not in _EXT:
            raise AppError(422, "INVALID_FILE", "Ảnh phiếu phải là jpg hoặc png.")
        max_mb = int(self.catalog.setting("max_upload_mb"))
        if size_bytes > max_mb * 1024 * 1024:
            raise AppError(422, "FILE_TOO_LARGE", f"File vượt quá {max_mb} MB.")
        upload_id = uuid.uuid4().hex
        return upload_id, self._store().create_upload_target(_path(row.id, page_no, upload_id, mime_type))

    def confirm_upload(self, style_id: int, page_no: int, upload_id: str, mime_type: str) -> HandwritingStylePage:
        row = self._draft(style_id)
        if not _UPLOAD_ID.match(upload_id or "") or mime_type not in _EXT or not 1 <= page_no <= sheet.pages():
            raise AppError(422, "INVALID_UPLOAD", "Mã tải lên không hợp lệ.")
        store, path = self._store(), _path(row.id, page_no, upload_id, mime_type)
        data = store.read(path)
        if data is None:
            raise AppError(409, "UPLOAD_NOT_FOUND", "Chưa nhận được file. Vui lòng tải lên rồi xác nhận lại.")
        max_mb = int(self.catalog.setting("max_upload_mb"))
        if sniff_mime(data) not in _EXT or len(data) > max_mb * 1024 * 1024:
            store.delete(path)
            raise AppError(422, "INVALID_FILE", "Ảnh phiếu phải là jpg hoặc png và không quá dung lượng cho phép.")
        try:
            result = sheet.read_page(data, page_no)
        except AppError:
            store.delete(path)                     # a photo that is not a readable page of the sheet is not kept
            raise
        return self._put_page(row, page_no, path, sniff_mime(data), result, "STYLE_PAGE_UPLOAD")

    def _put_page(self, row: HandwritingStyle, page_no: int, path: str, mime: str, result: dict,
                  action: str) -> HandwritingStylePage:
        """The page's row: replaced when the page was done before (its old file deleted), else added."""
        store = self._store()
        old = self.s.scalar(select(HandwritingStylePage).where(HandwritingStylePage.style_id == row.id,
                                                               HandwritingStylePage.page_no == page_no))
        before = {c["cell"]: c.get("strokes") or [] for c in old.read_result.get("cells", [])} if old is not None else {}
        before_photo = old.read_result.get("photo") if old is not None else None
        # a box the customer said is written right (`confirm_slip`) stays so while its strokes do not change
        confirmed = {c["cell"] for c in old.read_result.get("cells", []) if c.get("writer_confirmed")} if old is not None else set()
        for c in result["cells"]:
            if c["cell"] in confirmed and _same(before.get(c["cell"], []), c.get("strokes") or []):
                c["writer_confirmed"] = True
        if old is not None:
            old_path = old.file_url
            old.file_url, old.mime_type, old.read_result, old.uploaded_at = path, mime, result, _now()
            page = old
        else:
            old_path = None
            page = HandwritingStylePage(style_id=row.id, page_no=page_no, file_url=path, mime_type=mime, read_result=result)
            self.s.add(page)
        if row.rejected_samples:          # a box written again is a new sample: the Manager's drop of the old one goes
            changed = {c["cell"] for c in result["cells"] if not _same(before.get(c["cell"], []), c.get("strokes") or [])}
            row.rejected_samples = sorted(x for x in row.rejected_samples if x.partition(":")[0] not in changed)
        row.updated_at = _now()
        self.s.flush()
        kept = (result.get("photo") or {}).get("path")
        if old_path and old_path not in (path, kept):
            store.delete(old_path)
        old_photo = (before_photo or {}).get("path")
        if old_photo and old_photo not in (path, kept):
            store.delete(old_photo)
        counts = {k: sum(1 for c in result["cells"] if c["status"] == k) for k in ("OK", "EMPTY", "OVERFLOW", "NOISY",
                                                                                    "MARKS_UNCLEAR", "INCOMPLETE")}
        self._audit(action, row.id, new={"page_no": page_no, "cells": counts})
        return page

    # ---- a page written on the web with a pen (owner 2026-12-05) -----------------------------------------------------
    def save_drawn(self, style_id: int, page_no: int, cells: list[dict], pen_width_mm: float) -> HandwritingStylePage:
        """The strokes the customer drew in the boxes of one page (iPad + Apple Pencil, or any pointer), kept as a JSON
        file where a photographed page keeps its photo, and read like one (`sample_sheet.read_drawn`). Sent again, the
        page is replaced: the customer can go on with a page later (`drawn_cells`)."""
        row = self._draft(style_id)
        result = sheet.read_drawn(cells, page_no, pen_width_mm)
        # boxes written again on a photographed page: the photo stays with the page (the Manager compares the boxes carried
        # over from it, the retention purge deletes it) instead of being thrown away with the page it replaces
        old = next((p for p in page_results(self.s, row.id) if p.page_no == page_no), None)
        if old is not None and not old.read_result.get("photo_deleted_at") and any(
                isinstance(c, dict) and c.get("traced") for c in cells):
            photo = old.read_result.get("photo") or (
                {"path": old.file_url, "mime": old.mime_type} if old.mime_type != "application/json" else None)
            if photo:
                result["photo"] = photo
        kept = {"format": sheet.DRAWN_FORMAT, "page": page_no, "pen_width_mm": round(float(pen_width_mm), 3),
                "cells": [{"cell": c["cell"], "strokes": c["strokes"], **({"traced": True} if c.get("traced") else {})} for c in cells
                          if isinstance(c, dict) and c.get("strokes")]}
        path = f"styles/{row.id}/p{page_no}-{uuid.uuid4().hex}.json"
        self._store().write(path, json.dumps(kept, ensure_ascii=False).encode("utf-8"), "application/json")
        return self._put_page(row, page_no, path, "application/json", result, "STYLE_PAGE_DRAWN")

    def confirm_slip(self, style_id: int, cell_id: str) -> HandwritingStyle:
        """2026-12-05 (owner, "cách 2"): the customer says a box flagged as written for the letter next to it is written
        right (after writing it again twice on the web). The flag stays, marked `confirmed`, for the Manager to look at; the
        customer may send the style. Written again, the box loses the confirmation."""
        row = self._draft(style_id)
        pages = page_results(self.s, row.id)
        if cell_id not in sheet.misplaced([p.read_result for p in pages], set(row.rejected_samples or [])):
            raise AppError(422, "CELL_NOT_FLAGGED", "Ô này không bị cảnh báo viết nhầm chữ.")
        page = next(p for p in pages if any(c["cell"] == cell_id for c in p.read_result["cells"]))
        result = json.loads(json.dumps(page.read_result))           # a new object, so the JSON column is written
        for c in result["cells"]:
            if c["cell"] == cell_id:
                c["writer_confirmed"] = True
        page.read_result = result
        row.updated_at = _now()
        self.s.flush()
        self._audit("STYLE_SLIP_CONFIRMED", row.id, new={"cell": cell_id})
        return row

    def drawn_cells(self, style_id: int, page_no: int) -> dict | None:
        """What the customer drew on a page, to go on with it; None when the page was photographed or not done."""
        row = self._own(style_id)
        page = next((p for p in page_results(self.s, row.id) if p.page_no == page_no), None)
        if page is None or page.mime_type != "application/json":
            return None
        data = self._store().read(page.file_url)
        return json.loads(data) if data else None

    def submit(self, style_id: int) -> HandwritingStyle:
        row = self._draft(style_id)
        have = {p.page_no for p in page_results(self.s, row.id)}
        missing = [n for n in range(1, sheet.pages() + 1) if n not in have]
        if missing:
            raise AppError(422, "SHEET_PAGES_MISSING", f"Còn thiếu trang {', '.join(map(str, missing))} của phiếu.",
                           details={"missing_pages": missing})
        s = sheet.summary([p.read_result for p in page_results(self.s, row.id)])
        row.status, row.submitted_at, row.updated_at = StyleStatus.PENDING_REVIEW, _now(), _now()
        row.coverage_pct = s["coverage_pct"]
        self.s.flush()
        self._audit("STYLE_SUBMIT", row.id, {"status": "DRAFT"}, {"status": "PENDING_REVIEW", "coverage_pct": s["coverage_pct"]})
        for manager_id in self.s.scalars(select(Account.id).where(          # nobody waits unseen for a review (2026-12-05)
                Account.status == AccountStatus.ACTIVE, Account.role.has(code=RoleCode.MANAGER.value))):
            notifications.notify(self.s, account_id=manager_id, order_id=None, msg_code="STYLE_SUBMITTED", name=row.name,
                                 coverage=round(float(s["coverage_pct"])))
        return row

    def revise(self, style_id: int) -> HandwritingStyle:
        """Write a style again without starting over (2026-12-05). A REJECTED style goes back to DRAFT as it is: the
        Manager's reason and dropped samples stay, so the customer sees which boxes to write again. An APPROVED style stays
        approved (orders written with it keep working) and a DRAFT copy is made with its pages and dropped samples; once
        approved the copy is a style of its own. Returns the style to write in."""
        row = self._own(style_id, lock=True)
        if row.status == StyleStatus.REJECTED:
            row.status, row.submitted_at, row.approved_at, row.approved_by = StyleStatus.DRAFT, None, None, None
            row.updated_at = _now()
            self.s.flush()
            self._audit("STYLE_REOPEN", row.id, {"status": "REJECTED"}, {"status": "DRAFT"})
            return row
        if row.status != StyleStatus.APPROVED:
            raise AppError(409, "STYLE_NOT_REVISABLE", "Chỉ sửa lại được bộ nét đã duyệt hoặc bị từ chối.")
        drafts = self.s.scalar(select(func.count()).select_from(HandwritingStyle).where(
            HandwritingStyle.owner_id == self.customer.id, HandwritingStyle.status == StyleStatus.DRAFT))
        if (drafts or 0) >= MAX_STYLES_IN_PROGRESS:
            raise AppError(422, "TOO_MANY_DRAFT_STYLES", f"Đã có {MAX_STYLES_IN_PROGRESS} bộ nét đang làm dở.")
        copy = HandwritingStyle(owner_id=self.customer.id, name=f"{row.name} (bản sửa)"[:150], status=StyleStatus.DRAFT,
                                right_to_use_confirmed=True, keep_consent=row.keep_consent, sheet_version=row.sheet_version,
                                rejected_samples=list(row.rejected_samples or []))
        self.s.add(copy)
        self.s.flush()
        store = self._store()
        for p in page_results(self.s, row.id):
            data = store.read(p.file_url)
            path = p.file_url                    # a photo already purged: nothing to copy, the read strokes carry over
            if data is not None:
                path = re.sub(r"^styles/\d+/", f"styles/{copy.id}/", p.file_url).rsplit("-", 1)[0] + f"-{uuid.uuid4().hex}." \
                    + p.file_url.rsplit(".", 1)[-1]
                store.write(path, data, p.mime_type)
            result = dict(p.read_result)
            photo = result.get("photo")
            if photo and (pdata := store.read(photo["path"])) is not None:
                ppath = f"styles/{copy.id}/p{p.page_no}-{uuid.uuid4().hex}.{photo['path'].rsplit('.', 1)[-1]}"
                store.write(ppath, pdata, photo["mime"])
                result["photo"] = {**photo, "path": ppath}
            elif photo:
                result.pop("photo")
            self.s.add(HandwritingStylePage(style_id=copy.id, page_no=p.page_no, file_url=path, mime_type=p.mime_type,
                                            read_result=result))
        self.s.flush()
        self._audit("STYLE_REVISE", copy.id, None, {"from_style": row.id, "name": copy.name})
        return copy

    def delete(self, style_id: int) -> None:
        row = self._own(style_id, lock=True)
        old = row.status.value
        store = self.storage
        for p in page_results(self.s, row.id):
            if store is not None:
                store.delete(p.file_url)
                if (p.read_result.get("photo") or {}).get("path"):
                    store.delete(p.read_result["photo"]["path"])
            self.s.delete(p)
        if row.glyph_set_uri and store is not None:
            store.delete(row.glyph_set_uri)
        row.status, row.glyph_set_uri, row.updated_at = StyleStatus.DELETED, None, _now()
        self.s.flush()
        self._audit("STYLE_DELETE", row.id, {"status": old}, {"status": "DELETED"})


# -------------------------------------------------------------------------------------------------------------------
# Manager review (FR-42): used by manager_catalog
# -------------------------------------------------------------------------------------------------------------------
def toggle_sample(session: Session, row: HandwritingStyle, sample_id: str, rejected: bool) -> list[str]:
    cells = {c["cell"]: c for p in page_results(session, row.id) for c in p.read_result["cells"]}
    cell_id, _, mark = sample_id.partition(":")
    c = cells.get(cell_id)
    if c is None or (mark and mark not in {m["mark"] for m in c.get("marks", [])}):
        raise AppError(404, "SAMPLE_NOT_FOUND", "Không có mẫu này trong bộ nét.")
    cur = set(row.rejected_samples or [])
    (cur.add if rejected else cur.discard)(sample_id)
    row.rejected_samples = sorted(cur)
    row.updated_at = _now()
    return row.rejected_samples


def write_glyph_set(session: Session, row: HandwritingStyle, storage: ObjectStorage | None) -> dict:
    pages = page_results(session, row.id)
    if not pages:                                   # a style from before O2 (no sheet): nothing to build
        return {}
    if storage is None:
        raise AppError(503, "STORAGE_NOT_CONFIGURED", "Chưa cấu hình dịch vụ lưu trữ file.")
    gs = sheet.glyph_set([p.read_result for p in pages], set(row.rejected_samples or []))
    path = f"styles/{row.id}/glyphs-{uuid.uuid4().hex[:12]}.json"
    storage.write(path, json.dumps(gs, ensure_ascii=False).encode("utf-8"), "application/json")
    row.glyph_set_uri, row.coverage_pct = path, gs["coverage_pct"]
    return gs


def cell_image(session: Session, storage: ObjectStorage | None, row: HandwritingStyle, cell_id: str) -> bytes:
    m = re.match(r"^p(\d+)c\d{2}$", cell_id or "")
    page = next((p for p in page_results(session, row.id) if m and p.page_no == int(m.group(1))), None)
    if page is None:
        raise AppError(404, "CELL_NOT_FOUND", "Không có ô này trong bộ nét.")
    if storage is None:
        raise AppError(503, "STORAGE_NOT_CONFIGURED", "Chưa cấu hình dịch vụ lưu trữ file.")
    data = storage.read(page.file_url)
    if data is None:
        raise AppError(410, "PHOTO_PURGED", "Ảnh phiếu đã bị xoá theo chính sách lưu trữ.")
    if page.mime_type == "application/json":                      # drawn on the web: the strokes themselves, drawn
        drawn = json.loads(data)
        photo = page.read_result.get("photo")
        if photo and any(c.get("cell") == cell_id and c.get("traced") for c in drawn.get("cells", [])):
            shot = storage.read(photo["path"])                       # a box carried over from the photo: the photo of it
            if shot is not None:
                return sheet.cell_png(shot, page.page_no, cell_id)
        return sheet.drawn_cell_png(drawn, cell_id)
    return sheet.cell_png(data, page.page_no, cell_id)


# -------------------------------------------------------------------------------------------------------------------
# Writing a sentence with a style before it is approved (2026-12-05): the Manager sees what orders would look like, the
# customer sees their hand at work while still writing the sheet
# -------------------------------------------------------------------------------------------------------------------
PREVIEW_DEFAULT = "Chúc mừng sinh nhật, mãi bình an nhé!"
PREVIEW_MAX_CHARS = 200


def preview(session: Session, row: HandwritingStyle, text: str | None) -> dict[str, Any]:
    """`text` written with the style as it stands (the boxes read so far, minus the samples the Manager dropped), by the same
    composer as an OT-2 order. Characters the style cannot write yet are left out and listed in `missing`, so the rest can
    still be judged. Strokes in mm of the written block, y down, its top-left at 0,0."""
    from app.services.stroke_ai import style_source, text_to_stroke
    pages = page_results(session, row.id)
    if not pages:
        raise AppError(422, "STYLE_EMPTY", "Bộ nét chưa có trang nào để viết thử.")
    text = (text or PREVIEW_DEFAULT).strip()[:PREVIEW_MAX_CHARS] or PREVIEW_DEFAULT
    gs = sheet.glyph_set([p.read_result for p in pages], set(row.rejected_samples or []))
    src = style_source.StyleSource(gs, seed=0)
    missing = src.missing(text)
    kept = "".join(" " if c in missing else c for c in text)
    out: dict[str, Any] = {"text": text, "missing": missing, "width_mm": 0.0, "height_mm": 0.0, "strokes": []}
    if not kept.strip():
        return out
    pages_out = text_to_stroke.compose_text(kept, source=style_source.StyleSource(gs, seed=0), paper_size="A4",
                                            font_size_mm=9.0, seed=0, margin_mm=5.0)
    strokes = [s.points for p in pages_out[:1] for s in p.strokes if s.points]
    if not strokes:
        return out
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    x0, y0 = min(xs) - 2.0, min(ys) - 2.0
    out.update(width_mm=round(max(xs) - x0 + 2.0, 2), height_mm=round(max(ys) - y0 + 2.0, 2),
               strokes=[[[round(x - x0, 2), round(y - y0, 2)] for x, y in s] for s in strokes])
    return out
