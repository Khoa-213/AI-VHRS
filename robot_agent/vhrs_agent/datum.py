"""Block datum calibration (3-socket CNC block, drawing MUKCA-3S-01 Rev A; pin MUKCA-TOOL-05 Rev E). Pure numpy, no I/O.

Two steps, both from poses the robot REPORTS (nothing here moves the robot):

1. Pivot TCP. The pin's sphere sits in one socket and the arm is tilted into 4-6 poses (<= 40 deg). The sphere centre
   does not move, so for every flange pose (R_i, p_i):  R_i t + p_i = c. Least squares gives t (sphere centre in the
   flange frame = the TCP) and c (the socket's sphere centre in the base frame). FAIRINO reports rx, ry, rz in degrees
   and the order they compose in is not confirmed for controller V3.8.25-QX, so `rank_conventions` solves the pivot
   with all six orders: with real tilted poses only the right one fits to a few hundredths of a millimetre.

2. Block frame. With that TCP active, the sphere is set in S0, S1 and S2 and the TCP positions are read. They are
   fitted (Kabsch) to the socket centres in the block frame built from the CALIPER distances (drawing note 7: the
   measured values are used, not the nominal ones). The result T_base<-block turns anything stored in the block frame
   (paper corners) into base coordinates, so after the table is moved only the block is measured again.

Block frame (drawing): origin at datum B (left edge) x datum C (bottom edge) on the bottom face A, +x along S2 -> S0,
+y along S0 -> S1, +z up. Nominal sphere centres S0 (110, 30), S1 (110, 110), S2 (30, 30), z = 19.98 (cone 90 deg, mouth
14 at the top face z = 18, ball 12.7: 18 - 2.51 + 4.49). The pen touches the top face at z = 18.

The acceptance limits in `DatumLimits` are CHOSEN, not measured; they are reset from the repeatability measured on the
real robot (BE/docs/BLOCK_CALIBRATION_RUNBOOK.md, step 6).
"""
from __future__ import annotations

import itertools
import math
from dataclasses import asdict, dataclass
from typing import Any, Sequence

import numpy as np

# Nominal geometry (drawing MUKCA-3S-01 Rev A)
NOMINAL_S0 = (110.0, 30.0)
NOMINAL_D01 = 80.0                      # S0-S1
NOMINAL_D02 = 80.0                      # S0-S2
NOMINAL_D12 = math.hypot(80.0, 80.0)    # S1-S2, 113.137
SPHERE_Z = 19.98                        # sphere centre above the bottom face A
TOP_Z = 18.0                            # top face
SOCKETS = ("S0", "S1", "S2")
MEASURED_TCP_MM = 260.63                # flange -> pen tip on the real FR3, 2026-10-31: only the synthetic demo; a real solve
                                        # compares with fairino.tcp_offset_mm of agent.json (scripts/calibrate_block.py _agent_tcp)


@dataclass(frozen=True)
class DatumLimits:
    """Chosen acceptance limits (mm, deg). Reset them from the measured repeatability; they are not robot properties."""
    pivot_rms_mm: float = 0.15          # pivot residual RMS
    pivot_min_poses: int = 4
    pivot_min_tilt_spread_deg: float = 15.0   # largest angle between two pose orientations (a pivot needs real tilt)
    pivot_max_tilt_deg: float = 40.0    # pin drawing: keep tilt <= 40 deg so contact stays on the finished half-sphere
    convention_margin: float = 3.0      # the best order's RMS must be this many times smaller than the next one
    tcp_vs_measured_mm: float = 1.0     # same limit the agent uses for TCP_OFFSET_MISMATCH
    block_fit_rms_mm: float = 0.10      # socket residual after the rigid fit
    block_dist_err_mm: float = 0.15     # robot-measured socket distance vs caliper distance
    min_normal_z: float = 0.9           # the block's +z must point up (|tilt| < ~25 deg); a smaller value = wrong order
    pen_top_mm: float = 0.30            # pen tip on the top face: |z_block - 18|
    caliper_vs_nominal_mm: float = 0.10 # a caliper value further than this from nominal is probably mistyped


