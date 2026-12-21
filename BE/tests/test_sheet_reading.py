"""Reading the printed ruling of a sheet picture (services/stroke_ai/sheet_reading.py).

2026-12-21, paper 5270: the picture is a photograph, its printed lines slope by about 10 px across the width, and stamps
lie past the right end of most lines. The left margin was read as 35 mm on a sheet ruled from 18 mm, so the text stood
to the right of the lines and the customer's margins and alignment barely moved it."""
import cv2
import numpy as np

from app.services.stroke_ai import sheet_reading

W, H = 1200, 1600                     # a 130 x 170 mm sheet at about 9.2 px / mm
SHEET = "130x170"
LEFT, RIGHT = 165, 1040               # where the printed lines start and end, in px
FIRST, PITCH, LINES = 320, 59, 15


def _sheet(slope_px: float = 0.0, bow_px: float = 0.0, stamps: bool = False) -> np.ndarray:
    rng = np.random.default_rng(7)
    img = np.clip(rng.normal(205, 6, (H, W)), 0, 255).astype(np.uint8)          # mottled paper
    xs = np.arange(LEFT, RIGHT + 1)
    t = (xs - LEFT) / (RIGHT - LEFT)
    for i in range(LINES):
        ys = FIRST + i * PITCH + slope_px * t + bow_px * 4 * t * (1 - t)        # sloping and bowing, as in a photo
        for x, y in zip(xs, np.rint(ys).astype(int)):
            img[y - 1:y + 2, x] = 70
    if stamps:                                                                   # decoration past the end of most lines
        for i in range(0, LINES - 2):
            y = FIRST + i * PITCH
            cv2.rectangle(img, (RIGHT + 40, y - 20), (W - 10, y + 20), 60, 3)
            cv2.line(img, (RIGHT + 40, y), (W - 10, y), 60, 3)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)


def _mm(px: float) -> float:
    return px * 130.0 / W


def test_flat_ruling_margins():
    r = sheet_reading.ruling_of(_sheet(), SHEET)
    assert r is not None
    assert abs(r["left_mm"] - _mm(LEFT)) < 1.0
    assert abs(r["right_mm"] - _mm(W - 1 - RIGHT)) < 1.0


def test_sloping_bowing_lines_keep_their_margins():
    r = sheet_reading.ruling_of(_sheet(slope_px=10, bow_px=6), SHEET)
    assert r is not None
    assert abs(r["left_mm"] - _mm(LEFT)) < 1.5, r          # was read 15 mm and more too far right
    assert abs(r["right_mm"] - _mm(W - 1 - RIGHT)) < 1.5, r


def test_decoration_past_the_lines_is_not_ruling():
    r = sheet_reading.ruling_of(_sheet(slope_px=10, stamps=True), SHEET)
    assert r is not None
    assert abs(r["right_mm"] - _mm(W - 1 - RIGHT)) < 1.5, r
    assert abs(r["left_mm"] - _mm(LEFT)) < 1.5, r


def _bend(img: np.ndarray) -> float:
    """How far the most bent printed line strays from its row in the middle of the sheet (px)."""
    dark, level, first, pitch, lines = sheet_reading._grid(img)
    mid = slice(int(W * 0.3), int(W * 0.7))
    worst = 0.0
    for i in range(lines):
        path = sheet_reading._line_path(dark, int(round(first + i * pitch)), pitch, level)
        if path is not None:
            worst = max(worst, float(np.abs(path - np.median(path[mid])).max()))
    return worst


def test_flatten_straightens_a_photographed_sheet():
    """Owner 2026-12-21: the stored sheet picture has straight, level lines, so the reading and the sketch agree with it."""
    bent = _sheet(slope_px=10, bow_px=6, stamps=True)
    assert _bend(bent) > 6
    flat, moved = sheet_reading.flatten(bent)
    assert moved > 6 and flat.shape == bent.shape
    assert _bend(flat) <= 1.5
    r = sheet_reading.ruling_of(flat, SHEET)
    assert abs(r["left_mm"] - _mm(LEFT)) < 1.5 and abs(r["right_mm"] - _mm(W - 1 - RIGHT)) < 1.5
    assert (flat[0] == bent[0]).all() and (flat[-1] == bent[-1]).all()      # the sheet's top and bottom edges stay put


def test_flatten_leaves_straight_and_unruled_pictures_alone():
    straight = _sheet()
    same, moved = sheet_reading.flatten(straight)
    assert moved == 0 and same is straight
    plain = np.full((H, W, 3), 205, np.uint8)
    assert sheet_reading.flatten(plain) == (plain, 0.0)


def test_flatten_keeps_an_alpha_channel():
    bent = cv2.cvtColor(_sheet(slope_px=10), cv2.COLOR_BGR2BGRA)
    flat, moved = sheet_reading.flatten(bent)
    assert moved > 5 and flat.shape == bent.shape
