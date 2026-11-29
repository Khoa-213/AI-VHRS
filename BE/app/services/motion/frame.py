"""Paper frame -> robot base frame (SRS S7). Pure numpy, no I/O, no robot.

The paper frame is the trajectory frame: millimetres, origin at the top-left corner, x to the right, y downwards.
The technician probes the sheet with the pen tip and the robot reports the TCP positions in the robot BASE frame:

  P0  the paper origin (top-left corner)
  P1  a point on the paper's +x axis (e.g. the top-right corner)
  P2  a point on the paper's +y axis (e.g. the bottom-left corner)
  P3.. optional extra touch points anywhere on the sheet (a grid); they only refine the height map.

p_base = origin + x * x_hat + y * y_hat + (h(x, y) + lift) * normal, where `normal` points away from the paper towards
the tool side and h is the paper's height above the plane through P0, P1, P2 as measured by the extra points
(a least-squares plane over all probes, so a sheet that is not parallel to the robot plane is handled).

Nothing here guesses a physical value. A frame is built only from probe points; the sanity thresholds in FrameChecks
are software acceptance limits for the probe data, not properties of the robot or the paper.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np


class FrameError(ValueError):
    def __init__(self, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details


@dataclass(frozen=True)
class FrameChecks:
    """Acceptance limits for the probe data (software limits, adjustable per workshop)."""
    min_baseline_mm: float = 20.0       # P0-P1 and P0-P2 must be at least this far apart
    max_axes_skew_deg: float = 3.0      # P1-P0 and P2-P0 must be perpendicular within this (a sheet is rectangular)
    min_normal_z: float = 0.5           # |normal . robot +Z|: the sheet may not be steeper than ~60 deg from horizontal
    max_plane_residual_mm: float = 1.0  # extra probes further than this from the fitted plane mean a bad probe
    # P0-P1 and P0-P2 must match the width and height of the sheet the job writes on within this (sheet_mismatch). The
    # sizes differ by 43 mm or more (A6 105 x 148, A5 148 x 210, A4 210 x 297), so this tells them apart and still accepts a
    # pen tip set down a few millimetres inside a corner. A chosen limit, not a measured one.
    max_sheet_size_dev_mm: float = 10.0
    # A saved position's four measured corners are replaced by the sheet-sized rectangle that fits them best (fit_sheet,
    # owner 2026-11-29); a corner further than this from it was set down wrong and must be measured again. A chosen limit.
    max_corner_dev_mm: float = 3.0


CORNERS = ("P0", "P1", "P2", "P3")              # top-left, top-right, bottom-left, bottom-right


@dataclass(frozen=True)
class SheetFit:
    """The rectangle of the sheet's real size that is closest to the four measured corners (fit_sheet)."""
    points: list[dict[str, float]]              # P0..P3 on the rectangle, then any extra probe points unchanged
    deviations_mm: list[float]                  # per corner: measured -> fitted distance (3D)
    plane_max_mm: float                         # largest distance of a measured corner from the fitted plane
    limit_mm: float
    # The least-squares fit shares one misplaced corner's error out over all four (a corner 6 mm off shows ~3 mm on two
    # corners), so the deviations alone do not say which corner to measure again. `suspect` is the corner whose removal
    # leaves the other three agreeing best with the sheet's rectangle; set only when a corner is over the limit.
    suspect: str | None = None

    @property
    def max_mm(self) -> float:
        return max(self.deviations_mm)

    @property
    def off(self) -> list[str]:
        return [n for n, d in zip(CORNERS, self.deviations_mm) if d > self.limit_mm]

    def to_dict(self) -> dict[str, Any]:
        return {"corners": [{"corner": n, "deviation_mm": d, "ok": d <= self.limit_mm} for n, d in zip(CORNERS, self.deviations_mm)],
                "max_deviation_mm": round(self.max_mm, 2), "plane_max_mm": self.plane_max_mm, "limit_mm": self.limit_mm,
                "ok": not self.off, "suspect": self.suspect}


