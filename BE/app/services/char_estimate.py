"""How many letters a photo of handwriting holds (FR-33, BR-08): from the strokes the OT-1 recovery traces.

    letters = pen path length / (PATH_PER_LETTER x height of the small letters)

Both are measured on the recovery's strokes, so the table around the sheet, printed ruling and folds are already gone, and
the ratio does not change with the photo's resolution. The count it replaces (ink blobs of the raw photo,
`handwriting_image._estimate_chars`) read 76-122 letters on one 39-letter photo depending only on its size
(docs/benchmarks/OT1_CHAR_COUNT_2026-12-08.md). Still an ESTIMATE: joined writing reads high, print reads low.
"""
import cv2
import numpy as np

from app.core.errors import AppError
from app.services.stroke_ai import recovery_v2
from app.services.stroke_ai.trajectory import Page, sheet_mm

METHOD = "stroke-length-v2"
METHOD_RESTORED = "restored-strokes-v2"     # the same count, on the strokes of the restoration the customer sees
PATH_PER_LETTER = 3.1     # pen path of one letter, marks included, in heights of a small letter (benchmark median 3.09)
RANGE = 0.25              # chars_min / chars_max = estimate -/+ this share (benchmark: 9 pages in 10 within 31 %)
PX_PER_MM = 6.0           # raster used to find the lines
CORE_SHARE = 0.4          # a row belongs to the small-letter band when it holds this share of a busy row's ink


def spread(est: int) -> tuple[int, int]:
    """(chars_min, chars_max) of an estimate."""
    return int(round(est * (1 - RANGE))), int(round(est * (1 + RANGE)))


def from_restored(page: Page, mm_per_px: float, size_px: tuple[float, float], margin_mm: float = 10.0) -> int:
    """Letters on a page of the restoration itself (2026-12-22), whatever sheet it was laid on: the strokes are brought back
    to the size they have on the A5 the count was calibrated on, so a larger paper does not change the price."""
    w, h = sheet_mm("A5")
    on_a5 = min((w - 2 * margin_mm) / size_px[0], (h - 2 * margin_mm) / size_px[1])
    return from_page(page, scale=on_a5 / mm_per_px)


def from_page(page: Page, *, scale: float = 1.0) -> int:
    """Letters on a page of traced strokes; 0 when there are none. `scale` enlarges the strokes before they are measured."""
    strokes = [np.asarray(s.points, np.float64) * PX_PER_MM * scale for s in page.strokes if len(s.points) > 1]
    if not strokes:
        return 0
    length = sum(float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) for p in strokes)
    size = np.ceil(np.max([p.max(axis=0) for p in strokes], axis=0)).astype(int) + 3
    raster = np.zeros((size[1], size[0]), np.uint8)
    cv2.polylines(raster, [p.round().astype(np.int32) for p in strokes], False, 1, 1)
    rows = np.convolve(raster.sum(axis=1).astype(np.float64), np.ones(5) / 5, mode="same")
    dense = rows >= CORE_SHARE * np.percentile(rows[rows > 0], 95)
    # runs of dense rows: the small-letter band of each line; ascenders, descenders and tone marks are too sparse to count
    edges = np.flatnonzero(np.diff(np.concatenate(([0], dense.astype(np.int8), [0]))))
    bands = sorted((end - start, float(rows[start:end].sum())) for start, end in zip(edges[::2], edges[1::2]))
    if not bands:
        return 0
    weight = np.cumsum([ink for _, ink in bands])
    height = bands[int(np.searchsorted(weight, weight[-1] / 2))][0]     # median band, weighted by its ink
    return max(1, int(round(length / (PATH_PER_LETTER * height))))


def from_photo(data: bytes, *, rotation_deg: int = 0, crop_box: dict | None = None) -> tuple[int, int, int] | None:
    """(low, high, estimate), or None when the recovery cannot trace the photo (the caller keeps its own rough count).
    It never queues behind a recovery already running (2026-12-10: an upload waited a minute or more behind a restoration):
    then it is None too, and the rough count stands until the restoration counts its own strokes (`from_restored`, called by
    `SketchWorkService.generate`) and prices the order again."""
    try:
        page, _, _ = recovery_v2.recover_page(data, paper_size="A5", rotation_deg=rotation_deg, crop_box=crop_box,
                                              wait=False, options=recovery_v2.Options(feet=False))
    except (AppError, cv2.error, recovery_v2.RecoveryBusy):
        return None
    est = from_page(page)
    if est == 0:
        return None
    return (*spread(est), est)
