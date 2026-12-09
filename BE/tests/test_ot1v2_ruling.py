"""OT-1 recovery v2, R2 / S4 (docs/OT1_RECOVERY_V2_PLAN.md): printed ruling removed, letters crossing it kept.
Images are drawn here (no files, no database)."""
import cv2
import numpy as np

from app.services.stroke_ai import recovery as v1
from app.services.stroke_ai import recovery_v2 as R2
from app.services.stroke_ai.ruling import remove_ruling

W, H = 1400, 700
LINE_YS = list(range(80, H, 70))


def _page(ruled: bool = True, angle: float = 0.0, line_grey: int = 150) -> np.ndarray:
    img = np.full((H, W), 236, np.uint8)
    if ruled:
        t = np.tan(np.radians(angle))
        for y in LINE_YS:
            cv2.line(img, (0, y), (W, int(round(y + t * W))), line_grey, 2, cv2.LINE_AA)
    return img


def _pole(img: np.ndarray, x: int, y0: int, y1: int) -> None:
    """A letter's downstroke crossing a ruled line."""
    cv2.line(img, (x, y0), (x + 6, y1), 40, 4, cv2.LINE_AA)


def _loops(img: np.ndarray) -> None:
    rng = np.random.default_rng(3)
    for row, y in enumerate(LINE_YS[:-1]):
        x = 120
        while x < W - 160:
            pts = np.array([[x + i * 7, y + 32 + int(14 * np.sin(i * 0.9 + row))] for i in range(10)], np.int32)
            cv2.polylines(img, [pts], False, 40, 4, cv2.LINE_AA)
            x += int(rng.uniform(90, 130))


def _run(gray: np.ndarray):
    ink = v1._binarise(gray)
    return ink, *remove_ruling(ink, v1._flatten(gray))


def _between_letters(mask: np.ndarray, y: int) -> int:
    """Ink on the ruled line at y, in the empty right margin (x > 1300)."""
    return int((mask[y - 3:y + 4, 1300:] > 0).sum())


def test_ruled_lines_go_and_a_letter_crossing_one_stays_whole():
    img = _page()
    _loops(img)
    _pole(img, 700, 120, 190)                                  # crosses the line at y=150
    ink, out, ru = _run(img)
    assert ru.n_lines >= len(LINE_YS) - 1
    assert all(_between_letters(ink, y) > 0 for y in LINE_YS)   # the lines were ink before
    assert all(_between_letters(out, y) == 0 for y in LINE_YS)  # and are gone
    n, lab = cv2.connectedComponents(out[118:193, 690:715])     # the downstroke: still one piece through the line
    assert n == 2


def test_a_page_without_ruling_is_left_alone():
    img = _page(ruled=False)
    _loops(img)
    ink, out, ru = _run(img)
    assert ru.n_lines == 0 and np.array_equal(ink, out)


def test_ruling_tilted_eight_degrees_is_found():
    """A torn piece lying crooked: deskew turns only +-5 degrees, S4 searches +-15. What stays: the ends of lines cut off
    by the image corners, shorter than a ruled-line run (~5 % of the ruling here)."""
    img = _page(angle=8.0)
    ink, out, ru = _run(img)
    assert ru.n_lines >= 5 and abs(abs(ru.angle_deg) - 8.0) <= 1.0
    assert (out > 0).sum() < 0.10 * (ink > 0).sum()


def test_a_wide_dark_band_is_not_a_ruled_line():
    """A fold's shadow or the gap of a tear is long but wide: S4 leaves it (S5 / R3)."""
    img = _page(ruled=False)
    cv2.rectangle(img, (0, 300), (W, 322), 90, cv2.FILLED)
    ink, out, ru = _run(img)
    assert ru.n_lines == 0 and (out[300:323] > 0).sum() == (ink[300:323] > 0).sum()


