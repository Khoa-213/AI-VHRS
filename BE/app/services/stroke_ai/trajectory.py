"""Trajectory data model shared by the stroke-recovery (OT-1) and text-to-stroke (OT-3) pipelines.

A trajectory is a list of pages; a page is one sheet of paper with pen strokes in millimetres,
origin at the top-left corner, x to the right, y downwards. Pen-up moves between strokes are
implicit: the robot lifts the pen after every stroke. Motion planning (velocity profile, paper ->
robot transform, FR-37) is a later phase and consumes this format.
"""
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from app.core.errors import AppError

FORMAT = "vhrs-trajectory/1"
PAPER_MM = {"A6": (105.0, 148.0), "A5": (148.0, 210.0), "A4": (210.0, 297.0)}  # BR-07: up to A4
SHEET_MIN_MM = 30.0          # 2026-11-30: a sheet of any size (paper_types.sheet_width_mm / sheet_height_mm, 0040)
_SHEET_KEY = re.compile(r"^(\d{2,3}(?:\.5)?)x(\d{2,3}(?:\.5)?)$")
MAX_PAGES = 10
MAX_POINTS = 400_000
STROKE_KINDS = {"base", "mark", "canvas", "manual", "watermark"}   # watermark: U8 physical line (physical_mark.py)

# Writing-time model (used by scheduling, ETA and the K_cx suggestion). MEASURED 2026-12-19 on the real FR3: least-squares fit
# to the 9 REAL runs of 2026-12-09/10 (robot_runs 1385..1535, the motion settings in force since 2026-12-09), reproduced by
# `scripts/calibrate_writing_time.py --since-run 1385`; the fitted model is 0.83..1.08 of the real duration (mean 0.98).
# Limits of the data: one pen only (fineliner, v_max 25 mm/s), OT-3 text, one robot. Before, these were assumptions
# (0.6 x v_max, 100 mm/s, 0.5 s) and the estimate was 2.0..2.6 times too short.
WRITE_SPEED_MM_S = 5.89       # pen-down speed the robot really reaches on handwriting (many short segments); 5.44..6.77 per run
TRAVEL_SPEED_MM_S = 51.0      # pen-up travel between strokes (fit; weakly determined: travel and lift count rise together)
PEN_CYCLE_SEC = 0.96          # lift + lower per stroke (fit)


def writing_speed_mm_s(v_max_mm_s: float) -> float:
    """The pen's own limit (pen_types.v_max_mm_s) only binds when it is below what the robot reaches. The measured speed
    did not rise with the pen's limit (ballpoint 40 mm/s wrote at 6.3..6.5 mm/s on 2026-12-08), so it is not scaled by it."""
    return max(min(float(v_max_mm_s), WRITE_SPEED_MM_S), 1e-6)


def estimate_seconds(total_stroke_mm: float, travel_mm: float, pen_lifts: int, v_max_mm_s: float) -> float:
    return total_stroke_mm / writing_speed_mm_s(v_max_mm_s) + travel_mm / TRAVEL_SPEED_MM_S + pen_lifts * PEN_CYCLE_SEC


# 0041 (owner 2026-11-30): the size classes a Manager files a paper under, nominal and upright (width, height). The common
# small sizes A7, A8 and a few special ones (B5, B6, DL the long card, SQ150 the square card) besides A4 / A5 / A6. A class
# only names the paper: the sheet the robot writes on is its measured size (`paper_types.sheet_width_mm / height_mm`, 0040)
# lying as chosen (`orientation`), or the class's nominal size that way round. Only A4 / A5 / A6 have a sheet NAME
# (sheet_key); a nominal A8 sheet is "52x74".
CLASS_MM = {**PAPER_MM, "A7": (74.0, 105.0), "A8": (52.0, 74.0), "B5": (176.0, 250.0), "B6": (125.0, 176.0),
            "DL": (99.0, 210.0), "SQ150": (150.0, 150.0)}
