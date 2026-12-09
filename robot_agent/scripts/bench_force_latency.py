"""Software latency of the force chain, WITHOUT hardware: pretend ESP32 -> serial reader -> profile -> watching thread -> stop request.

    .simenv/python.exe scripts/bench_force_latency.py --trials 200

What it measures: the time between the moment the pretend device emits the first sample above F_hard (or goes silent) and
the moment the agent calls the robot's stop. What it does NOT measure: the USB/serial delay of a real ESP32, the ADS1115
conversion time, the controller's reaction to StopMotion, or how far the arm travels while it brakes. Those need the
bench test in BE/docs/FORCE_HARDWARE_CHECKLIST.md. Never quote these numbers as the robot's stop time.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BE"))

from vhrs_agent import hall_sim                                  # noqa: E402
from vhrs_agent.force_watch import ForceWatch                    # noqa: E402
from vhrs_agent.gripper import CalibrationProfile, ForceLimits, SafetyMonitor, SerialGripper   # noqa: E402

LIMITS = ForceLimits(f_min=0.6, f_target=1.0, f_max=1.6, f_hard=4.0)      # test fixture, not a recommendation


class Device(hall_sim.FakeEsp32):
    """Writing normally, then the event at a random phase of the 10 ms period; remembers when it emitted the first bad line."""

    def __init__(self, kind: str, at_s: float):
        super().__init__("oscillate")
        self.kind, self.at_s, self.event_at = kind, at_s, None

    def readline(self) -> bytes:
        t = self.clock() - self.t0
        if t >= self.at_s:
            if self.kind == "silent":
                self.event_at = self.event_at or time.perf_counter()     # the first frame that never came
                time.sleep(0.01)
                return b""
            hall_sim.SCENARIOS["oscillate"] = lambda _t: hall_sim.REST + 0.28
        line = super().readline()
        if t >= self.at_s and line.startswith(b"$R") and self.event_at is None:
            self.event_at = time.perf_counter()
        return line


def trial(kind: str, i: int) -> float:
    keep = hall_sim.SCENARIOS["oscillate"]
    dev = Device(kind, 0.30 + 0.0007 * (i % 14))
    g = SerialGripper("bench", profile=CalibrationProfile.from_dict(hall_sim.demo_profile()), opener=lambda p, b: dev, retry_s=5.0)
    hit = threading.Event()
    at = [0.0]

    def stop_robot(fault, sample, now):                               # where the runner calls robot.stop()
        at[0] = time.perf_counter()
        hit.set()

    w = ForceWatch(g, SafetyMonitor(LIMITS), stop_robot)
    try:
        while g.latest() is None:
            time.sleep(0.002)
        w.set_phase("write", writing=True, judge_contact=False)
        w.start()
        if not hit.wait(3.0):
            raise RuntimeError("no fault detected")
        return at[0] - dev.event_at
    finally:
        w.stop()
        g.close()
        hall_sim.SCENARIOS["oscillate"] = keep


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=100)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    report = {"note": "SIMULATED device, software path only; not a robot stop time", "trials": a.trials, "python": sys.version.split()[0]}
    for kind, label in (("overforce", "over_force_first_sample_to_stop_request"), ("silent", "last_frame_to_stop_request")):
        xs = sorted(trial(kind, i) * 1000.0 for i in range(a.trials))
        q = statistics.quantiles(xs, n=100)
        report[label + "_ms"] = {"mean": round(statistics.mean(xs), 2), "p50": round(q[49], 2), "p95": round(q[94], 2),
                                 "p99": round(q[98], 2), "max": round(xs[-1], 2)}
    text = json.dumps(report, indent=1)
    print(text)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