def fit_sheet(probe_points: Sequence[Any], width_mm: float, height_mm: float, checks: FrameChecks = FrameChecks()) -> SheetFit:
    """Corners measured by hand are a few millimetres off and do not form a rectangle; the sheet is one. Fits the sheet's
    rectangle (its true width and height, never scaled) to the four corners P0..P3 by least squares: a plane through the four
    points, then the rotation and shift in that plane that bring the rectangle's corners closest to the measured ones. Every
    corner's error is shared out instead of P0 and P1 alone setting the whole sheet. Extra probe points after P3 are kept as
    they are. The caller has already refused mirrored or degenerate points (build_frame)."""
    if len(probe_points) < 4:
        raise FrameError("PROBE_CHECK_POINT_REQUIRED", "Cần đủ bốn góc P0, P1, P2, P3 để khớp hình chữ nhật của tờ giấy.")
    pts = np.array([_vec(p, i) for i, p in enumerate(probe_points[:4])])
    fitted, plane = _fit_rectangle(pts, width_mm, height_mm, range(4))
    dev = [round(float(v), 2) for v in np.linalg.norm(fitted - pts, axis=1)]
    suspect = None
    if max(dev) > checks.max_corner_dev_mm:
        # leave each corner out in turn; the three left that fit the rectangle best point at the one to measure again
        worst = [float(np.max(np.linalg.norm(f - pts, axis=1)[[k for k in range(4) if k != i]]))
                 for i in range(4) for f in [_fit_rectangle(pts, width_mm, height_mm, [k for k in range(4) if k != i])[0]]]
        suspect = CORNERS[int(np.argmin(worst))]
    out = [{"x": round(float(p[0]), 3), "y": round(float(p[1]), 3), "z": round(float(p[2]), 3)} for p in fitted]
    out += [dict(p) for p in probe_points[4:]]
    return SheetFit(points=out, deviations_mm=dev, plane_max_mm=plane, limit_mm=checks.max_corner_dev_mm, suspect=suspect)


def _fit_rectangle(pts: np.ndarray, width_mm: float, height_mm: float, use) -> tuple[np.ndarray, float]:
    """The sheet's rectangle (corners P0..P3, 3D) fitted to the measured corners `use` (all four, or three of them), and the
    largest distance of those corners from their plane. The plane comes from all four corners."""
    centre = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - centre)
    normal = vt[2] if vt[2][2] >= 0 else -vt[2]
    # in-plane axes along the sheet's measured edges: x from the left edge to the right one, y from the top edge down
    along_x = (pts[1] - pts[0]) + (pts[3] - pts[2])
    x_hat = along_x - float(along_x @ normal) * normal
    x_hat /= np.linalg.norm(x_hat)
    y_hat = np.cross(normal, x_hat)
    if float(y_hat @ ((pts[2] - pts[0]) + (pts[3] - pts[1]))) < 0:
        y_hat = -y_hat
    q = np.stack([(pts - centre) @ x_hat, (pts - centre) @ y_hat], axis=1)        # measured corners in the plane
    ref = np.array([[0.0, 0.0], [width_mm, 0.0], [0.0, height_mm], [width_mm, height_mm]])
    idx = list(use)
    ra, qa = ref[idx], q[idx]
    a, b = ra - ra.mean(axis=0), qa - qa.mean(axis=0)
    u, _, vt2 = np.linalg.svd(a.T @ b)
    d = np.sign(np.linalg.det(u @ vt2)) or 1.0
    rot = u @ np.diag([1.0, d]) @ vt2                                             # rotation only: the corner order is kept
    fitted2 = (ref - ra.mean(axis=0)) @ rot + qa.mean(axis=0)
    fitted = centre + np.outer(fitted2[:, 0], x_hat) + np.outer(fitted2[:, 1], y_hat)
    plane = round(float(np.max(np.abs((pts - centre) @ normal))), 2)
    return fitted, plane


