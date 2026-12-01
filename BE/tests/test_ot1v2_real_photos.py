"""OT-1 recovery v2, 2026-12-01: what the owner's 22 real handwriting photos broke (docs/benchmarks/OT1_REAL_HANDWRITING_2026-12-01.md):
dashed ruling, squared paper as dark as the pen, the gap of a tear, a title in a second pen colour, a sheet with dim corners
on a dark cloth. Images are drawn here (no files, no database)."""
import cv2
import numpy as np

from app.services.stroke_ai import folds
from app.services.stroke_ai import paper as paper_mod
from app.services.stroke_ai import recovery as v1
from app.services.stroke_ai import recovery_v2 as R2
from app.services.stroke_ai.ruling import _pen_px
from tests.test_ot1v2_r3 import H, W, _loops


def _dashes(img: np.ndarray, ys, grey: int = 110, dash: int = 30, gap: int = 18) -> None:
    for y in ys:
        for x in range(10, W - 10, dash + gap):
            cv2.line(img, (x, y), (min(x + dash, W - 1), y), grey, 2, cv2.LINE_AA)


def test_dashed_ruling_goes_and_the_writing_stays():
    clean = np.full((H, W), 236, np.uint8)
    _loops(clean, rows=range(110, H - 60, 90))
    ruled = clean.copy()
    _dashes(ruled, range(150, H - 20, 90))                                # between the rows of writing
    letters, ink = v1._binarise(clean), v1._binarise(ruled)
    out, removed, _ = folds.remove_folds(ink, _pen_px(ink), 255 - v1._flatten(ruled))
    dash = (ink > 0) & (cv2.dilate(letters, np.ones((5, 5), np.uint8)) == 0)
    assert (out[dash] > 0).mean() < 0.1                                   # the dashes are gone
    assert (out[letters > 0] > 0).mean() > 0.97                           # the writing is not


def test_a_row_of_short_strokes_alone_is_not_a_dashed_line():
    """Fewer than DASH_RUNS dashes of one length on a line (a hyphen, an accent, a short row): nothing is taken."""
    g = np.full((H, W), 236, np.uint8)
    _loops(g)
    for x in (200, 420, 640):                                             # three dashes only
        cv2.line(g, (x, 640), (x + 30, 640), 110, 2, cv2.LINE_AA)
    ink = v1._binarise(g)
    assert not folds.dash_pieces(ink, _pen_px(ink)).any()


def test_a_family_of_lines_as_dark_as_the_pen_is_ruling_but_an_underline_is_not():
    """Squared paper photographed at an angle: grid lines S4 did not take are as dark as the pen. Four or more parallel bare
    lines are ruling; one dark line under the writing stays an underline (2026-11-22 rule kept)."""
    g = np.full((H, W), 236, np.uint8)
    _loops(g, rows=range(110, 200, 90))                                   # one row: a line crossing many rows of writing
    grid = g.copy()                                                       # has ink beside it too often to be called bare
    for x in range(100, W - 60, 140):                                     # dark lines leaning 8 degrees
        cv2.line(grid, (x, 0), (x + 98, H - 1), 40, 2, cv2.LINE_AA)
    ink = v1._binarise(grid)
    out, _, n = folds.remove_folds(ink, _pen_px(ink), 255 - v1._flatten(grid))
    lines = (ink > 0) & (cv2.dilate(v1._binarise(g), np.ones((5, 5), np.uint8)) == 0)
    assert n >= 4 and (out[lines] > 0).mean() < 0.1
    under = np.full((H, W), 236, np.uint8)
    _loops(under, rows=range(110, 400, 90))
    cv2.line(under, (300, 560), (1100, 500), 40, 4, cv2.LINE_AA)
    ink = v1._binarise(under)
    out, _, _ = folds.remove_folds(ink, _pen_px(ink), 255 - v1._flatten(under))
    assert (out[480:580, 280:1120] > 0)[ink[480:580, 280:1120] > 0].mean() > 0.9


