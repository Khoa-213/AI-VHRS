"""V2 Phase E2b: read the handwriting on a customer's photo (one page) into a plain transcript.

Measured in Phase E1 (`docs/benchmarks/E_htr_benchmark_2026-11-19.md`): Gemini, whole page, CER 0.024 on 50 public
pages; it answers "[?]" on blank / noisy pages and did not fill hidden parts. The prompt below is the one measured there.
Claude is the fallback when Gemini fails (owner 2026-11-19, decision E2-d); it has not been measured on handwriting.
Called over HTTP with httpx (no SDK) like the assistant (`llm.py`); keys stay in the environment. A refusal by one provider
(`RECITATION`, safety) moves on to the next; the result is a transcript or "nothing read", never a guess.
"""
from __future__ import annotations

import base64
import logging
from dataclasses import dataclass, field
from typing import Any

import cv2
import httpx
import numpy as np

from app.services import image_guard
from app.core.config import get_settings
from app.core.errors import AppError
from app.services.ai import llm
from app.services.ai.llm import ProviderError, _HttpProvider
from app.services.handwriting_image import _apply_orientation

PROMPT = ("Chép lại NGUYÊN VĂN toàn bộ chữ viết tay tiếng Việt trong ảnh, theo thứ tự đọc, giữ dấu và dấu câu. "
          "Không sửa chính tả, không thêm, không tóm tắt, không giải thích. Chữ nào không đọc được thì ghi [?] đúng chỗ "
          "đó, tuyệt đối không đoán hay tự điền. Nếu ảnh không có chữ viết tay thì chỉ trả lời [?]. Chỉ trả về phần chữ.")