ORIENTATIONS = ("PORTRAIT", "LANDSCAPE")
# How far a measured sheet may go beyond its class on a side: a card sold as A8 (52 x 74) measures 51 x 75. A smaller
# sheet may be filed under the class that holds it (a 112 x 165 letter as A5). A chosen limit, not a measured one.
CLASS_TOLERANCE_MM = 10.0


def nominal_mm(size: Any, orientation: str = "PORTRAIT") -> tuple[float, float]:
    """The class's nominal (width, height) as the sheet lies: LANDSCAPE puts the long side across."""
    w, h = CLASS_MM[getattr(size, "value", size)]
    return (max(w, h), min(w, h)) if orientation == "LANDSCAPE" else (min(w, h), max(w, h))


def class_mismatch(size: Any, width_mm: float, height_mm: float, orientation: str) -> str | None:
    """Why a measured sheet (width x height as written on) cannot be filed under `size` lying `orientation`; None when it
    can: the orientation agrees with the sides, and each side is within the class plus the tolerance."""
    size = getattr(size, "value", size)
    if not (math.isfinite(width_mm) and math.isfinite(height_mm)) or width_mm <= 0 or height_mm <= 0:
        return "kích thước phải là số dương"
    if orientation == "LANDSCAPE" and width_mm < height_mm:
        return f"giấy nằm ngang cần chiều rộng ≥ chiều cao (đang nhập {width_mm:g} × {height_mm:g} mm)"
    if orientation == "PORTRAIT" and width_mm > height_mm:
        return f"giấy dọc cần chiều rộng ≤ chiều cao (đang nhập {width_mm:g} × {height_mm:g} mm)"
    nw, nh = nominal_mm(size, orientation)
    if width_mm > nw + CLASS_TOLERANCE_MM or height_mm > nh + CLASS_TOLERANCE_MM:
        return (f"tờ {width_mm:g} × {height_mm:g} mm lớn hơn khổ {size} ({nw:g} × {nh:g} mm) quá "
                f"{CLASS_TOLERANCE_MM:g} mm")
    return None


def sheet_key(width_mm: float, height_mm: float) -> str:
    """The name of a sheet of this size: "A4" / "A5" / "A6" when it is one, else "WxH" in mm (half millimetres).
    Raises ValueError for a sheet the robot cannot write on (each side 30 mm or more, fits inside an A4)."""
    w, h = round(float(width_mm) * 2) / 2, round(float(height_mm) * 2) / 2
    if not (math.isfinite(w) and math.isfinite(h)) or min(w, h) < SHEET_MIN_MM:
        raise ValueError(f"mỗi cạnh tờ giấy tối thiểu {SHEET_MIN_MM:g} mm")
    a4 = sorted(PAPER_MM["A4"])
    if sorted((w, h))[0] > a4[0] or sorted((w, h))[1] > a4[1]:
        raise ValueError("tờ giấy phải nằm vừa trong khổ A4 (210 × 297 mm)")
    for name, dims in PAPER_MM.items():
        if dims == (w, h):
            return name
    return f"{w:g}x{h:g}"


def sheet_mm(size: Any) -> tuple[float, float]:
    """Width and height (mm) of a sheet named "A4" / "A5" / "A6" or "WxH". KeyError for anything else."""
    size = getattr(size, "value", size)
    if size in PAPER_MM:
        return PAPER_MM[size]
    m = _SHEET_KEY.match(size) if isinstance(size, str) else None
    if m is None:
        raise KeyError(size)
    w, h = float(m.group(1)), float(m.group(2))
    try:
        if sheet_key(w, h) != size:
            raise KeyError(size)
    except ValueError:
        raise KeyError(size) from None
    return w, h


def is_sheet(size: Any) -> bool:
    try:
        sheet_mm(size)
    except KeyError:
        return False
    return True