class DatumError(ValueError):
    def __init__(self, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details


# ------------------------------------------------------------------ rotations
def _rx(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def _ry(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _rz(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


_AXIS = {"x": _rx, "y": _ry, "z": _rz}
# Matrix product order, left to right. "zyx" = Rz(rz) @ Ry(ry) @ Rx(rx): fixed-axis X-Y-Z = moving-axis Z-Y'-X''.
# CONFIRMED on the real FR3 (V3.8.25-QX) 2026-12-01: flange pose + GetTCPOffset composed with zyx gives
# GetActualTCPPose within 0.0009 mm / 0.0000 deg; the other five orders miss by 7-94 mm.
# rank_conventions still checks it on every pivot.
CONVENTIONS = tuple("".join(p) for p in itertools.permutations("zyx"))
DEFAULT_CONVENTION = "zyx"


def convention_text(conv: str) -> str:
    fixed = "-".join(conv[::-1]).upper()
    moving = "-".join(conv).upper()
    return f"R = {' @ '.join('R' + a for a in conv)} (trục cố định {fixed} = trục động {moving})"


def euler_to_matrix(rx_deg: float, ry_deg: float, rz_deg: float, conv: str = DEFAULT_CONVENTION) -> np.ndarray:
    if conv not in CONVENTIONS:
        raise ValueError(f"unknown convention {conv!r}")
    ang = {"x": math.radians(rx_deg), "y": math.radians(ry_deg), "z": math.radians(rz_deg)}
    m = np.eye(3)
    for a in conv:
        m = m @ _AXIS[a](ang[a])
    return m


def matrix_to_euler(m: np.ndarray, conv: str = DEFAULT_CONVENTION) -> tuple[float, float, float]:
    """Inverse of euler_to_matrix for the default order only (used by the synthetic tests and reports)."""
    if conv != "zyx":
        raise ValueError("only zyx is inverted")
    ry = math.asin(max(-1.0, min(1.0, -m[2, 0])))
    rx = math.atan2(m[2, 1], m[2, 2])
    rz = math.atan2(m[1, 0], m[0, 0])
    return math.degrees(rx), math.degrees(ry), math.degrees(rz)


def _pose(p: Any) -> np.ndarray:
    a = np.asarray([float(v) for v in (p["pose"] if isinstance(p, dict) else p)], dtype=float)
    if a.shape != (6,) or not np.isfinite(a).all():
        raise DatumError("BAD_POSE", f"Pose phải có 6 số hữu hạn (x, y, z, rx, ry, rz), nhận {p!r}.")
    return a


# ------------------------------------------------------------------ step 1: pivot
@dataclass
class PivotResult:
    convention: str
    tcp_mm: list[float]                 # sphere centre in the flange frame
    tcp_length_mm: float
    pivot_base_mm: list[float]          # sphere centre in the base frame
    residuals_mm: list[float]
    rms_mm: float
    max_mm: float
    tilt_spread_deg: float              # largest angle between two pin axes
    max_tilt_deg: float          
    condition: float                    # condition number of the least-squares system (large = poses too alike)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def solve_pivot(flange_poses: Sequence[Any], conv: str = DEFAULT_CONVENTION) -> PivotResult:
    poses = [_pose(p) for p in flange_poses]
    if len(poses) < 3:
        raise DatumError("PIVOT_TOO_FEW", "Pivot cần ít nhất 3 tư thế (khuyên 4-6).")
    rots = [euler_to_matrix(*p[3:], conv=conv) for p in poses]
    a = np.vstack([np.hstack([r, -np.eye(3)]) for r in rots])
    b = np.concatenate([-p[:3] for p in poses])
    x, *_ = np.linalg.lstsq(a, b, rcond=None)
    t, c = x[:3], x[3:]
    res = [float(np.linalg.norm(r @ t + p[:3] - c)) for r, p in zip(rots, poses)]
    # Spread = largest angle between two pin axes: turning about the pin axis alone leaves the TCP length unknown.
    spread = max(math.degrees(math.acos(max(-1.0, min(1.0, float(r1[:, 2] @ r2[:, 2])))))
                 for r1, r2 in itertools.combinations(rots, 2))
    # Tilt = angle of the pin axis (flange +z) from straight down; turning about the pin axis is not tilt.
    down = np.array([0.0, 0.0, -1.0])
    tilt = max(math.degrees(math.acos(max(-1.0, min(1.0, float(r[:, 2] @ down))))) for r in rots)
    sv = np.linalg.svd(a, compute_uv=False)
    return PivotResult(
        convention=conv, tcp_mm=[float(v) for v in t], tcp_length_mm=float(np.linalg.norm(t)),
        pivot_base_mm=[float(v) for v in c], residuals_mm=res,
        rms_mm=float(math.sqrt(np.mean(np.square(res)))), max_mm=float(max(res)),
        tilt_spread_deg=spread, max_tilt_deg=tilt,
        condition=float(sv[0] / sv[-1]) if sv[-1] > 0 else math.inf)


def rank_conventions(flange_poses: Sequence[Any]) -> list[PivotResult]:
    """The pivot solved with each of the six rotation orders, best (smallest RMS) first."""
    return sorted((solve_pivot(flange_poses, c) for c in CONVENTIONS), key=lambda r: r.rms_mm)


@dataclass
class Check:
    name: str
    ok: bool
    value: float | str
    limit: float | str
    note: str = ""


def check_pivot(ranked: Sequence[PivotResult], limits: DatumLimits = DatumLimits(),
                expected_tcp_mm: float | None = MEASURED_TCP_MM, n_poses: int | None = None) -> list[Check]:
    best, nxt = ranked[0], ranked[1] if len(ranked) > 1 else None
    n = n_poses if n_poses is not None else len(best.residuals_mm)
    out = [
        Check("pivot_poses", n >= limits.pivot_min_poses, n, f">= {limits.pivot_min_poses}"),
        Check("pivot_tilt_spread_deg", best.tilt_spread_deg >= limits.pivot_min_tilt_spread_deg,
              round(best.tilt_spread_deg, 1), f">= {limits.pivot_min_tilt_spread_deg}",
              "các tư thế phải nghiêng khác nhau rõ, nếu không TCP không xác định được"),
        Check("pivot_max_tilt_deg", best.max_tilt_deg <= limits.pivot_max_tilt_deg,
              round(best.max_tilt_deg, 1), f"<= {limits.pivot_max_tilt_deg}",
              "bản vẽ chốt: nghiêng <= 40 độ để điểm tiếp xúc nằm trên nửa cầu tinh"),
        Check("pivot_rms_mm", best.rms_mm <= limits.pivot_rms_mm, round(best.rms_mm, 4), f"<= {limits.pivot_rms_mm}"),
    ]
    if nxt is not None:
        ratio = nxt.rms_mm / best.rms_mm if best.rms_mm > 0 else math.inf
        out.append(Check("euler_order_clear", ratio >= limits.convention_margin, round(ratio, 1),
                         f">= {limits.convention_margin}",
                         f"thứ tự tốt nhất {best.convention}, kế tiếp {nxt.convention}; tỉ số nhỏ = tư thế chưa đủ khác nhau"))
    if expected_tcp_mm is not None:
        d = abs(best.tcp_length_mm - expected_tcp_mm)
        out.append(Check("tcp_vs_expected_mm", d <= limits.tcp_vs_measured_mm, round(d, 3), f"<= {limits.tcp_vs_measured_mm}",
                         f"pivot {best.tcp_length_mm:.3f} mm so với {expected_tcp_mm} mm (tcp_offset_mm)"))
    return out


# ------------------------------------------------------------------ step 2: block frame
def block_model(d01: float = NOMINAL_D01, d02: float = NOMINAL_D02, d12: float = NOMINAL_D12) -> np.ndarray:
    """Socket sphere centres (3 x 3) in the block frame from the three caliper distances. S0 stays at its nominal
    place, S2 on the line through S0 parallel to +x, S1 placed by the triangle's real angle at S0."""
    for d in (d01, d02, d12):
        if not (math.isfinite(d) and d > 0):
            raise DatumError("BAD_DISTANCE", "Khoảng cách tâm hốc phải là số dương.")
    cos_g = (d01 ** 2 + d02 ** 2 - d12 ** 2) / (2 * d01 * d02)
    if not -1 < cos_g < 1:
        raise DatumError("BAD_TRIANGLE", "Ba khoảng cách không tạo được tam giác: kiểm tra lại số đo thước cặp.")
    g = math.acos(cos_g)                           # angle at S0 between S0->S2 (-x) and S0->S1
    s0 = np.array([*NOMINAL_S0, SPHERE_Z])
    s2 = s0 + np.array([-d02, 0.0, 0.0])
    phi = math.pi - g                               # direction of S0->S1 measured from +x
    s1 = s0 + d01 * np.array([math.cos(phi), math.sin(phi), 0.0])
    return np.vstack([s0, s1, s2])


@dataclass
class BlockFrame:
    rotation: list[list[float]]         # base <- block
    translation_mm: list[float]
    residuals_mm: list[float]           # per socket S0, S1, S2
    rms_mm: float
    measured_distances_mm: dict[str, float]
    caliper_distances_mm: dict[str, float]
    distance_errors_mm: dict[str, float]
    normal_z: float                     # block +z . base +z
    rpy_deg: list[float]                # block orientation, zyx order, for the report only

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def R(self) -> np.ndarray:
        return np.asarray(self.rotation)

    @property
    def t(self) -> np.ndarray:
        return np.asarray(self.translation_mm)

    def to_base(self, pts_block: Any) -> np.ndarray:
        p = np.atleast_2d(np.asarray(pts_block, dtype=float))
        return p @ self.R.T + self.t

    def to_block(self, pts_base: Any) -> np.ndarray:
        p = np.atleast_2d(np.asarray(pts_base, dtype=float))
        return (p - self.t) @ self.R


def kabsch(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Proper rotation R and t minimising |R src + t - dst|."""
    cs, cd = src.mean(axis=0), dst.mean(axis=0)
    h = (src - cs).T @ (dst - cd)
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    r = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    return r, cd - r @ cs


def fit_block(socket_base: Sequence[Sequence[float]], d01: float, d02: float, d12: float) -> BlockFrame:
    """socket_base: sphere centres of S0, S1, S2 in the base frame (in that order)."""
    meas = np.asarray(socket_base, dtype=float)
    if meas.shape != (3, 3) or not np.isfinite(meas).all():
        raise DatumError("BAD_SOCKETS", "Cần đúng 3 tâm hốc S0, S1, S2 (x, y, z).")
    model = block_model(d01, d02, d12)
    r, t = kabsch(model, meas)
    res = np.linalg.norm(model @ r.T + t - meas, axis=1)
    pairs = {"S0-S1": (0, 1), "S0-S2": (0, 2), "S1-S2": (1, 2)}
    cal = {"S0-S1": d01, "S0-S2": d02, "S1-S2": d12}
    md = {k: float(np.linalg.norm(meas[i] - meas[j])) for k, (i, j) in pairs.items()}
    rx = math.degrees(math.atan2(r[2, 1], r[2, 2]))
    ry = math.degrees(math.asin(max(-1.0, min(1.0, -r[2, 0]))))
    rz = math.degrees(math.atan2(r[1, 0], r[0, 0]))
    return BlockFrame(rotation=r.tolist(), translation_mm=t.tolist(), residuals_mm=[float(v) for v in res],
                      rms_mm=float(math.sqrt(np.mean(res ** 2))), measured_distances_mm=md, caliper_distances_mm=cal,
                      distance_errors_mm={k: md[k] - cal[k] for k in md}, normal_z=float(r[2, 2]), rpy_deg=[rx, ry, rz])


def check_caliper(d01: float, d02: float, d12: float, limits: DatumLimits = DatumLimits()) -> list[Check]:
    out = []
    for name, got, nom in (("S0-S1", d01, NOMINAL_D01), ("S0-S2", d02, NOMINAL_D02), ("S1-S2", d12, NOMINAL_D12)):
        d = abs(got - nom)
        out.append(Check(f"caliper_{name}", d <= limits.caliper_vs_nominal_mm, round(d, 3), f"<= {limits.caliper_vs_nominal_mm}",
                         f"đo {got:.3f} / danh nghĩa {nom:.3f}; lệch lớn = gõ nhầm hoặc khối gia công sai"))
    return out


def check_block(bf: BlockFrame, limits: DatumLimits = DatumLimits()) -> list[Check]:
    worst = max(bf.distance_errors_mm.items(), key=lambda kv: abs(kv[1]))
    return [
        Check("block_normal_up", bf.normal_z >= limits.min_normal_z, round(bf.normal_z, 4), f">= {limits.min_normal_z}",
              "âm hoặc nhỏ = đo sai thứ tự S0, S1, S2 hoặc khối đặt nghiêng"),
        Check("block_fit_rms_mm", bf.rms_mm <= limits.block_fit_rms_mm, round(bf.rms_mm, 4), f"<= {limits.block_fit_rms_mm}"),
        Check("block_dist_err_mm", abs(worst[1]) <= limits.block_dist_err_mm, round(abs(worst[1]), 4),
              f"<= {limits.block_dist_err_mm}", f"lớn nhất ở {worst[0]} (robot đo - thước cặp)"),
    ]


def pen_top_check(bf: BlockFrame, pen_tip_base: Sequence[float], limits: DatumLimits = DatumLimits()) -> Check:
    """The pen tip set on the top face (z = 18) with the pin's TCP: how far its height is from 18 in the block frame."""
    p = bf.to_block(pen_tip_base)[0]
    d = float(p[2] - TOP_Z)
    return Check("pen_top_dz_mm", abs(d) <= limits.pen_top_mm, round(d, 3), f"|dz| <= {limits.pen_top_mm}",
                 "dương = đầu bút cao hơn TCP (bút ngắn hơn chốt), âm = bút dài hơn / lò xo đã nén")


# ------------------------------------------------------------------ paper corners
def corners_to_block(bf: BlockFrame, corners_base: Sequence[Any]) -> list[list[float]]:
    pts = [[float(p["x"]), float(p["y"]), float(p["z"])] if isinstance(p, dict) else [float(v) for v in p[:3]]
           for p in corners_base]
    return bf.to_block(pts).tolist()


def corners_to_base(bf: BlockFrame, corners_block: Sequence[Sequence[float]]) -> list[dict[str, float]]:
    return [{"x": round(float(p[0]), 3), "y": round(float(p[1]), 3), "z": round(float(p[2]), 3)}
            for p in bf.to_base(corners_block)]


def block_from_dict(d: dict[str, Any]) -> BlockFrame:
    return BlockFrame(**{k: d[k] for k in BlockFrame.__dataclass_fields__})
