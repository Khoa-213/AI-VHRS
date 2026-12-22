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

import logging
import time

from app.core.errors import AppError
from app.integrations.storage import ObjectStorage
from app.models.account import Account
from app.models.ops import QualityEvaluation
from app.models.order import Order, OrderInput, OrderInputKind, OrderType
from app.models.sketch import HtrReading
from app.repositories.catalog import CatalogRepository
from app.repositories.orders import OrderRepository
from app.services import audit, photo_gate, text_check
from app.services.ai import htr, ink_image, photo_check, usage
from app.services.htr_hints import PROVIDER_LABEL, source_key

logger = logging.getLogger(__name__)
# The AI's part of confirming a photo (its reading, then its clean picture) runs inside the customer's request. All of it
# together may take this long; the picture is asked for only with what is left, and not at all with less than the least
# a picture needs. Past it the photo is kept as the system judged it and the restoration is the system's own.
AI_UPLOAD_SECONDS = 150.0
AI_PICTURE_LEAST_SECONDS = 20.0

VN = ZoneInfo("Asia/Ho_Chi_Minh")
KINDS = (OrderInputKind.ORIGINAL_IMAGE, OrderInputKind.HANDWRITING_SAMPLE)
DEFAULTS = {"photo_ai_check_enabled": False, "htr_daily_pages": 50, "ot1_ai_ink_enabled": True}
INK_SUFFIX = ".ink.png"                         # the AI's clean picture of the writing, kept beside the photo


def reads_today(session: Session) -> int:
    """Photos an AI read today (Vietnam day), for the one daily cap `htr_daily_pages`: OT-1 hints, customer checks, QC."""
    start = datetime.now(VN).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    hints = session.scalar(select(func.count()).select_from(HtrReading).where(HtrReading.created_at >= start)) or 0
    qc = session.scalar(select(func.count()).select_from(QualityEvaluation).where(
        QualityEvaluation.created_at >= start, QualityEvaluation.method == photo_check.METHOD)) or 0
    return int(hints) + int(qc)


def consent_text(providers: list[str]) -> str:
    """What the customer agrees to by ticking the box, shown under it. Short on purpose (owner 2026-12-20: the long text
    was not read to the end), and still says the four things that matter: who gets the photo, what they may do with it,
    that the AI's result goes into the restored strokes and may be wrong, and that the order goes on without it."""
    names = [PROVIDER_LABEL.get(p, p) for p in providers]
    who = names[0] if len(names) == 1 else (", ".join(names[:-1]) + " hoặc " + names[-1] if names else "dịch vụ AI")
    parts = [f"Ảnh sẽ được gửi tới {who}."]
    if "gemini" in providers:
        parts.append("Google có thể lưu và dùng ảnh để cải thiện dịch vụ của họ.")
    if "anthropic" in providers:
        parts.append("Anthropic xử lý ảnh theo chính sách dữ liệu của họ.")
    # 2026-12-19: for an OT-1 photo the AI's answer chooses between the recovery's settings (`stroke_ai/ai_guide.py`) and
    # its clean picture of the writing may be traced (`ink_hint.py`): "used to restore the writing" covers both
    parts.append("Kết quả của AI được dùng để phục dựng nét chữ và có thể sai. Không tích, xưởng vẫn xử lý đơn như thường.")
    return " ".join(parts)


def check_key(row: OrderInput) -> str:
    return hashlib.sha256(f"ai-photo-check|{source_key(row)}".encode()).hexdigest()


