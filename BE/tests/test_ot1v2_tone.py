"""OT-1 recovery v2, coloured paper (2026-12-09, `tone.py`): a purple-ink letter on mottled KRAFT paper lying on a blue cutting
mat (the owner's photo, docs/benchmarks/OT1_KRAFT_2026-12-09.md). Images are drawn here (no files, no database)."""
import cv2
import numpy as np
import pytest

from app.services.stroke_ai import paper as P
from app.services.stroke_ai import recovery_v2 as R2
from app.services.stroke_ai import tone as T

KRAFT = (150, 178, 205)        # BGR, Lab about (180, 133, 145)
PURPLE = (120, 40, 95)
BROWN = (60, 85, 115)


def _kraft_photo(pen=PURPLE, seed: int = 5) -> tuple[np.ndarray, np.ndarray]:
    """A mottled kraft sheet with brown ruling and rows of pen scribbles on a dark table, its top-left corner over a blue
    cutting mat with a dark grid. Returns the photo and the writing's mask in it."""
    rng = np.random.default_rng(seed)
    h, w = 1500, 1150
    photo = np.zeros((h, w, 3), np.uint8)
    photo[:] = (35, 45, 75)
    yy, xx = np.mgrid[0:h, 0:w]
    mat = (xx < 560) & (yy < 620)
    photo[mat] = (205, 190, 40)
    photo[mat & ((xx % 60 < 3) | (yy % 60 < 3))] = (90, 70, 20)
    x0, y0, x1, y1 = 120, 180, 1060, 1430
    sh, sw = y1 - y0, x1 - x0
    sheet = np.zeros((sh, sw, 3), np.float32)
    sheet[:] = KRAFT
    mott = cv2.GaussianBlur(rng.normal(0, 1, (sh, sw)).astype(np.float32), (0, 0), 9)
    mott = mott / mott.std() * 16 + cv2.GaussianBlur(rng.normal(0, 1, (sh, sw)).astype(np.float32), (0, 0), 1.5) * 6
    sheet = np.clip(sheet * (1 + mott[..., None] / 255.0 * 1.6), 0, 255).astype(np.uint8)
    for y in range(140, sh - 40, 52):
        cv2.line(sheet, (90, y), (sw - 60, y), (85, 105, 130), 2, cv2.LINE_AA)
    writing = np.zeros((sh, sw), np.uint8)
    for row, y in enumerate(range(140 + 52 * 3, 140 + 52 * 9, 52)):
        x = 150
        while x < sw - 200:
            pts = np.array([[x + i * 7, y - 6 - int(14 * abs(np.sin(i * 0.9 + row)))] for i in range(10)], np.int32)
            cv2.polylines(writing, [pts], False, 255, 3, cv2.LINE_AA)
            x += int(rng.uniform(90, 130))
    a = (writing.astype(np.float32) / 255)[..., None]
    photo[y0:y1, x0:x1] = (sheet * (1 - a) + np.float32(pen) * a).astype(np.uint8)
    gt = np.zeros((h, w), np.uint8)
    gt[y0:y1, x0:x1] = (writing > 100) * 255
    return photo, gt


def _jpg(img: np.ndarray) -> bytes:
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


def _precision_recall(photo: np.ndarray, gt: np.ndarray) -> tuple[float, float, dict]:
    page, _, geo = R2.recover_page(_jpg(photo), paper_size="A4")
    path = np.zeros(gt.shape, np.uint8)
    for s in page.strokes:
        q = R2.to_photo_px(np.array(s.points), geo)
        cv2.polylines(path, [np.round(q).astype(np.int32).reshape(-1, 1, 2)], False, 255, 1)
    near_gt = cv2.dilate(gt, np.ones((9, 9), np.uint8)) > 0
    precision = float(near_gt[path > 0].mean()) if path.any() else 0.0
    recall = float((cv2.dilate(path, np.ones((9, 9), np.uint8))[gt > 0] > 0).mean())
    return precision, recall, geo


