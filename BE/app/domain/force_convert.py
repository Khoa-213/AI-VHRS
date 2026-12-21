"""Hall signal -> force with a robot's calibration table. The same rule as the Robot Agent (robot_agent
`CalibrationProfile.convert`): linear between measured points, nothing outside them. Pure functions, no I/O.

The backend uses this only to SHOW the force of a live robot (docs/FORCE_MONITORING.md, section "Kênh trực tiếp"). It never
decides anything about the robot: the stop rules run at the workstation.
"""
from __future__ import annotations

from bisect import bisect_right
from typing import Any

SAMPLE_INVALID, SAMPLE_UNCAL = 16, 8            # robot_agent gripper.py FLAG_INVALID / FLAG_UNCAL
SAMPLE_OVERFORCE, SAMPLE_HIGH = 2, 64           # FLAG_OVERFORCE / FLAG_HIGH: in threshold-only mode, past the stop / warning level


def threshold_state(flags: int) -> str:
    """Threshold-only workstation (no newtons, robot_agent gripper.StopThreshold): the state is what the workstation judged."""
    return "CRITICAL_FORCE" if flags & SAMPLE_OVERFORCE else "HIGH_FORCE" if flags & SAMPLE_HIGH else "THRESHOLD_WATCH"


class ForceTable:
    def __init__(self, profile: dict[str, Any]):
        pts = sorted((float(s), float(f)) for s, f in profile["points"])
        self.signals, self.forces = [p[0] for p in pts], [p[1] for p in pts]
        self.rising = self.forces[-1] > self.forces[0]
        self.rest_noise = float(profile["rest_noise"])
        self.version = str(profile.get("version") or "")
        self.max_n = max(self.forces) / 1000.0

    def force_n(self, signal: float) -> tuple[float | None, str | None]:
        """(newtons, problem). problem: None, SENSOR_INVALID (past the rest point) or SENSOR_SATURATED (past the largest force)."""
        lo, hi = self.signals[0], self.signals[-1]
        beyond_rest = lo - signal if self.rising else signal - hi
        if beyond_rest > 0:
            return (0.0, None) if beyond_rest <= self.rest_noise else (None, "SENSOR_INVALID")
        if signal < lo or signal > hi:
            return None, "SENSOR_SATURATED"
        i = min(bisect_right(self.signals, signal), len(self.signals) - 1)
        s0, s1, f0, f1 = self.signals[i - 1], self.signals[i], self.forces[i - 1], self.forces[i]
        return (f0 + (signal - s0) / (s1 - s0) * (f1 - f0)) / 1000.0, None


def force_state(force_n: float, limits: dict[str, float] | None, phase: str | None) -> str:
    """What to call a measured force. Without the pen's limits (no job running) it is only MEASURED."""
    if not limits:
        return "MEASURED"
    if force_n > limits["f_hard_n"]:
        return "CRITICAL_FORCE"
    if force_n > limits["f_max_n"]:
        return "HIGH_FORCE"
    writing = phase == "write"
    if force_n < 0.3 * limits["f_min_n"]:
        return "LOW_FORCE" if writing else "NO_CONTACT"
    if force_n < limits["f_min_n"] and writing:
        return "LOW_FORCE"
    return "NORMAL"
