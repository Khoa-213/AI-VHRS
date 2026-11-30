"""Customer-facing sketch image: what the finished page would look like, as a JPEG (or PNG).

A picture of the planned strokes ON THE ORDER'S OWN PAPER (owner 2026-11-30): the sheet is the paper's flat picture when the
catalogue has one (a printed letter sheet with its lines and flowers), else its colour, else the near-white of its surface.
The ink is laid on it the way ink behaves: a transparent ink darkens the paper under it (blue on orange paper is not the
blue of white paper), an opaque ink covers it. The line follows the pen: its width, how dark it writes, and for a brush or a
fountain pen how the line swells and tapers.

It is NOT a photo of a real result. What is measured and what is an illustration:
  * measured, when the workshop measured this paper + pen + ink on a test sheet (material profile): the line width, the
    darkness and the bleed. They replace the values below;
  * illustration: the look per pen category (`PEN_STYLES`). No test sheet stands behind these numbers; they are chosen so
    that a ballpoint, a gel pen, a fineliner, a fountain pen and a brush pen can be told apart, and they say so here.
The image itself carries no caption; the page that shows it says which of the two it is (preview tier, material_profiles).
The technical PNG preview (with stroke start dots) stays for staff (trajectory.render_preview).
"""
import math
import re
from dataclasses import dataclass

import cv2
import numpy as np

from app.core.errors import AppError
from app.services.stroke_ai.trajectory import Page

PX_PER_MM = 5.0          # A4 -> 1050 x 1485 px
SUPERSAMPLE = 2
JPEG_QUALITY = 90
PAPER_BGR = {"PLAIN": (247, 250, 252), "ART": (244, 248, 250), "GLOSSY": (252, 252, 252), "COATED": (250, 251, 252),
             "CARD": (236, 243, 247), "OTHER": (248, 250, 252)}
DEFAULT_INK = "#1A1A2E"
MIN_WIDTH_MM, MAX_WIDTH_MM = 0.2, 3.0


@dataclass(frozen=True)
class PenStyle:
    """How a pen category is drawn. ILLUSTRATION values (see the module text), not measurements."""
    darkness: float = 1.0        # how much of the ink's colour one pass lays down (1 = full)
    taper: float = 0.0           # brush: the line starts and ends at this share of its width less (0 = no taper)
    taper_len: float = 0.0       # ... over this many line widths
    nib_deg: float | None = None  # fountain pen: the angle of a broad nib; the line is thinner along it
    nib_thin: float = 1.0        # ... down to this share of the width


PEN_STYLES = {
    "BALLPOINT": PenStyle(darkness=0.82),                        # oil ink: a slightly grey line
    "GEL": PenStyle(darkness=1.0),                               # the densest of the five
    "FINELINER": PenStyle(darkness=0.94),
    "FOUNTAIN": PenStyle(darkness=0.9, nib_deg=40.0, nib_thin=0.72),
    "BRUSH": PenStyle(darkness=0.92, taper=0.65, taper_len=2.5),
    "MARKER": PenStyle(darkness=0.85),
}
PLAIN_PEN = PenStyle()                                           # no pen known: the even line of before


@dataclass(frozen=True)
class PaperLook:
    """The sheet under the ink. `face`: its flat picture (BGR, any size, the whole sheet upright); `tone`: its colour (BGR)."""
    surface: str | None = None
    tone: tuple[int, int, int] | None = None
    face: np.ndarray | None = None


def _bgr(hex_code: str | None, default: str = DEFAULT_INK) -> tuple[int, int, int]:
    h = hex_code if hex_code and re.fullmatch(r"#[0-9a-fA-F]{6}", hex_code) else default
    return int(h[5:7], 16), int(h[3:5], 16), int(h[1:3], 16)


def tone_bgr(hex_code: str | None) -> tuple[int, int, int] | None:
    return _bgr(hex_code) if hex_code and re.fullmatch(r"#[0-9a-fA-F]{6}", hex_code) else None


