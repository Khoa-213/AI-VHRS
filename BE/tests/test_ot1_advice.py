"""OT-1 recovery branches chosen by advice (vlm_advisor.py) and the colour test for ink on coloured paper (2026-12-09).
No model is called here: advice is built by hand, and `advise()` is checked to stay silent while nothing is configured."""
import cv2
import numpy as np
import pytest

from app.services.stroke_ai import recovery_v2 as r2
from app.services.stroke_ai import vlm_advisor
from app.services.stroke_ai.vlm_advisor import Advice


def _jpeg(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    assert ok
    return buf.tobytes()


def _red_sheet() -> tuple[np.ndarray, np.ndarray]:
    """A red sheet with crease shadows (darker AND a little more saturated, as measured on the owner's photo) and three
    pen lines in dark blue. Returns (photo, mask of the pen lines)."""
    h, w = 700, 1000
    img = np.empty((h, w, 3), np.float32)
    img[:] = (70, 60, 215)                                   # BGR red paper
    shade = np.ones((h, w), np.float32)
    rng = np.random.default_rng(7)
    creases = np.zeros((h, w), np.uint8)
    for _ in range(40):
        x0, y0, x1, y1 = rng.integers(0, w), rng.integers(0, h), rng.integers(0, w), rng.integers(0, h)
        cv2.line(creases, (int(x0), int(y0)), (int(x1), int(y1)), 255, 3)
    shade[creases > 0] = 0.55
    shade = cv2.GaussianBlur(shade, (5, 5), 0)
    img *= shade[..., None]
    img[..., 2] += (1 - shade) * 40                          # shadows keep more of the red: more saturated
    pen = np.zeros((h, w), np.uint8)
    for y in (200, 350, 500):
        pts = np.array([[x, y + 25 * np.sin(x / 40)] for x in range(150, 850, 5)], np.int32)
        cv2.polylines(pen, [pts.reshape(-1, 1, 2)], False, 255, 5, cv2.LINE_AA)
    a = (pen.astype(np.float32) / 255)[..., None]
    img = img * (1 - a) + np.array([90, 40, 35], np.float32) * a * shade[..., None]
    return np.clip(img, 0, 255).astype(np.uint8), pen


def test_creases_of_coloured_paper_are_not_ink():
    photo, pen = _red_sheet()
    data = _jpeg(photo)
    try:
        r2.COLOUR_INK = "off"
        _, grey_only, _ = r2.recover_page(data, paper_size="A5")
    finally:
        r2.COLOUR_INK = "auto"
    page, stats, geo = r2.recover_page(data, paper_size="A5")
    assert geo["branches"]["ink_by_colour"] is True
    assert grey_only.n_strokes > 60                          # every crease became strokes
    assert stats.n_strokes <= 15                             # three pen lines, cut where a deep crease crosses them
    assert stats.n_strokes < grey_only.n_strokes / 4


def test_black_on_white_keeps_the_grey_image():
    img = np.full((400, 600, 3), 245, np.uint8)
    pts = np.array([[x, 200 + 30 * np.sin(x / 25)] for x in range(100, 500, 4)], np.int32)
    cv2.polylines(img, [pts.reshape(-1, 1, 2)], False, (20, 20, 20), 4, cv2.LINE_AA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    assert r2.paper_chroma(img) < r2.COLOUR_PAPER
    assert r2._colour_grey(img, gray, np.full(gray.shape, 255, np.uint8)) is None     # no colour to go by
    _, _, geo = r2.recover_page(_jpeg(img), paper_size="A5", advice=Advice(paper_style="crumpled_shadow"))
    assert geo["branches"]["ink_by_colour"] is False


def test_advice_chooses_the_branches_and_is_recorded():
    img = np.full((500, 700, 3), 240, np.uint8)
    for y in (150, 250, 350):                                # thin writing: recovery enlarges it
        pts = np.array([[x, y + 12 * np.sin(x / 15)] for x in range(80, 620, 3)], np.int32)
        cv2.polylines(img, [pts.reshape(-1, 1, 2)], False, (60, 40, 30), 2, cv2.LINE_AA)
    data = _jpeg(img)
    _, _, plain = r2.recover_page(data, paper_size="A5")
    assert plain["branches"] == {"ink_by_colour": False, "gap_split": False, "ruling": True, "faint_alpha": None,
                                 "char_px": None, "pens_per_char": None, "thick_pen": False, "enlarged": None, "mark_cuts": 0, "outside_lines": None}
    assert "advice" not in plain
    advice = Advice(paper_style="white", blur_level="compressed_blur", has_ruled_lines=False, transcript="Mẹ gửi con")
    page, stats, geo = r2.recover_page(data, paper_size="A5", advice=advice)
    assert geo["branches"]["gap_split"] is True and geo["branches"]["ruling"] is False
    assert geo["advice"]["expected_marks"] == 4 and geo["advice"]["marks_found"] == geo["marks"]
    assert "transcript" not in geo["advice"]                 # the customer's words are not kept in the record
    assert stats.n_strokes >= 3


def test_small_writing_is_told_from_the_transcript_and_aged_paper_is_measured():
    """First run with a real model (2026-12-09): it called a small photo "sharp" and a tan letter "coloured or aged".
    The split follows the size of a character worked out from the transcript; the colour test follows the paper's
    measured colour, not that answer."""
    img = np.full((500, 700, 3), (200, 225, 235), np.uint8)  # pale tan paper
    for y in (150, 250, 350):
        pts = np.array([[x, y + 12 * np.sin(x / 15)] for x in range(80, 620, 3)], np.int32)
        cv2.polylines(img, [pts.reshape(-1, 1, 2)], False, (120, 60, 30), 2, cv2.LINE_AA)
    data = _jpeg(img)
    long_text = "chị em mình mỗi người mỗi hướng " * 12        # many characters in a small box: small writing
    _, _, small = r2.recover_page(data, paper_size="A5",
                                  advice=Advice(paper_style="colored_or_aged", blur_level="sharp", transcript=long_text))
    assert small["branches"]["char_px"] < r2.SMALL_CHAR_PX and small["branches"]["gap_split"] is True
    assert small["branches"]["ink_by_colour"] is False
    _, _, large = r2.recover_page(data, paper_size="A5",
                                  advice=Advice(paper_style="colored_or_aged", blur_level="sharp", transcript="Mẹ gửi con ba dòng chữ nhỏ này"))
    assert large["branches"]["char_px"] > r2.SMALL_CHAR_PX and large["branches"]["gap_split"] is False
    _, _, few = r2.recover_page(data, paper_size="A5", advice=Advice(transcript="Mẹ"))
    assert few["branches"]["char_px"] is None                # too few characters read to judge


def test_strokes_merged_by_a_small_photo_are_told_apart_by_their_ridges():
    """Two thin strokes with a greyed slit between them, as a small photo shows the humps of an m: one blob for a single
    threshold, two runs of ink with the ridges."""
    gray = np.full((800, 1000), 235, np.uint8)               # a sheet, so that the paper level is measured as on a page
    cv2.line(gray, (30, 50), (210, 50), 40, 3)
    cv2.line(gray, (30, 56), (210, 56), 40, 3)
    gray[52:55, 20:221] = np.minimum(gray[52:55, 20:221], 150)   # the slit, greyed by compression
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    ink = ((gray < 180) * 255).astype(np.uint8)
    assert cv2.connectedComponents(ink)[0] - 1 == 1          # one piece for a threshold

    def runs(mask):                                          # runs of ink down the column through the middle
        col = (mask[:, 360] > 0).astype(np.int8)
        return int((np.diff(np.r_[0, col]) == 1).sum())
    whole = r2._fine_ink(ink, gray, 3.0)
    told = r2._fine_ink(ink, gray, 3.0, None, True, 4.0)
    assert runs(whole) == 1 and runs(told) == 2
    assert not (told & ~whole).any()                         # nothing is added to the ink


def test_expected_marks():
    assert vlm_advisor.expected_marks("") == 0
    assert vlm_advisor.expected_marks("ế") == 2 and vlm_advisor.expected_marks("ự") == 2
    assert vlm_advisor.expected_marks("đ Đ") == 2
    assert vlm_advisor.expected_marks("i j") == 2 and vlm_advisor.expected_marks("ì í") == 2
    assert vlm_advisor.expected_marks("ị") == 2              # the dot stays, one more below
    assert vlm_advisor.expected_marks("Hoàng Bảo Ân") == 3


def test_answer_of_the_model_is_checked():
    good = vlm_advisor.parse('{"paper_style": "crumpled_shadow", "blur_level": "compressed_blur", '
                             '"has_ruled_lines": false, "is_readable": true, "transcript": "Xinh đẹp"}')
    assert good == Advice("crumpled_shadow", "compressed_blur", False, True, "Xinh đẹp", "vlm")
    assert good.coloured_paper and good.blurred
    odd = vlm_advisor.parse({"paper_style": "run rm -rf", "blur_level": 3, "has_ruled_lines": "yes",
                             "transcript": ["x"], "extra": "ignored"})
    assert odd == Advice(source="vlm")                       # nothing asked for was answered properly
    assert not odd.coloured_paper and not odd.blurred
    assert vlm_advisor.parse("not json") is None and vlm_advisor.parse("[1, 2]") is None
    assert len(vlm_advisor.parse({"transcript": "a" * 10000}).transcript) == vlm_advisor.MAX_TRANSCRIPT


def test_no_model_is_called_until_one_is_configured(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "ot1_advisor_url", None, raising=False)

    def boom(*a, **k):
        raise AssertionError("the advisor must not open a connection while it is not configured")
    monkeypatch.setattr(vlm_advisor.urllib.request, "urlopen", boom)
    assert vlm_advisor.enabled() is False
    assert vlm_advisor.advise(np.zeros((10, 10, 3), np.uint8)) is None
    monkeypatch.setattr(get_settings(), "ot1_advisor_url", "file:///etc/passwd", raising=False)
    assert vlm_advisor.advise(np.zeros((10, 10, 3), np.uint8)) is None      # only http(s)


def test_a_model_that_does_not_answer_gives_no_advice(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "ot1_advisor_url", "http://localhost:11434/api/chat", raising=False)

    def down(*a, **k):
        raise OSError("connection refused")
    monkeypatch.setattr(vlm_advisor.urllib.request, "urlopen", down)
    assert vlm_advisor.advise(np.zeros((10, 10, 3), np.uint8)) is None


def _mottled_sheet():
    """A kraft-like sheet: soft mottles all over, one short thin line of writing."""
    rng = np.random.default_rng(7)
    h, w = 700, 500
    tex = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 2.5)
    gray = np.clip(170 + 14 * tex / tex.std(), 0, 255).astype(np.uint8)
    written = np.zeros((h, w), np.uint8)
    pts = np.array([[120 + i, 300 + int(18 * np.sin(i / 14))] for i in range(240)], np.int32)
    cv2.polylines(written, [pts.reshape(-1, 1, 2)], False, 255, 3, cv2.LINE_AA)
    gray = (gray * (1 - 0.72 * written / 255.0)).astype(np.uint8)
    return gray, written


def test_little_writing_on_a_mottled_sheet_is_not_cut_through_the_paper_texture(monkeypatch):
    gray, written = _mottled_sheet()
    mask = np.full(gray.shape, 255, np.uint8)
    none = np.zeros_like(mask)
    near = cv2.dilate(written, np.ones((9, 9), np.uint8)) > 0

    ink, _, _ = r2._sheet_ink(gray, mask, none, grow=False)
    assert ((ink > 0) & near).sum() >= 0.7 * (written > 127).sum()      # the line is there
    assert ((ink > 0) & ~near).sum() <= 0.02 * (ink > 0).sum()          # and next to nothing else

    monkeypatch.setattr(r2, "TEXTURE_K", 0.0)                  # Otsu alone: the mottles come back as ink
    plain, _, _ = r2._sheet_ink(gray, mask, none, grow=False)
    assert ((plain > 0) & ~near).sum() > 20 * max(1, ((ink > 0) & ~near).sum())


def test_ruling_on_another_surface_beside_the_sheet_does_not_cancel_the_sheet():
    from app.services.stroke_ai import paper as paper_mod

    h, w = 900, 700
    img = np.full((h, w, 3), (60, 50, 45), np.uint8)                    # dark table
    img[:260, :330] = (200, 190, 60)                                    # a cyan cutting mat with a printed grid
    for x in range(20, 330, 40):
        cv2.line(img, (x, 0), (x, 259), (120, 60, 20), 2)
    for y in range(20, 260, 40):
        cv2.line(img, (0, y), (329, y), (120, 60, 20), 2)
    mask = np.zeros((h, w), np.uint8)
    cv2.rectangle(mask, (120, 150), (620, 840), 255, cv2.FILLED)
    img[mask > 0] = (120, 160, 190)                                     # a kraft sheet, ruled
    for y in range(220, 820, 45):
        cv2.line(img, (160, y), (580, y), (70, 100, 125), 2)

    assert paper_mod._ruling_runs_out(img, mask) is False
    same = img.copy()                                                   # the same ruled paper going on outside: still caught
    same[:150, 120:620] = (120, 160, 190)
    for y in range(40, 150, 45):
        cv2.line(same, (160, y), (580, y), (70, 100, 125), 2)
    for y in range(220, 820, 45):
        cv2.line(same, (160, y), (580, y), (70, 100, 125), 2)
    assert paper_mod._ruling_runs_out(same, mask) is True


def test_small_writing_is_recovered_on_an_enlarged_copy_made_by_the_model_or_bicubic():
    img = np.full((500, 700, 3), (200, 225, 235), np.uint8)
    for y in (150, 250, 350):
        pts = np.array([[x, y + 12 * np.sin(x / 15)] for x in range(80, 620, 3)], np.int32)
        cv2.polylines(img, [pts.reshape(-1, 1, 2)], False, (120, 60, 30), 2, cv2.LINE_AA)
    data = _jpeg(img)
    small = Advice(blur_level="sharp", transcript="chị em mình mỗi người mỗi hướng " * 12)
    asked = []

    def model(bgr, factor):
        asked.append((bgr.shape[:2], factor))
        return cv2.resize(bgr, None, fx=factor, fy=factor, interpolation=cv2.INTER_LANCZOS4)

    page, _, geo = r2.recover_page(data, paper_size="A5", advice=small, enlarge=model)
    assert asked == [((500, 700), r2.UPSCALE_MAX)] and geo["branches"]["enlarged"] == "model"
    # the strokes still land on the writing of the photo as uploaded
    ys = np.concatenate([r2.to_photo_px(np.asarray(s.points, float), geo)[:, 1] for s in page.strokes])
    assert 130 <= ys.min() and ys.max() <= 370
    assert all(min(abs(y - c) for c in (150, 250, 350)) <= 16 for y in ys)

    for broken in (lambda bgr, factor: None, lambda bgr, factor: bgr):      # no answer, a picture of another size
        _, _, geo = r2.recover_page(data, paper_size="A5", advice=small, enlarge=broken)
        assert geo["branches"]["enlarged"] == "bicubic"

    asked.clear()                                                           # no advice, large writing: the photo as it is
    _, _, geo = r2.recover_page(data, paper_size="A5", enlarge=model)
    assert asked == [] and geo["branches"]["enlarged"] is None


def test_the_super_resolution_client_is_off_without_an_address_and_never_raises(monkeypatch):
    from app.core.config import get_settings
    from app.services.stroke_ai import sr_client

    settings = get_settings()
    monkeypatch.setattr(settings, "ot1_sr_url", None, raising=False)
    assert sr_client.enabled() is False and sr_client.enlarge(np.zeros((8, 8, 3), np.uint8)) is None
    monkeypatch.setattr(settings, "ot1_sr_url", "http://127.0.0.1:9/upscale", raising=False)   # nothing listens there
    monkeypatch.setattr(settings, "ot1_sr_timeout_seconds", 0.5, raising=False)
    assert sr_client.enabled() is True and sr_client.enlarge(np.zeros((8, 8, 3), np.uint8)) is None


def _letter_with_a_mark(neck_dark: float):
    """A letter stroke along y = 60 and a short mark above it, joined by a stretch of ink `neck_dark` as dark as the pen."""
    gray = np.full((100, 160), 230, np.uint8)
    cv2.line(gray, (20, 60), (140, 60), 40, 3, cv2.LINE_AA)                 # the letter
    cv2.line(gray, (80, 49), (100, 43), 40, 3, cv2.LINE_AA)                 # the mark
    cv2.line(gray, (80, 57), (80, 51), int(230 - neck_dark * 190), 3, cv2.LINE_AA)   # what joins them in the photo
    path = np.array([[20, 60], [80, 60], [80, 49], [100, 43]], float)       # traced as one line
    return gray, path


def test_an_accent_touching_its_letter_through_light_ink_is_cut_free_and_an_ascender_is_not():
    gray, path = _letter_with_a_mark(0.35)
    strokes, comps, cuts = r2._free_marks([path], [1], gray, 5.0)
    assert cuts == 1 and len(strokes) == 2 and len(set(comps)) == 2
    mark = min(strokes, key=lambda p: p[:, 1].mean())
    assert mark[:, 1].max() <= 52 and mark[:, 0].min() >= 78                # the mark alone, off the letter

    gray, path = _letter_with_a_mark(1.0)                                   # as dark as the letter: one stroke (an ascender)
    strokes, comps, cuts = r2._free_marks([path], [1], gray, 5.0)
    assert cuts == 0 and len(strokes) == 1


def test_text_lines_are_parsed_as_fractions_and_a_page_sized_box_is_dropped():
    answer = '```json\n[{"bbox_2d": [100, 50, 500, 100], "label": "a"}, {"bbox_2d": [0, 0, 1000, 1000], "label": "all"},' \
             ' {"bbox_2d": [600, 900, 400, 950], "label": "b"}]\n```'
    assert vlm_advisor.parse_lines(answer, 1000, 1000) == ((0.1, 0.05, 0.5, 0.1), (0.4, 0.9, 0.6, 0.95))
    assert vlm_advisor.parse_lines("no boxes here", 1000, 1000) == ()


def test_a_lone_straight_stroke_outside_the_lines_is_dropped_and_writing_stays():
    wave = np.array([[x, 100 + 8 * np.sin(x / 6.0)] for x in range(100, 500, 4)], float)     # writing inside the line
    bar = np.array([[300.0, 300.0], [340.0, 300.0]])                # a t-bar of a line the model missed ...
    letter = np.array([[300 + 10 * np.cos(a), 310 + 10 * np.sin(a)] for a in np.linspace(0, 6, 20)])   # ... beside a letter
    stub = np.array([[700.0, 600.0], [800.0, 603.0]])               # a stub of ruling, alone in the margin
    curl = np.array([[700 + 30 * np.cos(a), 800 + 30 * np.sin(a)] for a in np.linspace(0, 5, 30)])     # a drawing, alone
    strokes, comp = [wave, bar, letter, stub, curl], [0, 1, 2, 3, 4]
    lines = ((0.08, 0.08, 0.52, 0.12),)
    kept, kept_comp, n = r2._drop_outside_lines(strokes, comp, lines, np.eye(3), (1000, 1000), 2.0)
    assert n == 1 and kept_comp == [0, 1, 2, 4]
    # boxes that hold little of the writing are not trusted: nothing is touched
    same, _, n = r2._drop_outside_lines(strokes, comp, ((0.9, 0.9, 0.95, 0.92),), np.eye(3), (1000, 1000), 2.0)
    assert n is None and len(same) == 5


def test_on_a_row_of_the_ruling_only_the_pen_dark_stretch_of_a_straight_stroke_stays():
    dark = np.full((1000, 1000), 20, np.uint8)
    rows = np.zeros((1000, 1000), np.uint8)
    rows[118:123, :] = 255                                          # a ruled row under the line of writing
    dark[119:122, 100:900] = 100                                    # ... the ruling, light
    dark[117:124, 300:340] = 200                                    # ... the foot of a letter on it, pen-dark
    wave = np.array([[x, 100 + 8 * np.sin(x / 6.0)] for x in range(100, 500, 4)], float)
    under = np.array([[150.0, 120.0], [480.0, 120.0]])              # the ruling traced under the letters, inside the line
    stub = np.array([[700.0, 120.0], [860.0, 120.0]])               # ... and level with the line, past its end
    hand = np.array([[150.0, 135.0], [300.0, 136.0]])               # a hand-drawn underline: not on a row
    lines = ((0.08, 0.08, 0.52, 0.125),)
    kept, comp, n = r2._drop_outside_lines([wave, under, stub, hand], [0, 1, 2, 3], lines, np.eye(3), (1000, 1000), 2.0,
                                           rows, dark, 150.0)
    assert n == 2 and comp == [0, 1, 3]                             # the stub is gone, the foot of the letter stays
    foot = kept[1]
    assert 295 <= foot[:, 0].min() <= 305 and 335 <= foot[:, 0].max() <= 345


def test_a_full_stop_and_the_dots_of_an_ellipsis_stay_and_specks_elsewhere_go():
    """2026-12-10 (owner's blue sheet): "gần..." lost its three dots and the signature its full stop: each stands farther
    than three pen widths from a letter, which was the only way a small piece could stay."""
    ink = np.zeros((2000, 1500), np.uint8)
    cv2.line(ink, (300, 400), (300, 470), 255, 5)                    # a letter stem, pen 5 px
    cv2.line(ink, (300, 470), (340, 470), 255, 5)
    for x in (385, 420, 455):                                        # "...": 45 px after the letter, then 35 px apart
        cv2.circle(ink, (x, 466), 3, 255, -1)
    cv2.circle(ink, (320, 300), 3, 255, -1)                          # the same dot far above the line: noise
    cv2.line(ink, (900, 900), (940, 900), 255, 3)                    # a stub of ruling (a dash, not a letter) ...
    cv2.circle(ink, (975, 900), 3, 255, -1)                          # ... with a speck beside it
    out = r2._remove_specks(ink)
    assert all(out[466, x] for x in (385, 420, 455))
    assert not out[300, 320] and not out[900, 975]
    assert out[430, 300] and out[900, 920]


def test_unsteady_paper_colour_is_not_believed_where_it_is_much_lighter_than_the_pen():
    """2026-12-10: blue ink on a blue sheet. The paper's own colour wanders in a shaded patch as much as faint ink shifts
    it; believed, the patch came out as specks under the writing and as blots on the letters."""
    rng = np.random.default_rng(3)
    h, w = 600, 800
    bgr = np.empty((h, w, 3), np.uint8)
    bgr[:] = (235, 190, 90)                                          # a blue sheet
    patch = (slice(350, 550), slice(100, 700))
    wander = rng.normal(0, 9, (200, 600, 3))                         # its colour wanders there, and it is a little shaded
    bgr[patch] = np.clip(bgr[patch].astype(float) * 0.8 + wander, 0, 255).astype(np.uint8)
    cv2.line(bgr, (150, 150), (650, 150), (120, 40, 30), 5)          # the pen: darker and of another colour
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    mask = np.full((h, w), 255, np.uint8)
    out = r2._colour_grey(bgr, gray, mask)
    assert out is not None
    paper = float(np.median(out[20:100, 100:700]))
    assert paper - float(out[150, 400]) > 60                         # the stroke is still dark
    gate, r2.COLOUR_NOISE_GAIN = r2.COLOUR_NOISE_GAIN, 0.0
    try:
        before = r2._colour_grey(bgr, gray, mask)
    finally:
        r2.COLOUR_NOISE_GAIN = gate
    dark = lambda g: int((float(np.median(g[patch])) - g[patch].astype(float) > 25).sum())
    assert dark(before) > 40 and dark(out) < 0.6 * dark(before)      # about half as much of the patch is taken for ink
