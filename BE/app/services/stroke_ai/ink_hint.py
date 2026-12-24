"""OT-1: an AI's clean picture of the writing used as a MAP, never as the ink (2026-12-19, owner QuangLee: the recovery
cannot tell a faint stroke from the grain of the paper pixel by pixel; a model that understands the letters can say WHERE a
stroke must be).

The picture comes from `services/ai/ink_image.py` (one call at the upload, with the customer's consent): the writing in
black on white, in the frame of the photo. A generative model may move, redraw or invent strokes, so nothing is traced
from it. "The AI points, the photo is the witness":

  * where the map has a stroke, the photo is looked at with a LOWER threshold, and what the photo itself shows there (a
    thin dark line) is added to the ink: the faint hairline the recovery's own threshold lost;
  * where the map has a stroke and the photo shows nothing, nothing is added;
  * a SMALL piece of the recovery's ink that the map does not have anywhere (a stub of a ruled line, a speck of the
    paper's grain, a dot) is dropped. A large piece is never dropped: a word the AI left out stays.

The map is first laid over the photo (`fit`: the model does not return the picture pixel for pixel); when it does not
match the ink the recovery found by itself, it is not used at all (`MISALIGNED`).
"""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from app.services import image_guard
from app.services.stroke_ai.recovery import zhang_suen

MIN_INK_SHARE = 0.0005    # a map with less ink than this share of the picture is empty,
MAX_INK_SHARE = 0.30      # with more it is not black writing on white (the model returned the photo, or a dark picture)
FIT_SIDE_PX = 600         # the map is laid over the photo on copies this large
MATCH_MIN = 0.6           # used only when at least this share of the recovery's own ink lies on the map's strokes
LEFT_THIN = 1.5           # ... and what the map leaves out is not writing: pieces thinner than this many times its lines
LEFT_OUT_MAX = 0.25       # and larger than a speck are at most this share of the ink the map has (`_writing_left_out`)
MAP_ON_INK = 0.8          # ... or at least this share of the map's own lines lies on ink the recovery found
SHOWN_MIN = 0.7           # ... or, whatever ink was found, the photo itself shows a line along at least this share of the
                          # map's lines (`_shown`). Measured on 19 real photos: their own map 0.84 to 1.00; the map two
                          # line widths off, mirrored, or of another photo at most 0.40
SHOWN_REACH = 6.0         # "beside the line", for that: the surroundings, this many line widths across
SHOWN_BEATS = 80          # a pixel of the map's line counts when it stands out more than this percentage of those beside it
NOISY_INK = 0.3           # ... asked only when less than this share of the ink found lies on the map: that ink is then mostly
                          # not writing. Above it a map that lies on the photo but misses a line of writing stays refused
LEFT_CLEAR = 0.3          # there, ink the map leaves out is writing only when it stands out at least this much of what the
                          # map's own lines do (the grain of the paper, a crease: less)
LINE_WEAK = 232             # the AI's picture: lighter than this is its white ground
LINE_GHOST = 250            # an almost white line of the picture (`drawn`), kept only as the going-on of a line:
GHOST_SIDE = 0.8            # darker than the picture this many line widths away on both sides (the light rim every
GHOST_LIFT = 2.0            # line has is darker on one side only), by at least this much,
GHOST_LONG = 2.0            # at least this many line widths long, touching a line already found,
GHOST_DARK = 247            # ... and half of it at least this dark: the haze the model leaves round its letters, which nobody
                            # sees, is 249 to 254 (owner 2026-12-23, orders 20826 and 20828: it joined the dot of an "i" to
                            # its stem and grew marks at the feet of "m", "n" and "u"); the faint lines of the real pictures
                            # are 233 to 245
LINE_CLEAR = 170            # ... and a line has something at least this dark in it
FOLLOW_MIN = MATCH_MIN      # a map that lies over the photo IS the drawing: its lines are traced as the strokes (owner
                            # 2026-12-19: "the map is the master, the pipeline traces the map"; it was 0.9, and a
                            # crumpled sheet, whose creases the recovery took for ink, fell under it: order 20753)
FOLLOW_SEEN = 0.5           # ... a piece of it is kept when the photo shows something along this share of it
NEAR_PENS = 1.5           # "on a stroke of the map": within this many pen widths (the model's line wobbles; min 3 px)
EVIDENCE_Z = 2.5          # the photo shows a line: its response as a thin dark LINE (mean along a short segment, best
                          # direction) this many deviations over the paper's. The recovery's own ink is found far higher;
                          # this low a threshold alone would take the grain