def _sheet(look: PaperLook | None, paper_surface: str | None, w: int, h: int) -> np.ndarray:
    """The empty sheet at w x h pixels."""
    if look is not None and look.face is not None and look.face.size:
        face = look.face[:, :, :3] if look.face.ndim == 3 else cv2.cvtColor(look.face, cv2.COLOR_GRAY2BGR)
        fh, fw = face.shape[:2]
        # The picture shows the whole sheet. A small difference in proportion (a scan a little off, a photo straightened
        # by hand) is taken out by cropping the longer side evenly; it is never stretched, which would move the ruling.
        if fw * h > fh * w:
            keep = max(1, round(fh * w / h))
            face = face[:, (fw - keep) // 2:(fw - keep) // 2 + keep]
        elif fw * h < fh * w:
            keep = max(1, round(fw * h / w))
            face = face[(fh - keep) // 2:(fh - keep) // 2 + keep]
        shrink = face.shape[1] > w
        return cv2.resize(face, (w, h), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_CUBIC)
    img = np.empty((h, w, 3), np.uint8)
    surface = (look.surface if look is not None and look.surface else paper_surface) or "PLAIN"
    img[:] = (look.tone if look is not None and look.tone is not None else PAPER_BGR.get(surface, PAPER_BGR["PLAIN"]))
    return img


def _finer(pts: np.ndarray, step: float) -> np.ndarray:
    """The same polyline with a point at least every `step` pixels: a long straight piece of a letter is one segment, and
    a line that swells and tapers needs places in between to change its width."""
    out = [pts[0].astype(np.float32)]
    for a, b in zip(pts[:-1].astype(np.float32), pts[1:].astype(np.float32)):
        n = max(1, int(math.ceil(float(np.hypot(*(b - a))) / step)))
        out.extend(a + (b - a) * (i / n) for i in range(1, n + 1))
    return np.array(out, np.float32)


def _width_along(pts: np.ndarray, thick: float, style: PenStyle) -> np.ndarray | None:
    """Per segment of `pts`, the line width in pixels for a pen whose line is not even; None = even."""
    if len(pts) < 2 or (not style.taper and style.nib_deg is None):
        return None
    seg = np.diff(pts.astype(np.float32), axis=0)
    length = np.hypot(seg[:, 0], seg[:, 1])
    width = np.full(len(seg), float(thick), np.float32)
    if style.nib_deg is not None:                              # thin along the nib, full across it
        along = np.abs(np.cos(np.arctan2(seg[:, 1], seg[:, 0]) - math.radians(style.nib_deg)))
        width *= style.nib_thin + (1.0 - style.nib_thin) * (1.0 - along)
    if style.taper:
        run = np.concatenate([[0.0], np.cumsum(length)])
        mid = (run[:-1] + run[1:]) / 2
        ramp = max(style.taper_len * thick, 1.0)
        near_end = np.minimum(mid, run[-1] - mid)
        width *= (1.0 - style.taper) + style.taper * np.clip(near_end / ramp, 0.0, 1.0)
    return np.maximum(width, 1.0)


def _ink_mask(page: Page, w: int, h: int, s: float, thick: int, style: PenStyle) -> np.ndarray:
    """Where the pen lays ink, 0..255 (anti-aliased)."""
    mask = np.zeros((h, w), np.uint8)
    for st in page.strokes:
        pts = np.round(np.array(st.points, np.float32) * s).astype(np.int32)
        if len(pts) == 1:
            cv2.circle(mask, tuple(int(v) for v in pts[0]), max(1, thick // 2), 255, -1, cv2.LINE_AA)
            continue
        if not style.taper and style.nib_deg is None:
            cv2.polylines(mask, [pts], False, 255, thick, cv2.LINE_AA)
            continue
        fine = _finer(pts, max(2.0, thick / 3))
        widths = _width_along(fine, thick, style)
        for a, b, wd in zip(fine[:-1], fine[1:], widths):
            cv2.line(mask, (int(round(a[0])), int(round(a[1]))), (int(round(b[0])), int(round(b[1]))), 255,
                     max(1, int(round(wd))), cv2.LINE_AA)
    return mask


def render(page: Page, *, ink_hex: str | None = None, stroke_width_mm: float | None = None,
           paper_surface: str | None = None, look: PaperLook | None = None, pen_category: str | None = None,
           darkness: float | None = None, bleed_mm: float | None = None, opaque_ink: bool = False) -> np.ndarray:
    """The page as a BGR image at PX_PER_MM. `darkness` (0..1) and `bleed_mm`: measured values of the material profile;
    without them the pen category's illustration value and no bleed."""
    s = PX_PER_MM * SUPERSAMPLE
    w, h = int(round(page.width_mm * s)), int(round(page.height_mm * s))
    out_w, out_h = int(round(page.width_mm * PX_PER_MM)), int(round(page.height_mm * PX_PER_MM))
    style = PEN_STYLES.get((pen_category or "").upper(), PLAIN_PEN)
    width_mm = min(max(stroke_width_mm or 0.5, MIN_WIDTH_MM), MAX_WIDTH_MM)
    thick = max(1, int(round(width_mm * s)))
    mask = _ink_mask(page, w, h, s, thick, style)
    if bleed_mm and bleed_mm > 0:                              # measured: the ink spreads this far into the paper
        k = max(1, int(round(bleed_mm * s))) * 2 + 1
        mask = cv2.GaussianBlur(mask, (k, k), 0)
    mask = cv2.resize(mask, (out_w, out_h), interpolation=cv2.INTER_AREA)
    strength = float(np.clip(darkness if darkness is not None else style.darkness, 0.05, 1.0))
    alpha = (mask.astype(np.float32) / 255.0 * strength)[:, :, None]
    sheet = _sheet(look, paper_surface, out_w, out_h).astype(np.float32)
    ink = np.array(_bgr(ink_hex), np.float32)
    # a transparent ink filters the light the paper reflects (multiply); an opaque one hides the paper
    inked = np.broadcast_to(ink, sheet.shape) if opaque_ink else sheet * (ink / 255.0)
    return np.clip(sheet * (1.0 - alpha) + inked * alpha, 0, 255).astype(np.uint8)


def render_jpeg(page: Page, *, ink_hex: str | None = None, stroke_width_mm: float | None = None,
                paper_surface: str | None = None, look: PaperLook | None = None, pen_category: str | None = None,
                darkness: float | None = None, bleed_mm: float | None = None, opaque_ink: bool = False) -> bytes:
    img = render(page, ink_hex=ink_hex, stroke_width_mm=stroke_width_mm, paper_surface=paper_surface, look=look,
                 pen_category=pen_category, darkness=darkness, bleed_mm=bleed_mm, opaque_ink=opaque_ink)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:  # pragma: no cover
        raise AppError(500, "IMAGE_RENDER_FAILED", "Không tạo được ảnh phác thảo.")
    return buf.tobytes()


def render_png(page: Page, **kw) -> bytes:
    ok, buf = cv2.imencode(".png", render(page, **kw))
    if not ok:  # pragma: no cover
        raise AppError(500, "IMAGE_RENDER_FAILED", "Không tạo được ảnh phác thảo.")
    return buf.tobytes()