def test_v2_recovers_no_stroke_along_the_ruling():
    g = _page()
    _loops(g)
    img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    page, _, geo = R2.recover_page(cv2.imencode(".png", img)[1].tobytes(), paper_size="A4")
    assert page.strokes
    long_flat = 0
    for st in page.strokes:
        p = R2.to_photo_px(np.asarray(st.points), geo)
        if np.ptp(p[:, 0]) > 200 and np.ptp(p[:, 1]) < 6:          # a stroke running along a ruled line
            long_flat += 1
    assert long_flat == 0


def test_a_letter_stem_lying_on_a_light_grid_line_stays():
    """The owner's notebook letter (2026-11-22): the stem of an L / a T written exactly on a light vertical grid line was
    removed with the line (it reaches farther than DARKER's zone around the writing). A short piece much darker than the
    line around it, touching the writing, is pen ink and stays whole; the grid line around it still goes."""
    img = _page(line_grey=200)
    _loops(img)
    cv2.line(img, (1290, 0), (1290, H), 200, 2, cv2.LINE_AA)     # a light vertical grid line, right of the writing
    cv2.line(img, (1290, 226), (1290, 280), 40, 4, cv2.LINE_AA)  # the stem of an L on it
    cv2.line(img, (1290, 280), (1325, 280), 40, 4, cv2.LINE_AA)  # its foot, between two ruled lines
    ink, out, ru = _run(img)
    assert ru.n_vertical >= 1
    stem = ink[228:270, 1285:1296] > 0
    assert (out[228:270, 1285:1296] > 0)[stem].mean() > 0.97
    assert (out[H - 40:H - 5, 1285:1296] > 0).sum() == 0        # the grid line itself is removed


def test_a_light_grid_line_right_beside_a_stem_is_not_kept():
    """Same letter: a grid line running 3 px beside a letter's stem was kept by the touch rule and traced as a stroke of
    its own. With a ruling much lighter than the pen, a band pixel stays only if it is as dark as the pen."""
    img = _page(line_grey=170)
    _loops(img)
    cv2.line(img, (1290, 0), (1290, H), 170, 2, cv2.LINE_AA)     # the grid line (dark enough to binarise)
    cv2.line(img, (1285, 226), (1285, 280), 40, 4, cv2.LINE_AA)  # a stem right beside it
    ink, out, ru = _run(img)
    assert (ink[230:276, 1290:1293] > 0).sum() > 0               # the line was ink next to the stem
    assert (out[230:276, 1290:1293] > 0).sum() == 0              # and is gone
    assert (out[230:276, 1283:1288] > 0).mean() > 0.9            # the stem is whole


def test_lines_bent_a_few_degrees_near_the_spine_go_too():
    """Squared notebook, 2026-11-24: the page bends near the spine and the bottom, its lines turn 3-4 degrees from the
    page's angle; with only +-1 degree searched around it, those stretches were traced as strokes (on this clean drawing
    the old search still caught 3.5 degrees in pieces; 4.5 it did not). The bent part holds no writing, as near a real
    spine: a bent stretch is taken only when BENT_PIECE runs long on its own, so one cut short by letters stays (the
    price of keeping every stroke of the owner's torn letter)."""
    img = _page(ruled=False)
    for y in LINE_YS[:5]:                                          # the flat part of the page; grid nearly as dark as the
        cv2.line(img, (0, y), (W, y), 60, 2, cv2.LINE_AA)          # pen, so the lighter-than-the-pen rules cannot help
    t = np.tan(np.radians(4.5))
    for y in LINE_YS[5:]:                                          # the bent part: 4.5 degrees off
        cv2.line(img, (0, y), (W, int(round(y - t * W))), 60, 2, cv2.LINE_AA)
    writing = np.full_like(img, 255)
    _loops(writing)
    img[:LINE_YS[2] + 60] = np.minimum(img, writing)[:LINE_YS[2] + 60]
    ink, out, ru = _run(img)
    bent = [y - t * 1340 for y in LINE_YS[5:]]                     # where the bent lines cross the empty right margin
    before = sum(int((ink[int(y) - 4:int(y) + 5, 1330:1350] > 0).sum()) for y in bent)
    after = sum(int((out[int(y) - 4:int(y) + 5, 1330:1350] > 0).sum()) for y in bent)
    assert before > 50 and after == 0


