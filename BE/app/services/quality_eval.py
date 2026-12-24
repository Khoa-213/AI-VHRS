"""Service G: how close is the written sheet to the approved sketch? (FR-49 support, NFR-04)

Input: a photo of the written sheet and the approved sketch page. Output: millimetre measurements and an overlay image.

  1. find the sheet anywhere in the photo (any colour, any table: four channels, several thresholds, the sheet's own
     proportions) and flatten the full-size photo (perspective warp) to the sheet's real size at PX_PER_MM;
  2. pick the one of the four possible orientations that matches the sketch best (readings that score close on a blurred
     match, such as a centred line and its 180-degree turn, are measured in full and the best fit kept);
  3. take the ink (anything clearly darker than the paper around it, so any ink colour works) and thin it to a centre-line;
  4. fine-align the ink to the sketch (small shift/rotation, reported, never hidden);
  5. measure, in mm: coverage (how much of the planned line has ink within `tol_mm`), extra ink, Chamfer, HD95, Hausdorff.

Honest limits, repeated in the result:
  * the measurement is only as good as the photo: a sheet that cannot be found gives PAPER_NOT_FOUND, one found too small
    to see the ink (under MIN_PHOTO_PX_PER_MM) gives PAPER_TOO_SMALL, never a guess;
  * the flattening assumes a flat sheet whose four corners are visible; its mm accuracy depends on the photo and has NOT been
    calibrated against a ruler: use `scale_check` with a photographed ruler before treating a mm value as a measurement;
  * PASS / NEEDS_REVIEW / FAIL use DEFAULT thresholds nobody has validated on real writing yet (`thresholds_source`).
    The technician's QC verdict stays the decision; this is a second opinion with numbers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from app.core.errors import AppError
from app.services import image_guard
from app.services.stroke_ai import recovery
from app.services.stroke_ai.trajectory import Page

PX_PER_MM = 5.0
DETECT_SIDE_PX = 1200                   # the sheet is looked for on a copy this size; the flattening reads the full-size photo
MIN_SHEET_AREA = 0.003                  # a sheet as small as 0.3 % of the frame is still looked at (the paper can be far away)
MIN_PHOTO_PX_PER_MM = 3.0               # below this the ink of a 0.5 mm pen is under 1.5 px: too coarse to measure in mm
ASPECT_TOL = 0.25                       # |log(seen ratio / sheet ratio)|: perspective changes the ratio, a wrong object more
MAX_EDGE_DENSITY = 0.12                 # a sheet is mostly plain paper; a screen, a keyboard or a book page is not
BORDER_PX = 3                           # a corner this close to the frame edge was cut by the frame: not a whole sheet
MIN_SIDE_EDGE = 0.6                     # every side of a sheet lies on a visible edge for most of its length (a shadow does not)
EDGE_TOL = 0.006                        # ... within this share of the picture's diagonal (about 9 px on the 1200 px copy)
MARGIN_MM = 2.0                         # the sheet's edge and its shadow are not ink
INK_RATIO = 0.78                        # darker than 78 % of the paper around it = ink
THRESHOLDS = {"pass": {"coverage_pct": 90.0, "chamfer_mm": 1.0, "extra_ink_pct": 10.0},
              "review": {"coverage_pct": 70.0},
              "tol_mm": 1.0, "source": "DEFAULT_UNCALIBRATED"}
METHOD = "service-g/1"
ORIENT_CLOSE = 0.8                      # readings scoring within 80 % of the best blurred match are measured in full


class EvalError(AppError):
    pass


@dataclass
class Measured:
    code: str
    metrics: dict[str, Any]
    overlay_jpeg: bytes | None
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"method": METHOD, "verdict": self.code, **self.metrics, "warnings": self.warnings, "thresholds": THRESHOLDS}


# ---------------------------------------------------------------------------------------------- finding the sheet
def _order(pts: np.ndarray) -> np.ndarray:
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], np.float32)   # tl, tr, br, bl


@dataclass
class Sheet:
    corners: np.ndarray                 # tl, tr, br, bl in the pixels of the full-size photo
    area_frac: float                    # share of the frame the sheet covers
    px_per_mm: float                    # the photo's resolution on the sheet, at its coarsest side
    how: str                            # the picture channel the sheet stood out in


def _channels(img: np.ndarray) -> dict[str, np.ndarray]:
    """Brightness alone misses a coloured sheet on a table of the same brightness (red paper on light wood): colour helps."""
    hsv, lab = cv2.cvtColor(img, cv2.COLOR_BGR2HSV), cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    return {"gray": cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), "sat": hsv[..., 1], "lab_a": lab[..., 1], "lab_b": lab[..., 2]}


def _quad(c: np.ndarray, w: int, h: int) -> tuple[np.ndarray, float] | None:
    """The four corners of a contour that outlines a whole quadrilateral inside the frame, or None."""
    area = cv2.contourArea(c)
    if area < MIN_SHEET_AREA * w * h or area > 0.985 * w * h:
        return None
    hull = cv2.convexHull(c)
    peri = cv2.arcLength(hull, True)
    for eps in (0.01, 0.02, 0.03, 0.045):
        ap = cv2.approxPolyDP(hull, eps * peri, True)
        if len(ap) == 4:
            break
    else:
        return None
    q = ap.reshape(4, 2).astype(np.float32)
    fill = area / max(cv2.contourArea(q), 1.0)
    if not 0.88 <= fill <= 1.12:                                    # the region is not a quadrilateral: not a sheet
        return None
    if (q[:, 0] < BORDER_PX).any() or (q[:, 1] < BORDER_PX).any() or (q[:, 0] > w - 1 - BORDER_PX).any() or (q[:, 1] > h - 1 - BORDER_PX).any():
        return None                                                 # a corner is cut by the frame: four corners are needed
    return _order(q), area


def _sides(q: np.ndarray) -> list[float]:
    return [float(np.linalg.norm(q[i] - q[(i + 1) % 4])) for i in range(4)]


def _aspect_ok(q: np.ndarray, sheet_ratio: float) -> bool:
    s = _sides(q)
    r = (s[0] + s[2]) / max(s[1] + s[3], 1e-6)
    if r <= 1e-6:                                                   # two opposite sides of length 0: a sliver, not a sheet
        return False
    return abs(np.log(max(r, 1 / r) / sheet_ratio)) <= ASPECT_TOL


def _plain(small: np.ndarray, q: np.ndarray) -> bool:
    """Mostly plain paper inside: a screen, a keyboard or a printed page has far more edges than a sheet with handwriting."""
    mask = np.zeros(small.shape[:2], np.uint8)
    cv2.fillConvexPoly(mask, q.astype(np.int32), 1)
    k = max(3, int(0.04 * min(_sides(q))))
    mask = cv2.erode(mask, np.ones((k, k), np.uint8))               # the sheet's own edge and shadow are not inside
    n = int(mask.sum())
    if n < 50:
        return False
    edges = cv2.Canny(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), 60, 160)
    return float((edges[mask > 0] > 0).mean()) <= MAX_EDGE_DENSITY


def _edge_fit(edge_dist: np.ndarray, q: np.ndarray, tol: float) -> float:
    """The weakest side's share of points that lie within `tol` px of an edge of the picture (the corners left out:
    they are rounded or shaded)."""
    h, w = edge_dist.shape
    worst = 1.0
    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        t = np.linspace(0.1, 0.9, 40)[:, None]
        pts = np.round(a + (b - a) * t).astype(int)
        pts[:, 0] = pts[:, 0].clip(0, w - 1)
        pts[:, 1] = pts[:, 1].clip(0, h - 1)
        worst = min(worst, float((edge_dist[pts[:, 1], pts[:, 0]] <= tol).mean()))
    return worst


def _edged(edge_dist: np.ndarray, q: np.ndarray) -> bool:
    """Each of the four sides runs along an edge of the picture for most of its length: a real paper border, not a
    shadow, a gradient or a region the thresholds happened to cut into a quadrilateral. A real sheet is folded, curled
    or wavy, so its border may be EDGE_TOL of the picture's diagonal away from the straight line between its corners
    (2026-12-03: a folded A4 sheet was refused when only 1-2 px were allowed)."""
    return _edge_fit(edge_dist, q, max(4.0, EDGE_TOL * float(np.hypot(*edge_dist.shape)))) >= MIN_SIDE_EDGE


def _overlap(a: np.ndarray, b: np.ndarray) -> float:
    """Intersection over union of two convex quadrilaterals."""
    inter, _ = cv2.intersectConvexConvex(a.astype(np.float32), b.astype(np.float32))
    union = cv2.contourArea(a.astype(np.float32)) + cv2.contourArea(b.astype(np.float32)) - inter
    return float(inter / union) if union > 0 else 0.0


def _refine(img: np.ndarray, corners: np.ndarray, channel: str, scale: float) -> np.ndarray:
    """Corners found on the small copy are off by about `scale` pixels on the full-size photo. Each side is fitted again
    there: along the side, the strongest step of the channel the sheet stood out in, across a narrow band; the four
    fitted lines meet at the refined corners. A fit that moves a corner further than the band is not trusted."""
    H, W = img.shape[:2]
    band = int(np.ceil(2 * scale)) + 3
    x0, y0 = (np.floor(corners.min(0)) - band - 2).astype(int).clip(0)
    x1, y1 = np.minimum((np.ceil(corners.max(0)) + band + 3).astype(int), [W, H])
    ch = cv2.GaussianBlur(_channels(img[y0:y1, x0:x1])[channel].astype(np.float32), (0, 0), max(1.0, scale / 2))
    gx, gy = cv2.Sobel(ch, cv2.CV_32F, 1, 0), cv2.Sobel(ch, cv2.CV_32F, 0, 1)
    q = corners - np.float32([x0, y0])
    centre = q.mean(0)
    lines = []
    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        d = (b - a) / max(float(np.linalg.norm(b - a)), 1e-6)
        n = np.float32([-d[1], d[0]])
        if np.dot(centre - a, n) < 0:
            n = -n                                                  # the normal points into the sheet
        pts = []
        for t in np.linspace(0.08, 0.92, 48):
            p = a + (b - a) * t
            offs = np.arange(-band, band + 1, dtype=np.float32)
            xy = np.round(p + offs[:, None] * n).astype(int)
            okm = (xy[:, 0] >= 0) & (xy[:, 1] >= 0) & (xy[:, 0] < ch.shape[1]) & (xy[:, 1] < ch.shape[0])
            if okm.sum() < 3:
                continue
            xy, o = xy[okm], offs[okm]
            g = np.abs(gx[xy[:, 1], xy[:, 0]] * n[0] + gy[xy[:, 1], xy[:, 0]] * n[1])
            if g.max() > 0:
                pts.append(p + o[int(np.argmax(g))] * n)
        if len(pts) < 12:
            return corners
        vx, vy, px, py = cv2.fitLine(np.float32(pts), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append((np.float32([px, py]), np.float32([vx, vy])))
    out = []
    for i in range(4):                                              # corner i is where side i-1 meets side i
        (p1, v1), (p2, v2) = lines[i - 1], lines[i]
        m = np.array([[v1[0], -v2[0]], [v1[1], -v2[1]]], np.float64)
        if abs(np.linalg.det(m)) < 1e-6:
            return corners
        t = np.linalg.solve(m, (p2 - p1).astype(np.float64))[0]
        out.append(p1 + v1 * t)
    out = np.float32(out)
    if np.abs(out - q).max() > 2 * band:
        return corners
    return out + np.float32([x0, y0])


def find_sheets(img: np.ndarray, sheet_mm: tuple[float, float]) -> list[Sheet]:
    """Every whole sheet-shaped region of the photo, largest first.

    Looked for on a copy at most DETECT_SIDE_PX wide, in four channels (brightness, saturation, Lab a and b) and at
    several thresholds each, so a coloured or grey sheet on a table of any colour stands out in at least one of them.
    A region counts only if all four corners are inside the frame, its sides have the sheet's proportions (within the
    perspective tolerance) and it is mostly plain inside. The corners are scaled back to the full-size photo."""
    H, W = img.shape[:2]
    f = min(1.0, DETECT_SIDE_PX / max(H, W))
    small = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else img
    h, w = small.shape[:2]
    ratio = max(sheet_mm) / min(sheet_mm)
    found: list[tuple[np.ndarray, float, str]] = []
    all_edges = np.zeros((h, w), np.uint8)
    for name, ch in _channels(small).items():
        ch = cv2.GaussianBlur(ch, (0, 0), 1.5)
        binaries = []
        otsu, _ = cv2.threshold(ch, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        levels = {float(otsu), *(float(v) for v in np.percentile(ch, range(10, 100, 10)))}
        for t in sorted(levels):
            _, bw = cv2.threshold(ch, t, 255, cv2.THRESH_BINARY)
            binaries += [bw, 255 - bw]
        edges = cv2.dilate(cv2.Canny(ch, 20, 60), np.ones((3, 3), np.uint8))
        all_edges |= edges
        for bw in binaries:
            bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            for c in cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
                if (r := _quad(c, w, h)) is not None:
                    found.append((r[0], r[1], name))
        for c in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
            if (r := _quad(c, w, h)) is not None:
                found.append((r[0], r[1], name))

    edge_dist = cv2.distanceTransform((all_edges == 0).astype(np.uint8), cv2.DIST_L2, 3)
    # One sheet is found many times, in several channels and thresholds, with corners a little apart. Overlapping finds
    # are the same sheet: keep the one whose four sides sit tightest on the picture's edges.
    kept: list[tuple[np.ndarray, float, str, float]] = []
    for q, area, name in sorted(found, key=lambda x: -x[1]):
        if not _aspect_ok(q, ratio) or not _edged(edge_dist, q) or not _plain(small, q):
            continue
        fit = _edge_fit(edge_dist, q, 2.0) + 0.5 * _edge_fit(edge_dist, q, 4.0)
        same = next((i for i, k in enumerate(kept) if _overlap(k[0], q) > 0.7), None)
        if same is None:
            kept.append((q, area, name, fit))
        elif fit > kept[same][3]:
            kept[same] = (q, area, name, fit)
    sheets: list[Sheet] = []
    for q, area, name, _ in sorted(kept, key=lambda k: -k[1]):
        full = _refine(img, q / f, name, 1.0 / f)
        s = sorted(_sides(full))
        px_mm = min(s[0] / min(sheet_mm), s[2] / max(sheet_mm))     # the shorter of each pair of sides: the far edge counts
        sheets.append(Sheet(full.astype(np.float32), area / (w * h), px_mm, name))
    return sheets


def find_sheet(img: np.ndarray, sheet_mm: tuple[float, float] = (148.0, 210.0)) -> tuple[np.ndarray, str]:
    """Corners (tl, tr, br, bl) of the largest whole sheet in the photo, and the channel it was found in."""
    sheets = find_sheets(img, sheet_mm)
    if not sheets:
        raise EvalError(422, "PAPER_NOT_FOUND", PAPER_NOT_FOUND_MSG)
    return sheets[0].corners, sheets[0].how


PAPER_NOT_FOUND_MSG = ("Không tìm thấy tờ giấy trong ảnh. Chụp sao cho thấy đủ 4 góc tờ giấy (không bị khung ảnh cắt), "
                       "tờ giấy không bị vật khác che, đủ sáng.")


def _warp(img: np.ndarray, corners: np.ndarray, w_mm: float, h_mm: float) -> np.ndarray:
    W, H = int(round(w_mm * PX_PER_MM)), int(round(h_mm * PX_PER_MM))
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], np.float32)
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(corners, dst), (W, H), flags=cv2.INTER_AREA)


# ---------------------------------------------------------------------------------------------- ink and sketch masks
def _paper_ratio(flat_bgr: np.ndarray) -> np.ndarray:
    """Brightness of each pixel against the paper around it: about 1 on plain paper of any colour, low on ink."""
    gray = cv2.cvtColor(flat_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) + 1.0
    m = int(MARGIN_MM * PX_PER_MM)
    gray[:m, :], gray[-m:, :], gray[:, :m], gray[:, -m:] = (float(np.median(gray[m:-m, m:-m])),) * 4
    # ^ a table brighter than the sheet (light wood under red paper) must not raise the paper brightness at the edges
    paper = cv2.GaussianBlur(cv2.dilate(gray, np.ones((15, 15), np.uint8)), (0, 0), 20)     # local paper brightness, ignoring thin ink
    return gray / paper


def ink_mask(flat_bgr: np.ndarray) -> np.ndarray:
    m = int(MARGIN_MM * PX_PER_MM)
    ink = (_paper_ratio(flat_bgr) < INK_RATIO).astype(np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    ink[:m, :], ink[-m:, :], ink[:, :m], ink[:, -m:] = 0, 0, 0, 0
    return ink


def sketch_masks(page: Page, width_mm: float) -> tuple[np.ndarray, np.ndarray]:
    """(thick: where ink should be, thin: the 1-px centre-line of the plan)."""
    W, H = int(round(page.width_mm * PX_PER_MM)), int(round(page.height_mm * PX_PER_MM))
    thick, thin = np.zeros((H, W), np.uint8), np.zeros((H, W), np.uint8)
    t = max(1, int(round(width_mm * PX_PER_MM)))
    for s in page.strokes:
        pts = np.round(np.array(s.points, np.float32) * PX_PER_MM).astype(np.int32)
        if len(pts) == 1:
            cv2.circle(thick, tuple(int(v) for v in pts[0]), max(1, t // 2), 1, -1)
            thin[int(pts[0][1]), int(pts[0][0])] = 1
        else:
            cv2.polylines(thick, [pts], False, 1, t, cv2.LINE_8)
            cv2.polylines(thin, [pts], False, 1, 1, cv2.LINE_8)
    return thick, thin


def _blur(m: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(m.astype(np.float32), (0, 0), 4)


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a - a.mean(), b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / d) if d > 0 else 0.0


def _align(ink: np.ndarray, thick: np.ndarray) -> tuple[np.ndarray, dict[str, float] | None]:
    """Small Euclidean alignment of the measured ink onto the plan. Returns the aligned ink and what was applied (None: identity)."""
    s = 0.25                                                        # coarse enough to be fast and to tolerate thin-stroke noise
    a = cv2.resize(_blur(thick), None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    b = cv2.resize(_blur(ink), None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    warp = np.eye(2, 3, dtype=np.float32)
    try:
        _, warp = cv2.findTransformECC(a, b, warp, cv2.MOTION_EUCLIDEAN,
                                       (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 80, 1e-5), None, 5)
    except cv2.error:
        return ink, None
    full = warp.copy()
    full[:, 2] /= s
    aligned = cv2.warpAffine(ink, full, (ink.shape[1], ink.shape[0]), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
    return aligned, {"dx_mm": round(float(full[0, 2]) / PX_PER_MM, 2), "dy_mm": round(float(full[1, 2]) / PX_PER_MM, 2),
                     "rot_deg": round(float(np.degrees(np.arctan2(full[1, 0], full[0, 0]))), 2)}


# ---------------------------------------------------------------------------------------------- the evaluation
def evaluate(photo: bytes, page: Page, *, stroke_width_mm: float = 0.5, tol_mm: float | None = None) -> Measured:
    tol = tol_mm or THRESHOLDS["tol_mm"]
    img = image_guard.decode(photo, cv2.IMREAD_COLOR)
    if img is None:
        raise EvalError(422, "PHOTO_UNREADABLE", "Không đọc được ảnh.")
    thick, thin = sketch_masks(page, stroke_width_mm)
    if thin.sum() == 0:
        raise EvalError(422, "SKETCH_EMPTY", "Phác thảo không có nét nào để so sánh.")
    sheets = find_sheets(img, (page.width_mm, page.height_mm))
    if not sheets:
        raise EvalError(422, "PAPER_NOT_FOUND", PAPER_NOT_FOUND_MSG)
    sharp = [s for s in sheets if s.px_per_mm >= MIN_PHOTO_PX_PER_MM]
    if not sharp:                                                   # found, but too far away to see the ink: say so, never guess
        big = sheets[0]
        raise EvalError(422, "PAPER_TOO_SMALL",
                        f"Tờ giấy trong ảnh quá nhỏ để đo nét chữ (khoảng {big.px_per_mm:.1f} điểm ảnh/mm, cần từ "
                        f"{MIN_PHOTO_PX_PER_MM:.0f}). Chụp gần hơn để tờ giấy to hơn trong khung, vẫn thấy đủ 4 góc.",
                        {"photo_px_per_mm": round(big.px_per_mm, 2), "min_px_per_mm": MIN_PHOTO_PX_PER_MM,
                         "sheet_area_pct": round(100 * big.area_frac, 2)})

    cands = []
    for sheet in sharp[:4]:                                         # more than one sheet-like region: the one with this writing
        for k in range(4):                                          # which corner is the sheet's top-left? try all four
            rolled = np.roll(sheet.corners, -k, axis=0)
            flat = _warp(img, rolled, page.width_mm, page.height_mm)
            ink = ink_mask(flat)
            cands.append((_ncc(_blur(ink), _blur(thick)), flat, ink, sheet))
    cands.sort(key=lambda c: -c[0])
    score = cands[0][0]
    warnings: list[str] = []
    if len(sharp) > 1:
        warnings.append(f"Ảnh có {len(sharp)} vùng giống tờ giấy; đã chọn vùng khớp phác thảo nhất.")
    if score < 0.05:
        raise EvalError(422, "NO_MATCH", "Ảnh không khớp với phác thảo (không thấy chữ tương ứng). Kiểm tra đúng tờ và đúng đơn.",
                        {"match_score": round(score, 3)})
    # The blurred match cannot tell a writing from itself turned 180 degrees when it is centred on the page (one line in the
    # middle: job 4484, 2026-12-05, the upside-down reading scored higher and failed a good sheet). Every reading that scores
    # close to the best is measured in full and the one whose ink lies best on the plan is kept.
    mm = 1.0 / PX_PER_MM
    dt_plan = cv2.distanceTransform((1 - thin).astype(np.uint8), cv2.DIST_L2, 5) * mm        # distance to the plan's centre-line
    best = None
    for cand_score, flat, ink, sheet in cands:
        if cand_score < ORIENT_CLOSE * score:
            break
        ink, align = _align(ink, thick)
        skel = recovery.zhang_suen(ink)
        if skel.sum() == 0:
            continue
        dt_ink = cv2.distanceTransform((1 - skel.astype(np.uint8)), cv2.DIST_L2, 5) * mm      # distance to the measured centre-line
        d_extra = dt_plan[skel]                                      # measured ink -> plan ("is there ink where it should not be")
        d_missing = dt_ink[thin > 0]                                 # plan -> measured ink ("is the planned line there")
        coverage = 100.0 * float((d_missing <= tol).mean())
        extra = 100.0 * float((d_extra > tol).mean())
        if best is None or coverage - extra > best[0]:
            best = (coverage - extra, cand_score, flat, sheet, align, skel, dt_ink, d_extra, d_missing, coverage, extra)
    if best is None:
        raise EvalError(422, "NO_INK", "Không thấy nét mực trên tờ giấy trong ảnh.")
    _, score, flat, sheet, align, skel, dt_ink, d_extra, d_missing, coverage, extra = best
    chamfer = 0.5 * (float(d_extra.mean()) + float(d_missing.mean()))
    allv = np.concatenate([d_extra, d_missing])
    metrics = {"coverage_pct": round(coverage, 1), "extra_ink_pct": round(extra, 1), "chamfer_mm": round(chamfer, 3),
               "hd95_mm": round(float(np.percentile(allv, 95)), 3), "hausdorff_mm": round(float(allv.max()), 3), "tol_mm": tol,
               "match_score": round(score, 3), "alignment": align, "sheet_found": "quad", "sheet_channel": sheet.how,
               "photo_px_per_mm": round(sheet.px_per_mm, 2), "sheet_area_pct": round(100 * sheet.area_frac, 2), "sheet_mm": [page.width_mm, page.height_mm],
               "px_per_mm": PX_PER_MM, "stroke_width_mm": stroke_width_mm,
               "scale_check": "NOT_CALIBRATED: mm values assume a flat sheet; photograph a ruler to verify before trusting them"}
    p, r = THRESHOLDS["pass"], THRESHOLDS["review"]
    if coverage >= p["coverage_pct"] and chamfer <= p["chamfer_mm"] and extra <= p["extra_ink_pct"]:
        code = "PASS"
    elif coverage >= r["coverage_pct"]:
        code = "NEEDS_REVIEW"
    else:
        code = "FAIL"

    # overlay: the photo, flattened, its paper turned white (a red or green sheet would hide the marks of the same colour);
    # blue = measured centre-line, green = planned and present, red = planned but missing
    ov = cv2.cvtColor(np.clip(_paper_ratio(flat) * 290.0, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    ov[skel] = (255, 120, 0)
    present = (thin > 0) & (dt_ink <= tol)
    missing = (thin > 0) & (dt_ink > tol)
    ov[cv2.dilate(present.astype(np.uint8), np.ones((2, 2), np.uint8)) > 0] = (60, 180, 60)
    ov[cv2.dilate(missing.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = (40, 40, 230)
    ok, buf = cv2.imencode(".jpg", ov, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return Measured(code, metrics, buf.tobytes() if ok else None, warnings)