EVIDENCE_LOW = 1.25       # ... and, joined to such pixels, down to this many (a hairline fades and comes back)
RIM_PENS = 2.0            # response this close to the recovery's own ink is the soft edge of that ink, not a new line:
                          # added only as the way from the ink to a line that goes on beyond it
LINE_PENS = 3.0           # length of that segment, pen widths
RULE_PENS = 40.0          # a straight run of such response this many pen widths long, level or upright (within 4
                          # degrees), is printed ruling: never added, even under a word standing on it
ADD_MIN_PENS = 2.0        # an added piece is at least this many pen widths long
DROP_MAX_PENS = 8.0       # only pieces at most this many pen widths across are dropped,
DROP_ON_MAP = 0.2         # ... when less than this share of them lies on the map,
DROP_MAX_SHARE = 0.25     # and never more than this share of the ink in all (the map then misses writing: none dropped)


def load(png: bytes | None, shape: tuple[int, int], grow: float = 1.0) -> np.ndarray | None:
    """The AI's picture as grey (255 = white) at the size of the oriented photo (`shape` = (h, w)), or `up` times that
    size when it is larger and `grow` allows (the same `up` both ways); None when it is not a usable picture of black
    writing on white."""
    if not png:
        return None
    try:
        img = image_guard.decode(png, cv2.IMREAD_GRAYSCALE)
    except Exception:                                       # noqa: BLE001  a broken file from the provider is no map
        return None
    if img is None or min(img.shape[:2]) < 32:
        return None
    h, w = shape
    # `grow`: a picture larger than the photo keeps its own detail, up to this many times the photo (order 20758: a 2K
    # picture of an 828 px photo was reduced to 828 px before it was traced, and the humps of m / n ran together)
    up = max(1.0, min(float(grow), img.shape[1] / max(w, 1), img.shape[0] / max(h, 1)))
    w, h = int(round(w * up)), int(round(h * up))
    img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA if img.shape[1] > w else cv2.INTER_CUBIC)
    share = float((img < 128).mean())
    if not MIN_INK_SHARE <= share <= MAX_INK_SHARE:
        return None
    return img


