"""OT-1 recovery v2, stage S4 (docs/OT1_RECOVERY_V2_PLAN.md): remove the printed ruling of a notebook / letter sheet from the
binary ink and keep the places where handwriting crosses it.

Works after S1 (sheet straightened) and deskew, on the binary ink and the flattened grey image it came from:
  * a ruled line = a straight run that stays dark (`LINE_DARK`) along at least `H_RUN` of the width (grey opening of the
    flattened image, so a faint line that binarises only as dashes is still found whole) AND is thin across: within half
    the allowed thickness (`MAX_THICK_PENS` pens) on both sides the darkness falls below half. The test is per pixel: on
    the owner's crumpled letter the ruling, the vertical grid and the writing join into one connected piece. A fold's
    shadow or the gap of a tear is long but wide, so it is not a line (S5, R3);
  * the angle is searched in +-`SEARCH_DEG` (deskew turns only +-5 degrees, a torn piece can lie more crooked); vertical
    margin / grid lines the same way, `V_RUN` of the height;
  * removed: the line (core + 1 px across) and the halo ink that runs along it (ruling in the pen's colour binarises
    with a halo, which would otherwise sit right above and below the cleared line);
  * kept: where a letter crosses a line (ink right above AND right below: a short closing across the line), and line
    pixels within `TOUCH_PX` of letter ink (the foot of a letter standing on the line).
  * kept too (R3, `DARKER`): band ink clearly darker than the line's own darkness there (its lightest pixel along the run):
    pen ink lying on a light ruled line. A stand-in for S3 (ink colour model) that needs no colour.
    Only within `DARKER_NEAR_PENS` of writing off the line (a shaded stretch of the ruling is uneven too).
  * a ruling much lighter than the pen (`LIGHT_LINE`): band pixels are judged by darkness alone, see `remove_ruling`.
Not separated yet: an underline or a long dash written with the pen, as dark as the ruling, is removed like a ruled line.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

H_RUN = 0.125            # a horizontal ruled line is at least this share of the image width long
V_RUN = 0.15             # a vertical margin / grid line: at least this share of the height (a piece of a torn sheet)
MIN_RUN_PX = 40
SEARCH_DEG = 30          # the ruling's angle is searched in +-this many degrees
FINE = (-1.0, -0.5, 0.0, 0.5, 1.0)                   # around the angle found
BENT = (-5.0, -4.0, -3.0, -2.0, 2.0, 3.0, 4.0, 5.0)  # also searched: a notebook page bends near the spine and the
                         # bottom, its lines turn a few degrees off the page's angle. Lines found there only ADD to
                         # those found within FINE, never thicken them (see _lines)
BENT_RUN = 2.0           # ... over this many times the usual run: joined-up writing on a densely ruled letter makes
                         # short straight dark runs at some angle among many, a page's bent line runs on
BENT_PIECE = 3.0         # a stretch found only at a wider angle is kept when it is this many runs long on its own: at
                         # 1-2 runs the owner's torn letter (1.jpg) still lost strokes inside words, at 3 it keeps them all
GAP_PX = 5               # specks of paper texture breaking a line: gaps this short are closed before measuring the run
LINE_DARK = 12           # darkness (0-255, flattened image) a run must keep along its whole length to be a printed line
MAX_THICK_PENS = 1.6     # the core of a ruled line is at most this many pen widths thick (min 4 px)
TOUCH_PX = 2             # band pixels this close to letter ink (across the line) stay: letters standing on the line
DARKER_NEAR_PENS = 3.0   # DARKER ink kept only this close (pen widths) to writing off the line (shaded ruling, R3)
DARKER = 30              # band ink this much darker (0-255) than the line itself there is pen ink, kept
LIGHT_LINE = 50          # ruling this much lighter (0-255) than the pen: band pixels are judged by darkness alone
LIGHT_MIN_PX = 50        # ... measured on at least this many ruling pixels away from writing
LIGHT_FAINT = 0.05       # under this share of the lines binarised as ink: the lines are faint, measured on all their pixels
LIGHT_BETWEEN = 0.85      # ... and a band pixel with no ink right beside it across the line stays only at this share
LIGHT_ALONE = 0.85       # ... or, touching no ink off the lines, by this share (as dark as the pen)
STRAY_DARK = 0.75        # a thin piece along a found line, lighter than this share of the pen's darkness, is ruling
DOT_DARK = 0.75          # ... but a round piece (at most DOT_ROUND times longer than wide, at most 2 pens, DOT_MIN_PX
DOT_ROUND = 1.6          # pixels or more) whose darkest pixel reaches this share of the pen's darkness is a written dot
DOT_MIN_PX = 4
DOT_LINE = 0.65          # ... on a page whose ruling, at its dark end, is under this share of the pen's darkness
STRAY_CURVE = True        # the curved ends of found lines, by lightness and thinness (see remove_ruling)
STRAY_CURVE_DEG = 20.0    # ... within this many degrees of the lines' direction
STRAY_CURVE_SAG = 0.12    # ... sagging by at most this share of its length
STRAY_RUN = 0.5          # a straight run of ink this share of a line's least length, that light, is ruling too
LINE_ON = 0.9            # "along a line": this share of the piece on the continuation of found lines
CROSS_PENS = 8.0         # ... or a small piece (at most this many pens across) where a found row and column cross: the '+'
                         # left where two grid lines meet, thick in both directions so not 'thin'
LIGHT_SPLIT = 0.5        # ... and stay when darker than the ruling by this share of the gap to the pen
MIN_LINES = 4            # fewer lines than this in one direction are ruling only if one of them is long:
LONE_LINE = 0.5          # ... at least this share of the width (height for vertical lines)
RUN_PENS = 4.0           # halo ink of a line is cleared when it runs along the line at least this many pen widths
THICK_GAIN = 1.75        # band ink this many times thicker than the ruling itself (90th percentile) is a pen stroke
THICK_MIN_PX = 3.0       # ... and at least this thick (distance to the ink's edge, px)


@dataclass
class Ruling:
    removed: np.ndarray      # uint8 0/255: ink removed as ruling
    kept: np.ndarray         # uint8 0/255: ink on a line kept because a letter crosses there
    n_lines: int
    n_vertical: int
    angle_deg: float


def _pen_px(ink: np.ndarray) -> float:
    """Pen width = 2 x ink area / outline length (a stroke of width w and length L: area wL, outline ~2L). Within 3-10 % of
    v1's area / skeleton length on the benchmark, without a second thinning (2.5 s on an A5 scan at 300 dpi); a median of
    the distance transform jumped between 1.9 and 3.8 px on the same page."""
    contours, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    outline = sum(cv2.arcLength(c, True) for c in contours)
    return max(1.0, 2.0 * float((ink > 0).sum()) / max(outline, 1.0))


def _rot(img: np.ndarray, angle: float, inverse: bool = False) -> np.ndarray:
    if not angle:
        return img
    h, w = img.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    if inverse:
        m = cv2.invertAffineTransform(m)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR)


def _run_response(dark: np.ndarray, length: int, horizontal: bool) -> np.ndarray:
    """Grey opening along the line direction: how dark the lightest pixel of a straight run of `length` through each pixel
    is. A ruled line stays dark along its whole length; handwriting does not."""
    close_k = np.ones((1, GAP_PX), np.uint8) if horizontal else np.ones((GAP_PX, 1), np.uint8)
    open_k = np.ones((1, length), np.uint8) if horizontal else np.ones((length, 1), np.uint8)
    return cv2.morphologyEx(cv2.morphologyEx(dark, cv2.MORPH_CLOSE, close_k), cv2.MORPH_OPEN, open_k)


def _response(dark: np.ndarray, length: int, horizontal: bool, angle: float) -> np.ndarray:
    return _rot(_run_response(_rot(dark, angle), length, horizontal), angle, inverse=True)


def _ruling_angle(dark: np.ndarray, length: int) -> float:
    """Angle (deg) at which the most darkness lies in long straight runs (half-size copy, 1 degree steps)."""
    small = cv2.resize(dark, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    best, best_a = -1.0, 0.0
    for a in range(-SEARCH_DEG, SEARCH_DEG + 1):
        r = _response(small, max(10, length // 2), True, float(a))
        score = float(r[r >= LINE_DARK].sum())
        if score > best:
            best, best_a = score, float(a)
    return best_a


def _lines(dark: np.ndarray, length: int, horizontal: bool, angles: tuple[float, ...],
           pen: float, bent: tuple[float, ...] = ()) -> tuple[np.ndarray, np.ndarray, int, np.ndarray]:
    """Printed lines at any of `angles`: pixels of a long dark run (`_run_response` >= LINE_DARK) that are THIN across the
    run: within `half` pixels on BOTH sides the response falls below half its own value. A fold's shadow, the gap of a tear
    or the table along the sheet's edge are long too, but wide. Tested pixel by pixel (not per connected piece: on a real
    crumpled letter the ruling, the vertical grid and the writing join into one piece). Also returns the line's own
    darkness at each pixel (the run response: the lightest pixel along the run, so a letter on the line does not raise it)."""
    half = int(np.ceil(max(4.0, MAX_THICK_PENS * pen) / 2)) + 1
    up = np.zeros((2 * half + 1, 1), np.uint8) if horizontal else np.zeros((1, 2 * half + 1), np.uint8)
    down = up.copy()
    if horizontal:
        up[:half + 1, 0], down[half:, 0] = 1, 1
    else:
        up[0, :half + 1], down[0, half:] = 1, 1
    out = np.zeros_like(dark)
    level = np.zeros_like(dark)
    wide = np.zeros_like(dark)
    best_near = np.zeros_like(dark)                          # strongest run through each pixel at the page's angle(s) ...
    best_bent = np.zeros_like(dark)                          # ... and at the wider ones
    for a in tuple(angles) + tuple(bent):
        r = _run_response(_rot(dark, a), length if a in angles else int(BENT_RUN * length), horizontal).astype(np.int16)
        thin = (r >= LINE_DARK) & (2 * cv2.erode(r.astype(np.uint8), up).astype(np.int16) < r)             & (2 * cv2.erode(r.astype(np.uint8), down).astype(np.int16) < r)
        found = _rot((thin * 255).astype(np.uint8), a, inverse=True)
        back = _rot(r.astype(np.uint8), a, inverse=True)
        if a in angles:
            level = np.maximum(level, back)
            best_near = np.maximum(best_near, back)
            out |= found
        else:
            best_bent = np.maximum(best_bent, back)
            wide |= found
    out = ((out > 127) * 255).astype(np.uint8)
    # a line must still be long after the thin test (a short thin stretch at the edge of a wide band is not a line)
    n, lab, st, _ = cv2.connectedComponentsWithStats(out, connectivity=8)
    size = st[:, cv2.CC_STAT_WIDTH] if horizontal else st[:, cv2.CC_STAT_HEIGHT]
    keep = size >= length // 2
    keep[0] = False
    # ruling comes as a set of lines, or as one long margin line. One or two shorter straight runs on a page are written or
    # drawn with the pen (the stem and the bar of a large calligraphic T, owner's photo 2026-11-22)
    if 0 < keep.sum() < MIN_LINES and size[keep].max() < LONE_LINE * (dark.shape[1] if horizontal else dark.shape[0]):
        keep[:] = False
    out = (keep[lab] * 255).astype(np.uint8)
    added = np.zeros_like(out)
    if bent and keep.any():
        # a straight line still answers a little at the wider angles; taken there, every line thickens past the crossing
        # test and the letters crossing it lose their middles (the torn letter lost whole words when +-5 degrees were simply
        # searched). A bent stretch answers BEST at a wider angle: only there is it added, as pieces long on their own
        # (joined to a short straight stretch inside writing, it made that stretch "long" too; see BENT_PIECE)
        added = ((wide > 127) & (best_bent > best_near) & (out == 0)).astype(np.uint8) * 255
        n, lab, st, _ = cv2.connectedComponentsWithStats(added, connectivity=8)
        size = st[:, cv2.CC_STAT_WIDTH] if horizontal else st[:, cv2.CC_STAT_HEIGHT]
        long_ = size >= int(BENT_PIECE * length)
        long_[0] = False
        added = (long_[lab] * 255).astype(np.uint8)
        out |= added
    across = np.ones((3, 1), np.uint8) if horizontal else np.ones((1, 3), np.uint8)
    return cv2.dilate(out, across), level, int(keep.sum()), cv2.dilate(added, across)


def _halo(lines: np.ndarray, horizontal: bool, pen: float) -> np.ndarray:
    """The faint edge around a found line, where its anti-aliasing binarises as ink."""
    k = int(np.ceil(max(4.0, MAX_THICK_PENS * pen) / 2)) + 1
    return cv2.dilate(lines, np.ones((2 * k + 1, 1), np.uint8) if horizontal else np.ones((1, 2 * k + 1), np.uint8))


def _along(ink: np.ndarray, length: int, horizontal: bool, angle: float) -> np.ndarray:
    """Ink in straight runs at least `length` long along the line direction (binary opening at `angle`)."""
    h, w = ink.shape
    k = np.ones((1, length), np.uint8) if horizontal else np.ones((length, 1), np.uint8)
    if not angle:
        return cv2.morphologyEx(ink, cv2.MORPH_OPEN, k)
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    run = cv2.morphologyEx(cv2.warpAffine(ink, m, (w, h), flags=cv2.INTER_NEAREST), cv2.MORPH_OPEN, k)
    return cv2.warpAffine(run, cv2.invertAffineTransform(m), (w, h), flags=cv2.INTER_NEAREST) & ink


def remove_ruling(ink: np.ndarray, flat: np.ndarray) -> tuple[np.ndarray, Ruling]:
    """`ink` binary (0/255), `flat` the flattened grey image it came from (same geometry)."""
    h, w = ink.shape
    pen = _pen_px(ink)
    dark = 255 - flat
    hl = max(MIN_RUN_PX, int(H_RUN * w))
    vl = max(MIN_RUN_PX, int(V_RUN * h))
    base = _ruling_angle(dark, hl)
    angles = tuple(base + d for d in FINE)
    bent = tuple(base + d for d in BENT)
    hor, hlevel, nh, hbent = _lines(dark, hl, True, angles, pen, bent)
    ver, vlevel, nv, vbent = _lines(dark, vl, False, angles, pen, bent)
    core = hor | ver
    hpiece, vpiece = _halo(hor, True, pen), _halo(ver, False, pen)
    # the halo of a line binarises as ink where the line is dark (ruling in the pen's colour): that ink runs ALONG the line,
    # the foot of a letter standing on the line does not. Left in place, it would sit right above and below the cleared
    # core and the crossing test below would bridge the whole line back.
    run = max(8, int(round(RUN_PENS * pen)))
    hor = hor | (hpiece & _along(ink, run, True, base))
    ver = ver | (vpiece & _along(ink, run, False, base))
    if not (hor.any() or ver.any()):
        return ink, Ruling(np.zeros_like(ink), np.zeros_like(ink), 0, 0, base)
    hb, vb = hor & ink, ver & ink
    rest = ink & ~(hb | vb)
    extra = np.zeros_like(ink)                               # ink off the lines found, removed as ruling all the same
    # crossings: ink right above and right below a horizontal band (left / right of a vertical one)
    span = int(np.ceil(max(4.0, MAX_THICK_PENS * pen))) + 4
    bridge = cv2.morphologyEx(rest, cv2.MORPH_CLOSE, np.ones((span, 3), np.uint8)) & hb
    bridge |= cv2.morphologyEx(rest, cv2.MORPH_CLOSE, np.ones((3, span), np.uint8)) & vb
    if TOUCH_PX:
        # the foot of a letter standing on the line: band pixels right next to letter ink (one side is enough)
        bridge |= cv2.dilate(rest, np.ones((2 * TOUCH_PX + 1, 1), np.uint8)) & hb
        bridge |= cv2.dilate(rest, np.ones((1, 2 * TOUCH_PX + 1), np.uint8)) & vb
    if DARKER:
        # S3, by darkness: pen ink lying ON a line is darker than the line itself there (the line's own darkness is its
        # lightest pixel along the run); on the owner's letter the dense ruling hid the horizontal parts of most letters
        over = dark.astype(np.int16) - np.maximum(hlevel, vlevel).astype(np.int16)
        darker = (hb | vb) & (over > DARKER).astype(np.uint8) * 255
        if DARKER_NEAR_PENS:
            # only next to writing off the line: a faded / shaded stretch of the ruling itself is uneven too
            r = int(np.ceil(DARKER_NEAR_PENS * pen))
            near = darker & cv2.dilate(rest, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
            darker = near
        bridge |= darker
    if LIGHT_LINE and rest.any():
        # a ruling much lighter than the pen (light blue grid, dark pen; the owner's notebook letter, 2026-11-22): the
        # darkness alone tells pen from line, and the geometric rules do harm. A grid line running right beside a
        # letter's stem was kept by the touch rule (the line traced as a stroke); a stem lying ON a line went with it.
        # Decided for the whole page: the ruling's ink away from writing (median: the darkest band pixels there are pen
        # strokes lying on a line and coloured margin lines) against the pen (median of the ink off the lines).
        # Clearly apart -> a band pixel stays only if it is on the pen's side of the gap. Ruling about as dark as the pen: the rules
        # above decide, as before.
        r = int(np.ceil(DARKER_NEAR_PENS * pen))
        far = ~cv2.dilate(rest, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        away, lines = (hb | vb) & far, core & far
        if (away > 0).sum() < LIGHT_FAINT * (lines > 0).sum():
            away = lines                         # lines too faint to binarise (what did is pen on a line): all their pixels
        if (away > 0).sum() >= LIGHT_MIN_PX:
            line_dark = float(np.median(dark[away > 0]))
            pen_dark = float(np.median(dark[rest > 0]))
            if pen_dark - line_dark > LIGHT_LINE:
                cut = line_dark + LIGHT_SPLIT * (pen_dark - line_dark)
                # ... and darker than its own line (the notebook's main lines are darker than its fine grid)
                own = dark.astype(np.int16) - np.maximum(hlevel, vlevel).astype(np.int16)
                bridge = (hb | vb) & (((dark > cut) & (own > DARKER)).astype(np.uint8) * 255)
                if LIGHT_BETWEEN:
                    # the stretch of a line BETWEEN two letters of a word written on it (thick pen, 2026-12-09): the
                    # blur of the letters on both sides darkens it past the cut, and it was traced as a stroke joining
                    # their feet. A band pixel with no letter ink right above or below it (left / right for a vertical
                    # line) stays only when it is about as dark as the pen itself: the bottom of a bowl lying on the
                    # line is, the darkened line is not
                    t = 2 * max(TOUCH_PX, 1) + 1
                    beside = (cv2.dilate(rest, np.ones((t, 1), np.uint8)) & hb) | (cv2.dilate(rest, np.ones((1, t), np.uint8)) & vb)
                    full = (dark > line_dark + LIGHT_BETWEEN * (pen_dark - line_dark)).astype(np.uint8) * 255
                    # ... with its own soft edge (the anti-aliased rim of a stem lying on a grid line is lighter)
                    strong = bridge & (beside | full)
                    bridge &= cv2.dilate(strong, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
                # a kept bit standing alone on a line (touching no ink off the lines) must be as dark as the pen itself:
                # an uneven stretch of a main line or show-through from the back passes the cut, a hyphen written on
                # the line is full pen ink
                n, lab = cv2.connectedComponents(bridge, connectivity=8)
                if n > 1:
                    touch = np.zeros(n, bool)
                    touch[np.unique(lab[(cv2.dilate(rest, np.ones((3, 3), np.uint8)) > 0) & (lab > 0)])] = True
                    m = lab > 0
                    mean = np.bincount(lab[m], dark[m].astype(np.float64), n) / np.maximum(np.bincount(lab[m], minlength=n), 1)
                    keep = touch | (mean > line_dark + LIGHT_ALONE * (pen_dark - line_dark))
                    keep[0] = False
                    bridge = (keep[lab] * 255).astype(np.uint8)
    if THICK_GAIN:
        # a pen stroke running along a line, thicker than the ruling (a signature's long sweep across a squared page,
        # owner's notebook 2026-11-24): its middle is farther from the ink's edge than any printed line gets
        edge = cv2.distanceTransform((ink > 0).astype(np.uint8), cv2.DIST_L2, 5)
        band = (hb | vb) > 0
        if band.sum() >= LIGHT_MIN_PX:
            line_r = float(np.percentile(edge[band], 90))
            thick = band & (edge >= max(THICK_MIN_PX, THICK_GAIN * line_r))
            if thick.any():
                # a stroke, not the blob where a pen line crosses a ruled one (pen and ruling alike, ruled_same: -1.5)
                n, lab, st, _ = cv2.connectedComponentsWithStats(thick.astype(np.uint8), connectivity=8)
                ok = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) >= RUN_PENS * pen
                ok[0] = False
                thick = ok[lab]
            if thick.any():
                r = int(np.ceil(THICK_GAIN * line_r)) + 1
                grown = cv2.dilate(thick.astype(np.uint8) * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
                bridge |= (hb | vb) & grown
    if bent:
        # a stretch found only at the wider angles stays where writing is right beside it: on a densely written letter
        # in the pen's colour those stretches also follow the writing itself (torn letter); a notebook's bent line still
        # goes everywhere away from the letters
        near = cv2.dilate(rest, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * span + 1, 2 * span + 1)))
        bridge |= (hbent | vbent) & (hb | vb) & near
    if STRAY_DARK and rest.any():
        # bits of a line the search did not take (a stretch fainter or more bent than the rest, the last lines at the edge
        # of the photo): a thin piece lying along the continuation of a found line and clearly lighter than the pen
        ext = _rot(cv2.dilate(_rot(hor, base), np.ones((1, w), np.uint8)), base, inverse=True)
        ext |= _rot(cv2.dilate(_rot(ver, base), np.ones((h, 1), np.uint8)), base, inverse=True)
        n, lab, st, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
        m = lab > 0
        cnt = np.maximum(np.bincount(lab[m], minlength=n), 1)
        on = np.bincount(lab[m], (ext[m] > 0).astype(np.float64), n) / cnt
        mean = np.bincount(lab[m], dark[m].astype(np.float64), n) / cnt
        short, long_ = (np.minimum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]),
                        np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]))
        thin = short <= 2 * pen
        # ... or, on a row / column where no line was found at all, a straight dash at least 4 pens long (an accent or a
        # dot is shorter; a faint WORD is not thin)
        dash = thin & (long_ >= 4 * pen) & (long_ >= 4 * short)
        small = long_ <= CROSS_PENS * pen
        pen_dark = float(np.median(dark[rest > 0]))
        drop = ((on >= LINE_ON) & (thin | small) | dash) & (mean < STRAY_DARK * pen_dark)
        if DOT_DARK:
            # a dot written on a line (the dot under "chị", 2026-12-09: on a squared page every dot lies on some line's
            # continuation, and a dot of a few pixels is washed out, so its MEAN is light): round, and its darkest pixels
            # are still pen ink, which a bit of a light ruling never is. Only where the ruling's own dark end (90th
            # percentile away from writing: its main lines, the blobs where two of them cross) stays clearly under the
            # pen: 0.48 of it on that letter; on a grid printed nearly as dark as the pen (real_12 of the tracing bench,
            # 0.84) the same test kept a dozen crossings
            peak = np.zeros(n)
            np.maximum.at(peak, lab[m], dark[m].astype(np.float64))
            r = int(np.ceil(DARKER_NEAR_PENS * pen))
            away = core & ~cv2.dilate(rest | extra, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
            line_top = float(np.percentile(dark[away > 0], 90)) if (away > 0).sum() >= LIGHT_MIN_PX else 255.0
            floor = DOT_DARK * pen_dark if line_top <= DOT_LINE * pen_dark else 256.0
            drop &= ~((long_ <= DOT_ROUND * short) & (long_ <= 2 * pen) & (cnt >= DOT_MIN_PX) & (peak >= floor))
        drop[0] = False
        extra = (drop[lab] * 255).astype(np.uint8)
        rest = rest & ~extra
        if STRAY_RUN:
            # ... and a long straight stretch of a line the search missed, JOINED to writing (the line under "Task",
            # 2026-12-09: a bent stretch 700 px long hanging from the foot of the k, traced as an underline): ink in
            # straight runs along the lines' direction, as light as ruling over the whole run
            floor = STRAY_DARK * pen_dark
            for horizontal, length, found in ((True, hl, nh), (False, vl, nv)):
                if not found:
                    continue
                runs = np.zeros_like(ink)
                for angle in angles + bent:
                    runs |= _along(rest, max(MIN_RUN_PX, int(STRAY_RUN * length)), horizontal, angle)
                n2, lab2 = cv2.connectedComponents(runs, connectivity=8)
                if n2 > 1:
                    m2 = lab2 > 0
                    mean2 = np.bincount(lab2[m2], dark[m2].astype(np.float64), n2) / np.maximum(np.bincount(lab2[m2], minlength=n2), 1)
                    gone = mean2 < floor
                    gone[0] = False
                    stretch = (gone[lab2] * 255).astype(np.uint8)
                    # with its halo, but never ink as dark as the pen (the foot of the letter it hangs from)
                    stretch = _halo(stretch, horizontal, pen) & rest & ((dark < floor).astype(np.uint8) * 255)
                    extra |= stretch
                    rest = rest & ~stretch
    if STRAY_CURVE and rest.any() and ((hb | vb) & ~bridge).any():
        # the CURVED ends of the lines (a notebook page bending into its spine, 2026-12-09: the straight middle of every
        # line was found, its bent left end and the fanned lines at the top were not, and came out as strokes). With a
        # ruling clearly lighter than the pen: ink that is light like the ruling, away from the dark core of any pen
        # stroke (a stroke's own rim is light too), in a thin piece at least a short line long and lying within
        # STRAY_CURVE_DEG of the lines' direction
        gone = ((hb | vb) & ~bridge) > 0
        # the pen's darkness from the dark end of what is left: here the lines still in it pull the median down
        line_dark, pen_dark = float(np.median(dark[gone])), float(np.percentile(dark[rest > 0], 75))
        if pen_dark - line_dark > LIGHT_LINE:
            cut = line_dark + LIGHT_SPLIT * (pen_dark - line_dark)
            core = ((rest > 0) & (dark >= cut)).astype(np.uint8) * 255
            cand = rest & ~cv2.dilate(core, np.ones((5, 5), np.uint8))
            cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, np.ones((3, GAP_PX), np.uint8)) & rest
            n3, lab3, st3, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
            limit = max(4.0, MAX_THICK_PENS * pen) + 2
            drop3 = np.zeros(n3, bool)
            for i in range(1, n3):
                if max(st3[i, cv2.CC_STAT_WIDTH], st3[i, cv2.CC_STAT_HEIGHT]) < MIN_RUN_PX:
                    continue
                ys, xs = np.nonzero(lab3[st3[i, 1]:st3[i, 1] + st3[i, 3], st3[i, 0]:st3[i, 0] + st3[i, 2]] == i)
                (_, _), (rw, rh), ra = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
                long_, short = max(rw, rh), min(rw, rh)
                tilt = (ra if rw >= rh else ra + 90.0) % 180.0          # of the long side, 0 = horizontal
                off_h = min(abs(tilt - base) % 180.0, 180.0 - abs(tilt - base) % 180.0)
                along = off_h <= STRAY_CURVE_DEG or (nv and abs(off_h - 90.0) <= STRAY_CURVE_DEG)
                drop3[i] = along and long_ >= MIN_RUN_PX and short <= max(limit, STRAY_CURVE_SAG * long_) \
                    and len(xs) <= limit * long_
            if drop3.any():
                curve = (drop3[lab3] * 255).astype(np.uint8)
                curve = cv2.dilate(curve, np.ones((5, 5), np.uint8)) & rest & ~core     # with its rim, never pen-dark ink
                extra |= curve
                rest = rest & ~curve
    removed = ((hb | vb) & ~bridge) | extra
    return rest | bridge, Ruling(removed, bridge, nh, nv, base)