@dataclass
class Stroke:
    points: list[tuple[float, float]]
    kind: str = "base"
    # U7: strokes of one word share a value (consecutive); None = free stroke (drawing, underline). Not stored in the file.
    group: int | None = field(default=None, compare=False)

    def length_mm(self) -> float:
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))


@dataclass
class Page:
    paper_size: str
    strokes: list[Stroke] = field(default_factory=list)
    preview_path: str | None = None

    @property
    def width_mm(self) -> float:
        return sheet_mm(self.paper_size)[0]

    @property
    def height_mm(self) -> float:
        return sheet_mm(self.paper_size)[1]


@dataclass(frozen=True)
class Metrics:
    total_stroke_mm: float
    pen_lift_count: int
    travel_mm: float
    estimated_writing_sec: int


def compute_metrics(pages: list[Page], v_max_mm_s: float) -> Metrics:
    total, travel, lifts = 0.0, 0.0, 0
    for page in pages:
        prev_end = None
        for s in page.strokes:
            if len(s.points) < 2:
                continue
            total += s.length_mm()
            lifts += 1
            if prev_end is not None:
                travel += math.dist(prev_end, s.points[0])
            prev_end = s.points[-1]
    seconds = estimate_seconds(total, travel, lifts, v_max_mm_s)
    return Metrics(round(total, 2), lifts, round(travel, 2), int(math.ceil(seconds)))


def to_dict(pages: list[Page], engine: dict[str, Any]) -> dict[str, Any]:
    return {
        "format": FORMAT, "unit": "mm", "origin": "top-left", "engine": engine,
        "pages": [{
            "paper": {"size": p.paper_size, "width_mm": p.width_mm, "height_mm": p.height_mm},
            "preview_path": p.preview_path,
            "strokes": [{"kind": s.kind, "points": [[round(x, 2), round(y, 2)] for x, y in s.points]}
                        for s in p.strokes if len(s.points) >= 2],
        } for p in pages],
    }


def dumps(data: dict[str, Any]) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def content_hash(raw: bytes) -> str:
    """SHA-256 (hex, 64 chars) of the stored trajectory file (FR-38)."""
    return hashlib.sha256(raw).hexdigest()


def parse(data: Any) -> list[Page]:
    """Validate an uploaded / edited trajectory (Staff sketch editor) and return its pages."""
    def bad(msg: str) -> AppError:
        return AppError(422, "INVALID_TRAJECTORY", f"Quỹ đạo không hợp lệ: {msg}")

    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise bad(f'cần "format": "{FORMAT}"')
    raw_pages = data.get("pages")
    if not isinstance(raw_pages, list) or not 1 <= len(raw_pages) <= MAX_PAGES:
        raise bad(f"cần 1..{MAX_PAGES} trang")
    pages, n_points = [], 0
    for i, rp in enumerate(raw_pages):
        size = (rp.get("paper") or {}).get("size") if isinstance(rp, dict) else None
        if not is_sheet(size):
            raise bad(f"trang {i + 1}: khổ giấy phải là A6, A5, A4 hoặc RỘNGxCAO (mm)")
        page = Page(paper_size=size)
        for j, rs in enumerate(rp.get("strokes") or []):
            kind = rs.get("kind", "manual") if isinstance(rs, dict) else None
            pts = rs.get("points") if isinstance(rs, dict) else None
            if kind not in STROKE_KINDS or not isinstance(pts, list) or len(pts) < 2:
                raise bad(f"trang {i + 1}, nét {j + 1}: cần kind hợp lệ và ≥ 2 điểm")
            try:
                parsed = [(float(p[0]), float(p[1])) for p in pts]
            except (TypeError, ValueError, IndexError) as exc:
                raise bad(f"trang {i + 1}, nét {j + 1}: điểm phải là [x, y]") from exc
            if any(not (math.isfinite(x) and math.isfinite(y)) for x, y in parsed):
                raise bad(f"trang {i + 1}, nét {j + 1}: toạ độ không hữu hạn")
            if any(not (-0.5 <= x <= page.width_mm + 0.5 and -0.5 <= y <= page.height_mm + 0.5) for x, y in parsed):
                raise bad(f"trang {i + 1}, nét {j + 1}: có điểm nằm ngoài khổ giấy {size}")
            n_points += len(parsed)
            page.strokes.append(Stroke(parsed, kind))
        if not page.strokes:
            raise bad(f"trang {i + 1}: không có nét nào")
        pages.append(page)
    if n_points > MAX_POINTS:
        raise bad(f"tối đa {MAX_POINTS} điểm")
    return pages


