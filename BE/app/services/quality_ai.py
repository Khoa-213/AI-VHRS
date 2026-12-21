"""AI check of a technician's photo of a written sheet (owner 2026-12-03), beside Service G.

One AI look at the photo (`ai/photo_check.py`, QC_PROMPT) gives:
  * the photo's problems (blurred, glare, too dark, sheet cut off, skewed, no writing), so it is taken again at once;
  * whether it shows the whole sheet or a part, against the label the technician chose (OVERALL / CLOSE_UP);
  * what it reads on the sheet, compared word by word with the text the robot was to write (`text_check.differences`).
The text to compare with is the approved sketch's words of that page (each word carries its text: OT-3), else the order's
text when the sketch has a single page; otherwise there is nothing to compare with and it says so (an OT-1 copy, for one).
The result is kept in `quality_evaluations` (method `ai-photo-check/1`, listed apart from Service G). A suggestion only:
the technician's QC result on the photo is not touched. Off unless the Admin turns `qc_ai_enabled` on; every photo counts
against `htr_daily_pages`. The photo shows the customer's words: it goes to the AI provider named in the result.
"""
from __future__ import annotations

from typing import Any

from app.core.errors import AppError
from app.models.ops import ProductPhoto, QualityEvaluation
from app.models.order import OrderInputKind
from app.services import audit, text_check
from app.services.ai import htr, photo_check, usage
from app.services.photo_ai import reads_today
from app.services.quality_service import QualityService

DEFAULTS = {"qc_ai_enabled": False, "htr_daily_pages": 50}
# `quality_evaluations.verdict` takes PASS / NEEDS_REVIEW / FAIL (DB check, unchanged): the AI's own finding is
# `metrics.finding`; the AI never writes FAIL, a sheet is failed by a person only.
VERDICT = {"NOTHING_FOUND": "PASS", "LOOK_CLOSER": "NEEDS_REVIEW", "NOT_CHECKED": "NEEDS_REVIEW"}


class QualityAiService(QualityService):
    def __init__(self, *args: Any, readers: list[Any] | None = None, **kw: Any):
        super().__init__(*args, **kw)
        self._readers = readers

    def setting(self, key: str) -> Any:
        return self.catalog.setting(key, DEFAULTS[key])

    def readers(self) -> list[Any]:
        return self._readers if self._readers is not None else htr.configured_readers()

    def status(self) -> dict[str, Any]:
        names = [r.name for r in self.readers()]
        enabled = bool(self.setting("qc_ai_enabled"))
        return {"enabled": enabled, "available": enabled and bool(names) and usage.blocked(self.session) is None,
                "providers": names,
                "daily_cap": int(self.setting("htr_daily_pages")), "used_today": reads_today(self.session)}

    def _expected(self, job: Any, order: Any, page_no: int) -> tuple[str | None, str | None]:
        """(text the robot was to write on this page, where it comes from) or (None, reason)."""
        from app.services.sketches import SketchService
        sketch = self.sketches.get_by_id(job.sketch_id) if job.sketch_id else None
        if sketch is None:
            return None, "NO_APPROVED_SKETCH"
        doc = SketchService(self.session, self.tech, self.storage).document_of(sketch)
        pages = doc.get("pages") or []
        if not 1 <= page_no <= len(pages):
            raise AppError(422, "PAGE_OUT_OF_RANGE", f"Phác thảo có {len(pages)} trang.", {"pages": len(pages)})
        words = pages[page_no - 1].get("words") or []
        if words and all(w.get("text") for w in words):
            return " ".join(w["text"] for w in words), "SKETCH_WORDS"
        texts = [r.text_content for r in self.orders.inputs(order.id)
                 if r.kind == OrderInputKind.TEXT_CONTENT and r.text_content]
        if texts and len(pages) == 1:
            return "\n".join(texts), "ORDER_TEXT"
        return None, "NO_TEXT_TO_COMPARE"

    def check(self, job_id: int, photo_id: int, page_no: int) -> QualityEvaluation:
        job = self._job(job_id, lock=True)
        photo: ProductPhoto | None = self.photos.get(job.id, photo_id)
        if photo is None:
            raise AppError(404, "PHOTO_NOT_FOUND", "Không tìm thấy ảnh.")
        if not self.setting("qc_ai_enabled"):
            raise AppError(409, "AI_CHECK_DISABLED", "Tính năng AI kiểm tra ảnh thành phẩm đang tắt.")
        readers = self.readers()
        if not readers:
            raise AppError(503, "AI_CHECK_UNAVAILABLE", "Chưa cấu hình dịch vụ AI đọc ảnh.")
        cap, used = int(self.setting("htr_daily_pages")), reads_today(self.session)
        if used + 1 > cap:
            raise AppError(429, "AI_DAILY_CAP", "Hôm nay AI đã đọc đủ số ảnh cho phép; vui lòng thử lại ngày mai.",
                           {"daily_cap": cap, "used_today": used})
        usage.guard(self.session)                    # the whole AI budget and the daily cost cap (503 AI_BUDGET_EXHAUSTED)
        store = self._storage()
        order = self._order(job, lock=False)
        expected, source = self._expected(job, order, page_no)
        data = store.read(photo.url)
        if data is None:
            raise AppError(409, "FILE_MISSING", "Không đọc được ảnh từ kho lưu trữ.")
        res = photo_check.check(htr.page_jpeg(data), readers, photo_check.QC_PROMPT, feature="qc_check")
        # `usage`: every provider tried for this photo (calls, tokens, estimated cost in USD; services/ai/usage.py)
        metrics: dict[str, Any] = {**res.summary(), "input_tokens": res.input_tokens, "output_tokens": res.output_tokens,
                                   "attempts": res.attempts, "usage": htr.usage_of(res.attempts), "label": photo.kind.value, "label_matches": None,
                                   "expected_source": source, "expected_text": expected, "text": None}
        if res.status == "CHECKED":
            if res.view is not None and photo.kind.value in photo_check.VIEWS:
                metrics["label_matches"] = res.view == photo.kind.value
            if expected is not None:
                metrics["text"] = text_check.differences(expected, res.transcript or "")
        if res.status != "CHECKED":
            finding = "NOT_CHECKED"
        elif res.issues or metrics["label_matches"] is False or (metrics["text"] and not metrics["text"]["matches"]):
            finding = "LOOK_CLOSER"
        else:
            finding = "NOTHING_FOUND"
        metrics["finding"] = finding
        verdict = VERDICT[finding]
        row = QualityEvaluation(photo_id=photo.id, job_id=job.id, order_id=order.id, sketch_id=job.sketch_id, page_no=page_no,
                                method=photo_check.METHOD, verdict=verdict, metrics=metrics, overlay_path=None,
                                created_by=self.tech.id)
        self.session.add(row)
        self.session.flush()
        self.session.refresh(row)
        audit.record(self.session, actor_id=self.tech.id, action="QUALITY_AI_CHECK", entity_type="production_job",
                     entity_id=job.id, new={"photo_id": photo.id, "finding": finding, "issues": res.issues,
                                            "provider": res.provider}, ip=self.ip)
        usage.after_call(self.session)
        return row