def _thin_dark(flat: np.ndarray, pen: float) -> np.ndarray:
    """float32: how much darker each pixel is than what surrounds a pen line there (black top-hat of the flattened image)."""
    k = (2 * int(round(pen)) + 3) | 1
    closed = cv2.morphologyEx(flat, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    return closed.astype(np.float32) - flat.astype(np.float32)


def _segments(length: int, angles) -> list[np.ndarray]:
    out = []
    c = length // 2
    for a in angles:
        k = np.zeros((length, length), np.uint8)
        dx, dy = np.cos(np.radians(a)) * c, np.sin(np.radians(a)) * c
        cv2.line(k, (int(round(c - dx)), int(round(c - dy))), (int(round(c + dx)), int(round(c + dy))), 1, 1)
        out.append(k)
    return out


def _line_response(flat: np.ndarray, pen: float) -> tuple[np.ndarray, np.ndarray]:
    """(float32 `_thin_dark` averaged along a short segment, the best of twelve directions; `_thin_dark` itself). A pen
    line answers along its whole length, a grain of the paper only where it is; the average reaches half a segment past
    the end and the edge of a line, so a pixel counts only when it is itself darker than its surroundings."""
    top = _thin_dark(flat, pen)
    out = np.zeros_like(top)
    for k in _segments(int(round(LINE_PENS * pen)) | 1, range(0, 180, 15)):
        out = np.maximum(out, cv2.filter2D(top, -1, k.astype(np.float32) / float(k.sum())))
    return out, top


def _ruling(lines: np.ndarray, pen: float) -> np.ndarray:
    """uint8 0/255: the long level / upright straight runs of `lines` (printed ruling, margin lines), a little widened."""
    out = np.zeros_like(lines)
    for k in _segments(int(RULE_PENS * pen) | 1, (-4, -2, 0, 2, 4, 86, 88, 90, 92, 94)):
        out |= cv2.morphologyEx(lines, cv2.MORPH_OPEN, k)
    return cv2.dilate(out, np.ones((5, 5), np.uint8))


def fit(hint: np.ndarray, ink: np.ndarray) -> np.ndarray:
    """`hint` moved (affine) to lie on `ink` as well as it can (ECC on small blurred copies). Unchanged when no better fit
    is found."""
    h, w = ink.shape
    s = min(1.0, FIT_SIDE_PX / max(h, w))
    size = (max(8, int(round(w * s))), max(8, int(round(h * s))))
    a = cv2.GaussianBlur(cv2.resize(ink, size, interpolation=cv2.INTER_AREA).astype(np.float32), (0, 0), 3)
    b = cv2.GaussianBlur(cv2.resize(255 - hint, size, interpolation=cv2.INTER_AREA).astype(np.float32), (0, 0), 3)
    if a.max() <= 0 or b.max() <= 0:
        return hint
    warp = np.eye(2, 3, dtype=np.float32)
    try:
        _, warp = cv2.findTransformECC(a, b, warp, cv2.MOTION_AFFINE,
                                       (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-5), None, 5)
    except cv2.error:
        return hint
    if abs(warp[0, 0] - 1) > 0.25 or abs(warp[1, 1] - 1) > 0.25 or abs(warp[0, 1]) > 0.15 or abs(warp[1, 0]) > 0.15:
        return hint                                         # a wild fit: the map as it came
    full = warp.astype(np.float64).copy()
    full[:, 2] /= s                                         # the same transform at full size
    return cv2.warpAffine(hint, full, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=255)


def drawn(hint: np.ndarray) -> np.ndarray:
    """uint8 0/255: the lines of the AI's picture. The model draws a faint stroke in GREY, not black (seen on the first
    real picture, 2026-12-19: the faint lead-in of a letter was there, at 150 to 220 of 255), so a line is anything
    clearly off the white ground (`LINE_WEAK`) joined to something clearly drawn (`LINE_CLEAR`)."""
    weak = ((hint < LINE_WEAK) * 255).astype(np.uint8)
    n, lb = cv2.connectedComponents(weak, connectivity=8)
    keep = np.zeros(n, bool)
    keep[np.unique(lb[hint < LINE_CLEAR])] = True
    keep[0] = False
    lines = (keep[lb] * 255).astype(np.uint8)
    if not lines.any():
        return lines
    # a line the model drew almost white (seen 2026-12-19: the middle of a lead-in, one stem of an "H", at 233 to 248):
    # barely off the ground, so only where it is a LINE going on from one already found. Every line has a rim this
    # light around it; a ghost line is what reaches clearly beyond that rim, at least two line widths long
    width = max(2.0, 2.0 * float(np.percentile(cv2.distanceTransform(lines, cv2.DIST_L2, 3)[lines > 0], 90)))
    dark = 255.0 - cv2.GaussianBlur(hint, (0, 0), max(1.0, width / 4)).astype(np.float32)
    d = max(2, int(round(GHOST_SIDE * width)))
    ridge = np.zeros(hint.shape, bool)
    for dx, dy in ((d, 0), (0, d), (d, d), (d, -d)):        # darker than what lies on BOTH sides, across some direction
        a = np.roll(dark, (dy, dx), (0, 1))
        b = np.roll(dark, (-dy, -dx), (0, 1))
        ridge |= (dark > a + GHOST_LIFT) & (dark > b + GHOST_LIFT)
    ghost = ((ridge & (dark >= 255 - LINE_GHOST)) * 255).astype(np.uint8) & ~lines
    n, lb, stats, _ = cv2.connectedComponentsWithStats(ghost, connectivity=8)
    near = cv2.dilate(lines, np.ones((5, 5), np.uint8)) > 0
    touch = np.zeros(n, bool)
    touch[np.unique(lb[near & (ghost > 0)])] = True
    keep = np.zeros(n, bool)
    for i in range(1, n):
        x, y, w, h = (int(v) for v in stats[i, :4])
        if touch[i] and max(w, h) >= GHOST_LONG * width:
            box = (slice(y, y + h), slice(x, x + w))
            keep[i] = float(np.median(hint[box][lb[box] == i])) <= GHOST_DARK
    return lines | (keep[lb] * 255).astype(np.uint8)


def _on_map(hint: np.ndarray, pen: float) -> np.ndarray:
    """uint8 0/255: within `NEAR_PENS` of the CENTRE LINE of a stroke of the map. The model draws its lines as thick as it
    likes; taken whole and widened, a thick line would let the low threshold look at a band several pen widths wide."""
    # the project's own thinning: scikit-image was on the developer's machine only, never in requirements.txt, so on the
    # server every AI picture failed here with ModuleNotFoundError and the system's own drawing came back (orders 20766,
    # 20770, found 2026-12-21)
    from app.services.stroke_ai.recovery import zhang_suen
    lines = drawn(hint)
    centre = ((zhang_suen(lines) > 0) * 255).astype(np.uint8)
    n, lab, _, cent = cv2.connectedComponentsWithStats(lines, connectivity=8)
    left = np.ones(n, bool)
    left[np.unique(lab[centre > 0])] = False
    for i in np.flatnonzero(left[1:]) + 1:                  # an even round dot thins away to nothing (order 20869)
        centre[int(round(cent[i][1])), int(round(cent[i][0]))] = 255
    r = max(3, int(round(NEAR_PENS * pen)))
    return cv2.dilate(centre, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))