MAX_SIDE_PX = 2000           # enough for handwriting, keeps one page around 1-2k input tokens
# Gemini counts thinking tokens inside maxOutputTokens. 4096 was the whole answer before thinking models; a page of dense
# handwriting is about 2k tokens, so this leaves room for the thinking in front of it (2026-12-09). An answer that still
# stops at the limit is an error (TRUNCATED), never a transcript: half a page read as the page would give wrong hints.
MAX_OUTPUT_TOKENS = 16384
log = logging.getLogger("app.ai.htr")
REFUSED = {"RECITATION", "SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "refusal"}


@dataclass
class Transcript:
    provider: str
    model: str
    text: str
    finish: str | None
    input_tokens: int
    output_tokens: int


@dataclass
class Reading:
    """Outcome of one page: `transcript` is None when nobody could read it; `attempts` lists every provider tried."""
    transcript: Transcript | None
    attempts: list[dict[str, Any]] = field(default_factory=list)


def page_jpeg(data: bytes, rotation_deg: int = 0, crop_box: dict[str, Any] | None = None) -> bytes:
    """The photo as the customer set it (rotation, crop), scaled down, as JPEG."""
    img = image_guard.decode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh.")
    img = _apply_orientation(img, rotation_deg, crop_box)
    scale = MAX_SIDE_PX / max(img.shape[:2])
    if scale < 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


class GeminiReader(_HttpProvider):
    name = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, api_key: str, model: str, *, thinking_level: str | None = None, timeout: float | None = None,
                 transport: httpx.BaseTransport | None = None):
        super().__init__(api_key, model, timeout=timeout, transport=transport)
        self.thinking_level = thinking_level

    def read(self, jpeg: bytes, prompt: str = PROMPT) -> Transcript:
        body: dict[str, Any] = {"contents": [{"role": "user", "parts": [
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}, {"text": prompt}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": MAX_OUTPUT_TOKENS}}
        thinking = llm.gemini_thinking(self.thinking_level)
        if thinking is not None:
            body["generationConfig"]["thinkingConfig"] = thinking
        data = self._post(f"{self.base_url}/models/{self.model}:generateContent",
                          {"x-goog-api-key": self.api_key, "content-type": "application/json"}, body)
        cands = data.get("candidates") or []
        if not cands:
            block = (data.get("promptFeedback") or {}).get("blockReason")
            raise ProviderError("BLOCKED" if block else "BAD_RESPONSE", 200, str(block or "no candidate")[:300])
        finish = cands[0].get("finishReason")
        parts = (cands[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        tin, tout = llm.gemini_usage(data)              # billed whether or not the answer is usable
        if finish == "MAX_TOKENS":
            log.warning("gemini %s stopped at the output limit (maxOutputTokens=%s, output+thinking=%s tokens, %s chars of "
                        "text): the answer is cut and not used", self.model, MAX_OUTPUT_TOKENS, tout, len(text))
            raise ProviderError("TRUNCATED", 200, f"MAX_TOKENS after {tout} output tokens", tin, tout)
        if finish in REFUSED or not text:
            raise ProviderError("BLOCKED", 200, str(finish or "empty"), tin, tout)
        return Transcript(self.name, self.model, text, finish, tin, tout)


class AnthropicReader(_HttpProvider):
    name = "anthropic"
    url = "https://api.anthropic.com/v1/messages"

    def read(self, jpeg: bytes, prompt: str = PROMPT) -> Transcript:
        body = {"model": self.model, "max_tokens": 4096, "temperature": 0, "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(jpeg).decode()}},
            {"type": "text", "text": prompt}]}]}
        data = self._post(self.url, {"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                                     "content-type": "application/json"}, body)
        finish = data.get("stop_reason")
        text = "".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text").strip()
        u = data.get("usage") or {}
        tin, tout = int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)
        if finish == "max_tokens":
            log.warning("anthropic %s stopped at max_tokens (%s output tokens): the answer is cut and not used", self.model, tout)
            raise ProviderError("TRUNCATED", 200, f"max_tokens after {tout} output tokens", tin, tout)
        if finish in REFUSED or not text:
            raise ProviderError("BLOCKED", 200, str(finish or "empty"), tin, tout)
        return Transcript(self.name, self.model, text, finish, tin, tout)


def configured_readers() -> list[Any]:
    """Readers with a key, in HTR_PROVIDER_ORDER. Never exposes a key."""
    s = get_settings()
    build = {"gemini": (GeminiReader, s.gemini_api_key, s.gemini_model, {"thinking_level": s.gemini_thinking_level_htr}),
             "anthropic": (AnthropicReader, s.anthropic_api_key, s.anthropic_model, {})}
    out = []
    for name in [n.strip().lower() for n in s.htr_provider_order.split(",") if n.strip()]:
        cls, key, model, extra = build.get(name, (None, None, None, {}))
        if cls is not None and key and model:
            out.append(cls(key, model, timeout=s.htr_timeout_seconds, **extra))
    return out


def reader_names() -> list[str]:
    return [r.name for r in configured_readers()]


def _spent(model: str, input_tokens: int, output_tokens: int) -> dict[str, Any]:
    """The tokens of one call and their estimated cost (None without a price), as kept with each attempt."""
    return {"input_tokens": int(input_tokens), "output_tokens": int(output_tokens),
            "cost_usd": llm.cost_usd(model, int(input_tokens), int(output_tokens))}


def usage_of(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals over the calls of one reading: every provider tried, the failed ones that were billed included."""
    costs = [a["cost_usd"] for a in attempts if a.get("cost_usd") is not None]
    return {"calls": len(attempts), "input_tokens": sum(int(a.get("input_tokens") or 0) for a in attempts),
            "output_tokens": sum(int(a.get("output_tokens") or 0) for a in attempts),
            "cost_usd": round(sum(costs), 6) if costs else None}


def read_page(jpeg: bytes, readers: list[Any], prompt: str | None = None, *, feature: str = "htr_hints") -> Reading:
    """Try each reader in turn; any failure (network, quota, refusal, empty or cut answer) moves on to the next. `prompt`:
    another instruction than the measured PROMPT (`ai/photo_check.py`); None keeps the measured one. Each attempt keeps
    the tokens it used and their estimated cost (`feature` says which function paid: services/ai/usage.py)."""
    attempts: list[dict[str, Any]] = []
    for r in readers:
        try:
            t = r.read(jpeg) if prompt is None else r.read(jpeg, prompt)
        except ProviderError as exc:
            used = _spent(r.model, exc.input_tokens, exc.output_tokens) if exc.input_tokens or exc.output_tokens else {}
            attempts.append({"provider": r.name, "model": r.model, "ok": False, "reason": exc.reason,
                             "status": exc.status, "detail": exc.detail[:120], "feature": feature, **used})
            continue
        except httpx.HTTPError as exc:                 # transport errors not wrapped by _post
            attempts.append({"provider": r.name, "model": r.model, "ok": False, "reason": "NETWORK",
                             "status": None, "detail": str(exc)[:120], "feature": feature})
            continue
        attempts.append({"provider": r.name, "model": r.model, "ok": True, "finish": t.finish, "feature": feature,
                         **_spent(t.model, t.input_tokens, t.output_tokens)})
        return Reading(t, attempts)
    return Reading(None, attempts)