@dataclass(frozen=True)
class PaperFrame:
    origin: np.ndarray                   # robot-frame position of paper (0, 0) on the plane through P0
    x_axis: np.ndarray
    y_axis: np.ndarray
    normal: np.ndarray                   # unit, towards the tool side (positive robot Z component)
    height_coeffs: tuple[float, float, float]   # h(x, y) = a*x + b*y + c, mm along `normal` (zero for 3 probes)
    n_probes: int
    plane_rms_mm: float                  # RMS distance of all probes to the fitted plane (0.0 with 3 probes)
    plane_max_mm: float
    # TP-09: True when P0 -> P1 -> P2 turn the "wrong" way seen from the tool side. A sheet read from above has its y axis
    # to the right-hand side of its x axis, so x_hat x y_hat points INTO the paper; when it points up instead, P1 and P2 were
    # probed in the other order (or typed the other way round) and everything written comes out as a mirror image.
    mirrored: bool = False

    def height(self, x_mm: float | np.ndarray, y_mm: float | np.ndarray) -> float | np.ndarray:
        a, b, c = self.height_coeffs
        return a * np.asarray(x_mm) + b * np.asarray(y_mm) + c

    def to_base(self, xy_mm: np.ndarray, lift_mm: float | np.ndarray = 0.0) -> np.ndarray:
        """Map paper points (N, 2) to robot base-frame points (N, 3); `lift_mm` is along the normal (+ = off the paper)."""
        xy = np.atleast_2d(np.asarray(xy_mm, dtype=np.float64))
        h = self.height(xy[:, 0], xy[:, 1]) + lift_mm
        return (self.origin + np.outer(xy[:, 0], self.x_axis) + np.outer(xy[:, 1], self.y_axis)
                + np.outer(h, self.normal))

    def to_dict(self) -> dict[str, Any]:
        return {"origin": self.origin.tolist(), "x_axis": self.x_axis.tolist(), "y_axis": self.y_axis.tolist(),
                "normal": self.normal.tolist(), "height_coeffs": list(self.height_coeffs), "n_probes": self.n_probes,
                "plane_rms_mm": self.plane_rms_mm, "plane_max_mm": self.plane_max_mm, "mirrored": self.mirrored}


def _vec(p: Any, i: int) -> np.ndarray:
    try:
        v = np.array([float(p["x"]), float(p["y"]), float(p["z"])], dtype=np.float64)
    except (KeyError, TypeError, ValueError) as exc:
        raise FrameError("INVALID_PROBE_POINTS", f"Điểm dò {i}: cần x, y, z là số.") from exc
    if not np.all(np.isfinite(v)):
        raise FrameError("INVALID_PROBE_POINTS", f"Điểm dò {i}: toạ độ không hữu hạn.")
    return v


def sheet_mismatch(probe_points: Sequence[Any], width_mm: float, height_mm: float,
                   checks: FrameChecks = FrameChecks()) -> dict[str, float] | None:
    """Do the measured corners span the sheet that is to be written? None = they do.

    The frame only takes its origin and its directions from the probes: it never scales. A calibration measured on an A4
    sheet therefore "works" for an A5 job without any error, and the writing lands wherever the A4 sheet was, on the table if
    the smaller sheet is clamped elsewhere. This compares P0-P1 with the page width and P0-P2 with the page height, which
    holds when P0, P1, P2 are probed at the top-left, top-right and bottom-left corners (calibration.example.json).
    Returns the measured and expected lengths when they differ by more than `max_sheet_size_dev_mm`."""
    if len(probe_points) < 3:
        return None
    p0, p1, p2 = (_vec(p, i) for i, p in enumerate(probe_points[:3]))
    l1, l2 = float(np.linalg.norm(p1 - p0)), float(np.linalg.norm(p2 - p0))
    tol = checks.max_sheet_size_dev_mm
    if abs(l1 - width_mm) <= tol and abs(l2 - height_mm) <= tol:
        return None
    return {"p0p1_mm": round(l1, 1), "p0p2_mm": round(l2, 1), "width_mm": float(width_mm), "height_mm": float(height_mm),
            "tolerance_mm": tol}


