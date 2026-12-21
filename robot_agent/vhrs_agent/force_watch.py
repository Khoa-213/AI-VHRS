"""Force monitoring around the gripper sensor: the watching thread, the per-run statistics, the research recording and the
station-level owner of the serial device.

Why a thread of its own (audit 2026-12-09, G1): the rules used to run only inside the motion loop's position callback. A
FAIRINO SDK call that hangs, or a long wait inside one move, meant nobody looked at the force. ForceWatch looks at the
newest sample every few milliseconds whatever the motion thread does, and its only action on the robot is the runner's
software stop, which goes out on the adapter's separate StopMotion connection (never a motion command from a second thread).

None of this is a safety-rated system. It is software supervision next to the robot's own safety functions and the
physical E-Stop.
"""
from __future__ import annotations

import csv
import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

import numpy as np

from vhrs_agent.gripper import (CalibrationError, CalibrationProfile, Fault, ForceLimits, GripperPort, RawFrame, SafetyMonitor,
                                Sample, SerialGripper, StopThreshold, build_profile, classify)

WATCH_PERIOD_S = 0.005        # how often the watch thread looks: half the device's 10 ms period, so a new sample waits < 5 ms


class ForceStats:
    """Samples taken while the pen writes. A sample whose force is not known is counted, never averaged as 0."""

    def __init__(self) -> None:
        self._f: list[float] = []
        self._t: list[float] = []
        self.unknown = 0
        self._seq: int | None = None
        self._lock = threading.Lock()                          # fed by the watching thread and by the motion loop

    def add(self, sample: Sample | None, t: float) -> None:
        with self._lock:
            if sample is None:
                self.unknown += 1
                return
            if sample.seq == self._seq:
                return                                         # the same sample seen twice by a faster poller
            self._seq = sample.seq
            if not sample.force_known:
                self.unknown += 1
                return
            self._f.append(sample.force_n)
            self._t.append(t)

    def __len__(self) -> int:
        return len(self._f)

    def summary(self, lim: ForceLimits, monitor: SafetyMonitor | None = None, extra: dict[str, float] | None = None
                ) -> dict[str, float] | None:
        """None = not enough valid data (the caller reports INSUFFICIENT_DATA, never zeros)."""
        if not self._f:
            return None
        f, t = np.array(self._f), np.array(self._t)
        in_band = (f >= lim.f_min) & (f <= lim.f_max)
        dt = np.diff(t, append=t[-1])
        dt = np.where(dt > 0.5, 0.0, dt)                       # a gap between strokes is not time spent out of band
        out = {"f_mean": round(float(f.mean()), 4), "f_max": round(float(f.max()), 4), "f_min": round(float(f.min()), 4),
               "f_std": round(float(f.std()), 4), "f_median": round(float(np.median(f)), 4),
               "rms_err_pct": round(float(np.sqrt(np.mean((f - lim.f_target) ** 2)) / lim.f_target * 100.0), 2),
               "in_band_pct": round(float(np.mean(in_band) * 100.0), 2), "samples": float(len(f)),
               "out_of_band_s": round(float(dt[~in_band].sum()), 3), "invalid_samples": float(self.unknown),
               "coverage_pct": round(100.0 * len(f) / (len(f) + self.unknown), 2)}
        if monitor is not None:
            out.update({"over_force_count": float(monitor.counts["over_force"]), "force_high_count": float(monitor.counts["force_high"]),
                        "contact_lost_count": float(monitor.counts["contact_lost"]), "sensor_lost_count": float(monitor.counts["sensor_lost"]),
                        "dropped_frames": float(monitor.dropped)})
        out.update(extra or {})
        return out