class PhotoAiService:
    def __init__(self, session: Session, customer: Account, storage: ObjectStorage | None, *, readers: list[Any] | None = None,
                 ip: str | None = None, painter: Any = None):
        self.session, self.customer, self.storage, self.ip = session, customer, storage, ip
        self._readers = readers
        self._painter = painter                             # tests: a scripted painter; None = the configured one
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
        ink = ai.get("ink")                                 # where the AI's picture is kept stays inside
        out["result"] = {**{k: v for k, v in ai.items() if k != "ink"},
                         **({"ink_drawn": ink.get("status") == "DRAWN"} if ink else {})}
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

    def _ink(self, row: OrderInput, jpeg: bytes, seconds: float | None = None) -> dict[str, Any] | None:
        """The AI's clean picture of the writing of an OT-1 photo the check found usable (`ai/ink_image.py`): asked for,
        kept beside the photo (`<photo>.ink.png`), and described for `quality_result["ai"]["ink"]` (with the call under
        "attempt", for the reading's attempts). None when it is switched off or no image model is configured. A turned
        or cropped photo is checked again (`auto`), so the picture is always of the photo as it is now."""
        if not self.setting("ot1_ai_ink_enabled"):
            return None
        painter = self._painter if self._painter is not None else ink_image.configured_painter()
        if painter is None:
            return None
        if seconds is not None:
            if seconds < AI_PICTURE_LEAST_SECONDS:          # the reading took the time: no picture this once
                return {"status": "FAILED", "model": painter.model, "reason": "NO_TIME"}
            if getattr(painter, "timeout", None):
                painter.timeout = min(float(painter.timeout), seconds)
        try:
            img, attempt = ink_image.draw(jpeg, painter)
        except Exception as exc:                            # noqa: BLE001  whatever the provider's client does
            logger.exception("the AI's clean picture failed")
            return {"status": "FAILED", "model": painter.model, "reason": "ERROR", "detail": type(exc).__name__}
        out: dict[str, Any] = {"status": "FAILED", "model": painter.model, "attempt": attempt}
        if img is None:
            # `detail`: the provider's own word for it (Gemini's finishReason or blockReason: RECITATION, SAFETY,
            # IMAGE_OTHER...; an HTTP error's text), so the order itself says why it has no picture (owner 2026-12-20)
            return {**out, "reason": attempt.get("reason"), "detail": (attempt.get("detail") or None)}
        uri = row.file_url + INK_SUFFIX
        try:
            self.storage.write(uri, img.data, img.mime_type)
        except Exception:                                   # noqa: BLE001  the upload never fails for the AI's sake
            return {**out, "reason": "STORAGE"}
        try:                                                # its size, to see what the size asked for gave
            import cv2
            import numpy as np
            h, w = cv2.imdecode(np.frombuffer(img.data, np.uint8), cv2.IMREAD_GRAYSCALE).shape[:2]
            out["px"] = [int(w), int(h)]
        except Exception:                                   # noqa: BLE001
            pass
        return {**out, "status": "DRAWN", "uri": uri}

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
        try:
            self._auto(order, row, base, readers)
        except Exception:                                   # noqa: BLE001
            # Owner 2026-12-20: whatever the AI or the way to it does (no network, no answer, an answer in a shape
            # nobody foresaw), the upload goes on: the photo stays as the system judged it
            logger.exception("the AI's check of a photo failed; the system's check stands")
            row.quality_result = {**base, "ai": {"method": photo_check.METHOD, "status": "FAILED", "reason": "ERROR",
                                                 "issues": [], "issue_texts": [], "advisory": photo_check.ADVISORY}}

    def _auto(self, order: Order, row: OrderInput, base: dict[str, Any], readers: list) -> None:
        started = time.monotonic()
        data = self.storage.read(row.file_url)
        if data is None:
            row.quality_result = base
            return
        wording = consent_text([r.name for r in readers])
        ot1 = row.kind == OrderInputKind.ORIGINAL_IMAGE and order.order_type == OrderType.OT1_COPY_RESTORE
        jpeg = htr.page_jpeg(data, row.rotation_deg or 0, row.crop_box)
        res = photo_check.check(jpeg, readers,
                                photo_check.OT1_PROMPT if ot1 else photo_check.CUSTOMER_PROMPT, feature="photo_check")
        agreed = photo_gate.agreed(base.get("issues") or [], res.issues) if res.status == "CHECKED" else []
        ink = (self._ink(row, jpeg, AI_UPLOAD_SECONDS - (time.monotonic() - started))
               if ot1 and res.status == "CHECKED" and not agreed else None)
        if ink is not None and "attempt" in ink:
            res.attempts = [*res.attempts, ink.pop("attempt")]
        self.session.add(HtrReading(order_id=order.id, input_id=row.id, source_key=check_key(row),
                                    status="READ" if res.status == "CHECKED" else "FAILED", provider=res.provider,
                                    model=res.model, transcript=res.transcript, input_tokens=res.input_tokens,
                                    output_tokens=res.output_tokens, attempts=res.attempts, consent_by=self.customer.id,
                                    consent_text=wording))
        row.quality_result = {**base, "ai": {**res.summary(), "checked_at": datetime.now(timezone.utc).isoformat(),
                                             **({"ink": ink} if ink is not None else {})},
                              "ai_blocking": agreed,
                              "blocking": list(dict.fromkeys([*(base.get("blocking") or []), *agreed]))}
        if agreed:
            row.is_quality_warning = True
        self.session.flush()
        audit.record(self.session, actor_id=self.customer.id, action="AI_PHOTO_CHECK", entity_type="order", entity_id=order.id,
                     new={"input_id": row.id, "status": res.status, "issues": res.issues, "refused": agreed,
                          "provider": res.provider, "consent_text": wording,
                          **({"ink_image": ink["status"]} if ink is not None else {})}, ip=self.ip)
        usage.after_call(self.session)