def sheet_mismatch_text(m: dict[str, float], paper_size: str = "") -> str:
    name = f" {paper_size}" if paper_size else ""
    return (f"Các góc giấy đã đo cách nhau {m['p0p1_mm']:g} x {m['p0p2_mm']:g} mm, không khớp khổ giấy{name} "
            f"({m['width_mm']:g} x {m['height_mm']:g} mm, sai lệch cho phép {m['tolerance_mm']:g} mm). Toạ độ này được đo trên "
            "một tờ giấy khác khổ, hoặc P1 / P2 không nằm ở góc trên-phải / dưới-trái.")


def build_frame(probe_points: Sequence[Any], checks: FrameChecks = FrameChecks()) -> PaperFrame:
    """Build the paper frame from probe points given as [{"x","y","z"}] in the robot base frame, in mm."""
    if len(probe_points) < 3:
        raise FrameError("INVALID_PROBE_POINTS", "Cần ít nhất 3 điểm dò (P0, P1, P2).")
    pts = [_vec(p, i) for i, p in enumerate(probe_points)]
    p0, p1, p2 = pts[:3]
    v1, v2 = p1 - p0, p2 - p0
    l1, l2 = float(np.linalg.norm(v1)), float(np.linalg.norm(v2))
    if l1 < checks.min_baseline_mm or l2 < checks.min_baseline_mm:
        raise FrameError("PROBE_BASELINE_TOO_SHORT",
                         f"P0-P1 và P0-P2 phải dài ít nhất {checks.min_baseline_mm:g} mm.", {"p0p1_mm": l1, "p0p2_mm": l2})
    x_hat = v1 / l1
    y_raw = v2 - float(np.dot(v2, x_hat)) * x_hat           # Gram-Schmidt
    ly = float(np.linalg.norm(y_raw))
    if ly < 1e-9:
        raise FrameError("INVALID_PROBE_POINTS", "P0, P1, P2 thẳng hàng: không xác định được mặt giấy.")
    y_hat = y_raw / ly
    cos_axes = float(np.dot(v1, v2)) / (l1 * l2)
    skew = abs(90.0 - math.degrees(math.acos(max(-1.0, min(1.0, cos_axes)))))
    if skew > checks.max_axes_skew_deg:
        raise FrameError("PROBE_AXES_NOT_PERPENDICULAR",
                         f"P0-P1 và P0-P2 lệch vuông góc {skew:.2f} độ (tối đa {checks.max_axes_skew_deg:g}).",
                         {"skew_deg": skew})
    normal = np.cross(x_hat, y_hat)
    mirrored = bool(normal[2] > 0)                            # before the flip below: which way the probes turn (TP-09)
    if normal[2] < 0:
        normal = -normal                                      # the tool side is the side that looks up
    if abs(float(normal[2])) < checks.min_normal_z:
        raise FrameError("PAPER_PLANE_TOO_STEEP", "Mặt giấy dốc quá giới hạn so với mặt phẳng nằm ngang của robot.",
                         {"normal_z": float(normal[2])})

    # height of each probe above the plane P0/x_hat/y_hat, as a function of its paper coordinates
    rel = np.array([p - p0 for p in pts])
    u, w, h = rel @ x_hat, rel @ y_hat, rel @ normal
    if len(pts) > 3:
        a_mat = np.stack([u, w, np.ones_like(u)], axis=1)
        (a, b, c), *_ = np.linalg.lstsq(a_mat, h, rcond=None)
        resid = h - a_mat @ np.array([a, b, c])
        rms, mx = float(np.sqrt(np.mean(resid ** 2))), float(np.max(np.abs(resid)))
        if mx > checks.max_plane_residual_mm:
            raise FrameError("PROBE_NOT_ON_PLANE",
                             f"Có điểm dò cách mặt phẳng khớp {mx:.2f} mm (tối đa {checks.max_plane_residual_mm:g}).",
                             {"max_residual_mm": mx})
        coeffs = (float(a), float(b), float(c))
    else:
        coeffs, rms, mx = (0.0, 0.0, 0.0), 0.0, 0.0
    return PaperFrame(origin=p0, x_axis=x_hat, y_axis=y_hat, normal=normal, height_coeffs=coeffs,
                      n_probes=len(pts), plane_rms_mm=rms, plane_max_mm=mx, mirrored=mirrored)