def test_rows_of_writing_are_not_bare_lines():
    """Rows of small writing on squared paper line up and are evenly spaced like ruling (owner's photos 0 and 19): a line
    along a row has ink beside it, so the family rule does not take it."""
    g = np.full((H, W), 236, np.uint8)
    _loops(g)
    ink = v1._binarise(g)
    assert not folds._bare(ink, 120, 110, W - 160, 110, 6)                # along the first row of writing
    blank = np.zeros_like(ink)
    cv2.line(blank, (0, 50), (W - 1, 50), 255, 2)
    assert folds._bare(blank, 0, 50, W - 1, 50, 6)


def test_the_gap_of_a_tear_is_not_traced():
    g = np.full((H, W), 236, np.uint8)
    _loops(g)
    pts = np.array([[700 + int(30 * np.sin(y / 40)), y] for y in range(0, H, 10)], np.int32)
    cv2.polylines(g, [pts], False, 90, 14)                                # the table seen between two torn pieces
    ink = v1._binarise(g)
    flat = v1._flatten(g)
    gone = R2._gaps(ink, flat, _pen_px(ink))
    band = np.zeros_like(ink)
    cv2.polylines(band, [pts], False, 255, 18)
    assert ((ink & ~gone)[band > 0] > 0).mean() < 0.1                     # the gap's outline is gone
    letters = v1._binarise(np.where(band > 0, 236, g).astype(np.uint8))
    assert (gone[letters > 0] > 0).mean() < 0.02                          # the writing is not


def test_a_title_in_a_second_pen_colour_is_writing_not_print():
    """A red title over black writing (owner's photo 14): many letter-shaped, clearly coloured pieces as dark as a pen."""
    g = np.full((H, W), 255, np.uint8)
    _loops(g, rows=range(110, H - 20, 55))                                # ten rows of writing
    bgr = np.full((H, W, 3), 255, np.uint8)
    bgr[g < 200] = (40, 30, 30)                                           # black pen
    title = np.full((H, W), 255, np.uint8)
    _loops(title, rows=range(45, 70, 90))                                 # one row: under 15 % of the ink
    bgr[title < 200] = (40, 40, 200)                                      # the title in red
    ink = ((bgr.min(axis=2) < 200) * 255).astype(np.uint8)
    assert not R2._off_colour(ink, bgr).any()


def test_a_sheet_with_dim_corners_on_a_dark_cloth_is_found_whole():
    """Photo 6: GrabCut kept only the bright middle of the sheet. The bright region of the photo is the whole sheet."""
    h, w = 600, 800
    img = np.full((h, w, 3), 40, np.uint8)                                # dark cloth
    yy, xx = np.mgrid[0:h, 0:w]
    light = 235 - 90 * (((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2) / 2
    sheet = (xx > 80) & (xx < w - 80) & (yy > 50) & (yy < h - 50)
    img[sheet] = np.clip(light[sheet], 0, 255).astype(np.uint8)[:, None]
    mask = paper_mod.bright_mask(img)
    assert mask is not None
    assert (mask[sheet] > 0).mean() > 0.95 and (mask[~sheet] > 0).mean() < 0.02


def test_recoveries_run_one_at_a_time(monkeypatch):
    """Render's 512 MB instance restarted (2026-12-01): two recoveries of phone photos at once went over. A second call
    waits for the first."""
    import threading
    import time
    running, overlap = [0], [False]

    def slow(*_a, **_k):
        running[0] += 1
        overlap[0] |= running[0] > 1
        time.sleep(0.05)
        running[0] -= 1
        return None, None, None

    monkeypatch.setattr(R2, "_recover_page", slow)
    threads = [threading.Thread(target=R2.recover_page, args=(b"",), kwargs={"paper_size": "A4"}) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not overlap[0]


def test_paper_checks_run_on_a_reduced_copy_of_a_large_photo():
    """The sheet checks binarise the photo: on a 12 MP photo they ran at full size (~200 MB). Photos up to DETECT_SIDE are
    checked exactly as before."""
    big = np.zeros((4032, 3024, 3), np.uint8)
    small_img, small_mask = paper_mod._detect_copy(big, np.zeros((4032, 3024), np.uint8))
    assert max(small_img.shape[:2]) == paper_mod.DETECT_SIDE and small_mask.shape == small_img.shape[:2]
    same = np.zeros((1500, 1000, 3), np.uint8)
    assert paper_mod._detect_copy(same, np.zeros((1500, 1000), np.uint8))[0] is same
