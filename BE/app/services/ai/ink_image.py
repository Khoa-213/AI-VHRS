"""An AI's clean picture of the handwriting in a photo (2026-12-19, owner QuangLee): the writing alone, black on white, in
the frame of the photo. It is asked for once, at the upload, for an OT-1 photo whose customer agreed to send it to the AI
provider (`services/photo_ai.py`), and kept beside the photo. The recovery uses it ONLY as a map of where strokes are
(`stroke_ai/ink_hint.py`): every stroke the robot writes is still taken from the customer's photo, because a model that
draws can also move, tidy or invent a stroke.

Gemini's image model over HTTP like the reader (`htr.py`), with the same key. Off until GEMINI_IMAGE_MODEL names a model
(the name and the price change with Google's releases: read them on the Gemini API pricing page, never guessed here).
"""
from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import get_settings
from app.services.ai import llm
from app.services.ai.llm import ProviderError, _HttpProvider

log = logging.getLogger("app.ai.ink_image")
FEATURE = "photo_check"                 # paid by the customer's photo check (services/ai/usage.py)
PROMPT = (
    "This is a photo of a handwritten letter. Return ONE image with exactly the same framing, proportions and scale as "
    "the photo, in which only the handwritten pen strokes remain, drawn in pure black on a pure white background. "
    "Every stroke must stay exactly where it is in the photo, with the same shape, size and slant: do not move, "
    "straighten, tidy, complete, rewrite or correct any letter, and do not change the handwriting into a font. Keep "
    "faint and thin strokes, the thin lines that join letters, accents, tone marks, dots and punctuation that belong to "
    "the handwriting, even where they are almost the colour of the paper. Remove everything that was not written by "
    "hand: the colour and texture of the paper, stains, shadows, folds, printed ruled lines, printed text and logos, "
    "the table and any object around the sheet. Do not add anything that is not written in the photo.")


@dataclass
class InkImage:
    provider: str
    model: str
    data: bytes                 # the picture as the provider returned it (PNG or JPEG)
    mime_type: str
    input_tokens: int
    output_tokens: int


class GeminiInkPainter(_HttpProvider):
    name = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta"

    def draw(self, jpeg: bytes, prompt: str = PROMPT, size: str | None = None) -> InkImage:
        config: dict[str, Any] = {"responseModalities": ["IMAGE"]}
        if size:
            config["imageConfig"] = {"imageSize": size}
        body: dict[str, Any] = {"contents": [{"role": "user", "parts": [
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}, {"text": prompt}]}],
            "generationConfig": config}
        data = self._post(f"{self.base_url}/models/{self.model}:generateContent",
                          {"x-goog-api-key": self.api_key, "content-type": "application/json"}, body)
        tin, tout = llm.gemini_usage(data)                  # billed whether or not a picture came back
        cands = data.get("candidates") or []
        if not cands:
            block = (data.get("promptFeedback") or {}).get("blockReason")
            raise ProviderError("BLOCKED" if block else "BAD_RESPONSE", 200, str(block or "no candidate")[:300], tin, tout)
        for part in (cands[0].get("content") or {}).get("parts") or []:
            blob = part.get("inlineData") or part.get("inline_data")
            if blob and blob.get("data"):
                try:
                    raw = base64.b64decode(blob["data"])
                except ValueError as exc:
                    raise ProviderError("BAD_RESPONSE", 200, "picture not base64", tin, tout) from exc
                return InkImage(self.name, self.model, raw, blob.get("mimeType") or blob.get("mime_type") or "image/png",
                                tin, tout)
        raise ProviderError("BLOCKED", 200, str(cands[0].get("finishReason") or "no picture"), tin, tout)


def configured_painter() -> GeminiInkPainter | None:
    s = get_settings()
    if not s.gemini_api_key or not s.gemini_image_model:
        return None
    return GeminiInkPainter(s.gemini_api_key, s.gemini_image_model, timeout=s.gemini_image_timeout_seconds)


def _cost(model: str, tin: int, tout: int, drawn: bool) -> float | None:
    """By the token prices when LLM_PRICES has this model, else the flat price of one picture (GEMINI_IMAGE_PRICE_USD):
    an estimate either way, so that the AI budget counts the call."""
    cost = llm.cost_usd(model, tin, tout)
    if cost is not None:
        return cost
    return float(get_settings().gemini_image_price_usd) if drawn or tin or tout else None


def draw(jpeg: bytes, painter: Any) -> tuple[InkImage | None, dict[str, Any]]:
    """(the picture or None, the attempt as kept with the reading's `attempts`). Never raises for the provider's sake."""
    size = (get_settings().gemini_image_size or "").strip() or None
    base = {"provider": painter.name, "model": painter.model, "feature": FEATURE, "kind": "ink_image", "size": size}
    try:
        try:
            img = painter.draw(jpeg, size=size) if size else painter.draw(jpeg)
        except ProviderError as exc:
            if not size or exc.status != 400:
                raise
            # the model does not take the size (or not this one): the picture at its own size is better than none
            base = {**base, "size": None, "size_refused": size, "size_detail": exc.detail[:120]}
            img = painter.draw(jpeg)
    except ProviderError as exc:
        return None, {**base, "ok": False, "reason": exc.reason, "status": exc.status, "detail": exc.detail[:120],
                      "input_tokens": int(exc.input_tokens or 0), "output_tokens": int(exc.output_tokens or 0),
                      "cost_usd": _cost(painter.model, int(exc.input_tokens or 0), int(exc.output_tokens or 0), False)}
    except httpx.HTTPError as exc:
        return None, {**base, "ok": False, "reason": "NETWORK", "status": None, "detail": str(exc)[:120]}
    return img, {**base, "ok": True, "input_tokens": img.input_tokens, "output_tokens": img.output_tokens,
                 "cost_usd": _cost(img.model, img.input_tokens, img.output_tokens, True)}
