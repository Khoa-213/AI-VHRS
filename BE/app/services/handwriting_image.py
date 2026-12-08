"""Image quality check and character-count estimate for uploaded originals (FR-33, FR-10, UC-08).

Classic computer vision only (OpenCV): no OCR and no ML model, so the count is an ESTIMATE meant
for the instant price range (BR-08). The count comes from the traced strokes (`char_estimate`); the ink-blob count here only
says whether there is writing at all, and stands in when the photo cannot be traced. The official quote is made by Staff after the sketch.
The constants below are starting assumptions, NOT validated on a Vietnamese handwriting test set;
they must be benchmarked (NFR-02 test set) and tuned before relying on the numbers.
"""
from dataclasses import asdict, dataclass, field
from statistics import median
from typing import Any

import cv2
import numpy as np

from app.core.errors import AppError
from app.services import image_guard

MAX_SIDE_PX = 2000
SHARPNESS_MIN = 50.0            # Laplacian variance below this -> blurry (MSG04)
BRIGHTNESS_RANGE = (80.0, 252.0)  # median grey level of the page (white paper scans bright)
CONTRAST_MIN = 40.0             # paper level minus ink level (p50 - p1); faded ink / yellowed paper is low
MARK_HEIGHT_RATIO = 0.35        # components shorter than this x median height are diacritics/dots, not letters
STROKES_PER_GLYPH_HEIGHT = 3.0  # assumed average pen-path length of one letter, in glyph heights

# Photo gate (owner 2026-12-01: a photo the OT-1 recovery cannot restore faithfully is refused at the order step, so the
# Staff only judge what the system cannot see). Measured in docs/benchmarks/OT1_PHOTO_GATE_2026-12-01.md: the benchmark's
# 90 real-handwriting pages (ground truth) and the owner's 22 photos, each also blurred, shaken, shrunk, pixelated,
# sent through a chat app, over-compressed, darkened, faded and made noisy. With these limits no undamaged photo of
# either set is refused, and 612 of the 866 damaged copies whose recovery fell under F1 80 are; the rest (light blur,
# light pixelation, heavy JPEG) still pass and are the Staff's to judge.
GATE_MIN_SHORT_SIDE_PX = 300    # every undamaged photo measured had 346 px or more; shrunk copies 212 px or less
GATE_PEN_PX = 2.5               # sharpness is measured with the photo brought to this pen width (in pixels)
GATE_SHARPNESS_NORM_MIN = 60.0  # that Laplacian variance / (contrast / 100)^2; undamaged and enlarged photos 73 or more
GATE_DIRECTION_MIN = 0.15       # weakest / strongest of four gradient directions; shaken photos lose one; undamaged >= 0.19
GATE_REPEAT_MAX = 0.05          # share of written columns (or rows) repeating the previous one exactly: a small photo
                                # enlarged block by block; undamaged and smoothly enlarged photos 0.001 or less, 8x blocks 0.12+.
                                # Exact only: once such a photo is saved again as JPEG off its 8-px grid the repeats are gone
                                # and it is not caught (a near-repeat limit refused smooth enlargements too)
GATE_CODES = ("NO_WRITING", "TOO_SMALL", "TOO_BLURRY", "MOTION_BLUR", "PIXELATED")


@dataclass(frozen=True)
class ImageAnalysis:
    width: int
    height: int
    sharpness: float
    brightness: float
    contrast: float
    warning: bool
    chars_min: int
    chars_max: int
    chars_estimate: int
    # Why `warning` is set, so the customer is told what is wrong with the photo and not only that something is
    # (owner request 2026-11-29): BLURRY | TOO_DARK | TOO_BRIGHT | LOW_CONTRAST | NO_WRITING. Empty = no warning.
    issues: tuple[str, ...] = ()
    # Photo gate: why the recovery could not restore this photo faithfully (GATE_CODES). Whether it stops the order is the
    # caller's decision (OT-1 original, Admin setting `ot1_photo_gate`): see `as_quality_result(enforce=...)`.
    gate_issues: tuple[str, ...] = ()
    gate_signals: dict[str, float] = field(default_factory=dict)
    chars_method: str = "opencv-heuristic-v1"          # how chars_* were counted

    def as_quality_result(self, *, enforce: bool = False) -> dict[str, Any]:
        d = asdict(self)
        d["issues"] = list(self.issues)
        d["gate_issues"] = list(self.gate_issues)
        d["blocking"] = list(self.gate_issues) if enforce else []     # what stops the order (empty = usable)
        d["analysed"] = True
        d["method"] = d.pop("chars_method")
        d["gate_method"] = "photo-gate-v1"
        return d


