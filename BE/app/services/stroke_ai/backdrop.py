"""Staff sketch editor: the customer's photo as a background on the page, so the Staff can trace over the customer's ink.

The OT-1 v2 engine straightens the sheet (homography), deskews it and scales it onto the page; none of that is stored with a
sketch. The background is therefore made by running the same recovery on the photo (same rotation / crop / paper size, so
the same geometry as the generated sketch) and sampling the photo at every page pixel through `recovery_v2.to_photo_px`
(page millimetres -> photo pixels, the inverse the benchmark uses). The result is a JPEG of the whole page at
`PX_PER_MM`: placed on the page at (0, 0)-(width_mm, height_mm), each pixel lies under the stroke drawn from it.

Only for the v2 engine (`ot1_recovery_engine` = "v2", the default): v1 places the photo differently and records no
geometry to invert. Never shown to the customer and never written by the robot.
"""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from app.core.errors import AppError
from app.services import image_guard
from app.services.handwriting_image import _apply_orientation
from app.services.stroke_ai import recovery_v2
from app.services.stroke_ai.trajectory import sheet_mm, is_sheet

PX_PER_MM = 4.0           # A4 -> 840 x 1188 px: enough to trace a pen line, small enough to send at once
JPEG_QUALITY = 82
VERSION = 1               # part of the cache path: bump when the picture would change for the same photo


def page_backdrop(data: bytes, *, paper_size: str, rotation_deg: int = 0, crop_box: dict[str, Any] | None = None,
                  px_per_mm: float = PX_PER_MM) -> bytes:
    """JPEG of the page `paper_size` with the photo where the v2 engine puts it (white outside the photo). Raises the
    engine's own AppError when the photo cannot be read (INVALID_IMAGE, NO_STROKES_FOUND ...)."""
    if not is_sheet(paper_size):
        raise AppError(422, "INVALID_PAPER_SIZE", "Khổ giấy không hợp lệ.")
    _, _, geometry = recovery_v2.recover_page(data, paper_size=paper_size, rotation_deg=rotation_deg, crop_box=crop_box)
    img = image_guard.decode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh. Vui lòng tải lại file jpg/png.")
    img = _apply_orientation(img, rotation_deg, crop_box)        # the frame `to_photo_px` maps into
    pw, ph = sheet_mm(paper_size)
    w, h = int(round(pw * px_per_mm)), int(round(ph * px_per_mm))
    gx, gy = np.meshgrid((np.arange(w, dtype=np.float64) + 0.5) / px_per_mm,       # pixel centres, in millimetres
                         (np.arange(h, dtype=np.float64) + 0.5) / px_per_mm)
    src = recovery_v2.to_photo_px(np.c_[gx.ravel(), gy.ravel()], geometry)
    map_x = src[:, 0].reshape(h, w).astype(np.float32)
    map_y = src[:, 1].reshape(h, w).astype(np.float32)
    out = cv2.remap(img, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
    ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise AppError(500, "BACKDROP_FAILED", "Không tạo được ảnh nền.")
    return buf.tobytes()
