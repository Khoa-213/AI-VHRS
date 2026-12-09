"""Advice for OT-1 recovery from a vision-language model that looks at the photo first (owner 2026-12-09).

The model NEVER draws: it answers four questions about the photo and reads its words. `recovery_v2` uses the answers only
to choose between its own branches (ink told by colour on coloured / crumpled paper, gaps split on a small blurred photo,
ruling removal skipped on plain paper) and the transcript only to COUNT the accents the writing should have, so that a
second, more lenient pass is tried when many were lost. Every stroke still comes from the ink of the photo
("what the customer sees is what the robot writes").

Off until `ot1_advisor_url` is set (owner: "chưa cần kết nối AI vội, đang cài local"): `advise()` then returns None and
recovery measures what it can by itself (`recovery_v2.paper_chroma`). The address is an Ollama-style chat endpoint on
the workshop's own machine, e.g. http://localhost:11434/api/chat; the photo is sent there and nowhere else, so do not
point it at a service outside the workshop without the customer's consent (the AI photo check has its own consent box).
Any failure (not running, timeout, an answer that is not the JSON asked for) is None: recovery goes on without advice.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import unicodedata
import urllib.request
from dataclasses import dataclass, replace

import cv2
import numpy as np

log = logging.getLogger(__name__)

PAPER_STYLES = ("white", "colored_or_aged", "crumpled_shadow")
BLUR_LEVELS = ("sharp", "compressed_blur")
MAX_SIDE = 1024           # the model sees the photo reduced to this (enough to judge the paper and read the words)
MAX_TRANSCRIPT = 6000     # characters kept of what the model read

PROMPT = """Phân tích ảnh tài liệu viết tay này để cấu hình thông số tách nét mực.
Trả về duy nhất một JSON hợp lệ với đúng các trường sau:
- "paper_style": "white" (giấy trắng phẳng), "colored_or_aged" (giấy màu, giấy đỏ, giấy ố vàng), hoặc "crumpled_shadow" (nhàu nát, nhiều bóng nếp gấp)
- "blur_level": "sharp" (nét rõ) hoặc "compressed_blur" (ảnh nhỏ, mờ, dính khe chữ)
- "has_ruled_lines": true hoặc false (giấy có dòng kẻ ngang/ô ly hay không)
- "is_readable": true hoặc false
- "transcript": toàn bộ nội dung chữ viết tay đọc được trong ảnh (giữ nguyên dấu tiếng Việt)
"""


@dataclass(frozen=True)
class Advice:
    """What was said about one photo. A field left None was not answered: recovery decides it by itself."""
    paper_style: str | None = None          # one of PAPER_STYLES
    blur_level: str | None = None           # one of BLUR_LEVELS
    has_ruled_lines: bool | None = None
    readable: bool | None = None
    transcript: str = ""
    source: str = "manual"                  # "vlm" when it came from the model
    # where each line of writing lies, as (x0, y0, x1, y1) in fractions of the photo the model saw; empty = not asked
    # or not answered. Only used to drop straight strokes outside every line (recovery_v2.TEXT_LINES)
    text_lines: tuple[tuple[float, float, float, float], ...] = ()

    @property
    def coloured_paper(self) -> bool:
        return self.paper_style in ("colored_or_aged", "crumpled_shadow")

    @property
    def blurred(self) -> bool:
        return self.blur_level == "compressed_blur"

    def summary(self) -> dict:
        """For the engine record: the answers and how many accents the transcript holds, never the customer's words."""
        return {"source": self.source, "paper_style": self.paper_style, "blur_level": self.blur_level,
                "has_ruled_lines": self.has_ruled_lines, "readable": self.readable,
                "expected_marks": expected_marks(self.transcript), "text_lines": len(self.text_lines)}


def parse(answer: object) -> Advice | None:
    """The model's JSON -> Advice. Anything not asked for, or not one of the allowed values, is dropped."""
    if isinstance(answer, str):
        try:
            answer = json.loads(answer)
        except ValueError:
            return None
    if not isinstance(answer, dict):
        return None
    style = answer.get("paper_style")
    blur = answer.get("blur_level")
    ruled = answer.get("has_ruled_lines")
    readable = answer.get("is_readable")
    text = answer.get("transcript")
    return Advice(paper_style=style if style in PAPER_STYLES else None,
                  blur_level=blur if blur in BLUR_LEVELS else None,
                  has_ruled_lines=ruled if isinstance(ruled, bool) else None,
                  readable=readable if isinstance(readable, bool) else None,
                  transcript=text[:MAX_TRANSCRIPT] if isinstance(text, str) else "",
                  source="vlm")


