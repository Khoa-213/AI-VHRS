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
"""
from __future__ import annotations

import threading
from typing import Any, Callable

import os

import cv2
import numpy as np

from app.core.errors import AppError
from app.services import image_guard
from app.services.handwriting_image import _apply_orientation
from app.services.stroke_ai import folds as folds_mod
from app.services.stroke_ai import paper as paper_mod
from app.services.stroke_ai import recovery as v1
from app.services.stroke_ai import ruling as ruling_mod
from app.services.stroke_ai import skeleton_trace
from app.services.stroke_ai.regions import RegionDraft, label_for
from app.services.stroke_ai.vlm_advisor import Advice
from app.services.stroke_ai.trajectory import sheet_mm, Page, Stroke

QUAD_INSET = 0.02         # a four-cornered sheet: its rectangle pulled in by this share of the short side (edge shadow)
NEAR_SHEET = 0.03         # letters clipped by the sheet mask are looked for this far outside it (share of the short side)
EDGE_BAND = 0.012         # outline band of the sheet, share of its short side (edge shadow of the envelope: ~1 %)
LOW_RES_PEN_PX = 2.5      # S0: a pen line narrower than this in the photo is hard to tell from printed ruling / paper texture
RULING = True             # S4 on (switch off to measure R1 alone)
SMOOTH_WINDOW = 3         # S8: polish of the traced paths. v1's (window 5, Douglas-Peucker 0.7 px) pulled the path off
SIMPLIFY_EPS = 0.4        # the stroke's centre: F1 +4 points, fewer sharp turns, 40 % more points (R3 report)
MAX_SIDE_PX = 2000        # S8: working resolution (v1: 1,600); 1,600 -> 2,000 gave F1 +2.3 on the benchmark
UPSCALE_MAX = 2.0         # small writing (the advisor's verdict, as for the ridges) on a small photo is recovered a
UPSCALE_SIDE_PX = 2600    # second time ENLARGED (bicubic, this much, when the result is no longer than this): every step
                          # then has room between two strokes, not only the tracing (2026-12-09: the 870 px letter,
                          # ink left without a stroke 3.5 % -> 2.7 %, "Chinh", "trận", "người" readable). Not for every
                          # photo: enlarged, noisy photos of the bench doubled their strokes (615 -> 1,343)
FINE_PEN_PX = 7.0         # S8b: thin writing is traced on a copy enlarged until the pen line is about this wide,
FINE_MAX = 3.0            # at most this many times,
FINE_MAX_PIXELS = 8_000_000   # and to no more pixels than this (the copy covers only the box around the ink);
                          # below FINE_MIN the copy is not worth it
FINE_MIN = 1.25
FINE_CLOSE = 0.5          # (1.0 closed the small bowls again, test) gaps up to about one original pixel across a stroke are closed on the enlarged copy
DOT_MM = 0.25             # 2026-12-09: the shortest mark put on the page (a dot); the Staff editor's minimum is 0.2 mm
TRACER = "v2"             # 2026-12-09: skeleton_trace.py ("v1" = recovery.trace, the tracer before)
FOLDS = True              # S5 on (switch off to measure without it)
MARK_NECK = True          # S8c: an accent touching its letter is cut free where the traced path crosses a stretch of ink
MARK_NECK_DARK = 0.6      # lighter than this share of the path's own darkness,
MARK_NECK_PEN = 1.5       # no longer than this many pen widths,
MARK_LEN_PEN = 7.0        # when the piece cut off is no longer than this many pen widths and lies above the cut
TEXTURE_GROW = 2.5        # ... and thin ink this many spreads under the paper is kept where it continues such a piece
TEXTURE_CORE = 7.0        # ... and a piece kept by that cut must reach this many spreads under the paper somewhere
TEXTURE_K = 4.0           # the ink threshold stays at least this many spreads of the paper's texture under the paper
TEXTURE_NEAR = 2.0        # ... applied only when Otsu's cut is within this many spreads of the paper (inside its hump)
GAP_SPLIT = "auto"        # 2026-12-09: strokes that a small photo merged are told apart on the enlarged copy by the RIDGES
                          # of the grey image (`_ridges`), not by one threshold ("auto": when the advisor says the photo is
                          # small / compressed or its transcript shows small writing; "on" / "off")
RIDGE_PEN_PX = 12.0       # with the split the copy is enlarged until the pen line is about this wide (FINE_PEN_PX otherwise),
RIDGE_SIGMA_PEN = 0.18    # the grey is smoothed over this many pen widths before its curvature is taken,
RIDGE_CORE = 1.0          # ... or ink at least this share as dark as the ridges' median: where two strokes meet. On the
                          # letter 1,166 -> 1,112 strokes; 0.8 and a second, lower ridge threshold (0.08-0.25, tried the
                          # same day) joined more but merged the humps of m again
RIDGE_SHARE = 0.3         # and ink is kept where the curvature across the stroke is at least this share of the pen's own
                          # (90th percentile over the ink). On the owner's 870 px letter: 0.4 / 0.3 still merged the humps
                          # of m, 0.25 / 0.5 broke strokes, 0.18 / 0.3 reads like the photo. A white top-hat of the slits
                          # (the first try) opened fewer of them.
SMALL_CHAR_PX = 45.0      # with a transcript: writing whose characters take less than this (square root of the ink box's area
CHARS_MIN = 20            # per character, in working pixels; at least this many characters read) gets the split. The 870 px
                          # letter: 34; a full A5 page of 20 lines from a phone, reduced to 2,000 px: about 60
TEXT_LINES = True         # with the advisor's boxes of the lines of writing (vlm_advisor.text_lines, off unless
#                           `ot1_advisor_boxes`): a STRAIGHT stroke along or across the page that lies outside every line is
#                           a stub of the notebook's ruling or the sheet's edge, and is dropped (2026-12-09: a notebook page
#                           bent into its spine). The model only says where the writing is; inside a line nothing changes,
#                           and a curved stroke (a drawing, a signature) outside the lines stays
TEXT_LINES_PAD = (2.5, 0.5)   # ... a box is widened by this many of its heights along / across: the model cuts line ends short
TEXT_LINES_COVER = 0.6    # ... trusted only when the boxes hold this share of all the stroke length
TEXT_LINES_STRAIGHT = 0.92    # ... straight = chord over path length
TEXT_LINES_DEG = 20.0     # ... within this of horizontal or vertical
TEXT_LINES_ALONE = 1.0    # ... and farther than this many line heights from every stroke that stays
TEXT_LINES_ON_ROW = 0.8   # ... on a row of the ruling: this share of its points
TEXT_LINES_UNDER = 0.6    # ... under the letters of a line: flat and at least this many line heights long
TEXT_LINES_PEN = 0.5      # ... pen-dark = this far from the ruling's darkness to the pen's
TEXT_LINES_MIN_PENS = 3.0     # ... and at least this many pen widths long (a full stop stays)
CRAMPED_PENS = 20.0       # ... and so does writing with a THICK pen: fewer than this many pen widths of stroke per character
                          # read (ink area / characters / pen width squared). The bowls of o / a / e are then about as wide
                          # as the pen and close when binarised, on a photo of any size. A lined notebook page in a
                          # felt pen: 15.9 (its characters take 78 px, so SMALL_CHAR_PX did not see it); the 870 px
                          # letter 8; a page read at 24.5 and two with large writing (42, 152) stay as they were
RIDGE_SIGMA_THICK = 0.28  # the ridge smoothing for that case: at 0.18 a thick stroke has a flat top and comes out as two
                          # ridges (doubled strokes); 0.40 merges the bowls again
MARKS_CHECK = False       # accents check, OFF: on six clean synthetic lines with every accent drawn, only 30-65 % of the
                          # transcript's accents come out as marks of their own (a horn, a bar and stacked accents join their
                          # letter), so a fixed share fires on good pages too. The two counts are recorded per page
                          # (`advice.expected_marks`, `marks`) to calibrate it on real photos once the advisor is connected.
MARKS_MIN = 10            # when on: only when the advisor's transcript holds at least this many accent marks,
MARKS_SHARE = 0.65        # and fewer than this share of them came out as marks of their own;
MARKS_FAINT_ALPHA = 0.65  # then once more with the faint-ink threshold this close to the paper (0.5 otherwise),
MARKS_MAX_GROWTH = 1.3    # kept when more marks came out and the strokes did not grow past this (noise let in)
COLOUR_INK = "auto"       # 2026-12-09: ink told from crease shadows by its colour ("auto": on strongly coloured paper, or
                          # when the advisor says the paper is coloured, aged or crumpled; "off": grey only, as before)
COLOUR_PAPER = 0.15       # "auto" without an advisor: the paper's chromaticity is at least this far from neutral
COLOUR_SHADE_MIN = 0.03   # paper at least this coloured: a shift towards MORE colour is shade, not ink
COLOUR_DARK = 0.12        # "dark" for the colour test: this share darker than the paper around it
COLOUR_INK_MIN = 0.03     # the darkest colour shift (99.5th percentile of the dark pixels) under this: grey is kept (black on white)
COLOUR_BELIEF = (0.014, 0.026)   # chromaticity shift from "shade" to "ink" (red sheet: creases 0.004, p90 0.010; pen 0.027;
                                 # 0.010-0.020 left 711 strokes on it, this 435)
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
DOT_SIDE_PENS = 12.0      # 2026-12-10: a DOT standing apart on the line (the full stop after a signature, each dot of "...")
DOT_BAND_PENS = 2.0       # is kept this far to the side of a letter or of a dot already kept, within this much up and down,
DOT_MAX_PENS = 2.5        # when it is no larger than this many pen widths either way
DOT_MIN_PEN_AREA = 0.5    # and at least this many pen^2 big (paper texture let in by the colour test is smaller)
DOT_LETTER_PENS = 4.0     # ... a letter: a kept piece at least this many pen widths tall
COLOUR_NOISE_FLOOR = 0.005    # 2026-12-10: where the paper's own colour is unsteady (a blue sheet in blue ink: the local median
COLOUR_NOISE_GAIN = 3.0       # of the colour shift 0.007-0.012, 0.004 on the red sheet), the belief starts that much later
COLOUR_NOISE_DARK = 0.5       # ... for what is lighter than this share of the pen's own darkness (its 75th percentile)
BRIGHT_RETRY = True       # 2026-12-01: PAPER_EDGE_UNSURE -> try the sheet as the photo's bright region (paper.bright_mask)
GAP_PENS = 2.0            # 2026-12-01, tear gaps: a dark band at least this many pen widths thick ...
GAP_LONG = 0.25           # ... and at least this share of the image's short side long is the table seen between torn
                          # pieces (or a pen barrel, a ruler): its outline binarises as ink and was traced as a long line
GAP_DARK = 0.4            # "dark": darker than this share of the pen's own darkness (flattened image)
GAP_ELONGATED = 4.0       # ... and long and narrow: length at least this many times its mean thickness (a dense word
                          # blot is not)


def _sheet_ink(gray: np.ndarray, mask: np.ndarray, band: np.ndarray, grow: bool = True,
               faint_alpha: float | None = None,
               bgr: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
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
    cap = None
    if TEXTURE_K and (mask > 0).any():
        # little writing on a mottled sheet (kraft paper, 2026-12-09): the sheet's histogram is one hump, and Otsu cuts
        # it through the paper's own texture (3,368 "strokes"). Then the cut may not come closer to the paper than TEXTURE_K
        # times the texture's spread (robust: median absolute deviation)
        flat = v1._flatten(filled)[mask > 0].astype(np.float32)
        med = float(np.median(flat))
        spread = 1.4826 * float(np.median(np.abs(flat - med)))
        otsu = cv2.threshold(v1._flatten(filled), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[0]
        if otsu > med - TEXTURE_NEAR * max(spread, 1.0):    # only then: a sheet with enough writing has its cut far below
            cap = med - TEXTURE_K * max(spread, 1.0)
    seeds = v1._binarise(filled, faint_alpha, cap)
    if cap is not None and TEXTURE_CORE:
        # the cut that keeps the thin lead-in strokes also keeps the darkest mottles; a pen line has a dark core
        # somewhere along it, a mottle has none: pieces without a pixel TEXTURE_CORE spreads under the paper go
        core = (v1._flatten(filled) <= med - TEXTURE_CORE * max(spread, 1.0)) & (seeds > 0)
        n, lab = cv2.connectedComponents(seeds, connectivity=8)
        has = np.zeros(n, bool)
        has[np.unique(lab[core])] = True
        has[0] = False
        seeds = (has[lab] * 255).astype(np.uint8)
        if TEXTURE_GROW and seeds.any():
            # hairlines (the lead-in of a capital, the thin up-stroke closing a g) are lighter than that cut. They are
            # let in where they CONTINUE ink already found: lighter ink (TEXTURE_GROW spreads under the paper), thin
            # like a pen line (what an opening the size of the pen removes), in one piece with a seed
            flat_all = v1._flatten(filled)
            low = ((flat_all <= med - TEXTURE_GROW * max(spread, 1.0)) & (mask > 0)).astype(np.uint8) * 255
            pen = ruling_mod._pen_px(seeds)
            r = max(1, int(round(pen)))
            fat = cv2.morphologyEx(low, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
            thin = low & ~cv2.dilate(fat & ~seeds, np.ones((3, 3), np.uint8))
            n, lab = cv2.connectedComponents(thin | seeds, connectivity=8)
            has = np.zeros(n, bool)
            has[np.unique(lab[seeds > 0])] = True
            has[0] = False
            seeds = (has[lab] * 255).astype(np.uint8)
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
    if bgr is not None and paper_mod.SAME_SHEET_AB and (mask > 0).any():
        # ... and have the sheet's colour: a bright cutting mat with a printed grid beside a kraft letter is as light as
        # the paper, and its grid came back as strokes (2026-12-09)
        lab_ = cv2.cvtColor(cv2.GaussianBlur(bgr, (0, 0), 3), cv2.COLOR_BGR2LAB).astype(np.float32)
        sheet = np.median(lab_[mask > 0][:, 1:], axis=0)
        paperlike &= np.linalg.norm(lab_[..., 1:] - sheet, axis=2) <= paper_mod.SAME_SHEET_AB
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


def _chromaticity(bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(r, g) shares of the light: a shadow darkens the three channels alike and leaves them (nearly) where they were."""
    f = cv2.GaussianBlur(bgr, (3, 3), 0).astype(np.float32) + 1.0
    total = f.sum(axis=2)
    return f[..., 2] / total, f[..., 1] / total


