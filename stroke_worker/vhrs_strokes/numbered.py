"""A page with the strokes of every word numbered in the order they are written: green dot = pen down, arrow = pen up."""
from __future__ import annotations

from typing import Any, Sequence

import cv2
import numpy as np

COLOURS = [(200, 80, 20), (30, 30, 200), (20, 130, 20), (170, 30, 150), (0, 120, 220), (120, 90, 0)]    # BGR


def draw(page: dict[str, Any], words: Sequence[str] | None = None, px_per_mm: float = 14.0, pad_mm: float = 4.0) -> np.ndarray:
    """`words`: only these words, cut to them; None = every stroke of the page."""
    strokes = [s for s in page["strokes"] if words is None or s.get("word") in words]
    if not strokes:
        return np.full((60, 200, 3), 255, np.uint8)
    p = np.concatenate([np.asarray(s["points"], float)[:, :2] for s in strokes])
    lo = p.min(0) - pad_mm
    w, h = np.ceil((p.max(0) + pad_mm - lo) * px_per_mm).astype(int)
    img = np.full((h, w, 3), 255, np.uint8)
    labels, count = [], {}
    for s in strokes:
        q = np.round((np.asarray(s["points"], float)[:, :2] - lo) * px_per_mm).astype(np.int32)
        n = count[s.get("word")] = count.get(s.get("word"), 0) + 1
        colour = COLOURS[(n - 1) % len(COLOURS)]
        cv2.polylines(img, [q], False, colour, 2, cv2.LINE_AA)
        back = q[max(0, len(q) - 4)]
        if len(q) > 1 and (back != q[-1]).any():
            d = (q[-1] - back) / np.hypot(*(q[-1] - back))
            tip = np.round(q[-1] + d * 7).astype(int)
            cv2.arrowedLine(img, tuple(int(v) for v in q[-1]), tuple(int(v) for v in tip), colour, 2, cv2.LINE_AA, 0, 0.9)
        labels.append((str(n), tuple(int(v) for v in q[0]), colour))
    for text, (x, y), colour in labels:
        cv2.circle(img, (x, y), 4, (60, 170, 60), -1, cv2.LINE_AA)
        at = (x + 5, y - 5)
        cv2.putText(img, text, at, cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 4, cv2.LINE_AA)
        cv2.putText(img, text, at, cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA)
    return img