def _jpeg_b64(bgr: np.ndarray) -> str:
    h, w = bgr.shape[:2]
    scale = min(1.0, MAX_SIDE / float(max(h, w)))
    if scale < 1.0:
        bgr = cv2.resize(bgr, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise ValueError("cannot encode the photo")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def enabled() -> bool:
    from app.core.config import get_settings
    return bool((get_settings().ot1_advisor_url or "").strip())


def advise(bgr: np.ndarray) -> Advice | None:
    """Ask the configured model about the photo as recovery will see it (turned and cropped). None when no model is
    configured or it did not answer."""
    from app.core.config import get_settings
    settings = get_settings()
    url = (settings.ot1_advisor_url or "").strip()
    if not url or not url.lower().startswith(("http://", "https://")):
        return None
    try:
        payload = {"model": settings.ot1_advisor_model, "stream": False, "format": "json",
                   "options": {"temperature": 0.0, "num_ctx": 4096},
                   "messages": [{"role": "user", "content": PROMPT, "images": [_jpeg_b64(bgr)]}]}
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=settings.ot1_advisor_timeout_seconds) as resp:   # noqa: S310 (scheme checked)
            data = json.loads(resp.read(2_000_000).decode("utf-8"))
        advice = parse(data["message"]["content"])
        if advice is not None and settings.ot1_advisor_boxes:
            advice = replace(advice, text_lines=_text_lines(bgr, url, settings))
        return advice
    except Exception as exc:                                # not running, timeout, another answer: go on without advice
        log.warning("OT-1 advisor gave no advice: %s", type(exc).__name__)
        return None


LINES_PROMPT = ('Outline the position of each line of handwritten text and output all the coordinates in JSON format: '
                '[{"bbox_2d":[x1,y1,x2,y2],"label":"the text"}].')
LINES_SIDE = 1344         # the photo for that question: sides are multiples of 28, the model's own grid, so that the
LINES_GRID = 28           # pixel coordinates it answers in are those of the picture sent
LINES_MAX = 200
_BOX = re.compile(r'"bbox_2d"\s*:\s*\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]')


def parse_lines(answer: str, width: int, height: int) -> tuple[tuple[float, float, float, float], ...]:
    """The boxes of the model's answer, as fractions of the picture it saw. A box off the picture, empty, or covering
    most of the page (the small model's "one box for everything") is dropped."""
    out = []
    for m in list(_BOX.finditer(answer or ""))[:LINES_MAX]:
        x0, y0, x1, y1 = (float(v) for v in m.groups())
        x0, x1 = sorted((min(max(x0, 0.0), width) / width, min(max(x1, 0.0), width) / width))
        y0, y1 = sorted((min(max(y0, 0.0), height) / height, min(max(y1, 0.0), height) / height))
        if x1 - x0 < 0.005 or y1 - y0 < 0.003 or (x1 - x0) * (y1 - y0) > 0.4:
            continue
        out.append((round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)))
    return tuple(out)


def _text_lines(bgr: np.ndarray, url: str, settings) -> tuple[tuple[float, float, float, float], ...]:
    """Second question: where the lines of writing are. () on any failure: recovery then drops nothing."""
    try:
        h, w = bgr.shape[:2]
        scale = min(1.0, LINES_SIDE / float(max(h, w)))
        gw = max(LINES_GRID, int(round(w * scale / LINES_GRID)) * LINES_GRID)
        gh = max(LINES_GRID, int(round(h * scale / LINES_GRID)) * LINES_GRID)
        ok, buf = cv2.imencode(".jpg", cv2.resize(bgr, (gw, gh), interpolation=cv2.INTER_AREA),
                               [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            return ()
        payload = {"model": settings.ot1_advisor_model, "stream": False,
                   "options": {"temperature": 0.0, "num_ctx": 8192, "num_predict": 3000},
                   "messages": [{"role": "user", "content": LINES_PROMPT,
                                 "images": [base64.b64encode(buf.tobytes()).decode("ascii")]}]}
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=settings.ot1_advisor_timeout_seconds) as resp:   # noqa: S310 (scheme checked)
            data = json.loads(resp.read(2_000_000).decode("utf-8"))
        return parse_lines(data["message"]["content"], gw, gh)
    except Exception as exc:
        log.warning("OT-1 advisor gave no text lines: %s", type(exc).__name__)
        return ()


_MARKS = {0x0300, 0x0301, 0x0303, 0x0309, 0x0323,           # huyền, sắc, ngã, hỏi, nặng
          0x0302, 0x0306, 0x031B}                           # mũ (â ê ô), trăng (ă), móc (ơ ư)


def expected_marks(transcript: str) -> int:
    """How many separate pen marks the accents of the words need: one per tone mark, circumflex, breve and horn, one for
    the bar of đ and one for the dot of i / j (ế = 2, ự = 2, đ = 1, i = 1, ì = 1: the tone mark takes the dot's place)."""
    n = 0
    for ch in unicodedata.normalize("NFD", transcript or ""):
        code = ord(ch)
        if code in _MARKS or ch in "đĐ":
            n += 1
        elif ch in "ij":
            n += 1
    # a tone mark on i replaces its dot (ì í ỉ ĩ; ị keeps the dot and adds one below)
    nfd = unicodedata.normalize("NFD", transcript or "")
    for k, ch in enumerate(nfd[:-1]):
        if ch in "ij" and ord(nfd[k + 1]) in (0x0300, 0x0301, 0x0303, 0x0309):
            n -= 1
    return n
