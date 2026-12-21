"""AI check of a customer's photo (owner 2026-12-03): is the photo good enough, and, for an OT-2 handwriting sample, which
letters and marks the text to write needs that the sample never shows.

It runs by itself when the upload is confirmed (and again when the photo is turned or cropped), when the customer ticked
the box above the upload area that agrees to send their photos to the AI provider named there (`consent_text`; sent as
`ai_consent` with the confirm). No box ticked, switch off, no provider, daily cap reached or no usable answer: the photo
is kept with the system's own check only, as before; the upload never fails because of the AI. Off unless the Admin turns
`photo_ai_check_enabled` on; every photo read by an AI counts against `htr_daily_pages`.
What it finds is a warning, except where it agrees with the system's check on one of the five criteria: that photo is
then refused (`photo_gate.agreed`, owner 2026-12-03) and the customer is asked for another one. The answer is kept in the
photo's `quality_result["ai"]` and the call in `htr_readings` (with the consent wording), under a key of its own so the
OT-1 word hints never take it for their reading.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.integrations.storage import ObjectStorage
from app.models.account import Account
from app.models.ops import QualityEvaluation
from app.models.order import Order, OrderInput, OrderInputKind, OrderType
from app.models.sketch import HtrReading
from app.repositories.catalog import CatalogRepository
from app.repositories.orders import OrderRepository
from app.services import audit, photo_gate, text_check
from app.services.ai import htr, photo_check, usage
from app.services.htr_hints import PROVIDER_LABEL, source_key

VN = ZoneInfo("Asia/Ho_Chi_Minh")
KINDS = (OrderInputKind.ORIGINAL_IMAGE, OrderInputKind.HANDWRITING_SAMPLE)
DEFAULTS = {"photo_ai_check_enabled": False, "htr_daily_pages": 50}


def reads_today(session: Session) -> int:
    """Photos an AI read today (Vietnam day), for the one daily cap `htr_daily_pages`: OT-1 hints, customer checks, QC."""
    start = datetime.now(VN).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    hints = session.scalar(select(func.count()).select_from(HtrReading).where(HtrReading.created_at >= start)) or 0
    qc = session.scalar(select(func.count()).select_from(QualityEvaluation).where(
        QualityEvaluation.created_at >= start, QualityEvaluation.method == photo_check.METHOD)) or 0
    return int(hints) + int(qc)


def consent_text(providers: list[str]) -> str:
    names = [PROVIDER_LABEL.get(p, p) for p in providers]
    who = names[0] if len(names) == 1 else (", ".join(names[:-1]) + " hoặc " + names[-1] if names else "dịch vụ AI")
    parts = [f"Để AI kiểm tra ảnh và đọc chữ trên ảnh, ảnh này sẽ được gửi tới {who}."]
    if "gemini" in providers:
        parts.append("Google có thể lưu và dùng ảnh này để cải thiện dịch vụ của họ.")
    if "anthropic" in providers:
        parts.append("Anthropic xử lý ảnh theo chính sách dữ liệu của họ.")
    parts.append("Nhận xét của AI có thể sai và không thay đổi giá hay đơn của bạn. Nếu ảnh có thông tin riêng tư, bạn có thể "
                 "bỏ qua bước này; xưởng vẫn xử lý đơn như thường.")
    return " ".join(parts)


def check_key(row: OrderInput) -> str:
    return hashlib.sha256(f"ai-photo-check|{source_key(row)}".encode()).hexdigest()


class PhotoAiService:
    def __init__(self, session: Session, customer: Account, storage: ObjectStorage | None, *, readers: list[Any] | None = None,
                 ip: str | None = None):
        self.session, self.customer, self.storage, self.ip = session, customer, storage, ip
        self._readers = readers
        self.catalog = CatalogRepository(session)
        self.orders = OrderRepository(session)

    def setting(self, key: str) -> Any:
        return self.catalog.setting(key, DEFAULTS[key])

    def readers(self) -> list[Any]:
        return self._readers if self._readers is not None else htr.configured_readers()

    def _photo(self, order_id: int, input_id: int) -> tuple[Order, OrderInput]:
        order = self.orders.get_owned(order_id, self.customer.id)
        if order is None:
            raise AppError(404, "ORDER_NOT_FOUND", "Không tìm thấy đơn hàng.")
        row = self.orders.input(order.id, input_id)
        if row is None or row.kind not in KINDS or not row.file_url:
            raise AppError(404, "INPUT_NOT_FOUND", "Không tìm thấy ảnh.")
        if row.mime_type == "application/pdf":
            raise AppError(422, "AI_CHECK_NOT_FOR_PDF", "AI chỉ kiểm tra được ảnh, không kiểm tra tệp PDF.")
        if row.quality_result is None:
            raise AppError(409, "UPLOAD_NOT_CONFIRMED", "Ảnh chưa tải lên xong.")
        return order, row

    def _wanted_text(self, order: Order) -> str | None:
        texts = [r.text_content for r in self.orders.inputs(order.id)
                 if r.kind == OrderInputKind.TEXT_CONTENT and r.text_content]
        return "\n".join(texts) if texts else None

    def view(self, order: Order, row: OrderInput) -> dict[str, Any]:
        names = [r.name for r in self.readers()]
        enabled = bool(self.setting("photo_ai_check_enabled"))
        out: dict[str, Any] = {"enabled": enabled, "available": self._available(enabled, names), "providers": names,
                               "consent_text": consent_text(names), "result": None, "sample": None}
        ai = (row.quality_result or {}).get("ai")
        if not ai:
            return out
        out["result"] = ai
        # OT-2 sample: measured against the text as it is now (the customer may have changed it since the check)
        if (row.kind == OrderInputKind.HANDWRITING_SAMPLE and order.order_type == OrderType.OT2_LEARNED_STYLE
                and ai.get("status") == "CHECKED"):
            wanted = self._wanted_text(order)
            out["sample"] = (text_check.missing_in_sample(ai.get("transcript") or "", wanted) if wanted
                             else {"letters": [], "capitals": [], "marks": [], "mark_texts": [], "complete": None,
                                   "reason": "NO_TEXT_YET"})
        return out

    def get(self, order_id: int, input_id: int) -> dict[str, Any]:
        order, row = self._photo(order_id, input_id)
        return self.view(order, row)

    def info(self) -> dict[str, Any]:
        """What the upload area shows above the box: whether the check is on and the wording the customer agrees to."""
        names = [r.name for r in self.readers()]
        enabled = bool(self.setting("photo_ai_check_enabled"))
        return {"enabled": enabled, "available": self._available(enabled, names), "providers": names,
                "consent_text": consent_text(names)}

    def _available(self, enabled: bool, names: list[str]) -> bool:
        return bool(enabled and names) and usage.blocked(self.session) is None

    def auto(self, order: Order, row: OrderInput) -> None:
        """Called after the system's check of a confirmed (or turned / cropped) photo, with the customer's consent. Adds
        `ai`, `ai_consent` and `ai_blocking` to `row.quality_result` (and the agreed codes to `blocking`). Never raises for
        the AI's sake: anything that stops the check leaves the photo as the system judged it."""
        if row.kind not in KINDS or row.mime_type == "application/pdf" or not row.file_url or row.quality_result is None:
            return
        # Built apart and assigned once, never changed in place: an autoflush in between would otherwise make the
        # stored value and the new one the same object, and the change would not be written.
        base = {**row.quality_result, "ai_consent": True}
        if not self.setting("photo_ai_check_enabled"):
            row.quality_result = base
            return
        readers = self.readers()
        if (not readers or reads_today(self.session) + 1 > int(self.setting("htr_daily_pages")) or self.storage is None
                or usage.blocked(self.session) is not None):          # the AI budget is spent: skipped like the daily cap
            row.quality_result = {**base, "ai": {"method": photo_check.METHOD, "status": "SKIPPED", "issues": [],
                                                 "issue_texts": [], "advisory": photo_check.ADVISORY}}
            return
        data = self.storage.read(row.file_url)
        if data is None:
            row.quality_result = base
            return
        wording = consent_text([r.name for r in readers])
        res = photo_check.check(htr.page_jpeg(data, row.rotation_deg or 0, row.crop_box), readers, photo_check.CUSTOMER_PROMPT,
                                feature="photo_check")
        self.session.add(HtrReading(order_id=order.id, input_id=row.id, source_key=check_key(row),
                                    status="READ" if res.status == "CHECKED" else "FAILED", provider=res.provider,
                                    model=res.model, transcript=res.transcript, input_tokens=res.input_tokens,
                                    output_tokens=res.output_tokens, attempts=res.attempts, consent_by=self.customer.id,
                                    consent_text=wording))
        agreed = photo_gate.agreed(base.get("issues") or [], res.issues) if res.status == "CHECKED" else []
        row.quality_result = {**base, "ai": {**res.summary(), "checked_at": datetime.now(timezone.utc).isoformat()},
                              "ai_blocking": agreed,
                              "blocking": list(dict.fromkeys([*(base.get("blocking") or []), *agreed]))}
        if agreed:
            row.is_quality_warning = True
        self.session.flush()
        audit.record(self.session, actor_id=self.customer.id, action="AI_PHOTO_CHECK", entity_type="order", entity_id=order.id,
                     new={"input_id": row.id, "status": res.status, "issues": res.issues, "refused": agreed,
                          "provider": res.provider, "consent_text": wording}, ip=self.ip)
        usage.after_call(self.session)