def _apply_orientation(img: np.ndarray, rotation_deg: int, crop_box: dict[str, Any] | None) -> np.ndarray:
    rotate = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}.get(rotation_deg)
    if rotate is not None:
        img = cv2.rotate(img, rotate)
    if crop_box:
        h, w = img.shape[:2]
        try:
            x, y, cw, ch = (float(crop_box[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError) as exc:
            raise AppError(422, "INVALID_CROP", "Vùng cắt ảnh không hợp lệ.") from exc
        if max(x, y, cw, ch) <= 1.0:  # normalised 0..1 box; otherwise pixels of the rotated image
            x, y, cw, ch = x * w, y * h, cw * w, ch * h
        x0, y0 = max(int(x), 0), max(int(y), 0)
        x1, y1 = min(int(x + cw), w), min(int(y + ch), h)
        if x1 - x0 < 8 or y1 - y0 < 8:
            raise AppError(422, "INVALID_CROP", "Vùng cắt ảnh không hợp lệ.")
        img = img[y0:y1, x0:x1]
    return img


def oriented_jpeg(data: bytes, rotation_deg: int = 0, crop_box: dict[str, Any] | None = None) -> bytes:
    """The customer's photo as the order uses it (turned, then cut to the crop box, like `analyze_image`), in colour, at
    most `MAX_SIDE_PX` on its long side, as JPEG: for people to look at, not to measure."""
    img = image_guard.decode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh.")
    img = _apply_orientation(img, rotation_deg, crop_box)
    scale = MAX_SIDE_PX / max(img.shape[:2])
    if scale < 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh.")
    return buf.tobytes()


def _estimate_chars(gray: np.ndarray) -> tuple[int, int, int]:
    """Return (low, high, point estimate) of the number of letters."""
    h, w = gray.shape
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    ink = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    min_area = max(6, int(0.00002 * h * w))
    comps = [(int(s[cv2.CC_STAT_HEIGHT]), int(s[cv2.CC_STAT_AREA])) for s in stats[1:]
             if min_area <= s[cv2.CC_STAT_AREA] <= 0.25 * h * w]
    if not comps:
        return 0, 0, 0
    overall = median(c[0] for c in comps)
    tall = [c for c in comps if c[0] >= MARK_HEIGHT_RATIO * overall]
    median_h = median(c[0] for c in tall)
    by_components = sum(1 for c in comps if c[0] >= MARK_HEIGHT_RATIO * median_h)  # undercounts cursive

    ink_area = sum(c[1] for c in comps)
    contours, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    perimeter = sum(cv2.arcLength(c, True) for c in contours) or 1.0
    stroke_width = max(2.0 * ink_area / perimeter, 1.0)
    by_ink_length = int(round((ink_area / stroke_width) / (STROKES_PER_GLYPH_HEIGHT * max(median_h, 1))))

    low, high = sorted((by_components, by_ink_length))
    return low, high, int(round((low + high) / 2))


def analyze_image(data: bytes, *, rotation_deg: int = 0, crop_box: dict[str, Any] | None = None) -> ImageAnalysis:
    from app.services import char_estimate               # here: the recovery it runs imports this module

    img = image_guard.decode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh. Vui lòng tải lại file jpg/png.")
    img = _apply_orientation(img, rotation_deg, crop_box)
    short_side = int(min(img.shape[:2]))
    repeat = _repeat_share(img)                            # at the photo's own size: an enlarged photo repeats its pixels
    scale = MAX_SIDE_PX / max(img.shape)
    if scale < 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    sharpness = float(cv2.Laplacian(img, cv2.CV_64F).var())
    brightness = float(np.median(img))
    contrast = brightness - float(np.percentile(img, 1))
    low, high, est = _estimate_chars(img)
    issues = tuple(code for code, hit in (                 # the same limits as before; only named now
        ("BLURRY", sharpness < SHARPNESS_MIN), ("TOO_DARK", brightness < BRIGHTNESS_RANGE[0]),
        ("TOO_BRIGHT", brightness > BRIGHTNESS_RANGE[1]), ("LOW_CONTRAST", contrast < CONTRAST_MIN),
        ("NO_WRITING", est == 0)) if hit)
    sharp_norm = _sharpness_at_pen_scale(img, contrast)
    direction = _direction_balance(img)
    gate = tuple(code for code, hit in (
        ("NO_WRITING", est == 0), ("TOO_SMALL", short_side < GATE_MIN_SHORT_SIDE_PX),
        ("TOO_BLURRY", sharp_norm < GATE_SHARPNESS_NORM_MIN), ("MOTION_BLUR", direction < GATE_DIRECTION_MIN),
        ("PIXELATED", repeat >= GATE_REPEAT_MAX)) if hit)
    if "NO_WRITING" in gate:                               # a page without writing has no edges: the rest says nothing more
        gate = ("NO_WRITING",)
    signals = {"short_side_px": short_side, "sharpness_norm": round(sharp_norm, 1), "direction_balance": round(direction, 3),
               "repeat_share": round(repeat, 3)}
    method = "opencv-heuristic-v1"
    traced = char_estimate.from_photo(data, rotation_deg=rotation_deg, crop_box=crop_box) if est else None
    if traced:                                             # `issues` and `gate` above keep the limits they were measured with
        (low, high, est), method = traced, char_estimate.METHOD
    return ImageAnalysis(width=int(img.shape[1]), height=int(img.shape[0]), sharpness=round(sharpness, 1),
                         brightness=round(brightness, 1), contrast=round(contrast, 1), warning=bool(issues),
                         chars_min=low, chars_max=high, chars_estimate=est, issues=issues, gate_issues=gate,
                         gate_signals=signals, chars_method=method)


def _sharpness_at_pen_scale(gray: np.ndarray, contrast: float) -> float:
    """Laplacian variance with the photo brought to a size where the pen line is GATE_PEN_PX wide, divided by the contrast
    squared. Measured at the photo's own size, a large photo with soft edges looked blurred although it restores well
    (a page enlarged 3 times: F1 97, every one refused); a dark or faded photo has small gradients without being blurred."""
    # The pen width is read from the dark core of the strokes: blur spreads the grey edge but shrinks the core, so a
    # blurred photo is not shrunk until it looks sharp again (measured on the whole ink, chat-app photos all passed).
    k = max(15, (min(gray.shape) // 30) | 1)
    paper = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(np.float32)
    dark = np.clip(1 - cv2.medianBlur(gray, 3).astype(np.float32) / np.maximum(paper, 1), 0, 1)
    core = ((dark / (float(np.percentile(dark, 99.5)) or 1.0)) > 0.6).astype(np.uint8)
    contours, _ = cv2.findContours(core, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    perimeter = sum(cv2.arcLength(c, True) for c in contours) or 1.0
    pen = max(2.0 * float(core.sum()) / perimeter, 1.0)
    f = min(1.0, max(0.15, GATE_PEN_PX / pen))
    small = cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else gray
    return float(cv2.Laplacian(small, cv2.CV_64F).var()) / max(contrast / 100.0, 0.05) ** 2


def _repeat_share(gray: np.ndarray) -> float:
    """Share of neighbouring columns (or rows, the larger) that repeat each other among those with writing in them: a
    small photo enlarged without smoothing repeats every pixel several times; a real photo almost never does."""
    g = gray.astype(np.int16)

    def along(a: np.ndarray) -> float:
        busy = a.std(axis=0) > 12
        same = np.abs(np.diff(a, axis=1)).max(axis=0) == 0       # exact: a smooth enlargement is near, never equal
        both = busy[1:] & busy[:-1]
        return float(same[both].mean()) if both.sum() > 20 else 0.0

    return max(along(g), along(g.T))


def _direction_balance(gray: np.ndarray) -> float:
    """Weakest over strongest gradient energy of four directions (0, 90, 45, 135 degrees). Shaking the camera smears the
    picture along one direction, so that direction loses its edges; a still photo keeps them all."""
    g = gray.astype(np.float32)
    k45 = np.array([[0, 0, 1], [0, -1, 0], [0, 0, 0]], np.float32)
    k135 = np.array([[1, 0, 0], [0, -1, 0], [0, 0, 0]], np.float32)
    energy = [float((cv2.Sobel(g, cv2.CV_32F, 1, 0) ** 2).mean()), float((cv2.Sobel(g, cv2.CV_32F, 0, 1) ** 2).mean()),
              float((cv2.filter2D(g, cv2.CV_32F, k45) ** 2).mean()) * 16,
              float((cv2.filter2D(g, cv2.CV_32F, k135) ** 2).mean()) * 16]
    return min(energy) / max(max(energy), 1e-6)


def sniff_mime(data: bytes) -> str | None:
    """Detect the real file type from magic bytes; never trust the client-declared mime."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:5] == b"%PDF-":
        return "application/pdf"
    return None