def test_a_thick_pen_sweep_along_a_grid_line_stays():
    """A signature's long sweep lying along a line of the grid, pen and grid alike in colour (owner's notebook,
    2026-11-24): darkness cannot tell them apart, the pen line is three times thicker than the printed one."""
    img = _page(line_grey=60)
    _loops(img)
    y = LINE_YS[3]
    cv2.line(img, (300, y), (1000, y), 40, 7, cv2.LINE_AA)
    ink, out, ru = _run(img)
    assert (out[y - 1:y + 2, 400:900] > 0).mean() > 0.9           # the sweep stays
    assert _between_letters(out, y) == 0                           # its grid line beyond it still goes


def test_a_cross_left_where_two_grid_lines_meet_goes():
    """Where a found row and a found column cross, a small light '+' was left behind (the lines' search missed that
    stretch of both); it is not thin in either direction, so the thin-piece rule did not take it."""
    img = _page(ruled=False)
    cx, cy = 1340, LINE_YS[2]
    for y in LINE_YS:                                              # rows stop short of the right margin
        cv2.line(img, (0, y), (1280, y), 150, 2, cv2.LINE_AA)
    for x in range(80, W, 140):                                    # columns; the one at x=cx broken around the row at cy
        if x == cx:
            cv2.line(img, (x, 0), (x, cy - 60), 150, 2, cv2.LINE_AA)
            cv2.line(img, (x, cy + 60), (x, H), 150, 2, cv2.LINE_AA)
        else:
            cv2.line(img, (x, 0), (x, H), 150, 2, cv2.LINE_AA)
    _loops(img)
    cv2.line(img, (cx, cy - 14), (cx, cy + 14), 150, 2, cv2.LINE_AA)    # the '+' left on the crossing
    cv2.line(img, (cx - 14, cy), (cx + 14, cy), 150, 2, cv2.LINE_AA)
    ink, out, ru = _run(img)
    assert (ink[cy - 14:cy + 15, cx - 14:cx + 15] > 0).sum() > 40
    assert not (out[cy - 14:cy + 15, cx - 14:cx + 15] > 0).any()


def test_a_dot_written_on_a_light_grid_line_is_kept():
    """The dot under "chị" on a squared letter (2026-12-09): small, washed out by the photo, on a line's continuation.
    It went as a stray bit of ruling; its darkest pixels are pen ink, which the light grid never reaches."""
    import cv2
    import numpy as np

    from app.services.stroke_ai import ruling

    flat = np.full((600, 800), 245, np.uint8)
    for y in range(60, 600, 60):
        cv2.line(flat, (0, y), (799, y), 205, 1)
    for x in range(60, 800, 60):
        cv2.line(flat, (x, 0), (x, 599), 205, 1)
    for y in (150, 330, 510):                                 # writing between the lines
        pts = np.array([[x, y + 14 * np.sin(x / 17)] for x in range(90, 700, 3)], np.int32)
        cv2.polylines(flat, [pts.reshape(-1, 1, 2)], False, 40, 3, cv2.LINE_AA)
    flat[238:243, 260:330] = 245                              # a stretch of the line the photo lost,
    cv2.circle(flat, (290, 240), 2, 70, -1, cv2.LINE_AA)      # and the dot on it: small, lighter than the strokes
    flat = cv2.GaussianBlur(flat, (3, 3), 0)
    ink = ((flat < 150) * 255).astype(np.uint8)
    assert ink[240, 290] == 255
    out, found = ruling.remove_ruling(ink, flat)
    assert out[240, 290] == 255                               # the dot stays
    assert out.sum() > 0.5 * ink.sum()            # (and the writing is still there)
    old = ruling.DOT_DARK
    try:
        ruling.DOT_DARK = 0
        gone, _ = ruling.remove_ruling(ink, flat)
    finally:
        ruling.DOT_DARK = old
    assert gone[240, 290] == 0                                # what it did before