def _follow(ink: np.ndarray, hint: np.ndarray, near: np.ndarray, seen: np.ndarray, rule: np.ndarray, pen: float,
            score: float) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None, dict[str, Any]]:
    """The map lies over the photo (`FOLLOW_MIN`): its lines ARE the strokes (owner 2026-12-19: the robot only needs
    where the pen goes, whole, not how dark each part was). The map is the master (owner, same day: the recovery's own
    reading of a hard photo is the weaker of the two): nothing of it is left out because the photo does not show it,
    and nothing the photo's own ink has beside it is added. `not_in_photo` and `photo_only` record how often the two
    disagreed, for the Staff. Only a printed ruled line the model drew is taken out."""
    lines = drawn(hint)
    r = max(3, int(round(NEAR_PENS * pen)))
    # a printed ruled line the model drew as a stroke: a long run of the map along the photo's ruling, off the ink found
    # (a stroke that only crosses a ruled line is short there and stays whole)
    along = lines & cv2.dilate(rule, np.ones((5, 5), np.uint8)) & ~cv2.dilate(ink, np.ones((2 * r + 1, 2 * r + 1), np.uint8))
    n, lb, stats, _ = cv2.connectedComponentsWithStats(along, connectivity=8)
    long_ = np.zeros(n, bool)
    for i in range(1, n):
        long_[i] = max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) >= 0.5 * RULE_PENS * pen
    lines = lines & ~(long_[lb] * 255).astype(np.uint8)
    zone = cv2.dilate(seen, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    n, lb, stats, _ = cv2.connectedComponentsWithStats(lines, connectivity=8)
    on = np.bincount(lb[zone > 0], minlength=n)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        keep[i] = on[i] >= FOLLOW_SEEN * stats[i, cv2.CC_STAT_AREA]
    unseen = int((~keep[1:]).sum())
    out = lines.copy()
    n, lb, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    on = np.bincount(lb[near > 0], minlength=n)
    drop, skipped = np.zeros(n, bool), np.zeros(n, bool)
    for i in range(1, n):
        if on[i] >= DROP_ON_MAP * stats[i, cv2.CC_STAT_AREA]:
            continue
        small = max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) <= DROP_MAX_PENS * pen
        drop[i], skipped[i] = small, not small
    dropped = (drop[lb] * 255).astype(np.uint8)
    dropped |= (skipped[lb] * 255).astype(np.uint8)
    return out, (dropped if dropped.any() else None), out.copy(), {
        "status": "USED", "mode": "follow", "grey": hint, "match": score, "invented_pieces": 0, "kept_from_photo": 0,
        "not_in_photo": unseen, "photo_only": int(skipped.sum()), "dropped_px": int((dropped > 0).sum()), "dropped_pieces": int(drop.sum())}