def paper_chroma(bgr: np.ndarray, mask: np.ndarray | None = None) -> float:
    """How coloured the paper is: distance of its median chromaticity from neutral (white 0, tan ~0.08, red ~0.3)."""
    r, g = _chromaticity(bgr)
    m = mask > 0 if mask is not None and (mask > 0).any() else np.ones(r.shape, bool)
    return float(np.hypot(np.median(r[m]) - 1 / 3, np.median(g[m]) - 1 / 3))


def _colour_grey(bgr: np.ndarray, gray: np.ndarray, mask: np.ndarray) -> np.ndarray | None:
    """Grey image in which only what changes the paper's COLOUR stays dark (2026-12-09, a crumpled red sheet: every
    crease shadow was as dark as the pen and 1,463 strokes came out for three lines).

    A crease only dims the light: the paper under it keeps its chromaticity. Ink changes it. So each pixel's darkness
    against the local paper level (grey closing, as `_flatten`) is kept in proportion to how far its chromaticity is from
    the local paper's (`COLOUR_BELIEF`). The stroke's SHAPE still comes from
    the grey (sharp); the colour, which a JPEG stores at half the resolution, only says whether to believe it (it is
    spread by a pen width first). None when the ink is not told apart by colour (black on white): grey stays."""
    h, w = gray.shape
    inside = mask > 0
    if not inside.any():
        return None
    r, g = _chromaticity(bgr)
    k = max(15, (min(h, w) // 30) | 1)
    k8 = min(k, 255) | 1
    pr = cv2.medianBlur(np.clip(r * 255, 0, 255).astype(np.uint8), k8).astype(np.float32) / 255
    pg = cv2.medianBlur(np.clip(g * 255, 0, 255).astype(np.uint8), k8).astype(np.float32) / 255
    dr, dg = r - pr, g - pg                                 # (averaging it over 1.5 px broke the thin strokes: not done)
    # a shadow on coloured paper is MORE saturated than the paper around it (measured on the red sheet: red share +0.03 in
    # the creases, while the pen moved it towards blue): the part of the shift that points away from neutral is not ink
    ur, ug = pr - 1 / 3, pg - 1 / 3
    norm = np.hypot(ur, ug)
    tinted = norm > COLOUR_SHADE_MIN
    ur, ug = ur / np.maximum(norm, 1e-6), ug / np.maximum(norm, 1e-6)
    out = np.where(tinted, np.clip(dr * ur + dg * ug, 0, None), 0.0)
    dist = np.hypot(dr - out * ur, dg - out * ug)
    background = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    dark = np.clip(background.astype(np.float32) - gray, 0, None)
    shaded = inside & (dark > COLOUR_DARK * np.maximum(background, 1))
    if not shaded.any() or float(np.percentile(dist[shaded], 99.5)) < COLOUR_INK_MIN:
        return None                                         # nothing dark changes the colour: grey is all there is
    lo, hi = COLOUR_BELIEF
    plain = np.clip((dist - lo) / (hi - lo), 0.0, 1.0)
    # paper whose colour wanders by itself (texture, a stain, JPEG blocks in a shaded corner) shifts as much as faint ink:
    # there the shift must clear the local wander first, or the mottle is believed and comes out as specks and as blots
    # on the letters. Only for what is much LIGHTER than the pen: a stroke as dark as the pen keeps the plain test, since
    # a JPEG smears its colour around it and the wander measured beside writing would thin the writing itself
    noise = cv2.medianBlur(np.clip(dist * 2000, 0, 255).astype(np.uint8), k8).astype(np.float32) / 2000
    extra = COLOUR_NOISE_GAIN * np.clip(noise - COLOUR_NOISE_FLOOR, 0, None)
    rel = dark / np.maximum(background, 1)
    sure = inside & (plain >= 1.0) & (rel > COLOUR_DARK)
    pen_dark = float(np.percentile(rel[sure], 75)) if sure.any() else 1.0
    light = rel < COLOUR_NOISE_DARK * pen_dark
    belief = np.where(light, np.clip((dist - lo - extra) / (hi - lo), 0.0, 1.0), plain).astype(np.float32)
    belief = cv2.dilate(belief, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    return np.clip(background - dark * belief, 0, 255).astype(np.uint8)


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
        # dots standing apart on the line: a full stop a few pen widths after the last letter, the dots of "..." (each
        # next to the one before). Only compact pieces, to the SIDE of what is kept, so noise above or below stays out
        bw, bh = stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]
        dot = (small & ~keep & (np.maximum(bw, bh) <= DOT_MAX_PENS * pen) & (area >= DOT_MIN_PEN_AREA * pen * pen))
        rx, ry = max(1, int(round(DOT_SIDE_PENS * pen))), max(1, int(round(DOT_BAND_PENS * pen)))
        side = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * rx + 1, 2 * ry + 1))
        # beside a LETTER (as tall as DOT_LETTER_PENS), not beside a dash or another speck: the stubs of a notebook's
        # ruling in the margin have specks beside them too
        tall = keep & (bh >= DOT_LETTER_PENS * pen)
        for _ in range(4):                                   # "...." at most: each dot is reached from the one before
            if not dot.any():
                break
            beside = cv2.dilate((tall[lab] * 255).astype(np.uint8), side) > 0
            hit = np.unique(lab[beside & dot[lab]])
            hit = hit[hit > 0]
            if not len(hit):
                break
            keep[hit] = True
            tall[hit] = True
            dot[hit] = False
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


