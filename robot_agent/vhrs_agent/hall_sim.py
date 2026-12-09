"""A pretend ESP32 for tests, demos and failure injection. It speaks the same protocol 2 lines as firmware/gripper_hall
through the same reader (SerialGripper), so the parser, the identity check, the reconnect and the safety rules are the
real code; only the numbers are invented.

EVERYTHING this produces is SIMULATED. It is refused as the sensor of a REAL run and it is never evidence of a force.
`gripper_port: "sim:<scenario>"` in agent.json shows it on the workstation screen for a demo.
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable

from vhrs_agent.gripper import encode

SUPPLY = 26400                       # 3.3 V in ADS1115 counts
REST = 0.50                          # signal with the pen lifted (49E: about half the supply without a field)
SPAN = 0.30                          # signal change for the full spring travel of the pretend gripper


def frame(seq: int, t_ms: int, signal: float | None, flags: int = 0) -> str:
    a0 = 0 if signal is None else int(round(signal * SUPPLY))
    return encode(f"R,{seq},{t_ms},{a0},{0 if signal is None else SUPPLY},{flags}")


def hello(device_id: str = "esp32-SIM001", boot_id: int = 1, proto: int = 2, rate: int = 100) -> str:
    return encode(f"H,{proto},{device_id},sim-1.0.0,{rate},{boot_id}")


# signal as a function of seconds since the start; None = an unreadable sample (ADC error flag)
SCENARIOS: dict[str, Callable[[float], float | None]] = {
    "rest": lambda t: REST,
    "normal": lambda t: REST + 0.10 * (0.5 - 0.5 * math.cos(t)) if int(t / math.pi) % 2 == 0 else REST,
    "ramp_up": lambda t: REST + min(SPAN, 0.02 * t),
    "ramp_down": lambda t: REST + max(0.0, SPAN - 0.02 * t),
    "oscillate": lambda t: REST + 0.10 + 0.04 * math.sin(2 * math.pi * 3 * t),
    "overforce": lambda t: REST + (0.10 if t < 3 else 0.28),
    "spike": lambda t: REST + (0.28 if 3.0 <= t < 3.03 else 0.10),
    "contact_loss": lambda t: REST + (0.10 if t < 3 else 0.0),
    "noise": lambda t: REST + 0.10 + 0.03 * math.sin(977 * t) * math.sin(131 * t),
    "saturated": lambda t: REST + (0.10 if t < 3 else SPAN + 0.1),
    "invalid": lambda t: None if t >= 3 else REST + 0.10,
}
SILENT_AFTER = {"disconnect": 3.0, "stale": 3.0}       # scenarios whose device goes quiet (cable pulled / frozen firmware)


class FakeEsp32:
    """File-like: readline() / write() / close(), paced by the real clock at `rate_hz`."""

    def __init__(self, scenario: str = "normal", *, device_id: str = "esp32-SIM001", rate_hz: int = 100,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        if scenario not in SCENARIOS and scenario not in SILENT_AFTER and scenario != "restart":
            raise ValueError(f"unknown scenario {scenario!r}")
        self.scenario, self.device_id, self.rate_hz, self.clock, self.sleep = scenario, device_id, rate_hz, clock, sleep
        self.t0 = clock()
        self.seq, self.boot_id, self.closed = 0, 1, False
        self._pending: list[str] = [hello(device_id, self.boot_id, rate=rate_hz)]
        self._next = self.t0
        self._last_hello = self.t0

    def write(self, data: bytes) -> int:
        if data.strip() == b"?":
            self._pending.append(hello(self.device_id, self.boot_id, rate=self.rate_hz))
        return len(data)

    def readline(self) -> bytes:
        if self.closed:
            raise OSError("port closed")
        if self._pending:
            return self._pending.pop(0).encode()
        now = self.clock()
        if now < self._next:
            self.sleep(min(self._next - now, 0.05))
            if self.clock() < self._next:
                return b""                                         # like a serial read timeout
        t = self.clock() - self.t0
        self._next += 1.0 / self.rate_hz
        quiet = SILENT_AFTER.get(self.scenario)
        if quiet is not None and t >= quiet:
            if self.scenario == "disconnect":
                raise OSError("device removed")
            return b""
        if self.scenario == "restart" and t >= 3.0 and self.boot_id == 1:
            self.boot_id, self.seq = 2, 0                          # the ESP32 reset: new boot id, sequence from 0
            return hello(self.device_id, self.boot_id, rate=self.rate_hz).encode()
        if self.clock() - self._last_hello >= 1.0:
            self._last_hello = self.clock()
            self._pending.append(hello(self.device_id, self.boot_id, rate=self.rate_hz))
        fn = SCENARIOS.get(self.scenario, SCENARIOS["normal"])
        sig = fn(t)
        line = frame(self.seq, int(t * 1000), sig, 1 if sig is None else 0)
        self.seq += 1
        return line.encode()

    def close(self) -> None:
        self.closed = True


def opener_for(scenario: str) -> Callable[[str, int], Any]:
    return lambda _port, _baud: FakeEsp32(scenario or "normal")


def demo_profile(device_id: str = "esp32-SIM001") -> dict[str, Any]:
    """A profile for the pretend device only, so a demo shows newtons. Marked so nobody mistakes it for a measurement."""
    return {"schema": 1, "device_id": device_id, "points": [[REST, 0.0], [REST + 0.10, 1000.0], [REST + 0.20, 2500.0], [REST + SPAN, 4500.0]],
            "rest_noise": 0.002, "simulated": True, "sensor_model": "SIMULATED", "method": "piecewise_linear"}