class ForceWatch:
    """Evaluates the newest sample on its own thread and reports each fault once."""

    def __init__(self, gripper: GripperPort, monitor: SafetyMonitor, on_fault: Callable[[Fault, Sample | None, float], None], *,
                 stats: ForceStats | None = None, period_s: float = WATCH_PERIOD_S, clock: Callable[[], float] = time.monotonic):
        self.gripper, self.monitor, self.on_fault, self.stats = gripper, monitor, on_fault, stats
        self.period_s, self.clock = period_s, clock
        self.phase, self.writing, self.judge_contact = "idle", False, False
        self.tripped = False                 # a stop fault was reported: nothing more to decide in this run
        self._held = False                   # a pause fault was reported: no second pause until the next move starts
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def set_phase(self, phase: str, *, writing: bool, judge_contact: bool | None = None) -> None:
        """Called by the runner when a move starts. `writing`: the pen is meant to be on the paper (statistics).
        `judge_contact`: lost-contact / high-force rules apply (not during the first millimetre of a stroke)."""
        self.phase, self.writing = phase, writing
        self.judge_contact = writing if judge_contact is None else judge_contact
        self._held = False

    def tick(self) -> Fault | None:
        if self.tripped:
            return None
        sample = self.gripper.latest()
        now = self.clock()
        if self.writing and self.stats is not None:
            self.stats.add(sample, now)
        fault = self.monitor.evaluate(sample, writing=self.judge_contact and not self._held)
        if fault is None:
            return None
        if fault.stop:
            self.tripped = True
        elif not fault.warn:
            self._held = True
        self.on_fault(fault, sample, now)
        return fault

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.wait(self.period_s):
                try:
                    self.tick()
                except Exception:                              # noqa: BLE001 - the watcher dying silently is the one thing it may not do
                    self.tripped = True
                    self.on_fault(Fault("SENSOR_LOST", "Luồng giám sát lực gặp lỗi nội bộ", True), None, self.clock())
                    return

        self._thread = threading.Thread(target=loop, daemon=True, name="force-watch")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)


RECORD_COLUMNS = ("t_unix", "t_rx", "seq", "t_ms", "a0", "a1", "raw_flags", "signal", "force_n", "flags", "state", "phase", "stroke",
                  "job_id", "run_id", "mode", "device_id", "calibration_version", "f_target_n", "f_min_n", "f_max_n", "f_hard_n")


class ForceRecorder:
    """Every sample of one run as CSV, for the experiments (BE/docs/FORCE_RESEARCH_EXPERIMENTS.md). Stops at `max_bytes` and says so."""

    def __init__(self, path: Path, max_bytes: int = 50_000_000):
        self.path, self.max_bytes = Path(path), max_bytes
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._f = self.path.open("w", newline="", encoding="utf-8")
        self._w = csv.writer(self._f)
        self._w.writerow(RECORD_COLUMNS)
        self._lock = threading.Lock()
        self.rows, self.truncated = 0, False

    def write(self, row: dict[str, Any]) -> None:
        with self._lock:
            if self._f.closed or self.truncated:
                return
            if self._f.tell() > self.max_bytes:
                self.truncated = True
                return
            self._w.writerow(["" if row.get(c) is None else row[c] for c in RECORD_COLUMNS])
            self.rows += 1

    def close(self) -> dict[str, Any]:
        with self._lock:
            if not self._f.closed:
                self._f.close()
        return {"file": self.path.name, "rows": self.rows, "truncated": self.truncated}