def _gaps(ink: np.ndarray, flat: np.ndarray, pen: float) -> np.ndarray:
    """Ink on a TEAR GAP (2026-12-01, owner's real photos and the tear family: the noise rate there was 17 % on real
    handwriting): a long narrow band, far thicker than the pen, darker than `GAP_DARK` of the pen's darkness. The local
    binarisation keeps its two edges, which were traced as a long jagged stroke. Found on the flattened image: the dark
    pixels, opened with a disc `GAP_PENS` pens across (pen strokes vanish, the band stays), pieces at least `GAP_LONG` of
    the short side long and `GAP_ELONGATED` times longer than thick. Returns the ink within half a pen of such a band
    (letters touching the gap lose only that rim; the gap shows no writing)."""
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
    if not keep.any():
        return out
    r = int(np.ceil(0.5 * max(pen, 1.0)))
    zone = cv2.dilate((keep[lab] * 255).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    return ink & zone


def _fine_factor(pen: float, area: int, pen_px: float = FINE_PEN_PX) -> float:
    """How much to enlarge the box around the ink (`area` pixels) for tracing."""
    f = min(FINE_MAX, pen_px / max(pen, 1.0), (FINE_MAX_PIXELS / max(area, 1)) ** 0.5)
    return f if f >= FINE_MIN else 1.0


def _ridges(big_gray: np.ndarray, pen: float, ink: np.ndarray, sigma_pen: float = RIDGE_SIGMA_PEN) -> np.ndarray:
    """Where the enlarged grey copy is a dark RIDGE: the largest curvature of the smoothed, flattened image (largest
    eigenvalue of its Hessian) is high along the middle of a pen line and low or negative on its flanks and in the light
    slit between two lines. One threshold for the sheet takes the slit between the humps of an m, greyed by a small or
    compressed photo, for ink; the curvature still has two crests there. The mask is narrower than the ink (its middle),
    which is all the tracer needs."""
    k = max(15, (min(big_gray.shape) // 30) | 1)
    background = cv2.morphologyEx(big_gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    flat = cv2.divide(big_gray, np.maximum(background, 1), scale=255).astype(np.float32)
    smooth = cv2.GaussianBlur(flat, (0, 0), max(1.0, sigma_pen * pen))
    xx = cv2.Sobel(smooth, cv2.CV_32F, 2, 0, ksize=3)
    yy = cv2.Sobel(smooth, cv2.CV_32F, 0, 2, ksize=3)
    xy = cv2.Sobel(smooth, cv2.CV_32F, 1, 1, ksize=3)
    crest = (xx + yy) / 2 + np.sqrt(((xx - yy) / 2) ** 2 + xy ** 2)
    if not (ink > 0).any():
        return np.zeros(big_gray.shape, np.uint8)
    ref = max(float(np.percentile(crest[ink > 0], 90)), 1e-6)
    strong = crest > RIDGE_SHARE * ref
    if RIDGE_CORE and strong.any():
        # where two strokes meet (the arch of an h leaving its stem) the image is a saddle, not a ridge, and the letter
        # was cut there; but that spot is the darkest ink there is, darker than any greyed slit
        dark = 255.0 - flat
        strong |= (ink > 0) & (dark >= RIDGE_CORE * float(np.median(dark[strong & (ink > 0)])))
    return (strong * 255).astype(np.uint8)


def _fine_ink(ink: np.ndarray, gray: np.ndarray, f: float, noise: np.ndarray | None = None,
              split: bool = False, pen: float = 0.0, faint_alpha: float | None = None,
              ridge_sigma: float = RIDGE_SIGMA_PEN) -> np.ndarray:
    """The cleaned `ink` redrawn `f` times larger: the enlarged grey sheet binarised like the page was (v1's flattening
    and two thresholds), kept within one (original) pixel of the cleaned ink and off the pixels the noise stages removed. A cleaned piece the enlarged copy does not see at all is kept as it
    was, enlarged."""
    h, w = ink.shape
    size = (int(round(w * f)), int(round(h * f)))
    near = cv2.dilate(ink, np.ones((3, 3), np.uint8))
    if noise is not None:
        near &= ~noise                                      # what the stages took out next to a letter stays out
    near = cv2.resize(near, size, interpolation=cv2.INTER_NEAREST)
    big_gray = cv2.resize(gray, size, interpolation=cv2.INTER_CUBIC)
    out = v1._binarise(big_gray, faint_alpha) & near
    if FINE_CLOSE:
        # a stroke crossing a removed line: the line's pixels stay out, which leaves a hairline gap across the stroke
        k = 2 * int(round(FINE_CLOSE * f)) + 1
        out = cv2.morphologyEx(out, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    if split:
        out &= _ridges(big_gray, pen * f, out, ridge_sigma)              # after the closing, which would fill the slits again
    big = cv2.resize(ink, size, interpolation=cv2.INTER_NEAREST)
    n, comp = cv2.connectedComponents(big, connectivity=8)
    seen = np.zeros(n, bool)
    seen[np.unique(comp[out > 0])] = True
    seen[0] = True
    return out | ((~seen[comp]) * 255).astype(np.uint8)


def _drop_outside_lines(strokes: list[np.ndarray], comp_of: list[int], lines, back: np.ndarray, frame: tuple[int, int],
                        pen: float, rows: np.ndarray | None = None, dark: np.ndarray | None = None,
                        cut: float | None = None) -> tuple[list[np.ndarray], list[int], int | None]:
    """Drop the straight strokes that lie outside every line of writing the advisor boxed (see TEXT_LINES). `back` takes
    working pixels to the frame the boxes are fractions of. Returns the strokes, their components and how many were
    dropped; None when the boxes are not trusted (they hold too little of the writing) and nothing was touched."""
    fw, fh = frame
    boxes = []
    for x0, y0, x1, y1 in lines:
        bh = (y1 - y0) * fh
        boxes.append((x0 * fw - TEXT_LINES_PAD[0] * bh, y0 * fh - TEXT_LINES_PAD[1] * bh,
                      x1 * fw + TEXT_LINES_PAD[0] * bh, y1 * fh + TEXT_LINES_PAD[1] * bh))
    boxes = np.asarray(boxes, float)
    tight = boxes.copy()                                   # the boxes as answered, a little taller only
    tight[:, 0] += TEXT_LINES_PAD[0] * (boxes[:, 3] - boxes[:, 1]) / (1 + 2 * TEXT_LINES_PAD[1])
    tight[:, 2] -= TEXT_LINES_PAD[0] * (boxes[:, 3] - boxes[:, 1]) / (1 + 2 * TEXT_LINES_PAD[1])
    line_h = float(np.median((boxes[:, 3] - boxes[:, 1]) / (1 + 2 * TEXT_LINES_PAD[1])))
    on_row, in_tight, flat_len = [], [], []
    inside_share, lengths, straight, frames = [], [], [], []
    for p in strokes:
        p = np.asarray(p, float).reshape(-1, 2)
        q = np.c_[p, np.ones(len(p))] @ back.T
        q = q[:, :2] / q[:, 2:3]
        frames.append(q)
        hit = ((q[:, None, 0] >= boxes[None, :, 0]) & (q[:, None, 0] <= boxes[None, :, 2])
               & (q[:, None, 1] >= boxes[None, :, 1]) & (q[:, None, 1] <= boxes[None, :, 3])).any(axis=1)
        inside_share.append(float(hit.mean()))
        in_tight.append(bool(((q[:, None, 0] >= tight[None, :, 0]) & (q[:, None, 0] <= tight[None, :, 2])
                              & (q[:, None, 1] >= tight[None, :, 1]) & (q[:, None, 1] <= tight[None, :, 3])).any()))
        if rows is not None:
            xy = np.clip(np.round(p).astype(int), 0, (rows.shape[1] - 1, rows.shape[0] - 1))
            on_row.append(float((rows[xy[:, 1], xy[:, 0]] > 0).mean()))
        else:
            on_row.append(0.0)
        dq = q[-1] - q[0]
        flat_len.append(float(np.hypot(*dq)) if abs(dq[1]) <= np.tan(np.radians(TEXT_LINES_DEG)) * abs(dq[0]) + 1 else 0.0)
        length = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0
        lengths.append(length)
        d = p[-1] - p[0]
        chord = float(np.hypot(*d))
        tilt = np.degrees(np.arctan2(abs(d[1]), abs(d[0]))) if chord else 45.0
        straight.append(length >= TEXT_LINES_MIN_PENS * pen and chord >= TEXT_LINES_STRAIGHT * length
                        and (tilt <= TEXT_LINES_DEG or tilt >= 90.0 - TEXT_LINES_DEG))
    total = sum(lengths)
    if total <= 0 or sum(l * s for l, s in zip(lengths, inside_share)) < TEXT_LINES_COVER * total:
        return strokes, comp_of, None
    cand = [straight[i] and inside_share[i] == 0.0 for i in range(len(strokes))]
    # ... and alone: a line of writing the model missed keeps the bars of its t / đ and its dashes, which lie beside letters
    near = np.full((fh + 2, fw + 2), 255, np.uint8)
    for i, q in enumerate(frames):
        if not cand[i]:
            cv2.polylines(near, [np.round(q + 1).astype(np.int32).reshape(-1, 1, 2)], False, 0, 1)
    far = cv2.distanceTransform(near, cv2.DIST_L2, 3)
    alone = TEXT_LINES_ALONE * float(np.median((boxes[:, 3] - boxes[:, 1]) / (1 + 2 * TEXT_LINES_PAD[1])))
    keep = []
    for i, q in enumerate(frames):
        if cand[i]:
            xy = np.clip(np.round(q + 1).astype(int), 0, (fw + 1, fh + 1))
            keep.append(bool(far[xy[:, 1], xy[:, 0]].min() <= alone))
        else:
            keep.append(True)
    # ... and with the rows of the ruling known (what `remove_ruling` took out or kept as a letter's crossing) and a ruling
    # lighter than the pen: of a straight stroke lying ON a row, outside the boxes as answered (a stub level with a line of
    # writing) or long and flat inside one (the ruling under the feet of the letters), only the PEN-DARK stretches stay:
    # the feet of the letters the line runs through. A hand-drawn underline is not on a row, or is pen-dark, and stays
    parts: dict[int, list[np.ndarray]] = {}
    if rows is not None and dark is not None and cut is not None:
        deep = cv2.dilate(dark, np.ones((3, 3), np.uint8))
        for i, p in enumerate(strokes):
            if not (keep[i] and straight[i] and on_row[i] >= TEXT_LINES_ON_ROW
                    and (not in_tight[i] or flat_len[i] >= TEXT_LINES_UNDER * line_h)):
                continue
            p = np.asarray(p, float).reshape(-1, 2)
            seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
            at = np.concatenate([[0.0], np.cumsum(seg)])
            t = np.arange(0.0, at[-1] + 0.5, 1.0)
            dense = np.c_[np.interp(t, at, p[:, 0]), np.interp(t, at, p[:, 1])]
            xy = np.clip(np.round(dense).astype(int), 0, (dark.shape[1] - 1, dark.shape[0] - 1))
            pen_dark = deep[xy[:, 1], xy[:, 0]] >= cut
            if pen_dark.all():
                continue
            keep[i], parts[i], start = False, [], None
            for k, v in enumerate(np.append(pen_dark, False)):
                if v and start is None:
                    start = k
                elif not v and start is not None:
                    if k - start >= max(3.0, pen):
                        parts[i].append(dense[start:k])
                    start = None
    out_s, out_c = [], []
    for i, (st, c) in enumerate(zip(strokes, comp_of)):
        if keep[i]:
            out_s.append(st); out_c.append(c)
        for piece in parts.get(i, ()):
            out_s.append(piece); out_c.append(c)
    return out_s, out_c, keep.count(False)


def _free_marks(strokes: list[np.ndarray], comp_of: list[int], gray: np.ndarray,
                pen: float) -> tuple[list[np.ndarray], list[int], int]:
    """Accents written apart from their letter but TOUCHING it in the photo (the hat and tilde of "mỗi", the grave of
    "người": Vietnamese stacks marks close over the letters, and a small photo blurs the gap shut) are traced as one
    line with the letter. Where a traced path crosses such a touch the ink is lighter than the pen line on both sides
    of it, for less than MARK_NECK_PEN pen widths: the path is cut there when the piece cut off is short (a mark, at
    most MARK_LEN_PEN pen widths) and lies above the cut. A short stroke that only STARTS on the letter is pulled back
    off it the same way. Ascenders (h, k, l, t) are as dark as the rest of their letter and are left alone; so are the
    horns of ư / ơ where the writer joined them to the letter. Returns (strokes, comp_of, cuts made)."""
    if not MARK_NECK or pen <= 0 or not strokes:
        return strokes, comp_of, 0
    dark = cv2.dilate(255 - v1._flatten(gray), np.ones((3, 3), np.uint8)).astype(np.float32)
    h, w = dark.shape
    step = 0.5
    reach = max(2, int(round(MARK_NECK_PEN * pen / step)))
    edge = max(2, int(round(0.75 * pen / step)))
    out, out_comp, cuts, next_comp = [], [], 0, (max(comp_of) + 1 if comp_of else 1)
    for p, comp in zip(strokes, comp_of):
        p = np.asarray(p, float)
        seg = np.linalg.norm(np.diff(p, axis=0), axis=1) if len(p) > 1 else np.zeros(0)
        length = float(seg.sum())
        if length < 3 * pen:
            out.append(p), out_comp.append(comp)
            continue
        s_at = np.concatenate([[0.0], np.cumsum(seg)])
        t = np.arange(0.0, length + 1e-9, step)
        q = np.stack([np.interp(t, s_at, p[:, 0]), np.interp(t, s_at, p[:, 1])], 1)
        d = dark[np.clip(np.round(q[:, 1]).astype(int), 0, h - 1), np.clip(np.round(q[:, 0]).astype(int), 0, w - 1)]
        ref = float(np.median(d))
        low = d < MARK_NECK_DARK * ref
        n = len(d)
        necks = []                                          # (index of the lightest point, first, last) of each light run
        i = edge
        while i < n - edge:
            if not low[i]:
                i += 1
                continue
            j = i
            while j + 1 < n - edge and low[j + 1]:
                j += 1
            if j - i + 1 <= reach:
                necks.append((i + int(np.argmin(d[i:j + 1])), i, j))
            i = j + 1
        if short := length <= MARK_LEN_PEN * pen:
            # a mark that starts on its letter: the light stretch at its LOWER end is the touch, not the mark
            lo, hi = (0, n) if q[0, 1] >= q[-1, 1] else (n, 0)
            run = 0
            if lo == 0:
                while run < min(n - 1, reach) and low[run]:
                    run += 1
                keep = q[run:] if 0 < run < n - 2 * edge else None
            else:
                while run < min(n - 1, reach) and low[n - 1 - run]:
                    run += 1
                keep = q[:n - run] if 0 < run < n - 2 * edge else None
            if keep is not None and len(keep) >= 2:
                out.append(v1._simplify(keep, SIMPLIFY_EPS)), out_comp.append(next_comp)
                next_comp, cuts = next_comp + 1, cuts + 1
                continue
        if not necks or short:
            out.append(p), out_comp.append(comp)
            continue
        # pieces between the light runs; a cut is kept when a piece beside it is a mark: short and above the cut
        bounds = [0] + [k for k, _, _ in necks] + [n - 1]
        def is_mark(a: int, b: int, cut: int) -> bool:
            return (b - a) * step <= MARK_LEN_PEN * pen and float(q[a:b + 1, 1].mean()) < q[cut, 1] - 0.5 * pen
        kept = [is_mark(bounds[k], bounds[k + 1], c) or is_mark(bounds[k + 1], bounds[k + 2], c)
                for k, (c, _, _) in enumerate(necks)]
        if not any(kept):
            out.append(p), out_comp.append(comp)
            continue
        start, first = 0, True
        for (c, a, b), keep_cut in zip(necks + [(n - 1, n, n - 1)], kept + [True]):
            if not keep_cut:
                continue
            piece = q[start:min(a, n)] if c < n - 1 else q[start:]
            if len(piece) >= 2:
                out.append(v1._simplify(piece, SIMPLIFY_EPS))
                out_comp.append(comp if first else next_comp)
                next_comp += 0 if first else 1
                first = False
            start = b + 1
            cuts += c < n - 1
    return out, out_comp, cuts


def _min_length(pts: np.ndarray) -> np.ndarray:
    """A dot (the i's, the one under a) is traced as a mark of a pixel or two; on the page it is stretched about its centre
    to DOT_MM, as the Staff editor refuses strokes under `sketch_geometry.MIN_STROKE_MM` (0.2 mm)."""
    length = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()) if len(pts) > 1 else 0.0
    if length >= DOT_MM:
        return pts
    c = pts.mean(axis=0)
    d = pts[-1] - pts[0]
    n = float(np.linalg.norm(d))
    d = d / n if n > 1e-9 else np.array([1.0, 0.0])
    return np.array([c - d * DOT_MM / 2, c + d * DOT_MM / 2])


def _trace(ink: np.ndarray, debug: dict | None = None) -> tuple[list[np.ndarray], list[int], float]:
    """Binary ink -> (pen paths in pixels, skeleton piece of each path, pen width in pixels). `skeleton_trace` since
    2026-12-09 (owner: strokes were cut into pieces, spurs kept); TRACER = "v1" keeps `recovery.trace` for comparison."""
    if TRACER == "v1":
        return v1.trace(ink, SMOOTH_WINDOW, SIMPLIFY_EPS)
    return skeleton_trace.trace(ink, debug)


# 2026-12-01 (Render "exceeded memory limit", 512 MB instance): one recovery of a 12 MP phone photo needs ~175 MB of image
# arrays on top of the ~200 MB app; two at once (a customer rotating a photo while a Staff redraws) went over. Recoveries
# in one process run one at a time; the others wait (a few seconds each).
_ONE_AT_A_TIME = threading.Lock()


class RecoveryBusy(Exception):
    """`recover_page(wait=False)` found another recovery running (2026-12-10: a photo's upload waited behind a restoration
    that was itself waiting for the super-resolution server, a minute or more; the upload only wanted a character count)."""


def recover_page(data: bytes, *, paper_size: str, rotation_deg: int = 0, crop_box: dict[str, Any] | None = None,
                 margin_mm: float = 10.0, advice: "Advice | None" = None,
                 enlarge: "Callable[[np.ndarray, float], np.ndarray | None] | None" = None,
                 wait: bool = True) -> tuple[Page, v1.RecoveryStats, dict]:
    """Like `recovery.recover_page`; the third value describes the geometry (benchmark: map strokes back to the photo).
    `advice` (vlm_advisor.py) only chooses between branches of this module; no stroke comes from it. `enlarge`
    (sr_client.py) makes the enlarged copy of a small photo (see UPSCALE_MAX) instead of bicubic; None from it = bicubic.
    `wait=False`: raise `RecoveryBusy` at once when another recovery holds the lock instead of queueing behind it."""
    if not _ONE_AT_A_TIME.acquire(blocking=wait):
        raise RecoveryBusy
    try:
        return _recover_locked(data, paper_size=paper_size, rotation_deg=rotation_deg, crop_box=crop_box,
                               margin_mm=margin_mm, advice=advice, enlarge=enlarge)
    finally:
        _ONE_AT_A_TIME.release()


def _recover_locked(data: bytes, *, paper_size: str, rotation_deg: int, crop_box: dict[str, Any] | None, margin_mm: float,
                    advice: "Advice | None", enlarge) -> tuple[Page, v1.RecoveryStats, dict]:
    kw = dict(paper_size=paper_size, rotation_deg=rotation_deg, crop_box=crop_box, margin_mm=margin_mm, advice=advice,
              enlarge=enlarge)
    first = _recover_page(data, **kw)
    if advice is None:
        return first
    first[2]["advice"] = record = advice.summary()
    expected = record["expected_marks"]
    record["marks_found"] = first[2]["marks"]
    if not MARKS_CHECK or expected < MARKS_MIN or first[2]["marks"] >= MARKS_SHARE * expected:
        return first
    # many accents of the words the advisor read are missing as marks: once more, letting fainter ink in. The second
    # result is still only what the photo holds; it is kept when it found more marks without flooding the page
    try:
        second = _recover_page(data, faint_alpha=MARKS_FAINT_ALPHA, **kw)
    except AppError:
        second = None
    better = (second is not None and second[2]["marks"] > first[2]["marks"]
              and second[1].n_strokes <= MARKS_MAX_GROWTH * first[1].n_strokes)
    record["marks_retry"] = {"first": first[2]["marks"], "second": None if second is None else second[2]["marks"],
                             "kept": "second" if better else "first"}
    if better:
        second[2]["advice"] = record
        return second
    return first


def _recover_page(data: bytes, *, paper_size: str, rotation_deg: int, crop_box: dict[str, Any] | None,
                  margin_mm: float, advice: "Advice | None" = None,
                  faint_alpha: float | None = None, upscale: float = 1.0,
                  enlarge: "Callable[[np.ndarray, float], np.ndarray | None] | None" = None,
                  ) -> tuple[Page, v1.RecoveryStats, dict]:
    img = image_guard.decode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh. Vui lòng tải lại file jpg/png.")
    img = _apply_orientation(img, rotation_deg, crop_box)
    warnings: list[str] = []
    pre, enlarged_by = 1.0, None                            # the photo already enlarged by the model, and by whom
    if upscale > 1:
        big = enlarge(img, upscale) if enlarge is not None else None
        if big is not None and big.shape[:2] == (int(round(img.shape[0] * upscale)), int(round(img.shape[1] * upscale))):
            img, pre, upscale, enlarged_by = big, upscale, 1.0, "model"
        else:
            enlarged_by = "bicubic"

    # S1: the sheet, found on the photo at full size and straightened from it, THEN reduced to MAX_SIDE_PX: the writing keeps
    # all the photo's pixels instead of sharing them with the table around the sheet
    src_h, src_w = img.shape[:2]                           # the frame the advisor's boxes are fractions of
    found = paper_mod.find_paper(img)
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
        sc = upscale if upscale > 1 else 1.0 if pre > 1 else min(1.0, MAX_SIDE_PX / max(w0, h0))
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
        img = cv2.warpPerspective(img, homography, (w, h), flags=cv2.INTER_AREA if sc < 1 else cv2.INTER_CUBIC if sc > 1 else cv2.INTER_LINEAR,
                                  borderValue=(255, 255, 255))
        geo_scale = 1.0
    else:
        sc = upscale if upscale > 1 else 1.0 if pre > 1 else min(1.0, MAX_SIDE_PX / max(img.shape[:2]))
        if sc != 1:
            img = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_CUBIC)
        h, w = img.shape[:2]
        src_h, src_w = h, w
        mask = np.full((h, w), 255, np.uint8)
        homography = np.eye(3)
        geo_scale = sc
    geo_scale *= pre                                        # `to_photo_px` ends in the photo as uploaded
    sc *= pre                                               # from here on: working pixels per pixel of that photo

    # S2: flatten the sheet only
    anchor = None                                           # where a piece of ink must have a pixel to stay
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    by_colour = False
    # the advisor's "coloured or aged" is not enough (first real run, 2026-12-09: it said so of a tan letter in blue ink,
    # and the colour test thinned the writing, 848 -> 709 strokes): the paper's colour is measured; only "crumpled" is taken
    # from the advisor, since grey cannot tell creases from ink at all
    if COLOUR_INK == "auto" and (paper_chroma(img, mask) >= COLOUR_PAPER
                                 or (advice is not None and advice.paper_style == "crumpled_shadow")):
        tinted = _colour_grey(img, gray, mask)
        if tinted is not None:
            gray, by_colour = tinted, True
    if found is not None and found.method == "quad":
        ink, gray, _ = _sheet_ink(gray, mask, np.zeros_like(mask), grow=False, faint_alpha=faint_alpha)
    elif found is not None:
        band = paper_mod.edge_band(mask, max(3, int(round(EDGE_BAND * min(h, w)))))
        ink, gray, rim = _sheet_ink(gray, mask, band, faint_alpha=faint_alpha, bgr=img)
        ink = ink | rim
        anchor = ((mask > 0) & (band == 0) | (rim > 0)).astype(np.uint8) * 255
    else:
        ink = v1._binarise(gray, faint_alpha)
    ink = _remove_specks(ink)
    ink, angle = v1._deskew(ink)
    flat = v1._flatten(gray)
    if angle:
        rot = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        flat = cv2.warpAffine(flat, rot, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)
        img = cv2.warpAffine(img, rot, (w, h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))
        gray = cv2.warpAffine(gray, rot, (w, h), flags=cv2.INTER_LINEAR, borderValue=int(np.median(gray)))
        if anchor is not None:
            anchor = cv2.warpAffine(anchor, rot, (w, h), flags=cv2.INTER_NEAREST)
    removed: dict[str, np.ndarray] = {}                     # R4: what each stage took out (for `noise_removed`)
    ruling = None
    plain = advice is not None and advice.has_ruled_lines is False     # the advisor saw no ruling: nothing to take out
    if RULING and not plain:                                # S4: printed ruling out, crossings kept
        ink, ruling = ruling_mod.remove_ruling(ink, flat)
        removed["RULING"] = ruling.removed
    if FOLDS:                                               # S5: creases / long straight lines at any angle
        ink, removed["FOLD"], _ = folds_mod.remove_folds(ink, ruling_mod._pen_px(ink), 255 - flat)
    if anchor is not None and EDGE_AGAIN:
        # the band rule of S1 again, now that ruling and creases are gone: outline shadow joined to the writing only through
        # a ruled line (the owner's letter, R3) is a piece of its own and is dropped
        before = ink
        ink = _anchored(ink, anchor)
        removed["EDGE"] = before & ~ink
    removed["BLOB"] = _blobs(ink, img, ruling_mod._pen_px(ink))  # punch holes and other pieces far thicker than the pen
    ink = ink & ~removed["BLOB"]
    removed["TEAR"] = _gaps(ink, flat, ruling_mod._pen_px(ink))  # the table seen through a tear (2026-12-01)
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
    # how large one written character is in the working image, from the number of characters the advisor read: the model
    # itself called a 870 px photo of a 20-line letter "sharp" (it reads it well), but letters ~20 px apart have their
    # humps one or two pixels apart, which is what the split is for
    n_chars = sum(not c.isspace() for c in advice.transcript) if advice is not None else 0
    char_px = round(float(np.sqrt(bw * bh / n_chars)) / max(sc, 1.0), 1) if n_chars >= CHARS_MIN else None
    split = GAP_SPLIT == "on" or (GAP_SPLIT == "auto" and advice is not None
                                  and (advice.blurred or (char_px is not None and char_px < SMALL_CHAR_PX)))
    # a thick pen on writing of any size (see CRAMPED_PENS): the same split, with the smoothing a thick stroke needs
    pens_per_char = round(float(np.count_nonzero(ink)) / n_chars / pen_now ** 2, 1) if n_chars >= CHARS_MIN else None
    cramped = (not split and GAP_SPLIT == "auto" and enlarged_by is None
               and pens_per_char is not None and pens_per_char < CRAMPED_PENS)
    if split and enlarged_by is None and UPSCALE_MAX > 1 and sc == 1.0 and max(h, w) * UPSCALE_MAX <= UPSCALE_SIDE_PX:
        # small writing on a small photo: the whole recovery again on the photo enlarged (see UPSCALE_MAX)
        return _recover_page(data, paper_size=paper_size, rotation_deg=rotation_deg, crop_box=crop_box,
                             margin_mm=margin_mm, advice=advice, faint_alpha=faint_alpha, upscale=UPSCALE_MAX,
                             enlarge=enlarge)
    split = split or cramped
    fine = _fine_factor(pen_now, (bx1 - bx0) * (by1 - by0), RIDGE_PEN_PX if split else FINE_PEN_PX)
    split = split and fine > 1
    if fine > 1:
        noise = np.zeros_like(ink)
        for mask in removed.values():
            noise |= mask
        # S8b: a pen line 2-3 px wide (a small photo) closes the bowls of o / a / b and merges neighbouring strokes when
        # binarised, and its skeleton is a staircase. The cleaned ink stays the judge of WHERE ink is; its shape is taken
        # from an enlarged copy of the sheet
        box = (slice(by0, by1), slice(bx0, bx1))
        strokes_px, comp_of, width_px = _trace(_fine_ink(ink[box], gray[box], fine, noise[box], split, pen_now, faint_alpha,
                                                          RIDGE_SIGMA_THICK if cramped else RIDGE_SIGMA_PEN))
        strokes_px = [(np.asarray(p, float) + 0.5) / fine - 0.5 + (bx0, by0) for p in strokes_px]       # pixel centres
        width_px /= fine
    else:
        strokes_px, comp_of, width_px = _trace(ink)
    strokes_px, comp_of, mark_cuts = _free_marks(strokes_px, comp_of, gray, width_px)
    outside = None
    if TEXT_LINES and advice is not None and advice.text_lines and strokes_px:
        back = np.linalg.inv(homography)
        if angle:
            unrot = np.vstack([cv2.invertAffineTransform(cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)), [0, 0, 1]])
            back = back @ unrot
        rows = dark = cut = None
        if ruling is not None and ruling.n_lines + ruling.n_vertical and ruling.removed.any() and ink.any():
            dark = 255 - flat
            line_dark = float(np.median(dark[ruling.removed > 0]))
            pen_dark = float(np.percentile(dark[ink > 0], 75))
            if pen_dark - line_dark > ruling_mod.LIGHT_LINE:
                rows = cv2.dilate(ruling.removed | ruling.kept, np.ones((5, 5), np.uint8))
                cut = line_dark + TEXT_LINES_PEN * (pen_dark - line_dark)
        strokes_px, comp_of, outside = _drop_outside_lines(strokes_px, comp_of, advice.text_lines, back,
                                                           (src_w, src_h), width_px, rows, dark, cut)
    if width_px / sc < LOW_RES_PEN_PX:                     # S0: pen width in pixels of the photo as uploaded
        warnings.append("LOW_RESOLUTION")
    order = v1._reading_order(strokes_px, comp_of)
    marks = len({comp_of[i] for i, kind, _ in order if kind == "mark"})      # accents, dots: pieces of their own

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
        pts = _min_length(np.asarray(strokes_px[i], float) * s + (ox, oy))
        page.strokes.append(Stroke([(float(x), float(y)) for x, y in pts], kind))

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
                "offset_mm": (ox, oy), "placement": placement, "marks": marks,
                "branches": {"ink_by_colour": by_colour, "gap_split": bool(split), "ruling": bool(RULING and not plain),
                             "faint_alpha": faint_alpha, "char_px": char_px, "pens_per_char": pens_per_char, "thick_pen": cramped, "enlarged": enlarged_by, "mark_cuts": mark_cuts,
                             "outside_lines": outside},
                "noise_removed": noise_summary(removed, s, (ox, oy)),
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