def _shown(gray: np.ndarray, hint: np.ndarray) -> tuple[float, np.ndarray, float]:
    """(share of the map's lines along which the photo shows a line, the photo's local contrast in the sense of the
    writing: positive = like the pen, how much the map's lines stand out in it). Asks the photo and not the ink the
    recovery found: on a rough sheet lit from the side that ink is mostly grain, and on a picture with light writing on
    a dark ground it is not the writing at all (orders 20816, 20801). The writing may be darker or lighter than the
    paper."""
    lines = drawn(hint)
    path = zhang_suen(lines) > 0
    n = int(path.sum())
    if n < 50:
        return 0.0, np.zeros(gray.shape, np.float32), 0.0
    width = max(float((lines > 0).sum()) / n, 1.5)
    k = int(round(SHOWN_REACH * width)) | 1
    photo = gray.astype(np.float32)
    lift = cv2.blur(photo, (k, k)) - cv2.GaussianBlur(photo, (0, 0), max(width / 4, 0.6))
    ys, xs = np.nonzero(path)
    h, w = gray.shape

    def at(dx: float, dy: float) -> np.ndarray:
        y, x = ys + int(round(dy)), xs + int(round(dx))
        ok = (y >= 0) & (y < h) & (x >= 0) & (x < w)
        return lift[y[ok], x[ok]]

    on = at(0, 0)
    beside = np.concatenate([at(r * width * np.cos(t), r * width * np.sin(t))
                             for r in (3, 5) for t in np.arange(0, 2 * np.pi, np.pi / 4)])
    share, sign = max((float((s * on > np.percentile(s * beside, SHOWN_BEATS)).mean()), s) for s in (1.0, -1.0))
    return round(share, 3), sign * lift, float(np.median(sign * on))


def _writing_left_out(ink: np.ndarray, near: np.ndarray, pen: float, lift: np.ndarray | None = None,
                      clear: float = 0.0) -> float:
    """How much ink that looks like writing the map leaves out, as a share of the ink the map does have: pieces off the
    map (DROP_ON_MAP) that are as thin as the writing the map has (LEFT_THIN) and larger than a speck (DROP_MAX_PENS). A painted flower
    or a printed ornament is thick; a line of writing the AI forgot is not, and a map that forgot one is not followed
    (the rule "a word the AI left out stays"). With `lift` (`_shown`) only pieces that stand out from the paper like
    writing count (at least `clear`): a rough sheet gives thousands of thin pieces that do not."""
    n, lb, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    if n < 2:
        return 0.0
    on = np.bincount(lb[near > 0], minlength=n)
    dist = cv2.distanceTransform((ink > 0).astype(np.uint8), cv2.DIST_L2, 3)
    thick = np.zeros(n)
    np.maximum.at(thick, lb.ravel(), dist.ravel())
    area = stats[:, cv2.CC_STAT_AREA].astype(np.float64)
    off = on < DROP_ON_MAP * area
    off[0] = False
    size = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    have = ~off
    have[0] = False
    if not have.any():
        return 0.0
    # as thin as the writing the map does have (its pieces, by area), not as the pen: the pen width is an average over
    # the whole photo, decoration included
    order = np.argsort(thick[have])
    line = float(thick[have][order][np.searchsorted(np.cumsum(area[have][order]), 0.5 * area[have].sum())])
    written = off & (thick < LEFT_THIN * line) & (size > DROP_MAX_PENS * pen)
    if lift is not None:
        written &= np.bincount(lb.ravel(), weights=lift.ravel(), minlength=n) >= clear * np.maximum(area, 1.0)
    kept = float(area[have].sum())
    return round(float(area[written].sum()) / max(kept, 1.0), 3)


