"""Gripper IoT module: serial protocol, force table, safety rules (docs: "Gripper but dang thiet bi IoT", sections 6 and 7).

Hall sensor reading != force. The sensor gives a raw count; force exists only through a calibration table measured on
the team's own gripper (raw -> mN, experiment E1). Without that table the module reports UNCALIBRATED and the runner
refuses to write. Between table points the force is interpolated linearly; outside the measured range it is refused
rather than extrapolated.

Frame (device -> agent, 100 Hz, ASCII):   $F,<seq>,<t_ms>,<raw>,<force_mN>,<flags>*<cs>\n
Event:                                    $E,<NAME>,<arg>*<cs>\n
cs = XOR of every character between '$' and '*', two upper-case hex digits. flags: bit0 touching, bit1 over-force,
bit2 saturated, bit3 uncalibrated.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

FLAG_TOUCH, FLAG_OVERFORCE, FLAG_SATURATED, FLAG_UNCAL, FLAG_INVALID = 1, 2, 4, 8, 16
FLAG_THRESHOLD, FLAG_HIGH = 32, 64   # threshold-only mode (no newtons): 32 = judged by StopThreshold, 64 = past its warning level
RAW_INVALID, RAW_CLIP, RAW_SUPPLY, RAW_LATE = 1, 2, 4, 8     # flags of a $R frame (firmware/gripper_hall)
PROTO = 2
STALE_AFTER_S = 0.100            # docs 5: the agent stops if frames are missing for more than 100 ms


class FrameError(ValueError):
    pass


def checksum(body: str) -> str:
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return f"{cs:02X}"


def encode(body: str) -> str:
    return f"${body}*{checksum(body)}\n"


@dataclass(frozen=True)
class Sample:
    seq: int
    t_ms: int
    raw: int
    force_mn: int
    flags: int
    rx_time: float = field(default_factory=time.monotonic)
    signal: float | None = None      # protocol 2: a0 / a1, the calibrated quantity (None for protocol 1 and the model)

    @property
    def force_n(self) -> float:
        return self.force_mn / 1000.0

    @property
    def force_known(self) -> bool:
        """False: `force_n` is NOT a measurement (no calibration, bad reading, outside the calibrated range). Show the raw
        signal and the state instead; never show or average the number."""
        return not self.flags & (FLAG_UNCAL | FLAG_INVALID | FLAG_SATURATED | FLAG_THRESHOLD)

    @property
    def touching(self) -> bool:
        return bool(self.flags & FLAG_TOUCH)


def _split(line: str) -> tuple[str, str]:
    line = line.strip()
    if not line.startswith("$") or "*" not in line:
        raise FrameError("not a frame")
    body, _, cs = line[1:].rpartition("*")
    if checksum(body) != cs.strip().upper():
        raise FrameError("bad checksum")
    return body, cs


def parse_frame(line: str) -> Sample:
    body, _ = _split(line)
    parts = body.split(",")
    if parts[0] != "F" or len(parts) != 6:
        raise FrameError("not a force frame")
    try:
        seq, t_ms, raw, f_mn, flags = (int(x) for x in parts[1:])
    except ValueError as exc:
        raise FrameError("non-numeric field") from exc
    return Sample(seq, t_ms, raw, f_mn, flags)


def parse_event(line: str) -> tuple[str, str]:
    body, _ = _split(line)
    parts = body.split(",", 2)
    if parts[0] != "E" or len(parts) < 2:
        raise FrameError("not an event")
    return parts[1], parts[2] if len(parts) > 2 else ""


@dataclass(frozen=True)
class RawFrame:
    seq: int
    t_ms: int
    a0: int
    a1: int
    flags: int

    @property
    def signal(self) -> float | None:
        """Hall output as a fraction of the supply. None when the reading cannot be used."""
        if self.flags & (RAW_INVALID | RAW_SUPPLY) or self.a1 <= 0:
            return None
        return self.a0 / self.a1


@dataclass(frozen=True)
class Hello:
    proto: int
    device_id: str
    firmware: str
    rate_hz: int
    boot_id: int


def parse_raw(line: str) -> RawFrame:
    body, _ = _split(line)
    parts = body.split(",")
    if parts[0] != "R" or len(parts) != 6:
        raise FrameError("not a raw frame")
    try:
        return RawFrame(*(int(x) for x in parts[1:]))
    except ValueError as exc:
        raise FrameError("non-numeric field") from exc


def parse_hello(line: str) -> Hello:
    body, _ = _split(line)
    parts = body.split(",")
    if parts[0] != "H" or len(parts) != 6 or not parts[2]:
        raise FrameError("not a hello frame")
    try:
        return Hello(int(parts[1]), parts[2], parts[3], int(parts[4]), int(parts[5]))
    except ValueError as exc:
        raise FrameError("non-numeric field") from exc


class CalibrationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class CalibrationProfile:
    """signal (a0 / a1) -> mN for ONE device on ONE gripper, measured against a reference force. Piecewise linear between the
    measured points (the simplest model that needs no assumption about the magnet's field or the spring); nothing outside them.

    `rest_noise` is the peak-to-peak spread of the signal measured with the pen lifted: a signal that far beyond the rest
    point is still "no force"; further than that means the magnet or the sensor moved, and the reading is refused."""
    device_id: str
    points: tuple[tuple[float, float], ...]          # (signal, mN); one end is the rest point with 0 mN
    rest_noise: float
    meta: dict[str, Any] = field(default_factory=dict)   # sensor_model, gripper_id, firmware, calibrated_by, calibrated_at, quality

    def __post_init__(self) -> None:
        pts = sorted((float(s), float(f)) for s, f in self.points)
        if not self.device_id:
            raise CalibrationError("CALIBRATION_INVALID", "Hồ sơ hiệu chuẩn thiếu device_id.")
        if len(pts) < 2 or len({p[0] for p in pts}) != len(pts):
            raise CalibrationError("CALIBRATION_INVALID", "Hồ sơ hiệu chuẩn cần ít nhất 2 điểm có tín hiệu khác nhau.")
        forces = [p[1] for p in pts]
        rising = all(b > a for a, b in zip(forces, forces[1:]))
        falling = all(b < a for a, b in zip(forces, forces[1:]))
        if not (rising or falling):
            raise CalibrationError("CALIBRATION_INVALID", "Lực trong hồ sơ hiệu chuẩn không đơn điệu theo tín hiệu.")
        if min(forces) != 0.0:
            raise CalibrationError("CALIBRATION_INVALID", "Hồ sơ hiệu chuẩn thiếu điểm nghỉ (0 mN lúc nhấc bút).")
        if not self.rest_noise >= 0:
            raise CalibrationError("CALIBRATION_INVALID", "rest_noise của hồ sơ hiệu chuẩn không hợp lệ.")
        object.__setattr__(self, "points", tuple(pts))
        object.__setattr__(self, "_rising", rising)
        object.__setattr__(self, "_table", ForceTable(list(pts)))

    @property
    def version(self) -> str:
        """Changes whenever anything that affects the conversion changes; recorded with every run."""
        blob = json.dumps({"device_id": self.device_id, "points": self.points, "rest_noise": self.rest_noise}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]

    @property
    def max_mn(self) -> float:
        return max(f for _, f in self.points)

    def convert(self, signal: float) -> tuple[float | None, int]:
        """(mN, Sample flags). mN is None when the signal is outside what was measured."""
        lo, hi = self.points[0][0], self.points[-1][0]
        rest, beyond_rest = (lo, lo - signal) if self._rising else (hi, signal - hi)       # how far past the rest point
        if beyond_rest > 0:
            return (0.0, 0) if beyond_rest <= self.rest_noise else (None, FLAG_INVALID)
        if signal < lo or signal > hi:
            return None, FLAG_SATURATED                    # past the largest force that was calibrated
        return self._table.force_mn(signal), 0

    def as_dict(self) -> dict[str, Any]:
        return {"schema": 1, "device_id": self.device_id, "points": [list(p) for p in self.points],
                "rest_noise": self.rest_noise, "version": self.version, **self.meta}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CalibrationProfile":
        try:
            meta = {k: v for k, v in raw.items() if k not in ("schema", "device_id", "points", "rest_noise", "version")}
            return cls(str(raw["device_id"]), tuple((float(s), float(f)) for s, f in raw["points"]),
                       float(raw["rest_noise"]), meta)
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, CalibrationError):
                raise
            raise CalibrationError("CALIBRATION_INVALID", f"Không đọc được hồ sơ hiệu chuẩn: {exc}") from exc

    @classmethod
    def load(cls, path: Path) -> "CalibrationProfile | None":
        """None = no profile yet (CALIBRATION_REQUIRED). A file that exists but is wrong raises: it is never half-used."""
        path = Path(path)
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise CalibrationError("CALIBRATION_INVALID", f"Không đọc được {path.name}: {exc}") from exc
        return cls.from_dict(raw)


@dataclass(frozen=True)
class StopThreshold:
    """Threshold-only supervision (owner, 2026-12-09): the gripper's spring is preloaded, so the Hall signal does not move in
    the writing band and a signal -> newton table cannot be measured yet. What CAN be measured is how far the slider has been
    pushed in. Two levels of the signal (a0 / a1), read on THIS gripper while a reference scale showed a known load:

    `warn`: the slider has started to move (tell the operator, keep writing); `stop`: software stop.
    `rest` +- `rest_tol`: where the signal sits with the pen lifted, over several press-and-release cycles. Outside that
    band with the pen lifted, or on the far side of rest at any time, the magnet or the sensor moved: refused.

    Nothing here is a force. `reference` in `meta` records what the scale showed at each level, as evidence only."""
    device_id: str
    rest: float
    rest_tol: float
    warn: float
    stop: float
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.device_id:
            raise CalibrationError("THRESHOLD_INVALID", "File ngưỡng thiếu device_id.")
        vals = (self.rest, self.rest_tol, self.warn, self.stop)
        if not all(isinstance(v, (int, float)) and np.isfinite(v) for v in vals) or not self.rest_tol > 0:
            raise CalibrationError("THRESHOLD_INVALID", "File ngưỡng có số không hợp lệ (rest, rest_tol, warn, stop).")
        sign = 1.0 if self.stop > self.rest else -1.0
        warn_d, stop_d = (self.warn - self.rest) * sign, (self.stop - self.rest) * sign
        if not 0 < warn_d < stop_d:
            raise CalibrationError("THRESHOLD_INVALID", "Ngưỡng cảnh báo phải nằm giữa điểm nghỉ và ngưỡng dừng.")
        if warn_d < THRESHOLD_MIN_SEPARATION * self.rest_tol:
            raise CalibrationError("THRESHOLD_INVALID", f"Ngưỡng cảnh báo cách điểm nghỉ chưa tới {THRESHOLD_MIN_SEPARATION:g} lần "
                                   "độ dao động của điểm nghỉ: sẽ báo nhầm. Đo lại, hoặc cố định nam châm cho điểm nghỉ lặp lại.")
        object.__setattr__(self, "_sign", sign)

    @property
    def version(self) -> str:
        blob = json.dumps({"device_id": self.device_id, "rest": self.rest, "rest_tol": self.rest_tol, "warn": self.warn,
                           "stop": self.stop}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]

    def travel(self, signal: float) -> float:
        """How far the signal is from rest, positive towards "pressed in"."""
        return (signal - self.rest) * self._sign

    def at_rest(self, signal: float) -> bool:
        return abs(signal - self.rest) <= self.rest_tol

    def judge(self, signal: float, raw_flags: int = 0) -> int:
        """Sample flags for one reading. Fail-closed: a clipped sensor counts as past the stop level."""
        d = self.travel(signal)
        flags = FLAG_THRESHOLD
        if d < -self.rest_tol:
            return flags | FLAG_INVALID                    # further "released" than the pen lifted: something moved
        if raw_flags & RAW_CLIP or d >= self.travel(self.stop):
            return flags | FLAG_OVERFORCE | FLAG_HIGH | FLAG_TOUCH
        if d >= self.travel(self.warn):
            return flags | FLAG_HIGH | FLAG_TOUCH
        return flags

    def as_dict(self) -> dict[str, Any]:
        return {"schema": 1, "kind": "stop_threshold", "device_id": self.device_id, "rest": self.rest, "rest_tol": self.rest_tol,
                "warn": self.warn, "stop": self.stop, "version": self.version, **self.meta}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "StopThreshold":
        try:
            if raw.get("kind") != "stop_threshold":
                raise ValueError("kind != stop_threshold")
            meta = {k: v for k, v in raw.items() if k not in ("schema", "kind", "device_id", "rest", "rest_tol", "warn", "stop", "version")}
            return cls(str(raw["device_id"]), float(raw["rest"]), float(raw["rest_tol"]), float(raw["warn"]), float(raw["stop"]), meta)
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, CalibrationError):
                raise
            raise CalibrationError("THRESHOLD_INVALID", f"Không đọc được file ngưỡng: {exc}") from exc

    @classmethod
    def load(cls, path: Path) -> "StopThreshold | None":
        """None = no file. A file that exists but is wrong raises: it is never half-used."""
        path = Path(path)
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise CalibrationError("THRESHOLD_INVALID", f"Không đọc được {path.name}: {exc}") from exc
        return cls.from_dict(raw)


THRESHOLD_MIN_SEPARATION = 3.0   # the warning level must clear the rest band by this many times its half-width
THRESHOLD_MIN_SAMPLES = 50       # per hold: half a second at 100 Hz


def build_threshold(device_id: str, rests: list[list[float]], warn: list[float], stop: list[float],
                    meta: dict[str, Any] | None = None) -> StopThreshold:
    """Make the two levels from measurements, or raise saying what is missing.

    `rests`: the signal with the pen lifted, read at least 3 times with a full press and release in between, so the band
    includes how well the slider comes back (friction), not only the electrical noise. `warn` / `stop`: the signal while the
    slider was held at the chosen positions. `rest_tol` is the widest distance of any rest sample from the mean rest."""
    if len(rests) < 3 or any(len(r) < THRESHOLD_MIN_SAMPLES for r in rests):
        raise CalibrationError("THRESHOLD_INCOMPLETE", f"Cần ít nhất 3 lần đọc điểm nghỉ (mỗi lần {THRESHOLD_MIN_SAMPLES} mẫu trở lên), "
                               "giữa các lần có ấn hết rồi nhả.")
    if len(warn) < THRESHOLD_MIN_SAMPLES or len(stop) < THRESHOLD_MIN_SAMPLES:
        raise CalibrationError("THRESHOLD_INCOMPLETE", f"Mỗi ngưỡng cần ít nhất {THRESHOLD_MIN_SAMPLES} mẫu lúc đang giữ.")
    every = np.concatenate([np.asarray(r, dtype=float) for r in rests])
    rest = float(every.mean())
    rest_tol = float(np.max(np.abs(every - rest)))
    hold_spread = max(float(np.ptp(warn)), float(np.ptp(stop)))
    w, s = float(np.mean(warn)), float(np.mean(stop))
    if hold_spread > abs(s - w):
        raise CalibrationError("THRESHOLD_FAILED", "Tay giữ chưa yên: dao động trong một lần giữ lớn hơn khoảng cách giữa hai ngưỡng. Đo lại.")
    return StopThreshold(device_id, rest, rest_tol, w, s, {
        **(meta or {}), "quality": {"rest_reads": len(rests), "rest_means": [round(float(np.mean(r)), 6) for r in rests],
                                    "hold_spread": round(hold_spread, 6)}})


MAX_CHECK_ERROR_MN = 50.0     # same 0.05 N the docs use for "recalibrate" (zero drift): a check point further off fails the profile


def build_profile(device_id: str, rest: list[float], levels: list[dict[str, Any]], meta: dict[str, Any] | None = None
                  ) -> tuple[CalibrationProfile, dict[str, Any]]:
    """Make a profile from measurements, or raise CalibrationError saying what is missing. Pressing "save" is not enough:

    `rest`: signals read with the pen lifted. `levels`: [{"force_mn", "signals": [...], "direction": "load" | "unload",
    "check": bool}], one entry per time a reference force was held. The table is the mean signal of each force over the
    entries that are not `check`; the `check` entries are measured separately and only used to compute the error.
    Required: the rest reading, at least 3 forces, every force held at least twice, at least one check entry, and every
    check entry within MAX_CHECK_ERROR_MN of its reference."""
    if len(rest) < 10:
        raise CalibrationError("CALIBRATION_INCOMPLETE", "Cần ít nhất 10 mẫu lúc nhấc bút để lấy điểm nghỉ.")
    fit: dict[float, list[float]] = {}
    by_dir: dict[tuple[float, str], list[float]] = {}
    checks: list[tuple[float, float]] = []
    for lv in levels:
        f, sig = float(lv["force_mn"]), [float(x) for x in lv["signals"]]
        if f <= 0 or not sig:
            raise CalibrationError("CALIBRATION_INCOMPLETE", "Mỗi mức cần lực tham chiếu > 0 và có mẫu tín hiệu.")
        mean = float(np.mean(sig))
        if lv.get("check"):
            checks.append((f, mean))
        else:
            fit.setdefault(f, []).append(mean)
            by_dir.setdefault((f, str(lv.get("direction") or "load")), []).append(mean)
    if len(fit) < 3:
        raise CalibrationError("CALIBRATION_INCOMPLETE", "Cần ít nhất 3 mức lực tham chiếu khác nhau (ngoài điểm nghỉ).")
    if any(len(v) < 2 for v in fit.values()):
        raise CalibrationError("CALIBRATION_INCOMPLETE", "Mỗi mức lực phải đo ít nhất 2 lần để biết độ lặp lại.")
    if not checks:
        raise CalibrationError("CALIBRATION_INCOMPLETE", "Cần ít nhất 1 điểm kiểm tra độc lập (không dùng để dựng bảng).")
    rest_mean, rest_noise = float(np.mean(rest)), float(np.max(rest) - np.min(rest))
    points = [(rest_mean, 0.0)] + [(float(np.mean(v)), f) for f, v in fit.items()]
    profile = CalibrationProfile(device_id, tuple(points), rest_noise, dict(meta or {}))       # raises when not monotonic

    def to_mn(signal: float) -> float | None:
        return profile.convert(signal)[0]

    errors = []
    for f, sig in checks:
        est = to_mn(sig)
        if est is None:
            raise CalibrationError("CALIBRATION_FAILED", f"Điểm kiểm tra {f / 1000:.2f} N nằm ngoài dải đã đo.")
        errors.append(abs(est - f))
    spread = [abs((to_mn(max(v)) or 0.0) - (to_mn(min(v)) or 0.0)) for v in fit.values()]
    hyst = [abs((to_mn(float(np.mean(by_dir[(f, "load")]))) or 0.0) - (to_mn(float(np.mean(by_dir[(f, "unload")]))) or 0.0))
            for f in fit if (f, "load") in by_dir and (f, "unload") in by_dir]
    quality = {"levels": len(fit), "check_points": len(checks), "mae_mn": round(float(np.mean(errors)), 2),
               "max_error_mn": round(float(np.max(errors)), 2), "repeatability_mn": round(float(np.max(spread)), 2),
               "hysteresis_mn": round(float(np.max(hyst)), 2) if hyst else None, "valid_force_mn": [0.0, profile.max_mn]}
    if quality["max_error_mn"] > MAX_CHECK_ERROR_MN:
        raise CalibrationError("CALIBRATION_FAILED", f"Sai số điểm kiểm tra {quality['max_error_mn'] / 1000:.3f} N vượt "
                               f"{MAX_CHECK_ERROR_MN / 1000:.2f} N. Đo lại; không lưu hồ sơ này.")
    profile = CalibrationProfile(device_id, tuple(points), rest_noise, {**(meta or {}), "method": "piecewise_linear",
                                                                       "quality": quality})
    return profile, quality


class ForceTable:
    """raw -> mN from the team's calibration points. Monotonic in raw, at least 2 points, no extrapolation."""

    def __init__(self, points: list[tuple[float, float]]):
        pts = sorted((float(r), float(f)) for r, f in points)
        if len(pts) < 2:
            raise ValueError("cần ít nhất 2 điểm hiệu chuẩn")
        raws = [p[0] for p in pts]
        if len(set(raws)) != len(raws):
            raise ValueError("raw bị trùng trong bảng hiệu chuẩn")
        self.raw = np.array(raws)
        self.mn = np.array([p[1] for p in pts])

    def force_mn(self, raw: float) -> float | None:
        if raw < self.raw[0] or raw > self.raw[-1]:
            return None
        return float(np.interp(raw, self.raw, self.mn))


@dataclass(frozen=True)
class Fault:
    code: str            # event type to report to the backend: OVER_FORCE | SENSOR_LOST | STROKE_LOST | FORCE_HIGH
    reason: str
    stop: bool           # True: software stop now (no recovery move). False: pause.
    warn: bool = False   # True: only tell the operator and count it; the arm keeps writing


@dataclass(frozen=True)
class ForceLimits:
    """From the pen profile in the database (pen_types): all in N."""
    f_min: float
    f_target: float
    f_max: float
    f_hard: float
    contact_loss_s: float = 0.060        # SRS 3.6: force < 0.3 * F_min for more than 60 ms while writing


class SafetyMonitor:
    """Rules on one sample. The hard rules (lost / invalid / saturated / above F_hard) act on the newest RAW sample, with
    no averaging and no waiting: a filter that hides noise also hides the peak that tears the paper. Only the two rules that
    exist to avoid false alarms (contact lost, force above the writing band) wait `contact_loss_s`."""

    def __init__(self, limits: ForceLimits, now: Callable[[], float] = time.monotonic, stale_after_s: float = STALE_AFTER_S):
        self.limits, self.now, self.stale_after_s = limits, now, stale_after_s
        self._low_since: float | None = None
        self._high_since: float | None = None
        self._high_told = False
        self.last_seq: int | None = None
        self.dropped = 0
        self.counts = {"over_force": 0, "sensor_lost": 0, "contact_lost": 0, "force_high": 0}

    def reset_contact(self) -> None:
        self._low_since = None
        self._high_since, self._high_told = None, False

    def _fault(self, key: str, code: str, reason: str, stop: bool, warn: bool = False) -> Fault:
        self.counts[key] += 1
        return Fault(code, reason, stop, warn)

    def evaluate(self, sample: Sample | None, *, writing: bool) -> Fault | None:
        lim = self.limits
        if sample is None or self.now() - sample.rx_time > self.stale_after_s:
            return self._fault("sensor_lost", "SENSOR_LOST", f"Mất dữ liệu gripper quá {self.stale_after_s * 1000:.0f} ms", True)
        if self.last_seq is not None and sample.seq != self.last_seq:
            self.dropped += max(0, (sample.seq - self.last_seq - 1) & 0xFFFFFFFF)
        self.last_seq = sample.seq
        if sample.flags & FLAG_UNCAL:
            return self._fault("sensor_lost", "SENSOR_LOST", "Gripper báo chưa hiệu chuẩn", True)
        if sample.flags & FLAG_INVALID:
            return self._fault("sensor_lost", "SENSOR_LOST", "Số đo cảm biến Hall không hợp lệ (lỗi đọc, nguồn, hoặc lệch điểm nghỉ)", True)
        if sample.flags & FLAG_SATURATED:
            return self._fault("over_force", "OVER_FORCE", "Tín hiệu Hall vượt dải đã hiệu chuẩn: lò xo nén quá mức đã đo", True)
        if sample.flags & FLAG_THRESHOLD:
            # Threshold-only mode: the signal is compared with two measured levels, there is no force in newtons to judge.
            if sample.flags & FLAG_OVERFORCE:
                return self._fault("over_force", "OVER_FORCE", "Con trượt của gripper lún quá ngưỡng dừng (chế độ chỉ ngưỡng, không đo lực)", True)
            if sample.flags & FLAG_HIGH:
                if not self._high_told:
                    self._high_told = True                         # once until the slider is back under the level
                    return self._fault("force_high", "FORCE_HIGH", "Con trượt của gripper bắt đầu lún: bút đang bị ép mạnh hơn "
                                       "lực nén sẵn của lò xo (chế độ chỉ ngưỡng), chưa tới ngưỡng dừng", False, warn=True)
            else:
                self._high_told = False
            return None
        if sample.flags & FLAG_OVERFORCE or sample.force_n > lim.f_hard:
            return self._fault("over_force", "OVER_FORCE", f"Lực {sample.force_n:.2f} N vượt F_hard {lim.f_hard:.2f} N", True)
        if writing:
            t = self.now()
            if sample.force_n < 0.3 * lim.f_min:
                self._low_since = self._low_since if self._low_since is not None else t
                if t - self._low_since > lim.contact_loss_s:
                    return self._fault("contact_lost", "STROKE_LOST", "Mất tiếp xúc bút-giấy khi đang viết", False)
            else:
                self._low_since = None
            if sample.force_n > lim.f_max:
                self._high_since = self._high_since if self._high_since is not None else t
                if t - self._high_since > lim.contact_loss_s and not self._high_told:
                    self._high_told = True                         # once per stroke, not once per sample
                    return self._fault("force_high", "FORCE_HIGH", f"Lực {sample.force_n:.2f} N cao hơn vùng viết "
                                       f"(F_max {lim.f_max:.2f} N), chưa tới F_hard", False, warn=True)
            else:
                self._high_since, self._high_told = None, False
        return None


# What the operator is shown. Evaluated for display only; the decisions are SafetyMonitor's.
WRITING_PHASES = ("write",)


def classify(sample: Sample | None, limits: ForceLimits, *, phase: str, now: float, stale_after_s: float = STALE_AFTER_S,
             connected: bool = True) -> str:
    if not connected:
        return "SENSOR_LOST"
    if sample is None:
        return "UNKNOWN"
    if now - sample.rx_time > stale_after_s:
        return "SENSOR_STALE"
    if sample.flags & FLAG_UNCAL:
        return "CALIBRATION_REQUIRED"
    if sample.flags & FLAG_INVALID:
        return "SENSOR_INVALID"
    if sample.flags & FLAG_SATURATED:
        return "SENSOR_SATURATED"
    if sample.flags & FLAG_THRESHOLD:
        return "CRITICAL_FORCE" if sample.flags & FLAG_OVERFORCE else "HIGH_FORCE" if sample.flags & FLAG_HIGH else "THRESHOLD_WATCH"
    f = sample.force_n
    if sample.flags & FLAG_OVERFORCE or f > limits.f_hard:
        return "CRITICAL_FORCE"
    if f > limits.f_max:
        return "HIGH_FORCE"
    if f < 0.3 * limits.f_min:
        return "LOW_FORCE" if phase in WRITING_PHASES else "NO_CONTACT"
    if f < limits.f_min:
        return "LOW_FORCE" if phase in WRITING_PHASES else "NORMAL"
    return "NORMAL"


class GripperPort:
    """Reads the device. Subclasses: SerialGripper (hardware), SimGripper (model)."""

    def latest(self) -> Sample | None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class SimGripper(GripperPort):
    """Spring model: force = k * compression, compression = how far the commanded tip is below the paper surface.
    This is a MODEL fed by the planned path, not a measurement."""

    def __init__(self, depth_mm: Callable[[np.ndarray], float], k_n_per_mm: float, f_hard_n: float,
                 max_travel_mm: float, calibrated: bool = True, silent_after: int | None = None):
        self.depth_mm, self.k, self.f_hard, self.travel = depth_mm, k_n_per_mm, f_hard_n, max_travel_mm
        self.calibrated, self.silent_after = calibrated, silent_after
        self._seq, self._last = 0, None

    def observe(self, tcp_mm: np.ndarray) -> None:
        self._seq += 1
        if self.silent_after is not None and self._seq > self.silent_after:
            return                                              # rehearse a lost sensor
        comp = max(0.0, float(self.depth_mm(tcp_mm)))
        f = self.k * min(comp, self.travel)
        flags = (FLAG_TOUCH if comp > 0.0 else 0) | (FLAG_OVERFORCE if f > self.f_hard else 0) \
            | (FLAG_SATURATED if comp >= self.travel else 0) | (0 if self.calibrated else FLAG_UNCAL)
        self._last = Sample(self._seq, self._seq * 10, int(comp * 1000), int(round(f * 1000)), flags)

    def latest(self) -> Sample | None:
        if self.silent_after is not None and self._seq > self.silent_after:
            return None                                         # the sensor went quiet
        return self._last

    def status(self) -> dict[str, Any]:
        return {"source": "SIMULATED", "connection": "CONNECTED", "calibration": "VALID" if self.calibrated else "CALIBRATION_REQUIRED",
                "note": "Mô hình lò xo theo đường đi đã lập, KHÔNG phải số đo."}


def _open_serial(port: str, baud: int) -> Any:  # pragma: no cover - needs the real device
    import serial                                                   # lazy: only real hardware needs pyserial
    ser = serial.Serial(port, baud, timeout=0.05)
    ser.reset_input_buffer()                                        # nothing read before this moment is "now"
    return ser


class SerialGripper(GripperPort):
    """Reader thread for the ESP32 (protocol 2) with its own reconnect loop. Never blocks the caller: `latest()` only
    hands out the newest sample.

    What it refuses to pass on: frames before the device said who it is, frames of another device than the one this
    station expects, a sequence number that is not newer (duplicate / out of order), unreadable lines. After a
    reconnect or a restart of the ESP32 the previous sample is dropped, never replayed.

    `rx_time` is when the sample was MEASURED as far as this computer can tell: the arrival time, pulled back when the
    frame sat in a buffer (its device clock says it is older than the frames around it). So a backlog read in one go does
    not look fresh."""

    def __init__(self, port: str, baud: int = 115200, *, profile: CalibrationProfile | None = None,
                 threshold: StopThreshold | None = None, expected_device: str | None = None, opener: Callable[[str, int], Any] | None = None,
                 clock: Callable[[], float] = time.monotonic, retry_s: float = 1.0, touch_mn: float | None = None,
                 on_sample: Callable[[Sample, RawFrame], None] | None = None, start: bool = True):
        self.port, self.baud, self.profile, self.expected_device = port, baud, profile, expected_device
        self.threshold = threshold
        self._open, self.clock, self.retry_s, self.touch_mn = opener or _open_serial, clock, retry_s, touch_mn
        self.on_sample = on_sample
        self._lock = threading.Lock()
        self._ser: Any = None
        self._last: Sample | None = None
        self._last_raw: RawFrame | None = None
        self._last_seq: int | None = None
        self._offsets: deque[float] = deque(maxlen=500)             # arrival time minus device time, last ~5 s
        self.hello: Hello | None = None
        self.state = "DISCONNECTED"                                 # DISCONNECTED | CONNECTING | CONNECTED | WRONG_DEVICE | UNSUPPORTED
        self.error: str | None = None
        self.events: deque[tuple[str, str]] = deque(maxlen=50)
        self.stats = {"frames": 0, "bad_lines": 0, "dropped": 0, "duplicates": 0, "invalid": 0, "reconnects": 0, "restarts": 0}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if start:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="gripper-serial")
            self._thread.start()

    # ---- connection
    def _drop_link(self, why: str) -> None:
        with self._lock:
            ser, self._ser = self._ser, None
            self._last = self._last_raw = self._last_seq = self.hello = None
            self._offsets.clear()
            if self.state != "DISCONNECTED":
                self.stats["reconnects"] += 1
            self.state, self.error = "DISCONNECTED", why
        if ser is not None:
            try:
                ser.close()
            except Exception:                                       # noqa: BLE001 - the port is already gone
                pass

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.step()

    def step(self) -> None:
        """One turn of the reader: connect when there is no link, otherwise read one line. Public so tests can drive it."""
        if self._ser is None:
            try:
                ser = self._open(self.port, self.baud)
                ser.write(b"?\n")                                   # ask who it is instead of waiting for the 1 Hz hello
            except Exception as exc:                                # noqa: BLE001 - no port, port busy, no pyserial
                self.error = str(exc)
                if self._thread is not None:
                    self._stop.wait(self.retry_s)
                return
            with self._lock:
                self._ser, self.state, self.error = ser, "CONNECTING", None
            return
        try:
            line = self._ser.readline()
        except Exception as exc:                                    # noqa: BLE001 - cable pulled, ESP32 lost power
            self._drop_link(str(exc))
            return
        if line:
            self.feed(line.decode("ascii", "ignore") if isinstance(line, bytes) else line)

    # ---- frames
    def feed(self, line: str) -> None:
        kind = line[1:2] if line.startswith("$") else ""
        try:
            if kind == "H":
                self._on_hello(parse_hello(line))
            elif kind == "R":
                self._on_raw(parse_raw(line))
            elif kind == "E":
                self.events.append(parse_event(line))
            else:
                raise FrameError("unknown frame")
        except FrameError:
            self.stats["bad_lines"] += 1                            # a dead or noisy link shows as staleness, not as a guess

    def _on_hello(self, h: Hello) -> None:
        with self._lock:
            if self.hello is not None and h.boot_id != self.hello.boot_id:
                self.stats["restarts"] += 1                         # the ESP32 restarted: its sequence starts again
                self._last = self._last_raw = self._last_seq = None
                self._offsets.clear()
                self.events.append(("DEVICE_RESTART", h.device_id))
            self.hello = h
            if h.proto != PROTO:
                self.state, self.error = "UNSUPPORTED", f"Firmware dùng giao thức {h.proto}, agent cần {PROTO}."
            elif self.expected_device and h.device_id != self.expected_device:
                self.state, self.error = "WRONG_DEVICE", (f"Cổng {self.port} nối thiết bị {h.device_id}, "
                                                          f"máy trạm này chờ {self.expected_device}.")
                self._last = None
            else:
                self.state, self.error = "CONNECTED", None

    def calibration_state(self) -> str:
        if self.profile is None:
            return "CALIBRATION_REQUIRED"
        if self.hello is not None and self.profile.device_id != self.hello.device_id:
            return "CALIBRATION_INVALID"                            # the profile was measured on another device
        return "VALID"

    def mode(self) -> str | None:
        """FORCE: newtons from a calibration profile. THRESHOLD: two measured signal levels, no newtons. None: neither is
        usable for the connected device (the runner refuses to write). A valid profile wins."""
        if self.calibration_state() == "VALID":
            return "FORCE"
        t = self.threshold
        if t is not None and (self.hello is None or t.device_id == self.hello.device_id):
            return "THRESHOLD"
        return None

    def _on_raw(self, r: RawFrame) -> None:
        now = self.clock()
        with self._lock:
            if self.state != "CONNECTED":
                return                                              # not identified yet, or not the device we expect
            if self._last_seq is not None:
                gap = (r.seq - self._last_seq) & 0xFFFFFFFF
                if gap == 0 or gap > 0x7FFFFFFF:
                    self.stats["duplicates"] += 1                   # same or older than what we already have
                    return
                self.stats["dropped"] += gap - 1
            self._last_seq = r.seq
            self.stats["frames"] += 1
            self._offsets.append(now - r.t_ms / 1000.0)
            measured = min(now, min(self._offsets) + r.t_ms / 1000.0)
            signal, flags, mn = r.signal, 0, 0.0
            if signal is None:
                flags |= FLAG_INVALID
                self.stats["invalid"] += 1
            elif self.calibration_state() != "VALID":
                if self.mode() == "THRESHOLD":
                    flags |= self.threshold.judge(signal, r.flags)
                    if flags & FLAG_INVALID:
                        self.stats["invalid"] += 1
                else:
                    flags |= FLAG_UNCAL
            else:
                est, f = self.profile.convert(signal)
                flags |= f
                mn = est if est is not None else 0.0
                if f & FLAG_INVALID:
                    self.stats["invalid"] += 1
                if self.touch_mn is not None and est is not None and est > self.touch_mn:
                    flags |= FLAG_TOUCH
            sample = Sample(r.seq, r.t_ms, r.a0, int(round(mn)), flags, measured, signal)
            self._last, self._last_raw = sample, r
        if self.on_sample is not None:
            try:
                self.on_sample(sample, r)
            except Exception:                                       # noqa: BLE001 - a recorder must never stop the reader
                pass

    # ---- GripperPort
    def latest(self) -> Sample | None:
        with self._lock:
            return self._last if self.state == "CONNECTED" else None

    def status(self) -> dict[str, Any]:
        with self._lock:
            s, r, h, now = self._last, self._last_raw, self.hello, self.clock()
            return {"source": "ESP32_SERIAL", "port": self.port, "connection": self.state, "error": self.error,
                    "device_id": h.device_id if h else None, "firmware": h.firmware if h else None,
                    "rate_hz": h.rate_hz if h else None, "expected_device": self.expected_device,
                    "calibration": self.calibration_state(),
                    "calibration_version": self.profile.version if self.profile else None,
                    "calibrated_at": self.profile.meta.get("calibrated_at") if self.profile else None,
                    "valid_force_n": [0.0, self.profile.max_mn / 1000.0] if self.profile else None,
                    "mode": self.mode(),
                    "threshold": None if self.threshold is None else {
                        "version": self.threshold.version, "device_id": self.threshold.device_id, "rest": self.threshold.rest,
                        "rest_tol": self.threshold.rest_tol, "warn": self.threshold.warn, "stop": self.threshold.stop,
                        "measured_at": self.threshold.meta.get("measured_at"), "reference": self.threshold.meta.get("reference"),
                        "travel": None if s is None or s.signal is None else round(self.threshold.travel(s.signal), 5)},
                    "age_s": None if s is None else round(now - s.rx_time, 3),
                    "a0": r.a0 if r else None, "a1": r.a1 if r else None,
                    "signal": None if s is None or s.signal is None else round(s.signal, 5),
                    "force_n": round(s.force_n, 3) if s is not None and s.force_known else None,
                    "flags": s.flags if s else None, "raw_flags": r.flags if r else None,
                    "stats": dict(self.stats), "events": list(self.events)[-10:]}

    def send(self, command: str) -> None:
        with self._lock:
            ser = self._ser
        if ser is not None:
            ser.write(f"{command}\n".encode("ascii"))

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._drop_link("closed")