def render_preview(page: Page, px_per_mm: float = 2.0, margins=None, *, starts: bool = True) -> bytes:
    """PNG preview of one page: strokes on white paper, green dot = where each stroke starts. With `margins` (top, bottom,
    left, right in mm) a faint frame shows the writing area; it is only in the picture, never in the strokes.
    `starts=False` leaves the green dots out: they are a technical mark the robot never writes, so pictures shown to
    customers have none (owner 2026-11-27: the customer sees only what the robot writes)."""
    w, h = int(round(page.width_mm * px_per_mm)), int(round(page.height_mm * px_per_mm))
    img = np.full((h, w, 3), 255, np.uint8)
    cv2.rectangle(img, (0, 0), (w - 1, h - 1), (200, 200, 200), 1)
    if margins is not None:
        cv2.rectangle(img, (int(round(margins.left * px_per_mm)), int(round(margins.top * px_per_mm))),
                      (int(round((page.width_mm - margins.right) * px_per_mm)),
                       int(round((page.height_mm - margins.bottom) * px_per_mm))), (225, 225, 240), 1)
    for s in page.strokes:
        pts = np.array([[x * px_per_mm, y * px_per_mm] for x, y in s.points], np.float32)
        cv2.polylines(img, [np.round(pts).astype(np.int32)], False, (30, 30, 30), 1, cv2.LINE_AA)
    for s in page.strokes if starts else ():
        x, y = s.points[0]
        cv2.circle(img, (int(round(x * px_per_mm)), int(round(y * px_per_mm))), 2, (60, 170, 60), -1, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", img)
    if not ok:  # pragma: no cover - imencode only fails on invalid input
        raise AppError(500, "PREVIEW_FAILED", "Không tạo được ảnh xem trước.")
    return buf.tobytes()


def render_card(page: Page, px_per_mm: float = 6.0, pad_mm: float = 3.0) -> bytes:
    """PNG of the strokes of one page cut to the strokes themselves (plus `pad_mm` around): the same lines as
    `render_preview`, without the sheet, the frame or the start dots. For the small pictures of a writing style, where a
    whole sheet would be mostly empty paper. A page without strokes gives a small blank picture."""
    xs = [x for s in page.strokes for x, _ in s.points]
    ys = [y for s in page.strokes for _, y in s.points]
    if not xs:
        x0 = y0 = 0.0
        x1, y1 = 40.0, 12.0
    else:
        x0, y0 = max(0.0, min(xs) - pad_mm), max(0.0, min(ys) - pad_mm)
        x1, y1 = min(page.width_mm, max(xs) + pad_mm), min(page.height_mm, max(ys) + pad_mm)
    w, h = max(8, int(round((x1 - x0) * px_per_mm))), max(8, int(round((y1 - y0) * px_per_mm)))
    img = np.full((h, w, 3), 255, np.uint8)
    for s in page.strokes:
        pts = np.array([[(x - x0) * px_per_mm, (y - y0) * px_per_mm] for x, y in s.points], np.float32)
        cv2.polylines(img, [np.round(pts).astype(np.int32)], False, (30, 30, 30), 1, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", img)
    if not ok:  # pragma: no cover - imencode only fails on invalid input
        raise AppError(500, "PREVIEW_FAILED", "Không tạo được ảnh xem trước.")
    return buf.tobytes()
