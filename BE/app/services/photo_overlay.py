"""The product's writing laid on the customer's original, for the technician's eye (owner 2026-12-24, FR-49).

The robot writes the sketch faithfully, so comparing the product with the sketch says nothing new; what can go wrong is the
step before, where the strokes were taken from the customer's photo. So the ink of the product photo (a clean sheet) is
taken out and drawn on the original, which is shown as the customer sent it. `compare` then looks for the places where the two
writings differ and gives a verdict to read beside the picture (owner 2026-12-24): a suggestion, the technician decides.

The sketch is never shown; it is the bridge that places one photo on the other. Both photos show its writing, and its clean
lines are found in each more surely than two photos in one another:

  1. flatten a photo (the sheets `quality_eval` finds, else the whole frame) and take its ink;
  2. slide the sketch over the ink in its four directions, at several sizes and small turns, and keep the best places
     (the sheet's outline alone cannot be trusted: it once read a sheet turned by 90 degrees);
  3. from each, pull the sketch onto the nearest ink (closer and closer: turn and size, then slant, then perspective);
  4. keep the place where most of the sketch has ink and most ink has sketch. If even that one is poor, say so: a picture
     of two writings that are not on each other is worse than none.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from app.services import image_guard, quality_eval as qe
from app.services.stroke_ai import physical_mark, recovery
from app.services.stroke_ai.trajectory import Page

PX = qe.PX_PER_MM                       # matching works at this many px per mm
MAX_SIDE = 2400                         # the picture's longer side, at most
NEAR_MM = 1.0                           # sketch and ink closer than this are the same line
MIN_SCORE = 0.70                        # below: the writing was not found
COARSE = 0.2                            # the sliding search looks at 1 px per mm
# The product's ink, BGR: the colour that stands out most from both the paper and the ink of this original.
COLOURS = ((40, 40, 230), (230, 90, 0), (0, 225, 255), (255, 0, 255), (60, 230, 60), (255, 230, 0))
MIN_ORIGINAL = 0.70                     # the same for the original, whose ruling, shadows and stains count as ink too
MIN_COVERED = 0.70                      # ... and at least this share of the sketch must lie on its ink
STRENGTH = 0.65                         # how solid the product's ink is drawn: the original's ink stays visible under it
NEAR_LINE_MM = 0.6                      # a line this close to the other's ink is there too (right pairs differ by 0.2 to 0.4 mm)
PLACE_MM = 1.0                          # a difference shorter than this is not counted; an accent is longer
BLOT_MM2 = 0.4                          # ... but this much ink in one spot is (right pairs: up to 0.24; a dot: 2; the horn of a "ư": 0.56)
FAINT_RATIO = 0.90                      # original ink too pale to be read as ink, but there: up to this share of the paper's brightness
FAINT_MM2 = 0.2                         # ... in pieces at least this large: smaller ones are the grain of the photo
JOIN_MM = 2.0                           # differences closer than this are one place
AROUND_MM = 6.0                         # differences are looked for this far around the writing
CLEAR_ORIGINAL = 0.80                   # an original matched less well than this is too unclear for a verdict
# PASS: no difference found. FAIL: beyond these limits. NEEDS_REVIEW: between.
# Chosen on a handful of pictures (2026-12-24), not validated on many orders.
RULES = {"fail_missing_pct": 10.0, "fail_extra_pct": 10.0}
MAX_RINGS = 12
NO_MATCH_MSG = "Không khớp được nét chữ trong ảnh sản phẩm. Kiểm tra đúng tờ, đúng trang, và chụp rõ cả phần chữ."
NO_ORIGINAL_MSG = "Không khớp được nét chữ với ảnh gốc của khách (bố cục đã đổi nhiều, hoặc ảnh gốc quá mờ). Hãy so bằng mắt."


@dataclass
class Fit:
    score: float                        # 0 to 1: how much of both writings lies on the other
    covered: float                      # share of the sketch that has ink
    turn: int                           # quarter turns of the sketch in the photo
    to_page: np.ndarray                 # photo px -> sketch page px (at PX)
    ink: np.ndarray                     # the writing's ink on the sketch page
    unsure: np.ndarray                  # where the photo cannot tell: the ruling taken out, and all outside its frame
    faint: np.ndarray                   # an original's ink with its palest strokes: only to doubt an EXTRA, never to match or miss


def _frames(img: np.ndarray, page_mm: tuple[float, float]):
    """(photo -> flat matrix, flat size, is it a sheet). The flat keeps the longer side as the page's longer side."""
    long_px, short_px = max(page_mm) * PX, min(page_mm) * PX
    for sheet in qe.find_sheets(img, page_mm)[:2]:
        q = sheet.corners
        a, b, c, d = (float(np.linalg.norm(q[i] - q[(i + 1) % 4])) for i in range(4))
        w, h = (long_px, short_px) if a + c > b + d else (short_px, long_px)
        dst = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        yield cv2.getPerspectiveTransform(q.astype(np.float32), dst), (int(w), int(h)), True
    k = long_px / max(img.shape[:2])
    yield np.diag([k, k, 1.0]), (int(img.shape[1] * k), int(img.shape[0] * k)), False