def test_a_cutting_mat_grid_beside_the_sheet_is_not_its_ruling(monkeypatch):
    """The mat's grid is dense outside the sheet, but it is not on paper-coloured background: the sheet is kept (it was
    dropped and the mat traced)."""
    photo, _ = _kraft_photo()
    assert P.find_paper(photo) is not None
    monkeypatch.setattr(P, "OUT_PAPER_DE", 1e9)                 # every background counts, as before 2026-12-09
    monkeypatch.setattr(P, "OUT_PAPER_MIN", 0.0)
    assert P.find_paper(photo) is None


def test_on_kraft_the_mottling_and_ruling_go_and_the_writing_stays(monkeypatch):
    photo, gt = _kraft_photo()
    precision, recall, geo = _precision_recall(photo, gt)
    assert geo["tone"] is not None and geo["noise_removed"]["counts"]["TONE"] > 0
    # recall 0.98 with the old tracer (TRACER "v1"); skeleton_trace (2026-12-09) prunes some short ends of these random
    # scribbles to 0.94, with or without the colour step (measured after merging origin/BE)
    assert precision > 0.95 and recall > 0.92
    monkeypatch.setattr(T, "TONE", False)                       # the lightness alone traces the mottling and ruling
    precision_off, recall_off, geo_off = _precision_recall(photo, gt)
    assert geo_off["tone"] is None and precision_off < 0.6 and recall_off > 0.95


def test_white_paper_and_a_pen_in_the_paper_hue_leave_colour_out():
    """White paper: colour says nothing. Brown ink on kraft: the pen has the paper's hue. Both: recovery as before."""
    white = np.full((600, 800, 3), (235, 238, 240), np.uint8)
    cv2.putText(white, "abc", (100, 300), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 4, (140, 40, 30), 3, cv2.LINE_AA)
    mask = np.full((600, 800), 255, np.uint8)
    ink = ((cv2.cvtColor(white, cv2.COLOR_BGR2GRAY) < 150) * 255).astype(np.uint8)
    assert T.find(white, mask, ink) is None
    photo, gt = _kraft_photo(pen=BROWN)
    sheet = photo[180:1430, 120:1060]
    ink = ((cv2.cvtColor(sheet, cv2.COLOR_BGR2GRAY) < 120) * 255).astype(np.uint8)
    assert T.find(sheet, np.full(sheet.shape[:2], 255, np.uint8), ink) is None


def _tone(shift: np.ndarray) -> T.Tone:
    return T.Tone(shift.astype(np.float32), ((shift >= 5) * 255).astype(np.uint8), 5.0, 2.5, (134.0, 145.0), (0.4, -0.9),
                  shift.astype(np.float32))


def test_strokes_not_in_the_pen_colour_are_dropped_and_their_ruling_ends_cut():
    shift = np.zeros((100, 200), np.float32)
    shift[40:44, 20:120] = 9.0                                  # pen colour along y = 42, x 20..119
    tone = _tone(shift)
    letter_with_stub = np.array([[20.0, 42.0], [119.0, 42.0], [180.0, 42.0]])   # runs on along the ruling to x = 180
    ruling_only = np.array([[20.0, 80.0], [180.0, 80.0]])
    kept, comps, dropped, trimmed = T.check_strokes([letter_with_stub, ruling_only], [1, 2], tone)
    assert dropped == 1 and trimmed == 1 and comps == [1]
    assert kept[0][-1][0] == pytest.approx(120.0, abs=1.5)


def test_ruling_pixels_in_the_pen_colour_are_given_back():
    shift = np.zeros((50, 50), np.float32)
    shift[20:24, 10:20] = 9.0
    removed = np.zeros((50, 50), np.uint8)
    removed[20:24, :] = 255                                      # the whole ruled line was taken
    back = T.restore(removed, _tone(shift))
    assert (back[20:24, 10:20] > 0).all() and not back[20:24, 25:].any()


def test_a_dark_band_of_the_paper_hue_is_no_tear():
    band = np.zeros((40, 300), bool)
    band[10:30, :] = True
    ink = np.zeros((40, 300), np.uint8)
    assert T.paper_hued(band, ink, np.full((40, 300), 2.0, np.float32))       # mottling: same hue as the paper
    assert not T.paper_hued(band, ink, np.full((40, 300), 30.0, np.float32))  # the table through a tear: another colour
