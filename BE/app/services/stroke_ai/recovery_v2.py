"""OT-1 recovery v2 (docs/OT1_RECOVERY_V2_PLAN.md). Same stroke tracing as v1 (`recovery.trace`), with noise removal in front.

Done so far (R1):
  S0  LOW_RESOLUTION warning when the pen line is narrower than 2.5 px in the photo (the plan said "short side under 1,200
      px"; that fired on every narrow strip of clear writing, so R1 measures the pen width instead);
  S1  find the sheet, straighten it (perspective for a four-cornered sheet, rotation for a torn one), ink outside the sheet
      is never ink, ink that lives only in the thin band along the sheet's outline (torn fibres, edge shadow) is dropped;
  S2  illumination flattening sees only the sheet (the area outside is filled with the paper's own grey first);
  S9  when the sheet was found and its orientation matches the chosen paper, it is mapped onto the whole page (true size and
      position of the writing) instead of shrinking the writing into the margins.
R2:
  S4  printed ruling (horizontal lines, vertical margin / grid) removed, letters crossing or standing on it kept
      (`ruling.py`).
  S6 (hysteresis binarisation) was tried and dropped: +0.4 F1 on clean pages, but the faint threshold flooded fold shadows
      on the mixed family (69 -> 43 % unbounded, 58 % with growth limited to 2 px). S3 (ink colour) not done, see R2 report.
  S4 also keeps pen ink lying on a line that is clearly darker than the line itself (`ruling.DARKER`, R3).
R3:
  S1/S2 rim: ink just outside a torn sheet's mask (GrabCut misses paper next to a white backdrop: the title and date of the
      owner's letter) is used where the surroundings are paper-bright and the piece is pen-thin (`_sheet_ink`);
  S5  fold creases / long straight thin lines at any angle removed, crossings kept (`folds.py`);
  S8  tracing: working size 2,000 px (was 1,600), lighter polish (window 3, Douglas-Peucker 0.4 px), strokes mapped back
      to the photo on pixel centres.
  Not done: a separate piece classifier (S7) and stain handling; the shadow edge of a grey tear gap still traces as a thin
  line (tear family), see the R3 report.
R4:
  S10 similarity = tolerant F1 between paths and cleaned ink (`ink_f1`), region fit measured the same way; the pieces taken
      out are summarised in `geometry["noise_removed"]`. Used by the product when the Admin setting `ot1_recovery_engine` is
      "v2" (engine.generate_ot1); "v1" (default) keeps recovery.py.
2026-12-01 (owner's 22 real handwriting photos, docs/benchmarks/OT1_REAL_HANDWRITING_2026-12-01.md):
  tear gaps (`_gaps`, reason TEAR), writing in a second pen colour kept (`COLOUR_PEN_*`), the sheet taken as the photo's
  bright region when GrabCut's outline cuts the writing (`BRIGHT_RETRY`); dashed ruling and squared paper at an angle in
  folds.py, ruling angle searched +-30 degrees in ruling.py.
2026-12-09 (owner's kraft letter on a blue cutting mat, docs/benchmarks/OT1_KRAFT_2026-12-09.md): coloured paper (`tone.py`):
  ink of the sheet kept only near pen-coloured pixels (reason TONE), letters on a ruled line given back to the ruling stage,
  mottled patches of the paper's hue no tear gap, traced strokes that are not pen-coloured dropped / trimmed; the outline
  check of paper.py counts ruling outside the sheet only on paper-coloured background.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

import math

import cv2
import numpy as np

from app.core.errors import AppError
from app.services import image_guard
from app.services.handwriting_image import _apply_orientation
from app.services.stroke_ai import hand, folds as folds_mod
from app.services.stroke_ai import ink_hint as hint_mod
from app.services.stroke_ai import paper as paper_mod
from app.services.stroke_ai import recovery as v1
from app.services.stroke_ai import ruling as ruling_mod
from app.services.stroke_ai import tone as tone_mod
from app.services.stroke_ai.regions import RegionDraft, label_for
from app.services.stroke_ai.trajectory import sheet_mm, Page, Stroke

QUAD_INSET = 0.02         # a four-cornered sheet: its rectangle pulled in by this share of the short side (edge shadow)
NEAR_SHEET = 0.03         # letters clipped by the sheet mask are looked for this far outside it (share of the short side)
EDGE_BAND = 0.012         # outline band of the sheet, share of its short side (edge shadow of the envelope: ~1 %)
LOW_RES_PEN_PX = 2.5      # S0: a pen line narrower than this in the photo is hard to tell from printed ruling / paper texture
RULING = True             # S4 on (switch off to measure R1 alone)
SMOOTH_WINDOW = 3         # S8: polish of the traced paths. v1's (window 5, Douglas-Peucker 0.7 px) pulled the path off
SIMPLIFY_EPS = 0.4        # the stroke's centre: F1 +4 points, fewer sharp turns, 40 % more points (R3 report)
MAX_SIDE_PX = 2000        # S8: working resolution (v1: 1,600); 1,600 -> 2,000 gave F1 +2.3 on the benchmark
FINE_PEN_PX = 7.0         # S8b: thin writing is traced on a copy enlarged until the pen line is about this wide,
FINE_MAX = 3.0            # at most this many times,
FINE_MAX_PIXELS = 8_000_000   # and to no more pixels than this (the copy covers only the box around the ink);
                          # below FINE_MIN the copy is not worth it
FINE_MIN = 1.25
FINE_CLOSE = 0.5          # (1.0 closed the small bowls again, test) gaps up to about one original pixel across a stroke are closed on the enlarged copy
FOLDS = True              # S5 on (switch off to measure without it)
EDGE_AGAIN = True         # S1's band rule again after S4 / S5 (outline joined to the writing only by ruling)
RIM_MAX_PENS = 2.5        # rim pieces thicker than this many pen widths are the table seen through a tear gap
RIM_PAPER_TOL = 0.12      # rim ink counts only where the surroundings are not darker than the paper by more than this
COLOUR_DE = 25.0          # S3: an ink piece whose colour (Lab a, b) is this far from the pen's is print (logo, margin line)
COLOUR_MAX_SHARE = 0.15   # ... unless such pieces hold more than this share of the ink (a second pen: all kept)
COLOUR_PEN_PIECES = 8     # 2026-12-01: ... or they are WRITING in a second pen (a red title over black text, owner's photo
COLOUR_PEN_ASPECT = 4.0   # 14): at least this many pieces, their median box no longer than this many times its width,
COLOUR_PEN_WIDTH = 2.0    # their pen line within this factor of the main pen's,
COLOUR_PEN_CHROMA = 20.0  # and clearly coloured (Lab a, b this far from grey; measured: red / violet pens 38-47, tear
                          # edges, shadows, grid and a pen barrel 0-11). Print marks are few, a logo is a handful of
                          # pieces, a margin mark is a long thin bar
COLOUR_PEN_LIGHT = 0.45   # ... and nearly as dark as the main pen: their lightness at most this far from the pen's
                          # towards the paper's (red / violet pens 0.19-0.35; the brown specks along the torn edge of
                          # the owner's old yellowed page 0.52)
BLOB_PENS = 5.0           # a dark area this many pen widths thick is not written with the pen (a punch hole)
BLOB_INSIDE = 0.5         # ... and an ink piece goes when at least this share of it lies on such an area
MARK_NEAR_PENS = 3.0      # a piece too small for the speck filter stays when this close (pen widths) to a letter:
MARK_MIN_PEN_AREA = 0.3   # the dot of i, a full stop, a tone mark; and at least this many pen^2 big
BRIGHT_RETRY = True       # 2026-12-01: PAPER_EDGE_UNSURE -> try the sheet as the photo's bright region (paper.bright_mask)
GAP_PENS = 2.0            # 2026-12-01, tear gaps: a dark band at least this many pen widths thick ...
GAP_LONG = 0.25           # ... and at least this share of the image's short side long is the table seen between torn
                          # pieces (or a pen barrel, a ruler): its outline binarises as ink and was traced as a long line
GAP_DARK = 0.4            # "dark": darker than this share of the pen's own darkness (flattened image)
GAP_ELONGATED = 4.0       # ... and long and narrow: length at least this many times its mean thickness (a dense word
                          # blot is not)


def _sheet_ink(gray: np.ndarray, mask: np.ndarray, band: np.ndarray,
               grow: bool = True) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """Ink of the sheet, the grey image the rest of recovery measures darkness on, and the RIM candidates.

    1. Seeds: v1's binarisation of the image with everything outside the sheet painted in the paper's grey, so the
       background (dark wood, a backdrop) cannot move the threshold; seeds are the pieces with a pixel inside the sheet away
       from its outline (torn fibres / edge shadow along the outline are not seeds).
    2. Rim (when `grow`): the same threshold applied to the real pixels just outside the sheet mask (within `NEAR_SHEET`):
       GrabCut misses paper next to a white backdrop (the title and the date of the owner's letter). Only where the
       surroundings (grey closing, v1's flattening kernel) are not darker than the paper by more than `RIM_PAPER_TOL`: the
       table / wood around a sheet is darker, its edge and the sheet's shadow would otherwise come back as an outline
       (mixed family 86 -> 75 %). Two other rules were tried in R3 and dropped: keeping rim pieces that touch seeds before
       the ruling is removed (wood joined the letters through ruled lines) and after it (words lying wholly outside the
       mask, "cho" and "22" of the letter, were lost; folds and tear gaps still joined the outline).
    Returns (seeds, the grey image with the far background painted paper grey, rim or None); the caller joins seeds + rim."""
    paper_grey = int(np.median(gray[mask > 0])) if (mask > 0).any() else 255
    filled = gray.copy()
    filled[mask == 0] = paper_grey
    seeds = v1._binarise(filled)
    n, lab = cv2.connectedComponents(seeds, connectivity=8)
    good = np.zeros(n, bool)
    good[np.unique(lab[(seeds > 0) & (mask > 0) & (band == 0)])] = True
    good[0] = False
    seeds = (good[lab] * 255).astype(np.uint8)
    if not grow:
        return seeds, filled, None
    h, w = gray.shape
    r = max(3, int(round(NEAR_SHEET * min(h, w))))
    disc = lambda rad: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rad + 1, 2 * rad + 1))
    near = cv2.dilate(mask, disc(r))
    wide = cv2.dilate(mask, disc(2 * r))        # pieces are judged here, then cut back to `near`: a gap half inside
    t, _ = cv2.threshold(v1._flatten(filled)[mask > 0].reshape(-1, 1), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    real = gray.copy()
    real[wide == 0] = paper_grey
    k = max(15, (min(h, w) // 30) | 1)
    background = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    paperlike = background.astype(np.int16) >= (1 - RIM_PAPER_TOL) * paper_grey
    rim = ((v1._flatten(real) < t) & (wide > 0) & (mask == 0) & paperlike).astype(np.uint8) * 255
    if RIM_MAX_PENS:
        # a gap between torn pieces shows the table: the whole gap binarises as one thick piece, a letter is pen-thin
        pen = ruling_mod._pen_px(seeds) if seeds.any() else 2.0
        n, lab, st, _ = cv2.connectedComponentsWithStats(rim, connectivity=8)
        bad = np.zeros(n, bool)
        for i in range(1, n):
            x, y, bw, bh, area = st[i]
            if area < 4 * pen * pen:
                continue
            piece = (lab[y:y + bh, x:x + bw] == i).astype(np.uint8)
            bad[i] = ruling_mod._pen_px(cv2.copyMakeBorder(piece, 1, 1, 1, 1, cv2.BORDER_CONSTANT)) > RIM_MAX_PENS * pen
        rim[bad[lab]] = 0
    rim[near == 0] = 0
    real[near == 0] = paper_grey
    return seeds, real, rim


def _path_mask(strokes_px: list[np.ndarray], shape: tuple[int, int]) -> np.ndarray:
    """The traced paths drawn 1 px wide."""
    out = np.zeros(shape, np.uint8)
    for p in strokes_px:
        if len(p) >= 2:
            cv2.polylines(out, [np.round(p).astype(np.int32).reshape(-1, 1, 2)], False, 255, 1)
        elif len(p) == 1:
            x, y = np.round(p[0]).astype(int)
            if 0 <= y < shape[0] and 0 <= x < shape[1]:
                out[y, x] = 255
    return out


def _local_f1(path: np.ndarray, ink_dist: np.ndarray, ink: np.ndarray, path_dist: np.ndarray, width_px: float) -> float:
    tau = max(1.0, width_px / 2)
    pp = path > 0
    precision = float((ink_dist[pp] <= tau).mean()) if pp.any() else 0.0
    recall = float((path_dist[ink] <= width_px / 2 + tau).mean()) if ink.any() else 0.0
    return round(100 * 2 * precision * recall / (precision + recall), 2) if precision + recall else 0.0


def ink_f1(strokes_px: list[np.ndarray], ink: np.ndarray, width_px: float) -> float:
    """R4 (S10, Q1) similarity shown in the product, 0..100: F1 with a tolerance of half a pen width between the traced
    paths and the CLEANED ink. Precision = path pixels within tolerance of ink; recall = ink pixels within half a pen width +
    tolerance of a path. Without the true ink mask (the benchmark's ground truth) it only says "the strokes follow the ink
    that was kept"; how well noise was removed is measured by scripts/benchmark_ot1v2.py. Cheaper than the benchmark's
    skeleton F1 (no second thinning)."""
    path = _path_mask(strokes_px, ink.shape)
    ink_dist = cv2.distanceTransform((ink == 0).astype(np.uint8), cv2.DIST_L2, 3)
    path_dist = cv2.distanceTransform((path == 0).astype(np.uint8), cv2.DIST_L2, 3)
    return _local_f1(path, ink_dist, ink > 0, path_dist, width_px)


NOISE_MAX_PIECES = 100          # noise_removed lists at most this many pieces (the largest), the rest only counted


def noise_summary(removed: dict[str, np.ndarray], mm_per_px: float, offset_mm: tuple[float, float]) -> dict:
    """R4: the ink pieces the noise stages took out, for the Staff: per reason (RULING, FOLD, EDGE, BLOB, COLOUR) the number of pieces, and
    the largest pieces with their box in page millimetres (same frame as the strokes)."""
    ox, oy = offset_mm
    counts: dict[str, int] = {}
    pieces = []
    for reason, mask in removed.items():
        if mask is None or not mask.any():
            counts[reason] = 0
            continue
        n, _, st, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        counts[reason] = n - 1
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in st[i])
            pieces.append((area, reason, x, y, w, h))
    pieces.sort(reverse=True)
    return {"counts": counts, "pieces": [
        {"reason": r, "bbox_mm": [round(ox + x * mm_per_px, 1), round(oy + y * mm_per_px, 1),
                                  round(ox + (x + w) * mm_per_px, 1), round(oy + (y + h) * mm_per_px, 1)], "px": a}
        for a, r, x, y, w, h in pieces[:NOISE_MAX_PIECES]]}


def _anchored(ink: np.ndarray, anchor: np.ndarray) -> np.ndarray:
    """Pieces of `ink` with at least one pixel in `anchor`."""
    n, lab = cv2.connectedComponents(ink, connectivity=8)
    good = np.zeros(n, bool)
    good[np.unique(lab[(ink > 0) & (anchor > 0)])] = True
    good[0] = False
    return (good[lab] * 255).astype(np.uint8)


COLOUR_SMALL_PENS = 2.5   # 2026-12-24: a piece at most this many pen widths across is mostly soft edge, and a photo keeps colour
#                           coarser than light: the dot of an "i" on green paper is green (order 20869 lost it). Such a piece is
#                           another pen's only when its colour is far from every mixture of the pen's and the paper's


def _off_colour(ink: np.ndarray, bgr: np.ndarray) -> np.ndarray:
    """S3 (2026-11-22): ink pieces whose colour is far from the pen's. The pen's colour is the median (Lab a, b) over all
    ink pixels; a piece (connected component) is judged by its own median. On the owner's notebook letter the red margin
    marks, the pink logo and the shadow along the sheet's edge are 25-60 away, every letter under 20. Returns the pieces
    to remove (empty when they hold more than `COLOUR_MAX_SHARE` of the ink: two pens, nothing is print)."""
    out = np.zeros_like(ink)
    if not COLOUR_DE or not ink.any():
        return out
    lab = cv2.cvtColor(cv2.GaussianBlur(bgr, (3, 3), 0), cv2.COLOR_BGR2LAB)
    n, comp = cv2.connectedComponents(ink, connectivity=8)
    m = comp > 0
    idx = comp[m]
    a, b = lab[..., 1][m].astype(np.float32), lab[..., 2][m].astype(np.float32)
    pen_a, pen_b = float(np.median(a)), float(np.median(b))
    order = np.argsort(idx, kind="stable")
    idx_s, cuts = idx[order], np.flatnonzero(np.diff(idx[order])) + 1
    far = np.zeros(n, bool)
    size = np.zeros(n, np.int64)
    for ids, ga, gb in zip(np.split(idx_s, cuts), np.split(a[order], cuts), np.split(b[order], cuts)):
        size[ids[0]] = len(ids)
        far[ids[0]] = float(np.hypot(np.median(ga) - pen_a, np.median(gb) - pen_b)) > COLOUR_DE
    if far.any() and not m.all():
        paper = np.array([float(np.median(lab[..., 1][~m])) - pen_a, float(np.median(lab[..., 2][~m])) - pen_b])
        reach = COLOUR_SMALL_PENS * ruling_mod._pen_px(ink)
        for i in np.flatnonzero(far):
            ys, xs = np.nonzero(comp == i)
            if max(int(np.ptp(ys)), int(np.ptp(xs))) + 1 > reach:
                continue
            c = np.array([float(np.median(lab[ys, xs, 1])) - pen_a, float(np.median(lab[ys, xs, 2])) - pen_b])
            t = min(1.0, max(0.0, float(c @ paper) / max(float(paper @ paper), 1e-6)))
            far[i] = float(np.linalg.norm(c - t * paper)) > COLOUR_DE
    if not far.any() or size[far].sum() > COLOUR_MAX_SHARE * size.sum():
        return out
    gone = (far[comp] * 255).astype(np.uint8)
    if COLOUR_PEN_PIECES and far.sum() >= COLOUR_PEN_PIECES:
        ids = np.flatnonzero(far)
        pa = np.array([float(np.median(a[idx == i])) for i in ids])
        pb = np.array([float(np.median(b[idx == i])) for i in ids])
        chroma = float(np.hypot(np.median(pa) - 128.0, np.median(pb) - 128.0))
        if chroma < COLOUR_PEN_CHROMA:
            return gone                                      # grey or brown: shadows, tear edges, not a coloured pen
        light = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
        l_far, l_pen = float(np.median(light[gone > 0])), float(np.median(light[(ink > 0) & (gone == 0)]))
        l_paper = float(np.median(light[ink == 0]))
        if (l_far - l_pen) > COLOUR_PEN_LIGHT * max(l_paper - l_pen, 1.0):
            return gone                                      # much lighter than the pen: stains, not writing
        _, _, st, _ = cv2.connectedComponentsWithStats(gone, connectivity=8)
        long_ = np.maximum(st[1:, cv2.CC_STAT_WIDTH], st[1:, cv2.CC_STAT_HEIGHT]).astype(np.float64)
        short = np.maximum(np.minimum(st[1:, cv2.CC_STAT_WIDTH], st[1:, cv2.CC_STAT_HEIGHT]), 1).astype(np.float64)
        pen_far, pen_main = ruling_mod._pen_px(gone), ruling_mod._pen_px(ink & ~gone)
        if (float(np.median(long_ / short)) <= COLOUR_PEN_ASPECT
                and 1 / COLOUR_PEN_WIDTH <= pen_far / max(pen_main, 1e-6) <= COLOUR_PEN_WIDTH):
            return out                                       # a second pen: its writing stays
    return gone


def _remove_specks(ink: np.ndarray) -> np.ndarray:
    """v1's speck filter (a size share of the page), except that a small piece next to a letter is kept: on a book page
    photographed at 1500 x 2000 px the filter took the dots of i, the full stops and the tone marks (73 pieces under 36 px,
    owner's photo 2026-11-24). Noise far from the writing still goes."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    h, w = ink.shape
    area = stats[:, cv2.CC_STAT_AREA]
    min_area = max(6, int(0.000012 * h * w))                 # = v1._remove_specks
    keep = (area >= min_area) & (area <= 0.3 * h * w)
    keep[0] = False
    if not keep.any():
        return (keep[lab] * 255).astype(np.uint8)
    letters = (keep[lab] * 255).astype(np.uint8)
    pen = ruling_mod._pen_px(letters)
    small = ~keep & (area >= max(4.0, MARK_MIN_PEN_AREA * pen * pen))
    small[0] = False
    if small.any():
        r = max(1, int(round(MARK_NEAR_PENS * pen)))
        near = cv2.dilate(letters, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0
        hit = np.unique(lab[near & small[lab]])
        keep[hit[hit > 0]] = True
    return (keep[lab] * 255).astype(np.uint8)


def _blobs(ink: np.ndarray, bgr: np.ndarray, pen: float) -> np.ndarray:
    """Ink on a dark area far thicker than the pen (`BLOB_PENS`): a punch hole, a dark sticker, a thumb over the corner.
    Found on the photo itself (darker than half the paper's grey, still there after an opening of that size): the
    local binarisation keeps only the outline of such an area, which would be traced as a ring. Returns the ink pieces
    lying mostly on one (`BLOB_INSIDE`)."""
    out = np.zeros_like(ink)
    if not BLOB_PENS or not ink.any():
        return out
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    k = int(np.ceil(BLOB_PENS * max(pen, 1.0))) | 1
    area = cv2.morphologyEx(((gray < 0.5 * float(np.median(gray))) * 255).astype(np.uint8), cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    if not area.any():
        return out
    r = 2 * int(np.ceil(max(pen, 1.0))) + 1
    area = cv2.dilate(area, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    n, comp = cv2.connectedComponents(ink, connectivity=8)
    m = ink > 0
    inside = np.bincount(comp[m], (area[m] > 0).astype(np.float64), n) / np.maximum(np.bincount(comp[m], minlength=n), 1)
    bad = inside >= BLOB_INSIDE        # a word merely touching the area (the table seen through a tear) stays
    bad[0] = False
    return (bad[comp] * 255).astype(np.uint8)


def _gaps(ink: np.ndarray, flat: np.ndarray, pen: float, tone: tone_mod.Tone | None = None) -> np.ndarray:
    """Ink on a TEAR GAP (2026-12-01, owner's real photos and the tear family: the noise rate there was 17 % on real
    handwriting): a long narrow band, far thicker than the pen, darker than `GAP_DARK` of the pen's darkness. The local
    binarisation keeps its two edges, which were traced as a long jagged stroke. Found on the flattened image: the dark
    pixels, opened with a disc `GAP_PENS` pens across (pen strokes vanish, the band stays), pieces at least `GAP_LONG` of
    the short side long and `GAP_ELONGATED` times longer than thick. Returns the ink within half a pen of such a band
    (letters touching the gap lose only that rim; the gap shows no writing). On coloured paper (`tone`) a band of the
    paper's own hue is a darker patch of mottled kraft, not the table: kept (2026-12-09, it took the date and a word)."""
    out = np.zeros_like(ink)
    if not GAP_PENS or not ink.any():
        return out
    dark = 255 - flat
    pen_dark = float(np.median(dark[ink > 0]))
    k = int(np.ceil(GAP_PENS * max(pen, 1.0))) | 1
    band = cv2.morphologyEx(((dark > GAP_DARK * pen_dark) * 255).astype(np.uint8), cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    if not band.any():
        return out
    h, w = ink.shape
    n, lab, st, _ = cv2.connectedComponentsWithStats(band, connectivity=8)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        x, y, bw, bh, area = st[i]
        length = float(np.hypot(bw, bh))
        if length < GAP_LONG * min(h, w):
            continue
        keep[i] = length >= GAP_ELONGATED * area / length          # mean thickness = area / length
        if keep[i] and tone is not None:
            box = (slice(y, y + bh), slice(x, x + bw))
            keep[i] = not tone_mod.paper_hued(lab[box] == i, ink[box], tone.hue_off[box])
    if not keep.any():
        return out
    r = int(np.ceil(0.5 * max(pen, 1.0)))
    zone = cv2.dilate((keep[lab] * 255).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    return ink & zone


def _fine_factor(pen: float, area: int) -> float:
    """How much to enlarge the box around the ink (`area` pixels) for tracing."""
    f = min(FINE_MAX, FINE_PEN_PX / max(pen, 1.0), (FINE_MAX_PIXELS / max(area, 1)) ** 0.5)
    return f if f >= FINE_MIN else 1.0


CRISP_WEAK = 232          # `_crisp`: lighter than this is the white ground of the AI's picture (`ink_hint.LINE_WEAK`)
# how hard the narrow light spots between lines are opened, gentlest first: (a spot is narrower than this many line widths,
# at least this much lighter than what closes it in, and this light in itself). The first is used everywhere; a piece that
# does not agree with the AI's picture is done again with the next ones (`_crisp`)
CRISP_LADDER = ((1.5, 18, 150), (1.5, 10, 135), (2.5, 18, 150), (2.5, 10, 135), (3.5, 8, 120))
CRISP_CORE = 0.5          # the "core" of a piece of the AI's picture: at least this far from white to its darkest
CRISP_HOLE_MIN = 0.15     # a hole of the core counts when it is at least this many line widths across


def _core_holes(core: np.ndarray, min_area: float) -> list[np.ndarray]:
    """The enclosed white regions of `core` (bool, one piece's box with a margin), each as a bool mask."""
    n, lb, stats, _ = cv2.connectedComponentsWithStats((~core).astype(np.uint8), connectivity=4)
    edge = set(np.unique(np.concatenate([lb[0], lb[-1], lb[:, 0], lb[:, -1]])).tolist())
    return [lb == i for i in range(1, n) if i not in edge and stats[i, cv2.CC_STAT_AREA] >= min_area]


SPINE_SCALES = (0.18, 0.3, 0.42)   # blur radii the ridges are looked for at, in line widths
SPINE_MIN = 0.03                   # a ridge at least this strong (the picture's grey levels run 0 to 1),
SPINE_SHARE = 0.5                  # and at least this share of the strongest one within SPINE_NEAR pixels
SPINE_NEAR = 1.0                   # line widths


def _spine(big: np.ndarray, width: float) -> np.ndarray:
    """The middle of every dark line of a clean picture, a few pixels wide: where the picture is darker than on both
    sides across the line (the larger eigenvalue of its Hessian, the strongest of a few widths)."""
    g = big.astype(np.float32) / 255.0
    best = np.zeros(g.shape, np.float32)
    for sigma in (max(1.0, k * width) for k in SPINE_SCALES):
        b = cv2.GaussianBlur(g, (0, 0), sigma)
        xx = cv2.Sobel(b, cv2.CV_32F, 2, 0, ksize=3)
        yy = cv2.Sobel(b, cv2.CV_32F, 0, 2, ksize=3)
        xy = cv2.Sobel(b, cv2.CV_32F, 1, 1, ksize=3)
        ridge = 0.5 * (xx + yy + np.sqrt((xx - yy) ** 2 + 4.0 * xy ** 2)) * sigma ** 2
        best = np.maximum(best, ridge)
    near = max(3, int(round(SPINE_NEAR * width))) | 1
    peak = cv2.dilate(best, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (near, near)))
    return cv2.medianBlur(((best >= SPINE_SHARE * peak) & (best > SPINE_MIN)).astype(np.uint8) * 255, 3)


HALF_FROM = 13.0          # `_half`: lines at least this many pixels wide; a thinner one is mostly soft edge
HALF_REACH = 1.0          # `_half`: "the line there" is the darkest of the picture within this many line widths
HALF_FRINGE = 0.45        # ink this close to it (line widths) is the line's own soft edge; farther out, it is a line of its own
HALF_LONG = 0.8           # ... when it is at least this many line widths long
HALF_SOFT = 0.08          # the picture is softened by this many line widths first


def _rejoined(solid: np.ndarray, ink: np.ndarray, width: float) -> np.ndarray:
    """`solid` with a bridge wherever two of its parts are one line in `ink`: where a dark line turns faint, half as dark
    as the dark end is darker than the whole faint end, and the line came apart there. One bridge for each two parts, at
    the narrowest place, and only over ink."""
    n, part = cv2.connectedComponents(solid, connectivity=8)
    if n <= 2:
        return solid
    dist, near = cv2.distanceTransformWithLabels(1 - solid, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    ys, xs = np.nonzero(solid)
    at = np.zeros((int(near.max()) + 1, 2), np.int64)
    at[near[ys, xs]] = np.c_[xs, ys]
    side = part[at[near][..., 1], at[near][..., 0]]
    best: dict[tuple[int, int], tuple[float, int, int]] = {}
    for dy, dx in ((0, 1), (1, 0)):
        p = (slice(0, solid.shape[0] - dy), slice(0, solid.shape[1] - dx))
        q = (slice(dy, None), slice(dx, None))
        cost = dist[p] + dist[q]
        for y, x in zip(*np.nonzero((ink[p] > 0) & (ink[q] > 0) & (side[p] != side[q]) & (cost <= 2.5 * width))):
            a, b, c = int(near[y, x]), int(near[y + dy, x + dx]), float(cost[y, x])
            key = tuple(sorted((int(side[y, x]), int(side[y + dy, x + dx]))))
            if key not in best or c < best[key][0]:
                best[key] = (c, a, b)
    out = solid.copy()
    for _, a, b in best.values():
        line = np.zeros_like(solid)
        cv2.line(line, tuple(int(v) for v in at[a]), tuple(int(v) for v in at[b]), 1, 1)
        if bool((ink[line > 0] > 0).all()):
            cv2.line(line, tuple(int(v) for v in at[a]), tuple(int(v) for v in at[b]), 1, max(1, int(round(0.6 * width))))
            out |= line & (ink > 0)
    return out


def _half(big: np.ndarray, ink: np.ndarray, mask: np.ndarray, width: float) -> np.ndarray:
    """The lines with their edge where the picture is half as dark as the line there. `ink` takes everything off the white
    ground, the soft edge of the lines included, and that edge is ragged where the light spots were opened and the ridges
    put back: a few pixels nobody sees, but the centre line grew a twig into each lump (owner 2026-12-22, order 20817:
    marks at the feet of "n" and "m", the bottom of a "g" cut in two, the foot of an "h" pulled aside). The half-way edge
    is smooth by itself. What `ink` has beyond the soft edge of these lines, a faint hairline beside a dark stem, stays."""
    g = cv2.GaussianBlur(big, (0, 0), max(1.0, HALF_SOFT * width)).astype(np.float32)
    k = max(3, int(round(2 * HALF_REACH * width))) | 1
    darkest = cv2.erode(g, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    solid = ((g <= 255.0 - 0.5 * (255.0 - darkest)) & (mask > 0)).astype(np.uint8)
    r = max(2, int(round(HALF_FRINGE * width)))
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    beyond = ((ink > 0) & (cv2.dilate(solid, disc) == 0)).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(beyond, connectivity=8)
    far = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) >= HALF_LONG * width
    far[0] = False
    beyond = far[lab].astype(np.uint8)
    if beyond.any():
        solid |= cv2.dilate(beyond, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 3, 2 * r + 3))) & (ink > 0)
    return _rejoined(solid, ink, width) * 255


def _crisp(big: np.ndarray, zone: np.ndarray, note: dict[str, Any] | None = None,
           ghost: np.ndarray | None = None) -> np.ndarray:
    """Lines of a clean picture (dark on white, enlarged): everything off the white ground, faint grey lines included, minus
    the narrow light spots the soft edges of the lines would fill: the bowl of a small loop, the gap between two marks.

    Each piece is then CHECKED against the picture itself (owner 2026-12-19: "the AI's picture is the answer"). The dark
    core of the piece (`CRISP_CORE`) is the strictest reading of it: it shows every loop that is really open, and it is in
    as many parts as the piece can honestly be. So a piece is right when every hole of its core is open in it, and it is in
    no more parts than its core. A piece that is not right is done again, harder (`CRISP_LADDER`), and the first setting
    that makes it right is kept; when none does, the one that opens the most holes without cutting it up.
    Not checked (tried and dropped the same day): whether two marks the soft edges joined should be apart. The core is
    in many parts along any faint line, so "as many parts as the core" cut whole words up on the first real picture."""
    mask = ((big < CRISP_WEAK) & (zone > 0)).astype(np.uint8) * 255
    if ghost is not None:                                   # the almost white lines the map kept (`ink_hint.drawn`)
        mask |= ghost & ((big < 252) * 255).astype(np.uint8)
    if not mask.any():
        return mask
    width = 2.0 * float(np.percentile(cv2.distanceTransform(mask, cv2.DIST_L2, 3)[mask > 0], 90))
    soft = cv2.GaussianBlur(big, (0, 0), max(1.0, width / 6))
    spots: dict[float, np.ndarray] = {}

    def opened(setting: tuple[float, int, int], where: tuple[slice, slice]) -> np.ndarray:
        wide, lift, light = setting
        if wide not in spots:
            k = max(3, int(round(wide * width))) | 1
            spots[wide] = cv2.morphologyEx(soft, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        # only what is light in itself: the middle of a line that is merely less dark than its edges is not a hole
        return (spots[wide][where] >= lift) & (soft[where] >= light)

    whole = (slice(None), slice(None))
    out = cv2.medianBlur(mask & ~(opened(CRISP_LADDER[0], whole) * 255).astype(np.uint8), 3)
    n, lb, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    pad, redone, closed, checked = int(round(width)) + 2, 0, 0, 0
    for i in range(1, n):
        x, y, w, h = (int(stats[i, c]) for c in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        box = (slice(max(0, y - pad), y + h + pad), slice(max(0, x - pad), x + w + pad))
        piece = lb[box] == i
        darkest = float(soft[box][piece].min())
        core = piece & (soft[box] <= 255.0 - CRISP_CORE * (255.0 - darkest))
        core = np.pad(core, 1)
        holes = [m[1:-1, 1:-1] for m in _core_holes(core, (CRISP_HOLE_MIN * width) ** 2)]
        parts = cv2.connectedComponents(core.astype(np.uint8), connectivity=8)[0] - 1
        if not holes and parts <= 1:
            continue
        checked += 1

        def judge(cand: np.ndarray) -> tuple[int, bool]:
            """(holes of the core still shut, the piece is in no more parts than its core)."""
            shut = sum(1 for m in holes if not (m & ~cand).any())
            return shut, cv2.connectedComponents(cand.astype(np.uint8), connectivity=8)[0] - 1 <= max(parts, 1)

        shut, whole_ok = judge((out[box] > 0) & piece)
        if shut == 0 and whole_ok:
            continue
        best = None
        for setting in CRISP_LADDER:
            cand = cv2.medianBlur(((piece & ~opened(setting, box)) * 255).astype(np.uint8), 3) > 0
            s2, ok2 = judge(cand)
            if ok2 and cand.any() and (best is None or s2 < best[0]):
                best = (s2, cand)
                if s2 == 0:
                    break
        if best is None:                                    # every setting cut it up: the gentlest stays
            closed += shut
            continue
        if best[0] < shut or not whole_ok:
            view = out[box]
            view[piece] = 0
            view[best[1]] = 255
            redone += 1
        closed += best[0]
    if note is not None:
        note.update({"pieces_checked": checked, "pieces_redone": redone, "holes_shut": closed,
                     "line_px": round(width, 1)})
    # opening the light spots also cuts a thin line that runs beside a thick one: the hairline that climbs to the second
    # stem of a "u" (owner 2026-12-19: every "u" was in two pieces, its first stem drawn with the letter before). A
    # line, however thin, is a ridge of the picture; a gap between two lines is not. The ridges are put back
    ink = _even(out, width) | (_spine(big, width) & mask)
    return _half(big, ink, mask, width) if width >= HALF_FROM else ink


FOLLOW_FINE = 2.0         # a followed map is traced on a copy this much enlarged (as far as FINE_MAX_PIXELS allows): at 1.5 the
                          # small letters of order 20752 (12 px high) lost their bowls and humps; at 3 every line broke into more paths (2026-12-19)
# owner 2026-12-21: paths are split, the pen put down and the points spaced as before the AI picture came in (2026-12-10): the robot wrote those well. Joining (3.5 / 9 line widths) sent the pen back over its own line, 266 times on order 20778
DESKEW_MIN = 3.0          # with an AI picture the page is turned only when it lies at least this crooked (degrees). Handwritten
#                           lines are not parallel: turned by 2 degrees to level the second line, the first one, level in the
#                           customer's letter, climbed (owner 2026-12-24, order 20869)
FOLLOW_REJOIN = 0.0       # the pen goes back over a line up to this many pen widths rather than lift (`v1._rejoin`);
                          # on 1 500 real letters (UJI) the number of paths matches the writer's strokes most often here
# owner 2026-12-21: off with FOLLOW_REJOIN
FOLLOW_REJOIN_TIP = 0.0   # ... and up to this many along a line that ends in a free tip: a stem as tall as the small
                          # letters (the count on UJI is the same from 3.5 to 9; cursive stems need the longer one)
NO_BACK = 120.0           # a join that turns the pen more than this many degrees (back over the line just drawn) is not made
                          # (`v1._rejoin(max_turn=...)`, owner 2026-12-21: the robot writes such turns badly; 0 = as before)
FOLLOW_UNHOOK = True      # a followed map: the foot of a stem goes straight down instead of into the blot the resting pen left
                          # (owner 2026-12-22: "m and n end in a hook turned inwards"; `v1._unhook`), and pinhole rings go
FOLLOW_LOOK = 1.3         # ... and where lines meet, which one goes on is read over this many line widths. It was, while paths
                          # were joined; without joining it had fallen back to ten pixels of a line sixteen wide
FOLLOW_FAR = True         # ... and past the junction when that leaves two ways nearly as straight; the line that goes on goes on
                          # straight (owner 2026-12-23: stem of an "a" in three crooked pieces; `v1._heading`, `v1._through`)
TIPS = 1.5                # an end is drawn on to the tip of its line, at most this many line widths (`v1._to_tips`)
# owner 2026-12-21: off as for a followed map (was 3.5)
OWN_REJOIN = 0.0          # the recovery's own ink (no AI picture): the pen goes back over a line this many widths rather than lift
                          # (order 20757, a 620 px letter: 1,088 paths -> 667, the same similarity)
FOLLOW_EDGE = 0.2         # `_even`: the edge of a followed line is evened over this share of the line's width
FOLLOW_SMOOTH = 0.6       # a followed path is averaged over this share of the line's width (odd, at least 5 points)
FOLLOW_COVERED = 0.6      # a short twig whose tip lies this close (line widths) to another line is dropped (`v1._prune_covered`)
# owner 2026-12-21: the value of before (SIMPLIFY_EPS): 2.4 points a millimetre on order 20778 instead of 3.9, the same number of corners; above 0.6 curves break into straight pieces
FOLLOW_EPS = 0.4         # (0.6 left 9 points a stroke: curves came out as a few straight pieces, owner 2026-12-19)


def _even(out: np.ndarray, width: float) -> np.ndarray:
    """The ragged edge of lines cut out of an enlarged, soft picture, evened: their centre line then runs straight where
    the line is straight (the ragged edge made straight strokes snake, owner 2026-12-19). The holes that were open stay
    open and no two pieces are joined: only pixels of the piece's own outline move."""
    bg = (out == 0).astype(np.uint8)
    sm = ((cv2.GaussianBlur(out, (0, 0), max(1.0, FOLLOW_EDGE * width)) > 127) * 255).astype(np.uint8)
    n, lb = cv2.connectedComponents(bg, connectivity=4)
    edge = set(np.unique(np.concatenate([lb[0], lb[-1], lb[:, 0], lb[:, -1]])).tolist())
    holes = np.isin(lb, [i for i in range(1, n) if i not in edge]) & (bg > 0)
    core = cv2.erode(holes.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    sm[core | (holes & (sm == 0))] = 0                      # an open hole keeps at least its middle
    # never join what was apart: a pixel the evening added may only touch the piece it grew from
    n0 = cv2.connectedComponents(out, connectivity=8)[0]
    if cv2.connectedComponents(sm, connectivity=8)[0] < n0:
        return out
    return sm


def _fine_ink(ink: np.ndarray, gray: np.ndarray, f: float, noise: np.ndarray | None = None,
              faint: np.ndarray | None = None, as_is: bool = False,
              note: dict[str, Any] | None = None) -> np.ndarray:
    """The cleaned `ink` redrawn `f` times larger: the enlarged grey sheet binarised like the page was (v1's flattening
    and two thresholds), kept within one (original) pixel of the cleaned ink and off the pixels the noise stages removed. A cleaned piece the enlarged copy does not see at all is kept as it
    was, enlarged."""
    h, w = ink.shape
    size = (int(round(w * f)), int(round(h * f)))
    if as_is:
        # the lines of the AI's map, followed (`ink_hint._follow`). `gray` is the AI's own picture here: enlarged and cut
        # where its lines are darkest, so that a small loop stays open and two marks close together stay apart (a plain
        # threshold on the soft edges filled the bowl of an "e" and joined a hat to its tone mark, owner 2026-12-19)
        zone = cv2.resize(cv2.dilate(ink, np.ones((3, 3), np.uint8)), size, interpolation=cv2.INTER_NEAREST)
        big = cv2.resize(gray, size, interpolation=cv2.INTER_CUBIC)
        out = _crisp(big, zone, note, cv2.resize(ink, size, interpolation=cv2.INTER_NEAREST))
        n, comp = cv2.connectedComponents(cv2.resize(ink, size, interpolation=cv2.INTER_NEAREST), connectivity=8)
        seen = np.zeros(n, bool)
        seen[np.unique(comp[out > 0])] = True
        seen[0] = True
        return out | ((~seen[comp]) * 255).astype(np.uint8)
    near = cv2.dilate(ink, np.ones((3, 3), np.uint8))
    if noise is not None:
        near &= ~noise                                      # what the stages took out next to a letter stays out
    near = cv2.resize(near, size, interpolation=cv2.INTER_NEAREST)
    out = v1._binarise(cv2.resize(gray, size, interpolation=cv2.INTER_CUBIC)) & near
    if FINE_CLOSE:
        # a stroke crossing a removed line: the line's pixels stay out, which leaves a hairline gap across the stroke
        k = 2 * int(round(FINE_CLOSE * f)) + 1
        out = cv2.morphologyEx(out, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    big = cv2.resize(ink, size, interpolation=cv2.INTER_NEAREST)
    if faint is not None:
        # ink found below the page's own threshold (the AI's map, `ink_hint.py`): the two thresholds above cannot see it
        # on the enlarged copy either, so it is kept as it was found
        out |= cv2.resize(faint & ink, size, interpolation=cv2.INTER_NEAREST)
    n, comp = cv2.connectedComponents(big, connectivity=8)
    seen = np.zeros(n, bool)
    seen[np.unique(comp[out > 0])] = True
    seen[0] = True
    return out | ((~seen[comp]) * 255).astype(np.uint8)


STUB_HIGH_PENS = 1.6      # `_line_stubs`: a piece at most this many pen widths high (min 4 px)
STUB_LONG_PENS = 10.0     # ... and this many long,
STUB_RUN = 4.0            # lying on a dark line of the photo that runs at least this many times the piece's own length
STUB_RUN_PENS = 25.0      # ... and this many pen widths, both ways together
STUB_DARK = 0.5           # "dark line": at least this share of the piece's own darkness


def _line_stubs(ink: np.ndarray, flat: np.ndarray, pen: float) -> np.ndarray:
    """uint8 0/255: small flat pieces of `ink` that are a stretch of a printed ruled line (ink told by darkness near the
    pen's colour, `tone.dark_ink`: the colour gate lets a few pixels of the line beside a word through, and what the
    ruling stage leaves of them is a dash). A written dash ends where it ends; a stub goes on, as dark, far to both sides
    in the photo."""
    out = np.zeros_like(ink)
    n, lb, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    dark = 255 - flat
    h, w = ink.shape
    for i in range(1, n):
        x, y, bw, bh, _ = stats[i]
        if bh > max(4, STUB_HIGH_PENS * pen) or bw > STUB_LONG_PENS * pen or bw < bh:
            continue
        own = float(np.median(dark[lb == i]))
        row = dark[max(y - 1, 0):min(y + bh + 1, h)].max(axis=0) >= STUB_DARK * own
        gap = max(3, int(pen))
        run = bw
        for step in (-1, 1):
            k, miss = (x - 1 if step < 0 else x + bw), 0
            while 0 <= k < w and miss <= gap:
                miss = 0 if row[k] else miss + 1
                run += 1
                k += step
        if run >= max(STUB_RUN * bw, STUB_RUN_PENS * pen):
            out[lb == i] = 255
    return out


# 2026-12-01 (Render "exceeded memory limit", 512 MB instance): one recovery of a 12 MP phone photo needs ~175 MB of image
# arrays on top of the ~200 MB app; two at once (a customer rotating a photo while a Staff redraws) went over. Recoveries
# in one process run one at a time; the others wait (a few seconds each).
_ONE_AT_A_TIME = threading.Lock()


class RecoveryBusy(Exception):
    """`recover_page(wait=False)` found another recovery running (2026-12-10, QuangLee `c9b8cc0`: a photo's upload waited a
    minute or more behind a restoration; the upload only wanted a character count)."""


@dataclass(frozen=True)
class Options:
    """Which of the recovery's own stages run (2026-12-19, `ai_guide.py`: what an AI said about the photo chooses between
    them and its reading of the words judges the results; it never draws). The defaults are the recovery as it is without
    any advice; every other value only switches a stage OFF, so no new way of finding ink comes with it."""
    sheet: str = "auto"       # "full": the whole photo is the sheet, no outline looked for (a coloured sheet filling the photo)
    tone: str = "auto"        # "off": ink never told by the pen's colour (white paper taken for coloured); "dark": on
                              # coloured paper the ink is told by the pen's own darkness near its colour (`tone.dark_ink`:
                              # mottled paper whose lightness ink is a speckled blob around every letter)
    ruling: bool = True       # False: no printed ruling removed (plain paper: long strokes are not ruling)
    folds: bool = True        # False: no creases removed (a flat sheet: long straight strokes are not creases)
    ink: str = "auto"         # "ai": the AI's clean picture of the writing is used as a map (`ink_hint.py`; needs the
                              # picture, `recover_page(ink_hint=...)`: without one this is the recovery as it is)

    feet: bool = True         # False: sharp turns are not drawn out to their point (2026-12-20). Only the letter count
                              # asks for it (`char_estimate.py`): it is calibrated on the length of the strokes as they
                              # were, and a foot drawn out and back adds length without adding a letter

    def summary(self) -> dict[str, Any]:
        out = {"sheet": self.sheet, "tone": self.tone, "ruling": self.ruling, "folds": self.folds}
        return {**out, "ink": self.ink} if self.ink != "auto" else out


DEFAULT = Options()


DOT_MIN = 0.35            # `_dots`: a piece at least this many line widths across (by area) is a dot, not a speck
DOT_LONG = 2.5            # `_is_dot`: a dot is at most this many line widths long,
DOT_ROUND = 1.55          # ... and this many times as long as wide,
DOT_UNDER = 2.2           # ... or this many when it lies under a letter: no accent does, only the dot of "ọ", of "?" and "!".
                          # Above a letter a longer piece may be the short accent of a heavy pen, which looks the same
DOT_SOLID = 0.95          # ... filling its outline this far (a hat, a hook, a small "c" or "r" do not)
DOT_FULL = 0.88           # ... and as thick as it is wide
DOT_WIDE = 0.75           # ... which is at least this many line widths: a thinner one is a bit of a broken line
DOT_ABOVE = 6.0           # "under a letter": ink above it within this many line widths,
DOT_BELOW = 4.0           # ... and none below it within this many


def _is_dot(ink: np.ndarray, piece: np.ndarray, x: int, y: int, width: float) -> bool:
    """`piece` (0/1, its own box, at `x`, `y` of `ink`) is a dot, however the pen or the AI's picture smeared it. Measured
    2026-12-23 on 198 small pieces of 16 stored orders. Size alone is no answer: beside a large title the letters and the
    accents of the small print are no longer than its dots."""
    h, w = piece.shape
    ys, xs = np.nonzero(piece)
    points = np.c_[xs, ys].astype(np.float32)
    long, wide = sorted((v + 1.0 for v in cv2.minAreaRect(points)[1]), reverse=True)
    if long > DOT_LONG * width or long > DOT_UNDER * wide or wide < DOT_WIDE * width:
        return False
    outline = cv2.contourArea(cv2.convexHull(points)) + 1.0 + 0.5 * (long + wide)
    thick = 2.0 * float(cv2.distanceTransform(np.pad(piece, 2), cv2.DIST_L2, 5).max())
    if len(xs) < DOT_SOLID * outline or thick < DOT_FULL * wide:
        return False
    if long <= DOT_ROUND * wide:
        return True
    side = slice(max(0, x - int(round(width))), x + w + int(round(width)))              # a "?" does not end right above its dot
    above = ink[max(0, y - int(round(DOT_ABOVE * width))):y, side]
    below = ink[y + h:y + h + int(round(DOT_BELOW * width)), side]
    return int((above > 0).sum()) > len(xs) and not below.any()


def _dots(ink: np.ndarray, strokes: list, comp_of: list, width: float) -> tuple[list, list]:
    """A round piece of ink has no centre line, so the tracer gives it no path: the dot under "ạ", the dot of "i", a full
    stop (order 20752, 2026-12-19: every dot of the page was missing). Each such piece gets a touch of the pen. A dot that
    is a little long does get a path, and was written as a dash: that path goes, and the touch takes its place."""
    n, lab, stats, cent = cv2.connectedComponentsWithStats(ink, connectivity=8)
    dot = np.zeros(n, bool)
    for k in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[k])
        if max(w, h) <= DOT_LONG * width + 1 and area >= (DOT_MIN * width) ** 2:
            dot[k] = _is_dot(ink, (lab[y:y + h, x:x + w] == k).astype(np.uint8), x, y, width)
    seen = np.zeros(n, bool)
    left = []
    for i, p in enumerate(strokes):
        q = np.round(np.asarray(p)).astype(int)
        on = lab[np.clip(q[:, 1], 0, ink.shape[0] - 1), np.clip(q[:, 0], 0, ink.shape[1] - 1)]
        on = on[on > 0]
        if len(on) and dot[np.bincount(on).argmax()]:
            continue
        seen[on] = True
        left.append(i)
    strokes, comp_of = [strokes[i] for i in left], [comp_of[i] for i in left]
    nxt = max(comp_of, default=-1) + 1
    for k in range(1, n):
        if not seen[k] and stats[k, cv2.CC_STAT_AREA] >= (DOT_MIN * width) ** 2:
            c = cent[k]
            strokes.append(np.array([[c[0] - 0.25 * width, c[1]], [c[0] + 0.25 * width, c[1]]]))
            comp_of.append(nxt)
            nxt += 1
    return strokes, comp_of


FOLLOW_SPUR = 0.5         # a followed map: twigs down to this many line widths are kept (`v1.trace(spur=...)`)
FOLLOW_CORNERS = 2.5      # ... and a sharp turn is drawn out to its point when ink goes on up to this far (`_to_corners`)
OWN_SPUR = 1.2                                                    # the recovery's own ink (no AI picture): twigs as before (a photo's ink has rough edges),
OWN_CORNERS = 2.5         # ... sharp turns drawn out to their point like a followed map
CRUMB_LEN = 1.0           # `_crumbs`: a path shorter than this many line widths is a crumb when it is
CRUMB_AREA = 0.5          # ... on a piece of ink smaller than this many line widths squared (a speck), or beside other paths


def _crumbs(ink: np.ndarray, strokes: list, comp_of: list, width: float, note: dict | None = None) -> tuple[list, list]:
    """Paths that are no stroke of the pen (owner 2026-12-20, order 20758: 46 of 502 paths were under 3 px of the photo).
    Two kinds, both shorter than a line is wide: the path of a speck (a piece of ink far smaller than a dot: the dots of
    that page measured 1.2 line widths squared and more, the specks 0.04 to 0.28), and a stub left beside the strokes of
    a larger piece (a twig of the centre line, or a pixel off the ink). A dot, an accent and a comma are pieces of their
    own at least as large as a dot, so they stay."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    h, w = ink.shape
    mids, lens = [], []
    for p in strokes:
        p = np.asarray(p, float)
        x, y = np.round(p[len(p) // 2]).astype(int)
        mids.append(int(lab[min(max(y, 0), h - 1), min(max(x, 0), w - 1)]))
        lens.append(float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()))
    paths = np.bincount(mids, minlength=n)
    keep = []
    for i, (k, length) in enumerate(zip(mids, lens)):
        crumb = length < CRUMB_LEN * width and (
            k == 0 or paths[k] > 1 or stats[k, cv2.CC_STAT_AREA] < CRUMB_AREA * width * width)
        if not crumb:
            keep.append(i)
    if note is not None:
        note["crumbs_dropped"] = len(strokes) - len(keep)
    if not keep:                                            # never an empty page for the sake of tidiness
        return strokes, comp_of
    return [strokes[i] for i in keep], [comp_of[i] for i in keep]


def _writing_order(strokes: list[np.ndarray], comp_of: list[int]) -> list[tuple[int, str, int]]:
    """`v1._reading_order` for a followed map, closer to the order of the hand (owner 2026-12-19: "finish the o, then
    the a"; seen on order 20710: the hat of an "Â" written before the whole line, a "g" after the two words that follow
    it, an "o" begun after its "a"). Same result shape: [(stroke, 'base' | 'mark', word)], a word's strokes together.
      - the line of a piece is where most of its ink is (median height), not the middle of its box: a "g" hangs low;
      - a small piece wholly over or under the body of a larger one is a mark of that word, however wide (a hat);
      - in a word the strokes go from left to right by where their ink is, so one letter is done before the next."""
    comps: dict[int, list[int]] = {}
    for i, c in enumerate(comp_of):
        comps.setdefault(c, []).append(i)
    pts = {c: np.concatenate([strokes[i] for i in idx]) for c, idx in comps.items()}
    boxes = {c: (p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()) for c, p in pts.items()}
    heights = sorted(b[3] - b[1] for b in boxes.values())
    ref_h = max(heights[int(0.75 * (len(heights) - 1))], 4.0)
    tall = {c: (b[3] - b[1]) >= 0.35 * ref_h for c, b in boxes.items()}
    mid = {c: float(np.median(pts[c][:, 1])) for c in boxes}
    area = {c: (b[2] - b[0]) * (b[3] - b[1]) for c, b in boxes.items()}

    def rides(c: int) -> bool:
        """Small, and wholly over or under the body of a larger piece it shares its width with: a mark."""
        b = boxes[c]
        if b[3] - b[1] >= 0.6 * ref_h:
            return False
        for o, ob in boxes.items():
            if o == c or area[o] <= area[c] or min(b[2], ob[2]) - max(b[0], ob[0]) <= 0.3 * (b[2] - b[0]):
                continue
            if (b[3] < mid[o] and ob[1] - b[3] < 0.5 * ref_h) or (b[1] > mid[o] and b[1] - ob[3] > -0.1 * ref_h
                                                                  and b[1] - ob[3] < 0.5 * ref_h):
                return True
        return False

    is_base = {c: (tall[c] or (b[2] - b[0]) >= 0.8 * ref_h) and not rides(c) for c, b in boxes.items()}
    if not any(is_base.values()):
        is_base = {c: True for c in boxes}
    lines: list[list[int]] = []
    line_cy: list[float] = []
    for c in sorted((c for c in boxes if is_base[c]), key=lambda c: -(boxes[c][2] - boxes[c][0])):     # words first
        for li, ly in enumerate(line_cy):
            if abs(mid[c] - ly) < 0.6 * ref_h:
                lines[li].append(c)
                break
        else:
            lines.append([c])
            line_cy.append(mid[c])
    wide = [sum(boxes[c][2] - boxes[c][0] for c in ln) for ln in lines]
    real = [li for li in range(len(lines)) if wide[li] >= 3 * ref_h] or list(range(len(lines)))
    for li in range(len(lines)):                            # a few small pieces are no line: they go with the nearest one
        if li not in real:
            lines[min(real, key=lambda r: abs(line_cy[r] - line_cy[li]))] += lines[li]
            lines[li] = []
    words: list[list[int]] = []
    for li in sorted(range(len(lines)), key=lambda i: line_cy[i]):
        cur: list[int] = []
        right = -1e9
        for c in sorted(lines[li], key=lambda c: boxes[c][0]):
            if cur and boxes[c][0] - right > 0.45 * ref_h:
                words.append(cur)
                cur = []
            cur.append(c)
            right = max(right, boxes[c][2])
        if cur:
            words.append(cur)
    owner = {c: wi for wi, w in enumerate(words) for c in w}
    foot = {c: v1._foot([strokes[i] for i in comps[c]]) for c in owner}
    word_marks: dict[int, list[int]] = {wi: [] for wi in range(len(words))}
    for c in boxes:
        if is_base[c]:
            continue
        mx, my = (boxes[c][0] + boxes[c][2]) / 2, (boxes[c][1] + boxes[c][3]) / 2

        def dist(b: int) -> float:
            x0, y0, x1, y1 = boxes[b]
            y1 = v1._bottom(my, foot[b], y1, ref_h)
            return math.hypot(max(x0 - mx, 0.0, mx - x1), max(y0 - my, 0.0, 2.0 * (my - y1)))   # marks sit above

        word_marks[owner[min(owner, key=dist)]].append(c)

    def where(i: int) -> float:
        return float(np.median(strokes[i][:, 0]))

    order: list[tuple[int, str, int]] = []
    for wi, w in enumerate(words):
        order += [(i, "base", wi) for i in sorted((i for c in w for i in comps[c]), key=where)]
        order += [(i, "mark", wi) for i in sorted((i for c in word_marks[wi] for i in comps[c]), key=where)]
    return order


def recover_page(data: bytes, *, paper_size: str, rotation_deg: int = 0, crop_box: dict[str, Any] | None = None,
                 margin_mm: float = 10.0, wait: bool = True,
                 options: Options | None = None, ink_hint: bytes | None = None) -> tuple[Page, v1.RecoveryStats, dict]:
    """Like `recovery.recover_page`; the third value describes the geometry (benchmark: map strokes back to the photo).
    `wait=False`: raise `RecoveryBusy` at once when another recovery holds the lock instead of queueing behind it.
    `options`: stages switched off (`Options`); None = the recovery as measured. `ink_hint`: the AI's clean picture of
    the writing (PNG / JPEG, the frame of the oriented photo), used only with `Options(ink="ai")`."""
    if not _ONE_AT_A_TIME.acquire(blocking=wait):
        raise RecoveryBusy
    try:
        return _recover_page(data, paper_size=paper_size, rotation_deg=rotation_deg, crop_box=crop_box, margin_mm=margin_mm,
                             opts=options or DEFAULT, ink_hint=ink_hint)
    finally:
        _ONE_AT_A_TIME.release()


def _recover_page(data: bytes, *, paper_size: str, rotation_deg: int, crop_box: dict[str, Any] | None,
                  margin_mm: float, opts: Options = DEFAULT,
                  ink_hint: bytes | None = None) -> tuple[Page, v1.RecoveryStats, dict]:
    img = image_guard.decode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh. Vui lòng tải lại file jpg/png.")
    img = _apply_orientation(img, rotation_deg, crop_box)
    warnings: list[str] = []
    # the AI's map, carried through every change of frame the photo goes through below
    hint = (hint_mod.load(ink_hint, img.shape[:2], MAX_SIDE_PX / max(img.shape[:2])) if opts.ink == "ai" else None)
    # a picture larger than the photo: the page is worked at the picture's size (the photo enlarged to it), so the lines
    # the AI drew are traced with all their detail. `up` = picture pixels per photo pixel
    up = 1.0 if hint is None else hint.shape[1] / img.shape[1]
    to_hint = np.diag([up, up, 1.0])
    hint_info = {"status": "UNREADABLE"} if opts.ink == "ai" and ink_hint and hint is None else None
    map_added = None                                        # the faint ink the map pointed at and the photo showed
    map_grey = None                                         # the AI's picture as placed on the page, when it is followed

    # S1: the sheet, found on the photo at full size and straightened from it, THEN reduced to MAX_SIDE_PX: the writing keeps
    # all the photo's pixels instead of sharing them with the table around the sheet
    found = paper_mod.find_paper(img) if opts.sheet != "full" else None
    cut = paper_mod.cut_letters(img, found.mask) if found is not None else 0
    if found is not None and cut >= paper_mod.CUT_LETTERS and BRIGHT_RETRY:
        # GrabCut's outline runs through the writing: the sheet as the bright region instead, when that cuts fewer letters
        # and covers at least as much (2026-12-01, a letter with dim corners on a dark cloth)
        alt = paper_mod.bright_mask(img)
        if alt is not None and (alt > 0).sum() >= (found.mask > 0).sum():
            alt_cut = paper_mod.cut_letters(img, alt)
            if alt_cut < cut:
                retry = paper_mod.find_paper(img, alt)
                if retry is not None:
                    found, cut = retry, alt_cut
    if found is not None and cut >= paper_mod.CUT_LETTERS:
        # the outline runs through words: part of the sheet may have been taken for background (shade, a picture printed
        # on the page). Not decided here (a torn letter cuts a few too): the customer is asked to crop to the sheet
        warnings.append("PAPER_EDGE_UNSURE")
    if found is not None:
        w0, h0 = found.size
        sc = min(up, MAX_SIDE_PX / max(w0, h0))
        homography = np.diag([sc, sc, 1.0]) @ found.homography
        w, h = max(8, int(round(w0 * sc))), max(8, int(round(h0 * sc)))
        if found.method == "quad":
            # four clear corners: the sheet is exactly this rectangle after straightening; GrabCut's outline runs a few
            # pixels into the shadow around an envelope, so the rectangle (pulled in a little) replaces it
            x, y, iw, ih = (v * sc for v in found.inner)
            inset = QUAD_INSET * min(iw, ih)
            mask = np.zeros((h, w), np.uint8)
            cv2.rectangle(mask, (int(round(x + inset)), int(round(y + inset))),
                          (int(round(x + iw - 1 - inset)), int(round(y + ih - 1 - inset))), 255, cv2.FILLED)
        else:
            mask = cv2.warpPerspective(found.mask, homography, (w, h), flags=cv2.INTER_NEAREST)
        img = cv2.warpPerspective(img, homography, (w, h), flags=cv2.INTER_AREA if sc < 1 else cv2.INTER_CUBIC if sc > 1
                                  else cv2.INTER_LINEAR, borderValue=(255, 255, 255))
        if hint is not None:
            hint = cv2.warpPerspective(hint, homography @ np.linalg.inv(to_hint), (w, h), flags=cv2.INTER_LINEAR,
                                       borderValue=255)
        geo_scale = 1.0
    else:
        sc = min(up, MAX_SIDE_PX / max(img.shape[:2]))
        if sc != 1:
            img = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_CUBIC)
        h, w = img.shape[:2]
        if hint is not None and hint.shape[:2] != (h, w):
            hint = cv2.resize(hint, (w, h), interpolation=cv2.INTER_AREA)
        mask = np.full((h, w), 255, np.uint8)
        homography = np.eye(3)
        geo_scale = sc

    # S2: flatten the sheet only
    anchor = None                                           # where a piece of ink must have a pixel to stay
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if found is not None and found.method == "quad":
        ink, gray, _ = _sheet_ink(gray, mask, np.zeros_like(mask), grow=False)
    elif found is not None:
        band = paper_mod.edge_band(mask, max(3, int(round(EDGE_BAND * min(h, w)))))
        ink, gray, rim = _sheet_ink(gray, mask, band)
        ink = ink | rim
        anchor = ((mask > 0) & (band == 0) | (rim > 0)).astype(np.uint8) * 255
    else:
        ink = v1._binarise(gray)
    # coloured paper (kraft): where the ink is, from the pen's colour; its shape still from lightness (tone.py)
    tone = tone_mod.find(img, mask, ink) if found is not None and opts.tone != "off" else None
    tone_cut = None
    by_dark = None
    if tone is not None and opts.tone == "dark":
        by_dark = tone_mod.dark_ink(v1._flatten(gray), tone)
    if by_dark is not None:
        tone_cut = ink & ~by_dark
        ink = by_dark
    elif tone is not None:
        allowed = tone_mod.gate(tone)
        tone_cut = ink & ~allowed
        ink = ink & allowed
    ink = _remove_specks(ink)
    level, angle = v1._deskew(ink)
    if hint is not None and abs(angle) < DESKEW_MIN:
        angle = 0.0
    if angle:
        ink = level
    flat = v1._flatten(gray)
    if angle:
        rot = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        flat = cv2.warpAffine(flat, rot, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)
        img = cv2.warpAffine(img, rot, (w, h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))
        gray = cv2.warpAffine(gray, rot, (w, h), flags=cv2.INTER_LINEAR, borderValue=int(np.median(gray)))
        if anchor is not None:
            anchor = cv2.warpAffine(anchor, rot, (w, h), flags=cv2.INTER_NEAREST)
        if hint is not None:
            hint = cv2.warpAffine(hint, rot, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)
        if tone is not None:
            tone = tone_mod.rotate(tone, rot, (w, h))
            tone_cut = cv2.warpAffine(tone_cut, rot, (w, h), flags=cv2.INTER_NEAREST)
    removed: dict[str, np.ndarray] = {}                     # R4: what each stage took out (for `noise_removed`)
    if tone_cut is not None:
        removed["TONE"] = tone_cut
    ruling = None
    if RULING and opts.ruling:                              # S4: printed ruling out, crossings kept
        ink, ruling = ruling_mod.remove_ruling(ink, flat)
        if tone is not None:                                # a letter standing on a ruled line: its pen-coloured part back
            back = tone_mod.restore(ruling.removed, tone, weak=by_dark is not None)
            ink = ink | back
            ruling.removed = ruling.removed & ~back
        if by_dark is not None:                             # a stub of a ruled line left beside a word
            stubs = _line_stubs(ink, flat, ruling_mod._pen_px(ink))
            ink = ink & ~stubs
            ruling.removed = ruling.removed | stubs
        removed["RULING"] = ruling.removed
    if hint is not None:                                    # the AI points, the photo is the witness (`ink_hint.py`)
        ink, dropped, map_added, hint_info = hint_mod.apply(ink, flat, hint, ruling_mod._pen_px(ink), gray)
        map_grey = hint_info.pop("grey", None)
        if dropped is not None:
            removed["AI_MAP"] = dropped
    mapped = hint_info is not None and hint_info.get("status") == "USED"
    if FOLDS and opts.folds:                                # S5: creases / long straight lines at any angle
        ink, removed["FOLD"], _ = folds_mod.remove_folds(ink, ruling_mod._pen_px(ink), 255 - flat)
    if anchor is not None and EDGE_AGAIN:
        # the band rule of S1 again, now that ruling and creases are gone: outline shadow joined to the writing only through
        # a ruled line (the owner's letter, R3) is a piece of its own and is dropped
        before = ink
        ink = _anchored(ink, anchor)
        removed["EDGE"] = before & ~ink
    removed["BLOB"] = _blobs(ink, img, ruling_mod._pen_px(ink))  # punch holes and other pieces far thicker than the pen
    ink = ink & ~removed["BLOB"]
    removed["TEAR"] = _gaps(ink, flat, ruling_mod._pen_px(ink), tone)  # the table seen through a tear (2026-12-01)
    ink = ink & ~removed["TEAR"]
    removed["COLOUR"] = _off_colour(ink, img)             # S3: print in another colour than the pen (logo, margin marks)
    ink = ink & ~removed["COLOUR"]
    ink = _remove_specks(ink)
    if not ink.any():
        raise AppError(422, "NO_STROKES_FOUND", "Không tìm thấy nét chữ trong ảnh. Hãy kiểm tra độ tương phản.")

    pen_now = ruling_mod._pen_px(ink)
    pad = int(3 * pen_now) + 8                              # the box around the ink: a page with two lines of small writing
    bx, by, bw, bh = cv2.boundingRect(ink)                  # is enlarged as much as a small photo of them would be
    bx0, by0, bx1, by1 = max(bx - pad, 0), max(by - pad, 0), min(bx + bw + pad, w), min(by + bh + pad, h)
    fine = _fine_factor(pen_now, (bx1 - bx0) * (by1 - by0))
    if map_grey is not None:
        # a followed map is always traced on the enlarged copy of the AI's picture (its own lines, `_crisp`), whatever the
        # pen width measured on the map says
        fine = max(fine, min(FOLLOW_FINE, (FINE_MAX_PIXELS / max((bx1 - bx0) * (by1 - by0), 1)) ** 0.5))
    if fine > 1:
        noise = np.zeros_like(ink)
        for mask in removed.values():
            noise |= mask
        # S8b: a pen line 2-3 px wide (a small photo) closes the bowls of o / a / b and merges neighbouring strokes when
        # binarised, and its skeleton is a staircase. The cleaned ink stays the judge of WHERE ink is; its shape is taken
        # from an enlarged copy of the sheet
        box = (slice(by0, by1), slice(bx0, bx1))
        traced = _fine_ink(ink[box], (gray if map_grey is None else map_grey)[box], fine, noise[box],
                      None if map_added is None else map_added[box], as_is=map_grey is not None,
                      note=hint_info if map_grey is not None else None)
        strokes_px, comp_of, width_px = v1.trace(
            traced,
            *((max(5, int(round(FOLLOW_SMOOTH * float(hint_info.get("line_px") or 6))) | 1), FOLLOW_EPS)
              if map_grey is not None and "line_px" in hint_info else (SMOOTH_WINDOW, SIMPLIFY_EPS)),
            **({"rejoin": FOLLOW_REJOIN, "rejoin_tip": FOLLOW_REJOIN_TIP, "tips": TIPS, "note": hint_info, "spur": FOLLOW_SPUR, "corners": FOLLOW_CORNERS, "covered": FOLLOW_COVERED, "no_back": NO_BACK, "unhook": FOLLOW_UNHOOK, "look": FOLLOW_LOOK, "far": FOLLOW_FAR}
               if map_grey is not None else {"rejoin": OWN_REJOIN, "rejoin_tip": OWN_REJOIN, "tips": TIPS, "spur": OWN_SPUR, "no_back": NO_BACK,
                     "corners": OWN_CORNERS if opts.feet else 0.0}))
        if map_grey is not None:
            strokes_px, comp_of = _dots(traced, strokes_px, comp_of, width_px)
        strokes_px, comp_of = _crumbs(traced, strokes_px, comp_of, width_px, hint_info if map_grey is not None else None)
        strokes_px = [(np.asarray(p, float) + 0.5) / fine - 0.5 + (bx0, by0) for p in strokes_px]       # pixel centres
        width_px /= fine
        if map_grey is not None:                            # each path in the direction the hand draws it (`hand`)
            strokes_px = [hand.orient(p, 1.5 * width_px) for p in strokes_px]
    else:
        strokes_px, comp_of, width_px = v1.trace(ink, SMOOTH_WINDOW, SIMPLIFY_EPS, tips=TIPS if opts.feet else 0.0,
                                                 corners=OWN_CORNERS if opts.feet else 0.0)
    tone_info = None
    if tone is not None and mapped:
        # a stroke the map pointed at and the photo showed is the pen's even where it carries no colour (a faint hairline)
        tone_info = {**tone.summary(), "strokes_dropped": 0, "strokes_trimmed": 0, "ink": "map"}
    elif tone is not None:                                  # strokes that are not the pen's colour / their ends
        strokes_px, comp_of, n_drop, n_trim = tone_mod.check_strokes(strokes_px, comp_of, tone, lenient=by_dark is not None)
        tone_info = {**tone.summary(), "strokes_dropped": n_drop, "strokes_trimmed": n_trim,
                     **({"ink": "dark"} if by_dark is not None else {})}
        if not strokes_px:
            raise AppError(422, "NO_STROKES_FOUND", "Không tìm thấy nét chữ trong ảnh. Hãy kiểm tra độ tương phản.")
    if width_px / sc < LOW_RES_PEN_PX:                     # S0: pen width in pixels of the photo as uploaded
        warnings.append("LOW_RESOLUTION")
    order = _writing_order(strokes_px, comp_of) if map_grey is not None else v1._reading_order(strokes_px, comp_of)

    thick = max(1, int(round(width_px)))
    similarity = ink_f1(strokes_px, ink, width_px)                      # R4 (Q1): replaces v1's pixel IoU

    # S9: the sheet onto the page at its true size when the orientations match; otherwise v1's fit inside the margins
    pw, ph = sheet_mm(paper_size)
    if found is not None and (w >= h) == (pw >= ph):
        s = min(pw / w, ph / h)
        placement = "sheet"
    else:
        s = min((pw - 2 * margin_mm) / w, (ph - 2 * margin_mm) / h)
        placement = "fit"
    ox, oy = (pw - w * s) / 2, (ph - h * s) / 2
    page = Page(paper_size)
    for i, kind, _ in order:
        page.strokes.append(Stroke([(ox + float(x) * s, oy + float(y) * s) for x, y in strokes_px[i]], kind))

    # regions (S10): v1's confidence = min(fit relative to the page, contrast), with the fit measured as the same tolerant F1
    # as the page similarity instead of v1's pixel IoU
    path_px = _path_mask(strokes_px, ink.shape)
    ink_dist = cv2.distanceTransform((ink == 0).astype(np.uint8), cv2.DIST_L2, 3)
    path_dist = cv2.distanceTransform((path_px == 0).astype(np.uint8), cv2.DIST_L2, 3)
    runs: dict[int, list[int]] = {}
    for pos, (_, _, wi) in enumerate(order):
        runs.setdefault(wi, []).append(pos)
    page_dark = float(np.median(255 - flat[ink > 0])) if ink.any() else 1.0
    measured = []
    for wi in sorted(runs, key=lambda k: runs[k][0]):
        pos = runs[wi]
        allp = np.concatenate([strokes_px[order[k][0]] for k in pos])
        x0, y0 = np.floor(allp.min(axis=0)).astype(int) - thick
        x1, y1 = np.ceil(allp.max(axis=0)).astype(int) + thick + 1
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)
        k = ink[y0:y1, x0:x1] > 0
        fit = round(_local_f1(path_px[y0:y1, x0:x1], ink_dist[y0:y1, x0:x1], k, path_dist[y0:y1, x0:x1], width_px) / 100, 3)
        dark = float(np.median(255 - flat[y0:y1, x0:x1][k])) if k.any() else 0.0
        measured.append((pos, fit, round(min(dark / max(page_dark, 1.0), 1.0), 3)))
    page_fit = float(np.median([m[1] for m in measured])) if measured else 1.0
    regions = []
    for n, (pos, fit, contrast) in enumerate(measured, start=1):
        fit_rel = round(min(fit / max(page_fit, 1e-6), 1.0), 3)
        conf = min(fit_rel, contrast)
        mm = [page.strokes[k2] for k2 in range(pos[0], pos[-1] + 1)]
        bx = (min(p[0] for st in mm for p in st.points), min(p[1] for st in mm for p in st.points),
              max(p[0] for st in mm for p in st.points), max(p[1] for st in mm for p in st.points))
        regions.append(RegionDraft(1, n, pos[0], pos[-1] + 1, tuple(round(v, 2) for v in bx), label_for(conf), conf,
                                   metrics={"fit": fit, "fit_rel": fit_rel, "contrast": contrast}))

    stats = v1.RecoveryStats(similarity=similarity, n_strokes=len(page.strokes), mm_per_px=round(s, 5),
                             stroke_width_mm=round(width_px * s, 3), deskew_deg=angle, warnings=warnings, regions=regions)
    geometry = {"scale": geo_scale, "homography": homography, "size": (w, h), "deskew_deg": angle, "mm_per_px": s,
                "offset_mm": (ox, oy), "placement": placement,
                "noise_removed": noise_summary(removed, s, (ox, oy)), "tone": tone_info,
                "ink_map": hint_info,
                "paper": None if found is None else {"method": found.method, "pieces": found.pieces,
                                                     "share": round(found.share, 3)}}
    return page, stats, geometry


def to_photo_px(points_mm: np.ndarray, geometry: dict) -> np.ndarray:
    """Page millimetres -> pixels of the photo after orientation / crop (inverse of every step above)."""
    s, (ox, oy) = geometry["mm_per_px"], geometry["offset_mm"]
    w, h = geometry["size"]
    p = (np.asarray(points_mm, np.float64) - (ox, oy)) / s
    if geometry["deskew_deg"]:
        inv = cv2.invertAffineTransform(cv2.getRotationMatrix2D((w / 2, h / 2), geometry["deskew_deg"], 1.0))
        p = p @ inv[:, :2].T + inv[:, 2]
    hinv = np.linalg.inv(geometry["homography"])
    q = np.c_[p, np.ones(len(p))] @ hinv.T
    p = q[:, :2] / q[:, 2:3]
    # cv2.resize maps pixel CENTRES: x_small + 0.5 = scale * (x_photo + 0.5) (dividing by the scale alone was off by
    # 0.5 * (1 / scale - 1) px, ~0.1 px at 1,900 -> 1,600)
    return (p + 0.5) / geometry["scale"] - 0.5