def apply(ink: np.ndarray, flat: np.ndarray, hint: np.ndarray, pen: float, gray: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None, dict[str, Any]]:
    """`ink` (uint8 0/255, the recovery's own, ruling removed), `flat` (flattened grey, 255 = paper), `hint` (the AI's
    picture in the same frame) and `gray` (the photo as it is, for `_shown`) -> (ink, what was dropped or None, what was added or None, record). See the module text
    for the rules."""
    if not ink.any():
        return ink, None, None, {"status": "NO_INK"}

    def match(zone: np.ndarray) -> float:
        return float(((ink > 0) & (zone > 0)).sum()) / float((ink > 0).sum())

    fitted = fit(hint, ink)
    placed = hint                                           # as the AI drew it, over the photo it was given
    near, moved = _on_map(hint, pen), _on_map(fitted, pen)
    if match(moved) > match(near):
        near, hint = moved, fitted
    score = round(match(near), 3)
    shown: float | None = None                              # set when the photo, not the ink found, vouched for the map
    if score < MATCH_MIN:
        # Read the other way round too (owner 2026-12-20, order 20764: a poem on a sheet with painted flowers and a
        # printed border). The recovery's own ink was mostly the decoration, which the AI rightly left out, so little of
        # it lay on the map (0.28) and a map lying exactly over the writing was refused as misaligned. A map whose own
        # lines nearly all lie on ink the recovery found (MAP_ON_INK) is over the photo: it is followed.
        lines = drawn(hint)
        r = max(3, int(round(NEAR_PENS * pen)))
        zone = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        back = round(float(((lines > 0) & (zone > 0)).sum()) / max(float((lines > 0).sum()), 1.0), 3)
        left = _writing_left_out(ink, near, pen)
        if back >= MAP_ON_INK and left <= LEFT_OUT_MAX:
            score = back
        else:
            # The ink found is the wrong witness when it is itself mostly noise (owner 2026-12-22, order 20816: a rough
            # sheet lit from the side; every line of the map lay on the writing, the map was refused because it "left
            # out" the grain, and the grain was traced: 1,160 strokes). The photo is asked instead.
            seen_share, lift, clear = _shown(gray, placed) if gray is not None and score < NOISY_INK else (0.0, None, 0.0)
            if seen_share >= SHOWN_MIN:
                left = _writing_left_out(ink, _on_map(placed, pen), pen, lift, LEFT_CLEAR * clear)
            if seen_share < SHOWN_MIN or left > LEFT_OUT_MAX:
                return ink, None, None, {"status": "MISALIGNED", "match": score, "map_on_ink": back,
                                         "writing_left_out": left, "shown": seen_share}
            hint, near, score, shown = placed, _on_map(placed, pen), seen_share, seen_share

    # the photo's own witness, at a threshold that is only safe where the map points
    top, raw = _line_response(flat, pen)
    off = (cv2.dilate(ink, np.ones((9, 9), np.uint8)) == 0) & (near == 0)
    if off.sum() < 100:
        return ink, None, None, {"status": "MISALIGNED", "match": score}
    med = float(np.median(top[off]))
    mad = float(np.median(np.abs(top[off] - med))) * 1.4826
    mad = max(mad, 1.0)
    own = raw >= float(np.median(raw[off])) + 0.5 * mad
    lines = (((top >= med + EVIDENCE_Z * mad) & own) * 255).astype(np.uint8)
    weak = (((top >= med + EVIDENCE_LOW * mad) & own) * 255).astype(np.uint8) & near & ~ink & ~_ruling(lines, pen)
    n, lb = cv2.connectedComponents(weak, connectivity=8)   # hysteresis: weak response joined to clear response
    keep = np.zeros(n, bool)
    keep[np.unique(lb[(lines > 0) & (weak > 0)])] = True
    keep[0] = False
    seen = (keep[lb] * 255).astype(np.uint8)
    if score >= FOLLOW_MIN:
        seen_any = (((top >= med + EVIDENCE_LOW * mad) & own) * 255).astype(np.uint8) | ink
        out, dropped, added, info = _follow(ink, hint, near, seen_any, _ruling(lines, pen), pen, score)
        return out, dropped, added, info if shown is None else {**info, "shown": shown}
    # beyond the soft edge of the ink already found, and long enough to be a stroke
    far = seen & ((cv2.distanceTransform(255 - ink, cv2.DIST_L2, 3) > RIM_PENS * pen) * 255).astype(np.uint8)
    n, lb, stats, _ = cv2.connectedComponentsWithStats(far, connectivity=8)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        keep[i] = max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) >= ADD_MIN_PENS * pen
    far = (keep[lb] * 255).astype(np.uint8)
    r = int(round(2 * RIM_PENS * pen)) + 1
    added = cv2.dilate(far, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) & seen
    # a faint line comes out ragged at this threshold: its holes and notches closed, or it is traced as a row of twigs
    added = cv2.morphologyEx(added, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) & near & ~ink

    # small pieces the map does not have
    n, lb, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    on = np.bincount(lb[near > 0], minlength=n)
    drop = np.zeros(n, bool)
    for i in range(1, n):
        small = max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) <= DROP_MAX_PENS * pen
        drop[i] = small and on[i] < DROP_ON_MAP * stats[i, cv2.CC_STAT_AREA]
    dropped = (drop[lb] * 255).astype(np.uint8)
    if float((dropped > 0).sum()) > DROP_MAX_SHARE * float((ink > 0).sum()):
        dropped = np.zeros_like(ink)
    out = (ink & ~dropped) | added
    return out, (dropped if dropped.any() else None), (added if added.any() else None), {
        "status": "USED", "match": score, "added_px": int((added > 0).sum()), "dropped_px": int((dropped > 0).sum()),
        "dropped_pieces": int(drop.sum()) if dropped.any() else 0}