def _line_kernels(mm: float) -> list[np.ndarray]:
    """Lines this long, level and upright, each also up to 4 degrees off: ruling is seldom straight in a photo."""
    half, out = int(mm / 2 * PX), []
    for base in (0, 90):
        for off in range(-4, 5, 2):
            a = np.deg2rad(base + off)
            k = np.zeros((2 * half + 1, 2 * half + 1), np.uint8)
            dx, dy = half * np.cos(a), half * np.sin(a)
            cv2.line(k, (round(half - dx), round(half - dy)), (round(half + dx), round(half + dy)), 1, 1)
            out.append(k[np.ix_(k.any(1), k.any(0))])
    return out


LINES = _line_kernels(9.0)
PALE_LINES = _line_kernels(25.0)           # pale ink: a stem is 9 mm too, and taking it for ruling would ring it


def _writing(ink: np.ndarray) -> np.ndarray:
    """Without lone specks and very long pieces (the table, a shadow, a fold): they are not writing."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    big = 0.45 * max(ink.shape)
    keep = np.array([i > 0 and st[i, 4] >= 6 and max(st[i, 2], st[i, 3]) < big for i in range(n)], np.uint8)
    return keep[lab]


def _without_lines(mask: np.ndarray, lines: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """(the mask without its long straight lines, those lines)."""
    ruling = np.zeros_like(mask)
    thick = cv2.dilate(mask, np.ones((2, 2), np.uint8))
    for k in lines:
        ruling |= cv2.morphologyEx(thick, cv2.MORPH_OPEN, k)
    ruling = cv2.dilate(ruling, np.ones((3, 3), np.uint8))
    return mask & (1 - ruling), ruling


def _inks(img: np.ndarray, m: np.ndarray, size: tuple[int, int], original: bool):
    """The ink of the flattened photo. A clean product has one reading; an original may be any pen on any paper, so it has
    several (dark ink; ink that is light but coloured), without the ruling, and the one the sketch fits best is used.
    Yields (ink, the ruling taken out, the ink with its palest strokes: a brush or a dry pen leaves some almost as light as
    the paper, and the robot writes them as dark as the rest)."""
    flat = cv2.warpPerspective(img, m, size, flags=cv2.INTER_AREA)
    dark = qe.ink_mask(flat)
    if not original:
        ink = _writing(dark)
        yield ink, np.zeros_like(dark), ink
        return
    px = cv2.GaussianBlur(flat, (0, 0), 0.8).astype(np.float32) + 25.0
    paper = cv2.GaussianBlur(cv2.dilate(px, np.ones((15, 15), np.uint8)), (0, 0), 20)
    edge = int(qe.MARGIN_MM * PX)
    ratio = (px / paper).min(2)
    colour, faint = ((ratio < limit).astype(np.uint8) for limit in (0.75, FAINT_RATIO))
    for mask in (colour, faint):
        mask[:edge], mask[-edge:], mask[:, :edge], mask[:, -edge:] = 0, 0, 0, 0
    faint, _ = _without_lines(faint, PALE_LINES)                                # pale squared paper is not a pale stroke
    _, lab, st, _ = cv2.connectedComponentsWithStats(faint, connectivity=8)
    big = st[:, 4] >= FAINT_MM2 * PX * PX
    big[0] = False
    faint = big[lab].astype(np.uint8)
    for ink in (dark, colour):
        ink, ruling = _without_lines(ink, LINES)
        ink = _writing(ink)
        yield ink, ruling, ink | faint


def _coarse(ink: np.ndarray, plan: np.ndarray, sheet: bool, turns: tuple[int, ...]) -> list[tuple[float, int, np.ndarray]]:
    """The best places of the sketch's writing on the ink, for each quarter turn: (score, turn, plan px -> flat px)."""
    pad = 60
    small = cv2.resize(cv2.GaussianBlur(ink.astype(np.float32), (0, 0), 1.2 / COARSE), None, fx=COARSE, fy=COARSE, interpolation=cv2.INTER_AREA)
    small = cv2.copyMakeBorder(small, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    # blank paper has no contrast and the normalised match answers 1.0 on it: a little fixed noise makes it answer 0
    small += np.random.default_rng(0).normal(0, 0.01, small.shape).astype(np.float32)
    ys, xs = np.nonzero(plan)
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    bw, bh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
    soft = cv2.GaussianBlur(plan.astype(np.float32), (0, 0), 1.2 / COARSE)
    scales = np.arange(0.86, 1.2, 0.04) if sheet else 0.5 * 1.05 ** np.arange(24)
    tilts = (0,) if sheet else (-5, -2.5, 0, 2.5, 5)
    out = []
    for turn in turns:
        best = []
        for s in scales:
            for tilt in tilts:
                a = np.deg2rad(90 * turn + tilt)
                c, n = np.cos(a) * s * COARSE, np.sin(a) * s * COARSE
                w, h = (int(np.ceil(abs(c) * u + abs(n) * v)) + 8 for u, v in ((bw, bh), (bh, bw)))
                if w >= small.shape[1] or h >= small.shape[0]:
                    continue
                t = np.array([[c, -n, w / 2 - c * cx + n * cy], [n, c, h / 2 - n * cx - c * cy]])
                tpl = cv2.warpAffine(soft, t, (w, h), flags=cv2.INTER_AREA)
                _, v, _, at = cv2.minMaxLoc(cv2.matchTemplate(small, tpl, cv2.TM_CCOEFF_NORMED))
                full = np.vstack([t, [0, 0, 1]])
                full[0, 2] += at[0] - pad
                full[1, 2] += at[1] - pad
                full[:2] /= COARSE
                best.append((float(v), turn, full))
        best.sort(key=lambda x: -x[0])
        # the best few that are really different: the same place a step larger or smaller leads to the same answer
        kept: list[tuple[float, int, np.ndarray]] = []
        for cand in best:
            where, size = _move(cand[2], np.array([[cx, cy]]))[0], np.linalg.norm(cand[2][:2, 0])
            if all(np.linalg.norm(where - _move(k[2], np.array([[cx, cy]]))[0]) > 5 * PX
                   or abs(np.log(size / np.linalg.norm(k[2][:2, 0]))) > 0.08 for k in kept):
                kept.append(cand)
                if len(kept) == 4:
                    break
        out += kept
    return sorted(out, key=lambda x: -x[0])


def _move(m: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(pts.reshape(-1, 1, 2).astype(np.float64), m).reshape(-1, 2)


class _Nearest:
    def __init__(self, mask: np.ndarray):
        self.dist, lab = cv2.distanceTransformWithLabels((mask == 0).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        ys, xs = np.nonzero(mask)
        self.where = np.zeros((int(lab.max()) + 1, 2))
        self.where[lab[ys, xs]] = np.stack([xs, ys], 1)
        self.lab = lab

    def __call__(self, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h, w = self.dist.shape
        x, y = np.round(pts[:, 0]).astype(int), np.round(pts[:, 1]).astype(int)
        inside = (x >= 0) & (y >= 0) & (x < w) & (y < h)
        x, y = np.clip(x, 0, w - 1), np.clip(y, 0, h - 1)
        return np.where(inside, self.dist[y, x], 1e6), self.where[self.lab[y, x]]


def _sane(m: np.ndarray, start: np.ndarray, centre: np.ndarray) -> bool:
    """The pull may correct a photo, not bend the writing: size and proportions stay near those of the place it began at."""
    d = 50.0
    p = _move(m, centre + np.array([[0, 0], [d, 0], [0, d]]))
    q = _move(start, centre + np.array([[0, 0], [d, 0], [0, d]]))
    u, v = np.linalg.norm(p[1] - p[0]), np.linalg.norm(p[2] - p[0])
    size = np.linalg.norm(q[1] - q[0])
    cos = abs(float((p[1] - p[0]) @ (p[2] - p[0]))) / max(u * v, 1e-6)
    return bool(0.8 < u / size < 1.25 and 0.8 < v / size < 1.25 and 0.85 < u / v < 1.18 and cos < 0.12)


def _pull(near: _Nearest, pts: np.ndarray, start: np.ndarray) -> np.ndarray:
    m, centre = start, pts.mean(0)
    for radius_mm, kind in ((8, 0), (6, 0), (4, 0), (3, 0), (3, 1), (2.5, 1), (2, 1), (2, 2), (1.5, 2), (1.5, 2)):
        d, to = near(_move(m, pts))
        ok = d < radius_mm * PX
        if ok.sum() < 30:
            break
        a, b, tol = pts[ok].astype(np.float32), to[ok].astype(np.float32), 0.6 * radius_mm * PX
        if kind == 2:
            new, _ = cv2.findHomography(a, b, cv2.RANSAC, tol)
        else:
            est = cv2.estimateAffine2D if kind else cv2.estimateAffinePartial2D
            new, _ = est(a, b, method=cv2.RANSAC, ransacReprojThreshold=tol)
            new = None if new is None else np.vstack([new, [0, 0, 1]])
        if new is None or not _sane(new, start, centre):
            break
        m = new
    return m


def register(img: np.ndarray, plan: np.ndarray, page_mm: tuple[float, float], *, original: bool = False) -> Fit | None:
    """Where the sketch (`plan`: its 1-px lines at PX) lies in the photo; None when the writing is not found."""
    ys, xs = np.nonzero(plan)
    pts = np.stack([xs, ys], 1).astype(np.float64)
    pts = pts[:: max(1, len(pts) // 4000)]
    turns = (0,) if original else (0, 1, 2, 3)                      # the order keeps the original the way up its sketch was read
    best: Fit | None = None
    for to_flat, size, sheet in _frames(img, page_mm):
        for ink, ruling, faint in _inks(img, to_flat, size, original):
            if ink.sum() < 30:
                continue
            skel = recovery.zhang_suen(ink).astype(np.uint8)
            if not skel.any():
                continue
            near = _Nearest(skel)
            sy, sx = np.nonzero(skel)
            dots = np.stack([sx, sy], 1).astype(np.float64)
            plan_dist = cv2.distanceTransform((plan == 0).astype(np.uint8), cv2.DIST_L2, 5)
            x0, y0, x1, y1 = xs.min() - 25, ys.min() - 25, xs.max() + 25, ys.max() + 25
            for _, turn, start in _coarse(ink, plan, sheet, turns):
                m = _pull(near, pts, start)
                covered = float((near(_move(m, pts))[0] <= NEAR_MM * PX).mean())
                back = np.round(_move(np.linalg.inv(m), dots)).astype(int)
                here = back[(back[:, 0] >= max(x0, 0)) & (back[:, 1] >= max(y0, 0)) & (back[:, 0] <= min(x1, plan.shape[1] - 1))
                            & (back[:, 1] <= min(y1, plan.shape[0] - 1))]
                explained = float((plan_dist[here[:, 1], here[:, 0]] <= NEAR_MM * PX).mean()) if len(here) else 0.0
                score = 0.5 * (covered + explained)
                if best is None or score > best.score:
                    page = np.linalg.inv(m)
                    edge = int(qe.MARGIN_MM * PX) + 2                 # ink this close to the frame was dropped by `_inks`
                    clear = np.zeros_like(ink)
                    clear[edge:-edge, edge:-edge] = 255 * (1 - ruling[edge:-edge, edge:-edge])
                    on_page = [cv2.warpPerspective(x, page, plan.shape[::-1], flags=cv2.INTER_LINEAR) > 110 for x in (ink * 255, clear, faint * 255)]
                    best = Fit(score, covered, turn, page @ to_flat, on_page[0].astype(np.uint8), (~on_page[1]).astype(np.uint8),
                               on_page[2].astype(np.uint8))
        if best is not None and best.score > 0.85:                  # a sheet that fits this well needs no second look
            break
    if best is None or best.score < (MIN_ORIGINAL if original else MIN_SCORE) or (original and best.covered < MIN_COVERED):
        return None
    return best


def _hex(bgr: np.ndarray) -> str:
    return "#{2:02X}{1:02X}{0:02X}".format(*(int(v) for v in bgr))


def _colours(img: np.ndarray, line: np.ndarray, px_mm: float) -> tuple[tuple[int, int, int], np.ndarray]:
    """(the colour to draw the product's ink in, the colour of the original's own ink), read around the writing."""
    side = int(3 * px_mm) | 1
    spots = img[cv2.dilate(line, np.ones((side, side), np.uint8)) > 0].astype(np.float32)
    light = spots.mean(1)
    paper = np.median(spots[light >= np.median(light)], axis=0)
    ink = np.median(spots[light <= np.percentile(light, 4)], axis=0)

    def lab(bgr) -> np.ndarray:
        return cv2.cvtColor(np.float32([[bgr]]) / 255.0, cv2.COLOR_BGR2LAB)[0, 0]
    best = max(COLOURS, key=lambda c: min(np.linalg.norm(lab(c) - lab(paper)), np.linalg.norm(lab(c) - lab(ink))))
    return best, ink


def _photo_ink(img: np.ndarray, m: np.ndarray, size: tuple[int, int], px_mm: float, near: np.ndarray) -> np.ndarray:
    """Strength (0 to 1) of the product's ink, `m` taking its photo to the picture. Only the writing: what is far from the
    sketch (`near`: its surroundings), like the table or the line at the foot of the sheet, is left out."""
    flat = cv2.warpPerspective(img, m, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    gray = cv2.GaussianBlur(cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY), (0, 0), 0.8).astype(np.float32) + 1.0
    side = int(3 * px_mm) | 1
    paper = cv2.GaussianBlur(cv2.dilate(gray, np.ones((side, side), np.uint8)), (0, 0), 4 * px_mm)
    ink = np.clip((0.86 - gray / paper) / 0.2, 0, 1)
    n, lab, st, _ = cv2.connectedComponentsWithStats((ink > 0.5).astype(np.uint8), connectivity=8)
    touching = np.zeros(n, np.uint8)
    touching[np.unique(lab[near > 0])] = 1
    touching[0] = 0
    touching[st[:, 4] < max(4, 0.03 * px_mm * px_mm)] = 0
    return ink * cv2.dilate(touching[lab], np.ones((5, 5), np.uint8))


@dataclass
class Difference:
    """The product's writing against the original's: a second look for the technician, who decides (FR-49)."""
    verdict: str                        # PASS | NEEDS_REVIEW | FAIL, by the limits in RULES
    reasons: list[str]                  # why it is not PASS: MISSING | EXTRA | ORIGINAL_UNCLEAR
    missing_pct: float                  # share of the original's writing the product does not have
    extra_pct: float                    # share of the product's writing the original does not have
    missing: list[np.ndarray]           # the places, longest first, each its pixels (x, y) on the sketch page
    extra: list[np.ndarray]


def _places(line: np.ndarray, ink: np.ndarray, other: np.ndarray, blot_mm2: float) -> tuple[list[np.ndarray], float]:
    """(where `line`, the centre of `ink`, has none of the `other` ink near it: longest first; their share of the line in %).
    Pieces closer than JOIN_MM are one place. A dot, or the horn of a "ư" against its stem, has next to no line of its own:
    `blot_mm2` of ink with nothing near it is a place too."""
    away = cv2.distanceTransform((other == 0).astype(np.uint8), cv2.DIST_L2, 5) if other.any() else np.full(line.shape, 1e3)
    far = away > NEAR_LINE_MM * PX
    off = line & far
    _, lab, st, _ = cv2.connectedComponentsWithStats((ink > 0).astype(np.uint8) & far, connectivity=8)
    big = st[:, 4] >= blot_mm2 * PX * PX
    big[0] = False
    blots = big[lab]
    side = int(JOIN_MM * PX) | 1
    n, lab = cv2.connectedComponents(cv2.dilate((off | blots).astype(np.uint8), np.ones((side, side), np.uint8)), connectivity=8)
    length = np.bincount(lab[off], minlength=n)
    keep = (length >= PLACE_MM * PX) | (np.bincount(lab[blots], minlength=n) > 0)
    keep[0] = False
    lab = np.where(off | blots, lab, 0)
    places = [np.stack(np.nonzero(lab == i)[::-1], 1) for i in sorted(np.flatnonzero(keep), key=lambda i: -length[i])]
    return places, 100.0 * float(length[keep].sum()) / max(1, int(line.sum()))


def compare(product: Fit, original: Fit, plan: np.ndarray) -> Difference:
    """Line against line, both placed on the sketch page and only around the writing: what else the customer's photo shows is
    not counted, nor what it cannot show (under its ruling, outside its frame). A stroke is extra only where the original has not
    even pale ink (owner 2026-12-24: the thin arches of an "h" and an "n" were ringed); pale ink is never counted as missing."""
    ys, xs = np.nonzero(plan)
    edge = int(AROUND_MM * PX)
    area = np.zeros(plan.shape, bool)
    area[max(0, ys.min() - edge):ys.max() + edge + 1, max(0, xs.min() - edge):xs.max() + edge + 1] = True
    known = area & (original.unsure == 0)
    ours, theirs = (recovery.zhang_suen(f.ink).astype(bool) for f in (product, original))       # thinned whole: a cut piece thins elsewhere
    missing, lost = _places(theirs & area, original.ink * area, product.ink, BLOT_MM2)
    extra, more = _places(ours & known, product.ink * known, original.ink | original.faint, 4 * BLOT_MM2)
    reasons = ["MISSING"] * bool(missing) + ["EXTRA"] * bool(extra)
    if original.score < CLEAR_ORIGINAL:                             # stains and shadows read as ink: no verdict either way
        return Difference("NEEDS_REVIEW", [*reasons, "ORIGINAL_UNCLEAR"], lost, more, missing, extra)
    fail = lost > RULES["fail_missing_pct"] or more > RULES["fail_extra_pct"]
    return Difference("FAIL" if fail else "NEEDS_REVIEW" if reasons else "PASS", reasons, lost, more, missing, extra)


@dataclass
class Picture:
    jpeg: bytes
    product_color: str                  # #RRGGBB, for the legend
    original_color: str
    score: float                        # how well the original was matched, to choose among several
    difference: Difference


def _decode(data: bytes) -> np.ndarray:
    img = image_guard.decode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise qe.EvalError(422, "PHOTO_UNREADABLE", "Không đọc được ảnh.")
    return img


def draw(product: np.ndarray, product_to_page: np.ndarray, original: np.ndarray, original_to_page: np.ndarray,
         lines: list[np.ndarray], places: Sequence[np.ndarray] = ()) -> tuple[np.ndarray, str, str]:
    """The original with the product's ink on it. `lines`: the sketch's strokes in mm, only to know where the writing is.
    `places` (pixels of the sketch page): the differences to ring."""
    longest = max(original.shape[:2])
    k = MAX_SIDE / longest if longest > MAX_SIDE else max(1.0, 1600 / longest)
    out = cv2.resize(original, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    size = (out.shape[1], out.shape[0])
    # pixel centres: the enlarged picture starts half a pixel later than a plain k * x
    from_page = np.array([[k, 0, (k - 1) / 2], [0, k, (k - 1) / 2], [0, 0, 1.0]]) @ np.linalg.inv(original_to_page)
    to_out = from_page @ np.diag([PX, PX, 1.0])                                         # page mm -> picture px
    mid = np.concatenate(lines).mean(0)
    p = _move(to_out, mid + np.array([[0, 0], [10, 0], [0, 10]]))
    px_mm = float(np.linalg.norm(p[1] - p[0]) + np.linalg.norm(p[2] - p[0])) / 20
    line = np.zeros(out.shape[:2], np.uint8)
    for pts in lines:
        q = np.round(_move(to_out, pts)).astype(np.int32)
        if len(q) == 1:
            cv2.circle(line, tuple(int(v) for v in q[0]), max(1, int(round(0.5 * px_mm))), 255, -1)
        else:
            cv2.polylines(line, [q], False, 255, max(1, int(round(px_mm))))
    ink = _photo_ink(product, from_page @ product_to_page, size, px_mm, line)
    colour, own = _colours(out, line, px_mm) if line.any() else (COLOURS[0], np.zeros(3))
    a = (STRENGTH * ink)[..., None]
    out = np.clip(out * (1 - a) + np.array(colour, np.float32) * a, 0, 255).astype(np.uint8)
    for pts in places:
        q = _move(from_page, pts.astype(np.float64))
        c, radius = (q.min(0) + q.max(0)) / 2, np.linalg.norm(q.max(0) - q.min(0)) / 2 + 1.5 * px_mm
        for bgr, w in (((255, 255, 255), 0.5), ((0, 0, 0), 0.22)):                      # black on white: seen on any paper
            cv2.circle(out, tuple(int(round(v)) for v in c), int(round(radius)), bgr, max(1, int(round(w * px_mm))), cv2.LINE_AA)
    return out, _hex(np.array(colour)), _hex(own)


class Product:
    """The product photo with its writing found once, to be laid on one original or tried on several."""

    def __init__(self, photo: bytes, page: Page):
        page = Page(page.paper_size, list(page.strokes))
        physical_mark.strip([page])                                 # the line at the foot of the sheet is not the customer's
        self.mm = (page.width_mm, page.height_mm)
        self.img = _decode(photo)
        _, self.plan = qe.sketch_masks(page, 0.5)
        if not self.plan.any():
            raise qe.EvalError(422, "SKETCH_EMPTY", "Phác thảo không có nét nào để so sánh.")
        self.lines = [np.array(s.points, np.float64) for s in page.strokes if s.points]
        fit = register(self.img, self.plan, self.mm)
        if fit is None:
            raise qe.EvalError(422, "WRITING_NOT_MATCHED", NO_MATCH_MSG)
        self.fit = fit

    def on(self, original: bytes) -> Picture | None:
        """None when this original does not show the same writing."""
        img = _decode(original)
        fit = register(img, self.plan, self.mm, original=True)
        if fit is None:
            return None
        diff = compare(self.fit, fit, self.plan)
        rings = sorted(diff.missing + diff.extra, key=lambda p: -len(p))[:MAX_RINGS]
        out, colour, own = draw(self.img, self.fit.to_page, img, fit.to_page, self.lines, rings)
        ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 88,                       # full colour detail: thin lines keep theirs
                                             cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])
        if not ok:
            raise qe.EvalError(422, "PHOTO_UNREADABLE", "Không đọc được ảnh.")
        return Picture(buf.tobytes(), colour, own, fit.score, diff)
