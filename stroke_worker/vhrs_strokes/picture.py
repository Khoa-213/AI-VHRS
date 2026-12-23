"""One word's strokes -> the 224 x 224 picture InkSight reads, and the way back to millimetres.

The word is drawn from the sketch's strokes, never cut from the customer's photo. As in InkSight's own code the word's box is
scaled to fit, centred, and the rest of the square is black.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

from vhrs_strokes.thresholds import IMAGE_SIZE, LINE_PX, MARGIN

INK, PAPER, OUTSIDE = 25, 255, 0
_FINE = 4                            # drawn this many times larger, then reduced: smooth edges


@dataclass(frozen=True)
class Placement:
    """pixel = (mm - origin) * scale + offset"""
    scale: float
    origin: tuple[float, float]
    offset: tuple[int, int]

    def to_px(self, points) -> np.ndarray:
        return (np.asarray(points, float) - self.origin) * self.scale + self.offset

    def to_mm(self, points) -> np.ndarray:
        return (np.asarray(points, float) - self.offset) / self.scale + self.origin


def box_of(strokes: Sequence[Sequence[Sequence[float]]]) -> tuple[float, float, float, float]:
    p = np.concatenate([np.asarray(s, float)[:, :2] for s in strokes])
    return float(p[:, 0].min()), float(p[:, 1].min()), float(p[:, 0].max()), float(p[:, 1].max())


def long_side(strokes: Sequence[Sequence[Sequence[float]]]) -> float:
    x0, y0, x1, y1 = box_of(strokes)
    return max(x1 - x0, y1 - y0)


def scale_of(strokes: Sequence[Sequence[Sequence[float]]]) -> float:
    """The size of the writing in mm, what every distance is measured by: the long side of a short word, but for a line 1.5 times
    its height. (A lone long stroke has no letter height: half its own length.) The backend has the same rule in
    services/ink_version.py."""
    x0, y0, x1, y1 = box_of(strokes)
    w, h = x1 - x0, y1 - y0
    return min(max(w, h), max(1.5 * min(w, h), 0.5 * max(long_side([s]) for s in strokes)))


def draw_word(strokes: Sequence[Sequence[Sequence[float]]]) -> tuple[np.ndarray, Placement]:
    """(grey picture 224 x 224 uint8, placement). The strokes must not all be one point."""
    x0, y0, x1, y1 = box_of(strokes)
    side = max(x1 - x0, y1 - y0)
    if side <= 0:
        raise ValueError("the word has no size")
    pad = MARGIN * side
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    scale = IMAGE_SIZE / max(w, h)
    pw, ph = min(IMAGE_SIZE, round(w * scale)), min(IMAGE_SIZE, round(h * scale))
    place = Placement(scale, (x0 - pad, y0 - pad), ((IMAGE_SIZE - pw) // 2, (IMAGE_SIZE - ph) // 2))
    fine = np.full((ph * _FINE, pw * _FINE), PAPER, np.uint8)
    thick = max(1, round(LINE_PX * _FINE))
    for s in strokes:
        p = np.round((place.to_px(np.asarray(s, float)[:, :2]) - place.offset) * _FINE).astype(np.int32)
        cv2.polylines(fine, [p], False, INK, thick, cv2.LINE_AA)
    img = np.full((IMAGE_SIZE, IMAGE_SIZE), OUTSIDE, np.uint8)
    ox, oy = place.offset
    img[oy:oy + ph, ox:ox + pw] = cv2.resize(fine, (pw, ph), interpolation=cv2.INTER_AREA)
    return img, place


def jpeg(img: np.ndarray) -> bytes:
    """Three equal channels, as InkSight's own code sends."""
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:                       # pragma: no cover
        raise ValueError("the picture could not be encoded")
    return buf.tobytes()
