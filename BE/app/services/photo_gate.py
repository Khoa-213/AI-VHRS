"""Photo gate for copy / restore orders (OT-1), owner decision 2026-12-01.

A photo the recovery cannot restore faithfully is refused at the order step: the customer is asked for another one before
the order is sent, so the Staff only judge what the system cannot see (and refuse those with the usual reasons). The checks
themselves are in `handwriting_image.analyze_image` (`gate_issues`, measured in
docs/benchmarks/OT1_PHOTO_GATE_2026-12-01.md); here is only whether they stop the order and how that is said.

The photo stays on the order (the customer sees which one and why, and removes or replaces it); `quality_result.blocking`
lists the reasons, empty when the photo is usable. The Admin setting `ot1_photo_gate` (on by default) turns the gate off:
the reasons are then still measured (`gate_issues`) but nothing is refused.
"""
from __future__ import annotations

from typing import Any, Iterable

from app.core.errors import AppError

SETTING = "ot1_photo_gate"

REASONS_VI = {
    "NO_WRITING": "không thấy chữ viết trong ảnh",
    "TOO_SMALL": "ảnh quá nhỏ",
    "TOO_BLURRY": "ảnh quá mờ",
    "MOTION_BLUR": "ảnh bị rung, nét bị kéo nhoè",
    "PIXELATED": "ảnh bị vỡ hạt",
}


def enforced(catalog: Any) -> bool:
    return bool(catalog.setting(SETTING, True))


def blocking(quality: dict[str, Any] | None) -> list[str]:
    return list((quality or {}).get("blocking") or [])


_FOR_ASSISTANT = ("analysed", "sharpness", "brightness", "contrast", "reason", "issues", "blocking")


def for_assistant(quality: dict[str, Any] | None, extra: tuple[str, ...] = ()) -> dict[str, Any]:
    """What the AI assistant reads of a photo's quality: the measures, plus the refusal reasons in words
    (`blocking_reasons`) so its answer says them to the customer instead of the codes."""
    q = quality or {}
    out = {k: v for k, v in q.items() if k in _FOR_ASSISTANT + extra}
    codes = blocking(q)
    if codes:
        out["blocking_reasons"] = [REASONS_VI.get(c, c) for c in codes]
    return out


def problems(photos: Iterable[tuple[int, dict[str, Any] | None]]) -> list[dict[str, Any]]:
    """{field, code, message, photo, reasons} for each refused photo; `photos` = (1-based number, quality_result)."""
    out = []
    for n, quality in photos:
        codes = blocking(quality)
        if codes:
            why = ", ".join(REASONS_VI.get(c, c) for c in codes)
            out.append({"field": "inputs", "code": "PHOTO_UNUSABLE", "photo": n, "reasons": codes,
                        "message": f"Ảnh {n} không dùng được để phục dựng ({why}). Vui lòng chụp lại hoặc chọn ảnh khác."})
    return out


def refuse(photos: Iterable[tuple[int, dict[str, Any] | None]]) -> None:
    """A restoration from refused photos is not drawn for the customer either: it would look like a usable result."""
    found = problems(photos)
    if found:
        raise AppError(422, "PHOTO_UNUSABLE", found[0]["message"], found)
