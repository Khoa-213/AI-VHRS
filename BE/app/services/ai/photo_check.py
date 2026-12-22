"""AI look at one photo of handwriting (owner 2026-12-03): is the photo usable, and what does it say.

Used for the customer's photos (OT-1 original, OT-2 handwriting sample; with consent each time, `services/photo_ai.py`) and
for the technician's photos of a written sheet (`services/quality_ai.py`). One call per photo, through the HTR readers
(`ai/htr.py`: Gemini first, Claude when Gemini fails), with the instruction below instead of the measured HTR prompt.

Honest limits, repeated with every result:
  * this instruction has NOT been measured: neither how often it calls a good photo bad (or the reverse), nor how well it
    reads here; the HTR prompt measured in Phase E1 (CER 0.024 on 50 public pages) is a different instruction;
  * the transcript of a robot-written sheet and of calligraphy has not been measured either; diacritics are the likeliest
    misreadings;
  * an answer that is not the JSON asked for gives status UNREADABLE_ANSWER, never a guess.
Everything here is a suggestion; people decide (the customer whether to send another photo, the technician the QC result).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.services.ai import htr

METHOD = "ai-photo-check/1"
ADVISORY = ("Chỉ để tham khảo: AI có thể nhận xét sai hoặc đọc sai chữ, nhất là dấu và chữ thư pháp; cách kiểm này chưa được "
            "đo trên ảnh thật. Người xem vẫn là người quyết định.")
ISSUES = ("BLURRY", "GLARE", "TOO_DARK", "FADED", "CUT_OFF", "SKEWED", "NOT_HANDWRITING")
ISSUE_VI = {
    "BLURRY": "Ảnh bị mờ hoặc rung, nét chữ không rõ.",
    "GLARE": "Ảnh bị lóa hoặc phản chiếu ánh sáng, che mất một phần nét chữ.",
    "TOO_DARK": "Ảnh thiếu sáng, khó nhìn nét chữ.",
    "FADED": "Chữ quá nhạt, khó tách khỏi nền giấy.",
    "CUT_OFF": "Tờ giấy hoặc chữ bị cắt mất ở mép ảnh.",
    "SKEWED": "Ảnh chụp nghiêng nhiều làm chữ bị méo.",
    "NOT_HANDWRITING": "Ảnh không có chữ viết tay.",
}
VIEWS = ("OVERALL", "CLOSE_UP")

_RULES = ("Chép lại NGUYÊN VĂN toàn bộ chữ viết tay tiếng Việt trong ảnh, theo thứ tự đọc, giữ dấu và dấu câu, mỗi dòng một "
          "dòng. Không sửa chính tả, không thêm, không tóm tắt. Chữ nào không đọc được thì ghi [?] đúng chỗ đó, tuyệt đối không "
          "đoán hay tự điền.")
_ISSUE_RULES = ("\"issues\": các mã sau, CHỈ khi thấy rõ trong ảnh (không chắc thì bỏ qua): "
                "BLURRY (mờ hoặc rung, nét không rõ), GLARE (lóa, cháy sáng hoặc phản chiếu che mất nét), TOO_DARK (thiếu sáng), "
                "FADED (chữ quá nhạt, khó tách khỏi nền giấy), "
                "CUT_OFF (tờ giấy hoặc chữ bị cắt mất ở mép ảnh), SKEWED (chụp nghiêng nhiều làm chữ méo), "
                "NOT_HANDWRITING (không có chữ viết tay). Ảnh tốt thì để [].")
CUSTOMER_PROMPT = ("Bạn kiểm tra một ảnh chụp chữ viết tay tiếng Việt. Chỉ trả về MỘT đối tượng JSON, không thêm gì khác: "
                   "{\"issues\": [...], \"transcript\": \"...\"}. " + _ISSUE_RULES + " \"transcript\": " + _RULES)
# 2026-12-19 (owner QuangLee): the customer's OT-1 photo. The same two answers as CUSTOMER_PROMPT, word for word, plus a
# few questions about the sheet that steer the recovery (`stroke_ai/ai_guide.py`). Not measured either.
OT1_PROMPT = ("Bạn kiểm tra một ảnh chụp chữ viết tay tiếng Việt. Chỉ trả về MỘT đối tượng JSON, không thêm gì khác: "
              "{\"issues\": [...], \"analysis\": {...}, \"transcript\": \"...\"}. " + _ISSUE_RULES +
              " \"analysis\": một đối tượng mô tả tờ giấy, với đúng các khoá sau (khoá nào không chắc thì bỏ): "
              "\"paper\": WHITE (giấy trắng hoặc xám nhạt), COLOURED (giấy màu, giấy kraft), AGED (giấy cũ ố vàng); "
              "\"ruled\": true nếu giấy có dòng kẻ hoặc ô ly in sẵn, false nếu giấy trơn; "
              "\"sheet\": FILLS_PHOTO (tờ giấy chiếm trọn ảnh, không thấy nền xung quanh), ON_BACKGROUND (thấy trọn tờ giấy "
              "nằm trên mặt bàn hoặc nền khác), CUT_OFF (thấy nền nhưng tờ giấy bị cắt ở mép ảnh); "
              "\"damage\": NONE (giấy phẳng), FOLDED (có nếp gấp hoặc nhàu), TORN (rách); "
              "\"lines\": số dòng chữ viết tay (số nguyên). \"transcript\": " + _RULES)
QC_PROMPT = ("Bạn kiểm tra ảnh chụp một tờ giấy mà robot vừa viết tay tiếng Việt lên. Chỉ trả về MỘT đối tượng JSON, không thêm "
             "gì khác: {\"issues\": [...], \"view\": \"...\", \"transcript\": \"...\"}. " + _ISSUE_RULES +
             " \"view\": OVERALL nếu thấy trọn cả tờ giấy, CLOSE_UP nếu chỉ thấy một phần tờ giấy. \"transcript\": " + _RULES)


@dataclass
class Check:
    status: str                          # CHECKED | NOT_READ (every provider failed) | UNREADABLE_ANSWER
    issues: list[str] = field(default_factory=list)
    view: str | None = None
    transcript: str | None = None
    analysis: dict[str, Any] | None = None      # OT1_PROMPT only: what the AI said about the sheet (cleaned)
    provider: str | None = None
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {"method": METHOD, "status": self.status, "issues": self.issues,
                "issue_texts": [ISSUE_VI[c] for c in self.issues], "view": self.view, "transcript": self.transcript,
                **({"analysis": self.analysis} if self.analysis is not None else {}),
                "provider": self.provider, "model": self.model, "advisory": ADVISORY}


def parse(text: str) -> dict[str, Any] | None:
    """The JSON object in a model's answer (it may wrap it in a code fence); None when there is none."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def check(jpeg: bytes, readers: list[Any], prompt: str, *, feature: str = "photo_check") -> Check:
    reading = htr.read_page(jpeg, readers, prompt, feature=feature)
    t = reading.transcript
    if t is None:
        return Check("NOT_READ", attempts=reading.attempts)
    base = dict(provider=t.provider, model=t.model, input_tokens=t.input_tokens, output_tokens=t.output_tokens,
                attempts=reading.attempts)
    data = parse(t.text)
    if data is None or not isinstance(data.get("transcript", ""), str):
        return Check("UNREADABLE_ANSWER", **base)
    issues = [c for c in ISSUES if c in {str(x).upper() for x in (data.get("issues") or []) if isinstance(x, str)}]
    view = str(data.get("view") or "").upper()
    analysis = None
    if "analysis" in data:
        from app.services.stroke_ai.ai_guide import clean_analysis      # keeps only the keys and values asked for
        analysis = clean_analysis(data.get("analysis"))
    return Check("CHECKED", issues=issues, view=view if view in VIEWS else None,
                 transcript=(data.get("transcript") or "").strip(), analysis=analysis, **base)
