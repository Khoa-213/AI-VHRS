"""OT-1 recovery v2, stage S5 (docs/OT1_RECOVERY_V2_PLAN.md): remove fold creases and other long straight thin lines at ANY
angle from the binary ink (S4 handles printed ruling near the page's own angle; a crease of a folded letter runs anywhere).

  * candidates: straight segments at least `MIN_LEN` of the short side long (`cv2.HoughLinesP` on the ink). Handwriting has
    no straight run that long; a row of text can line up, so every candidate must also pass
  * the line test, sampled along the segment: ink on the segment at `ON_SHARE` of the points AND, at a little more than the
    allowed thickness (`MAX_THICK_PENS` pens) away on either side, ink at no more than `SIDE_SHARE` of them (thin across);
  * removed: segment pixels within that thickness; kept: pixels of the band touching ink that is not part of the line
    (a letter crossing the crease), as in S4.
  * 2026-12-01 (owner's real photos, docs/benchmarks/OT1_REAL_HANDWRITING_2026-12-01.md):
    - a FAMILY of at least `FAMILY_MIN` parallel lines (within `FAMILY_DEG`) is printed ruling however dark it is: squared
      paper photographed at an angle leaves grid lines S4 did not take (the keystone turns them away from the page's angle),
      and they are as dark as the pen, which the `PEN_SHARE` rule kept as underlines. A pen underline comes alone;
    - DASHED ruled lines: a second search bridges gaps up to `DASH_GAP_SHARE` of the short side; a segment is a dashed line
      when its ink comes in at least `DASH_RUNS` runs of about the same length (`DASH_SAME`), thin across, and it belongs
      to a family. A row of handwriting lines up too, but its pieces are not of one length.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

MIN_LEN = 0.15           # share of the short side
MAX_THICK_PENS = 1.6     # thickness of a crease, in pen widths (min 4 px)
ON_SHARE = 0.8
SIDE_SHARE = 0.3
MAX_GAP_PENS = 2.0       # gaps along a crease bridged by Hough
MAX_SEGMENTS = 400
PEN_SHARE = 0.6          # a segment at least this dark, relative to the ink's median darkness, is a pen stroke (an
                         # underline, the flourish under a signature), not a crease: creases are lighter than the pen
FAMILY_MIN = 4           # ... unless it is one of at least this many distinct parallel lines (printed ruling)
FAMILY_DEG = 10.0        # "parallel": within this many degrees (a keystone spreads a grid's columns by a few degrees)
FAMILY_SIDE = 0.1        # a family line as dark as the pen must also be BARE: ink beside it (at 1, 1.5 and 2 times the
                         # side offset) at no more than this share of its points. Rows of small writing on squared paper
                         # line up and are evenly spaced too (owner's photos 0 and 19 lost whole lines without this);
                         # a printed line only has letters crossing it here and there. Measured: text rows of photo
                         # 19 from 0.15, grid lines of photo 12 0.04-0.14; a line crossing many rows of writing is left
DASH_GAP_SHARE = 0.03    # dashed lines: gaps up to this share of the short side bridged by the second search
DASH_RUNS = 5            # a dashed line has at least this many dashes along the segment
DASH_SAME = 0.6          # ... and at least this share of them within +-40 % of the median dash length
DASH_ON = 0.35           # ... covering at least this share of the segment
EXTEND_RULED = False     # tried: a family's line cleared across the whole image. The found angle is off by a fraction of a
                         # degree, so far from the segment the band leaves the line (dashed -0.2, grid_tilt -0.5 F1)
DASH_PIECES = True       # dashes left over (in a row the segment search missed, or past a segment's ends): pieces of
                         # dash shape lying in a row of at least DASH_RUNS such pieces of about one length
DASH_ROW_PENS = 0.6      # "in a row": the centre of each piece within this many pen widths of the row's line (min 2 px)


def _segment_ok(ink: np.ndarray, x1: int, y1: int, x2: int, y2: int, off: int) -> bool:
    h, w = ink.shape
    n = int(math.hypot(x2 - x1, y2 - y1))
    if n < 2:
        return False
    t = np.linspace(0.0, 1.0, n)
    xs, ys = x1 + t * (x2 - x1), y1 + t * (y2 - y1)
    nx, ny = -(y2 - y1) / n, (x2 - x1) / n          # unit normal

    def hit(dx: float, dy: float) -> np.ndarray:
        px = np.clip(np.round(xs + dx).astype(int), 0, w - 1)
        py = np.clip(np.round(ys + dy).astype(int), 0, h - 1)
        return ink[py, px] > 0

    on = hit(0, 0) | hit(nx, ny) | hit(-nx, -ny)
    if on.mean() < ON_SHARE:
        return False
    side = hit(off * nx, off * ny) | hit(-off * nx, -off * ny)
    return float(side[on].mean()) <= SIDE_SHARE


def _bare(ink: np.ndarray, x1: int, y1: int, x2: int, y2: int, off: int) -> bool:
    """Little ink beside the segment (`FAMILY_SIDE`), looked for at 1, 1.5 and 2 times `off` on both sides."""
    h, w = ink.shape
    n = int(math.hypot(x2 - x1, y2 - y1))
    if n < 2:
        return False
    t = np.linspace(0.0, 1.0, n)
    xs, ys = x1 + t * (x2 - x1), y1 + t * (y2 - y1)
    nx, ny = -(y2 - y1) / n, (x2 - x1) / n
    side = np.zeros(n, bool)
    for k in (1.0, 1.5, 2.0):
        for sgn in (1, -1):
            px = np.clip(np.round(xs + sgn * k * off * nx).astype(int), 0, w - 1)
            py = np.clip(np.round(ys + sgn * k * off * ny).astype(int), 0, h - 1)
            side |= ink[py, px] > 0
    return float(side.mean()) <= FAMILY_SIDE


def _dashed_ok(ink: np.ndarray, x1: int, y1: int, x2: int, y2: int, off: int) -> bool:
    """A dashed line: ink along the segment in `DASH_RUNS`+ runs of about one length, thin across (as `_segment_ok`)."""
    h, w = ink.shape
    n = int(math.hypot(x2 - x1, y2 - y1))
    if n < 2:
        return False
    t = np.linspace(0.0, 1.0, n)
    xs, ys = x1 + t * (x2 - x1), y1 + t * (y2 - y1)
    nx, ny = -(y2 - y1) / n, (x2 - x1) / n

    def hit(dx: float, dy: float) -> np.ndarray:
        px = np.clip(np.round(xs + dx).astype(int), 0, w - 1)
        py = np.clip(np.round(ys + dy).astype(int), 0, h - 1)
        return ink[py, px] > 0

    on = hit(0, 0) | hit(nx, ny) | hit(-nx, -ny)
    if on.mean() < DASH_ON or not on.any():
        return False
    side = hit(off * nx, off * ny) | hit(-off * nx, -off * ny)
    if float(side[on].mean()) > SIDE_SHARE:
        return False
    edges = np.flatnonzero(np.diff(np.r_[0, on.astype(np.int8), 0]))
    runs = edges[1::2] - edges[0::2]
    runs = runs[runs >= 3]                                 # specks of grain are not dashes
    if len(runs) < DASH_RUNS:
        return False
    med = float(np.median(runs))
    return float(np.mean(np.abs(runs - med) <= 0.4 * med)) >= DASH_SAME


def dash_pieces(ink: np.ndarray, pen: float) -> np.ndarray:
    """Pieces of `ink` that are dashes of a dashed printed line: thin straight pieces (at most about a pen wide, at least 3
    times as long as wide and 3 pens long) of which at least `DASH_RUNS` of about one length (`DASH_SAME`, +-40 % of their
    median) lie on one straight line at one angle. A word's strokes are neither all straight nor of one length; an accent
    or a hyphen comes alone."""
    out = np.zeros_like(ink)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    cand = []
    for i in range(1, n):
        x, y, bw, bh, area = st[i]
        if max(bw, bh) < 3 * pen or area > 4 * max(bw, bh) * max(2.0, pen):
            continue
        pts = (np.column_stack(np.nonzero(lab[y:y + bh, x:x + bw] == i))[:, ::-1] + (x, y)).astype(np.float32)
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
        long_, short = max(rw, rh), min(rw, rh)
        if long_ < 3 * pen or long_ < 3 * max(short, 1.0) or short > max(2.5, 1.3 * pen):
            continue
        a = ang if rw >= rh else ang + 90.0                 # direction of the long side, degrees
        cand.append((i, cx, cy, long_, math.radians(a)))
    if len(cand) < DASH_RUNS:
        return out
    tol = max(2.0, DASH_ROW_PENS * pen)
    drop = np.zeros(n, bool)
    for i, cx, cy, ln, a in cand:
        if drop[i]:
            continue
        nx, ny = -math.sin(a), math.cos(a)
        row = [(j, l2) for j, x2, y2, l2, a2 in cand
               if abs((x2 - cx) * nx + (y2 - cy) * ny) <= tol and abs(math.sin(a2 - a)) <= math.sin(math.radians(5))]
        if len(row) < DASH_RUNS:
            continue
        lens = np.array([l2 for _, l2 in row])
        med = float(np.median(lens))
        same = [j for j, l2 in row if abs(l2 - med) <= 0.4 * med]
        if len(same) >= DASH_RUNS and len(same) >= DASH_SAME * len(row):
            drop[same] = True
    return (drop[lab] * 255).astype(np.uint8)


def _angle(x1: int, y1: int, x2: int, y2: int) -> float:
    return math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180.0


def _families(segs: list[tuple[int, int, int, int]], thick: int) -> list[int]:
    """For each segment, how many DISTINCT lines (offset across more than two thicknesses apart) run parallel to it,
    itself included."""
    out = []
    ang = [_angle(*s) for s in segs]
    mid = [((s[0] + s[2]) / 2, (s[1] + s[3]) / 2) for s in segs]
    for i, s in enumerate(segs):
        a = math.radians(ang[i])
        nx, ny = -math.sin(a), math.cos(a)
        offs = []
        for j in range(len(segs)):
            d = abs(ang[i] - ang[j])
            if min(d, 180 - d) <= FAMILY_DEG:
                offs.append(mid[j][0] * nx + mid[j][1] * ny)
        offs.sort()
        distinct = 1 + sum(1 for p, q in zip(offs, offs[1:]) if q - p > 2 * thick)
        out.append(distinct)
    return out


def _darkness(dark: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> float:
    """Median darkness along the segment (its darkest pixel across, +-1 px)."""
    h, w = dark.shape
    n = max(2, int(math.hypot(x2 - x1, y2 - y1)))
    t = np.linspace(0.0, 1.0, n)
    xs, ys = x1 + t * (x2 - x1), y1 + t * (y2 - y1)
    nx, ny = -(y2 - y1) / n, (x2 - x1) / n
    best = np.zeros(n, np.uint8)
    for k in (-1, 0, 1):
        px = np.clip(np.round(xs + k * nx).astype(int), 0, w - 1)
        py = np.clip(np.round(ys + k * ny).astype(int), 0, h - 1)
        best = np.maximum(best, dark[py, px])
    return float(np.median(best))


def remove_folds(ink: np.ndarray, pen: float, dark: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, int]:
    """Returns (ink without creases, removed pixels, number of segments removed). `dark` (255 - flattened grey, same
    geometry): when given, a segment as dark as the pen is left alone (`PEN_SHARE`)."""
    h, w = ink.shape
    min_len = max(40, int(MIN_LEN * min(h, w)))
    thick = int(math.ceil(max(4.0, MAX_THICK_PENS * pen)))
    lines = cv2.HoughLinesP(ink, 1, np.pi / 360, threshold=int(0.6 * min_len), minLineLength=min_len,
                            maxLineGap=max(3, int(round(MAX_GAP_PENS * pen))))
    empty = np.zeros_like(ink)
    off = thick // 2 + 2
    segs: list[tuple[int, int, int, int]] = []           # thin straight segments (solid or dashed), any darkness
    solid: list[bool] = []
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4)[:MAX_SEGMENTS]:
            if _segment_ok(ink, int(x1), int(y1), int(x2), int(y2), off):
                segs.append((int(x1), int(y1), int(x2), int(y2)))
                solid.append(True)
    if DASH_GAP_SHARE:
        gap = max(3, int(round(MAX_GAP_PENS * pen)), int(DASH_GAP_SHARE * min(h, w)))
        dashed = cv2.HoughLinesP(ink, 1, np.pi / 360, threshold=int(DASH_ON * min_len), minLineLength=min_len, maxLineGap=gap)
        if dashed is not None:
            for x1, y1, x2, y2 in dashed.reshape(-1, 4)[:MAX_SEGMENTS]:
                if _dashed_ok(ink, int(x1), int(y1), int(x2), int(y2), off):
                    segs.append((int(x1), int(y1), int(x2), int(y2)))
                    solid.append(False)
    family = _families(segs, thick) if FAMILY_MIN and segs else [1] * len(segs)
    band = np.zeros_like(ink)
    n = 0
    pen_dark = PEN_SHARE * float(np.median(dark[ink > 0])) if dark is not None and ink.any() else None
    for (x1, y1, x2, y2), is_solid, fam in zip(segs, solid, family):
        ruled = bool(FAMILY_MIN) and fam >= FAMILY_MIN
        if not is_solid and not ruled:
            continue                                 # a row of handwriting can look dashed; ruling comes as a set
        if pen_dark is not None and _darkness(dark, x1, y1, x2, y2) >= pen_dark:
            if not (ruled and _bare(ink, x1, y1, x2, y2, off)):
                continue                             # written with the pen: an underline, not a crease
        if ruled and EXTEND_RULED:
            # a printed line runs across the whole sheet; the search found only the stretch long enough to vote, the dashes
            # (or grid stretches) past its ends would stay as short strokes
            L = 2 * (h + w)
            d = np.array([x2 - x1, y2 - y1], np.float64)
            d /= max(np.linalg.norm(d), 1e-9)
            x1, y1 = int(round(x1 - d[0] * L)), int(round(y1 - d[1] * L))
            x2, y2 = int(round(x2 + d[0] * L)), int(round(y2 + d[1] * L))
        cv2.line(band, (x1, y1), (x2, y2), 255, thick | 1)
        n += 1
    on = band & ink
    rest = ink & ~on
    if DASH_PIECES:
        dashes = dash_pieces(rest, pen)
        on |= dashes
        rest &= ~dashes
    if not on.any():
        return ink, empty, 0
    # letters crossing the crease: band pixels next to ink that is not a sliver of the crease itself
    cnt, lab, st, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
    big = st[:, cv2.CC_STAT_AREA] >= max(8, int(2 * pen * pen))
    big[0] = False
    letters = (big[lab] * 255).astype(np.uint8)
    keep = on & cv2.dilate(letters, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(math.ceil(pen)) + 1,) * 2))
    removed = on & ~keep
    return rest | keep, removed, n