class HallStation:
    """The one owner of the gripper's serial port on this workstation. It lives as long as the agent, so the operator sees the
    sensor before, during and after a run, and two runs never fight over the port."""

    RING = 3000                                                   # ~30 s at 100 Hz for the live chart

    def __init__(self, port: str, *, profile_path: Path, threshold_path: Path | None = None, expected_device: str | None = None,
                 opener: Callable[[str, int], Any] | None = None, clock: Callable[[], float] = time.monotonic,
                 start: bool = True):
        self.profile_path, self.clock = Path(profile_path), clock
        self.profile_error: str | None = None
        self.simulated = port.startswith("sim:")
        if self.simulated and opener is None:
            from vhrs_agent.hall_sim import opener_for
            opener = opener_for(port[4:])
        profile = None
        try:
            if self.simulated:                                    # the pretend device gets a pretend profile, never the station's file
                from vhrs_agent.hall_sim import demo_profile
                profile = CalibrationProfile.from_dict(demo_profile())
            else:
                profile = CalibrationProfile.load(self.profile_path)
        except CalibrationError as exc:                           # a broken file: stay uncalibrated and say why
            self.profile_error = exc.message
        # Threshold-only supervision (gripper.StopThreshold): used when there is no valid newton profile. Never for the pretend device.
        self.threshold_path = Path(threshold_path) if threshold_path is not None else None
        self.threshold_error: str | None = None
        threshold = None
        if self.threshold_path is not None and not self.simulated:
            try:
                threshold = StopThreshold.load(self.threshold_path)
            except CalibrationError as exc:                       # a broken file is not half-used: no threshold, and say why
                self.threshold_error = exc.message
        self.ring: deque[tuple[float, int, float | None, float | None, int]] = deque(maxlen=self.RING)
        self.context: dict[str, Any] = {"phase": "idle", "stroke": None, "job_id": None, "run_id": None, "mode": None, "limits": None}
        self.recorder: ForceRecorder | None = None
        self.relay: Any = None                                    # force_relay.ForceRelay: a copy of the signal for the backend (display only)
        self.gripper = SerialGripper(port, profile=profile, threshold=threshold, expected_device=expected_device, opener=opener, clock=clock,
                                     on_sample=self._on_sample, start=start)

    # ---- samples
    def _on_sample(self, s: Sample, r: RawFrame) -> None:
        self.ring.append((time.time(), s.seq, s.signal, s.force_n if s.force_known else None, s.flags))
        if self.relay is not None:
            self.relay.offer(s)
        rec, ctx = self.recorder, self.context
        if rec is not None:
            lim: ForceLimits | None = ctx.get("limits")
            g = self.gripper
            rec.write({"t_unix": round(time.time(), 4), "t_rx": round(s.rx_time, 4), "seq": s.seq, "t_ms": s.t_ms, "a0": r.a0, "a1": r.a1,
                       "raw_flags": r.flags, "signal": None if s.signal is None else round(s.signal, 6),
                       "force_n": round(s.force_n, 4) if s.force_known else None, "flags": s.flags,
                       "state": classify(s, lim, phase=ctx["phase"], now=s.rx_time) if lim else None,
                       "phase": ctx["phase"], "stroke": ctx["stroke"], "job_id": ctx["job_id"], "run_id": ctx["run_id"], "mode": ctx["mode"],
                       "device_id": g.hello.device_id if g.hello else None, "calibration_version": g.profile.version if g.profile else None,
                       "f_target_n": lim.f_target if lim else None, "f_min_n": lim.f_min if lim else None,
                       "f_max_n": lim.f_max if lim else None, "f_hard_n": lim.f_hard if lim else None})

    def series(self, after_seq: int | None = None, limit: int = 600) -> list[list[Any]]:
        """[t_unix, seq, signal, force_n | null, flags] newest last. A missing stretch stays missing: the chart breaks the line
        where `seq` jumps or the time gap is long."""
        rows = [list(x) for x in list(self.ring) if after_seq is None or x[1] > after_seq or x[1] < after_seq - 100000]
        return rows[-limit:]

    def collect(self, seconds: float, min_samples: int = 10) -> list[float]:
        """Signals of the samples that arrive in the next `seconds` (calibration capture). Raises when the sensor gives too few."""
        g = self.gripper
        start = g.latest()
        first = start.seq if start else None
        got: dict[int, float] = {}
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            s = g.latest()
            if s is not None and s.seq != first and s.signal is not None:
                got[s.seq] = s.signal
            time.sleep(0.004)
        if len(got) < min_samples:
            raise CalibrationError("SENSOR_NOT_READY", f"Chỉ nhận {len(got)} mẫu hợp lệ trong {seconds:g} s; kiểm tra cảm biến.")
        return list(got.values())

    # ---- status
    def status(self, limits: ForceLimits | None = None) -> dict[str, Any]:
        g = self.gripper
        st = g.status()
        s, now = g.latest(), self.clock()
        if st["connection"] != "CONNECTED":
            state = "SENSOR_LOST" if st["connection"] == "DISCONNECTED" else st["connection"]
        elif st["calibration"] != "VALID" and st.get("mode") == "THRESHOLD":
            # no newtons, but the two measured levels are watched: the state comes from the sample's flags, limits not needed
            state = classify(s, limits or ForceLimits(0.0, 0.0, 0.0, 0.0), phase=self.context["phase"], now=now)
        elif st["calibration"] != "VALID":
            state = st["calibration"] if s is not None and now - s.rx_time <= g_stale() else "SENSOR_STALE"
        elif limits is not None:
            state = classify(s, limits, phase=self.context["phase"], now=now)
        else:
            state = "UNKNOWN" if s is None else ("SENSOR_STALE" if now - s.rx_time > g_stale() else "READY")
        return {**st, "state": state, "simulated": self.simulated, "phase": self.context["phase"],
                "profile_error": self.profile_error, "threshold_error": self.threshold_error, "recording": self.recorder.path.name if self.recorder else None,
                "relay": self.relay.status() if self.relay is not None else None}

    # ---- calibration profile
    def save_profile(self, profile: CalibrationProfile) -> None:
        tmp = self.profile_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(profile.as_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        if self.profile_path.exists():                            # keep the one it replaces: a calibration is evidence
            old = json.loads(self.profile_path.read_text(encoding="utf-8-sig"))
            keep = self.profile_path.with_name(f"{self.profile_path.stem}.{old.get('version', 'old')}.json")
            if not keep.exists():
                os.replace(self.profile_path, keep)
        os.replace(tmp, self.profile_path)
        self.gripper.profile, self.profile_error = profile, None

    def close(self) -> None:
        if self.relay is not None:
            self.relay.close()
        self.gripper.close()
        if self.recorder is not None:
            self.recorder.close()


def g_stale() -> float:
    from vhrs_agent.gripper import STALE_AFTER_S
    return STALE_AFTER_S


class CalibrationSession:
    """What the technician measured so far, kept in memory until it becomes a profile or is thrown away."""

    def __init__(self, station: HallStation, by: str):
        if station.simulated:
            raise CalibrationError("SIMULATED_SENSOR", "Cảm biến đang là bản mô phỏng: không hiệu chuẩn lực trên dữ liệu giả.")
        hello = station.gripper.hello
        if station.gripper.state != "CONNECTED" or hello is None:
            raise CalibrationError("SENSOR_NOT_READY", "Chưa kết nối được cảm biến Hall.")
        self.station, self.by, self.device_id, self.firmware = station, by, hello.device_id, hello.firmware
        self.rest: list[float] = []
        self.levels: list[dict[str, Any]] = []
        self.started_at = time.time()

    def _same_device(self) -> None:
        h = self.station.gripper.hello
        if h is None or h.device_id != self.device_id:
            raise CalibrationError("SENSOR_CHANGED", "Thiết bị cảm biến đã đổi hoặc mất kết nối giữa chừng: làm lại từ đầu.")

    def capture_rest(self, seconds: float = 1.0) -> dict[str, Any]:
        self._same_device()
        self.rest = self.station.collect(seconds)
        return {"samples": len(self.rest), "signal": float(np.mean(self.rest)), "noise": float(np.max(self.rest) - np.min(self.rest))}

    def capture_level(self, force_n: float, direction: str = "load", check: bool = False, seconds: float = 1.0) -> dict[str, Any]:
        self._same_device()
        if not self.rest:
            raise CalibrationError("CALIBRATION_INCOMPLETE", "Lấy điểm nghỉ (bút nhấc) trước.")
        if not 0 < force_n <= 20 or direction not in ("load", "unload"):
            raise CalibrationError("INVALID_REFERENCE", "Lực tham chiếu phải > 0 N, chiều là load hoặc unload.")
        sig = self.station.collect(seconds)
        spread = float(np.max(sig) - np.min(sig))
        self.levels.append({"force_mn": force_n * 1000.0, "signals": sig, "direction": direction, "check": bool(check)})
        return {"index": len(self.levels) - 1, "force_n": force_n, "direction": direction, "check": bool(check), "samples": len(sig),
                "signal": float(np.mean(sig)), "spread": spread, "steady": spread <= 3 * max(float(np.ptp(self.rest)), 1e-9)}

    def remove_level(self, index: int) -> None:
        if not 0 <= index < len(self.levels):
            raise CalibrationError("INVALID_REFERENCE", "Không có điểm đo này.")
        self.levels.pop(index)

    def summary(self) -> dict[str, Any]:
        return {"device_id": self.device_id, "by": self.by, "rest": {"samples": len(self.rest), "signal": float(np.mean(self.rest))} if self.rest else None,
                "levels": [{"index": i, "force_n": lv["force_mn"] / 1000.0, "direction": lv["direction"], "check": lv["check"],
                            "signal": float(np.mean(lv["signals"]))} for i, lv in enumerate(self.levels)]}

    def build(self, meta: dict[str, Any]) -> tuple[CalibrationProfile, dict[str, Any]]:
        self._same_device()
        return build_profile(self.device_id, self.rest, self.levels, {
            **meta, "firmware": self.firmware, "calibrated_by": self.by,
            "calibrated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
