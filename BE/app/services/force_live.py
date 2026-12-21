"""Live force of the robots, relayed by their Robot Agents over a WebSocket (owner request 2026-12-09).

Path: ESP32 --USB--> Robot Agent --WebSocket--> here --WebSocket / GET--> Manager and technician screens.
The agent sends the raw Hall signal (a few samples a second, not the full 100 Hz); the backend turns it into newtons
with the robot's ACTIVE calibration (`gripper_calibrations`) and hands it to whoever watches.

Rules:
  * display only. Nothing here stops, pauses or resumes a robot; the workstation does that without the backend;
  * no calibration, or a calibration other than the one the workstation says it converts with -> the force is null and
    the state says why. A raw signal is never shown as newtons;
  * memory only (the last ~60 s per robot), one process (Dockerfile: `--workers 1`). A restart forgets it; the agents
    reconnect by themselves. Samples are not written to the database: a run's statistics arrive with the run's closing.
"""
from __future__ import annotations

import asyncio
import threading
import time
from collections import deque
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.force_convert import SAMPLE_INVALID, ForceTable, force_state, threshold_state
from app.models.ops import GripperCalibration

RING = 1200                  # samples kept per robot (~60 s at 20 Hz)
STALE_AFTER_S = 2.0          # no sample for this long = the picture is old (the agent sends several a second)
MAX_BATCH = 200
QUEUE = 64                   # frames a slow watcher may fall behind before it is dropped


class _Robot:
    def __init__(self, robot_id: int):
        self.robot_id = robot_id
        self.connected = False
        self.hello: dict[str, Any] = {}
        self.table: ForceTable | None = None
        self.limits: dict[str, float] | None = None
        self.ring: deque[list[Any]] = deque(maxlen=RING)
        self.last_rx = 0.0
        self.watchers: set[asyncio.Queue] = set()

    def calibration(self) -> tuple[str, str | None]:
        if self.hello.get("simulated"):
            return "SIMULATED", None
        if self.hello.get("mode") == "THRESHOLD":
            # the workstation watches two levels of the raw signal and converts nothing: no newtons, whatever table is on record
            return "THRESHOLD_ONLY", None
        if self.table is None:
            return "CALIBRATION_REQUIRED", None
        if self.hello.get("calibration_version") != self.table.version:
            return "CALIBRATION_MISMATCH", self.table.version          # the workstation converts with another table than ours
        return "VALID", self.table.version

    def status(self, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        cal, version = self.calibration()
        last = self.ring[-1] if self.ring else None
        fresh = self.connected and last is not None and now - self.last_rx <= STALE_AFTER_S
        state = "OFFLINE" if not self.connected else ("SENSOR_STALE" if not fresh else last[4])
        return {"robot_id": self.robot_id, "connected": self.connected, "fresh": fresh, "state": state,
                "device_id": self.hello.get("device_id"), "firmware": self.hello.get("firmware"),
                "simulated": bool(self.hello.get("simulated")), "calibration": cal, "calibration_version": version,
                "workstation_calibration_version": self.hello.get("calibration_version"),
                "max_force_n": self.table.max_n if self.table else None, "limits": self.limits,
                "latest": None if last is None else {"t": last[0], "seq": last[1], "signal": last[2],
                                                     "force_n": last[3] if fresh else None, "state": last[4], "phase": last[5]},
                "age_s": None if last is None else round(max(0.0, now - self.last_rx), 2)}


class ForceHub:
    def __init__(self) -> None:
        self._robots: dict[int, _Robot] = {}
        self._lock = threading.Lock()                # GET routes read from worker threads

    def robot(self, robot_id: int) -> _Robot:
        with self._lock:
            return self._robots.setdefault(robot_id, _Robot(robot_id))

    # ---- the agent's side
    def source_opened(self, robot_id: int, hello: dict[str, Any], table: ForceTable | None) -> _Robot:
        r = self.robot(robot_id)
        with self._lock:
            r.connected, r.hello, r.table, r.limits = True, dict(hello), table, None
            r.ring.clear()                           # a new connection never continues an old picture
        self._tell(r, {"type": "status", "status": r.status()})
        return r

    def source_closed(self, robot_id: int) -> None:
        r = self.robot(robot_id)
        with self._lock:
            r.connected = False
        self._tell(r, {"type": "status", "status": r.status()})

    def set_table(self, robot_id: int, table: ForceTable | None) -> None:
        with self._lock:
            self.robot_unlocked(robot_id).table = table

    def robot_unlocked(self, robot_id: int) -> _Robot:
        return self._robots.setdefault(robot_id, _Robot(robot_id))

    def ingest(self, robot_id: int, msg: dict[str, Any]) -> int:
        """One `samples` message: items [[t_unix, seq, signal | null, flags, phase], ...]. Returns how many were taken."""
        r = self.robot(robot_id)
        items = msg.get("items")
        if not isinstance(items, list) or len(items) > MAX_BATCH:
            raise ValueError("items must be a list of at most %d samples" % MAX_BATCH)
        lim = msg.get("limits")
        limits = None
        if isinstance(lim, dict):
            limits = {k: float(lim[k]) for k in ("f_min_n", "f_target_n", "f_max_n", "f_hard_n")}
        cal, _ = r.calibration()
        out = []
        for it in items:
            t, seq, signal, flags, phase = float(it[0]), int(it[1]), it[2], int(it[3]), (str(it[4])[:16] if it[4] is not None else None)
            signal = None if signal is None else float(signal)
            force, state = None, cal
            if signal is None or flags & SAMPLE_INVALID:
                state = "SENSOR_INVALID"
            elif cal == "VALID":
                force, problem = r.table.force_n(signal)
                state = problem or force_state(force, limits, phase)
                force = None if force is None else round(force, 3)
            elif cal == "THRESHOLD_ONLY":
                state = threshold_state(flags)
            out.append([t, seq, signal, force, state, phase])
        with self._lock:
            changed, r.limits = limits != r.limits, limits
            r.ring.extend(out)
            r.last_rx = time.time()
        if changed:                                   # a job started or ended: the watchers' limits follow at once
            self._tell(r, {"type": "status", "status": r.status()})
        if out:
            self._tell(r, {"type": "samples", "items": out})
        return len(out)

    # ---- the watchers' side
    def snapshot(self, robot_id: int, series: bool = True) -> dict[str, Any]:
        r = self.robot(robot_id)
        with self._lock:
            return {**r.status(), **({"series": [list(x) for x in r.ring]} if series else {})}

    def watch(self, robot_id: int) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE)
        r = self.robot(robot_id)
        with self._lock:
            r.watchers.add(q)
        return q

    def unwatch(self, robot_id: int, q: asyncio.Queue) -> None:
        with self._lock:
            self.robot_unlocked(robot_id).watchers.discard(q)

    def _tell(self, r: _Robot, frame: dict[str, Any]) -> None:
        with self._lock:
            watchers = list(r.watchers)
        for q in watchers:
            try:
                q.put_nowait(frame)
            except asyncio.QueueFull:                # a watcher that cannot keep up loses its OLDEST frame, never slows the sender
                try:
                    q.get_nowait()
                    q.put_nowait(frame)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass

    def reset(self) -> None:
        with self._lock:
            self._robots.clear()


hub = ForceHub()


def active_table(session: Session, robot_id: int) -> ForceTable | None:
    row = session.scalar(select(GripperCalibration).where(GripperCalibration.robot_id == robot_id,
                                                          GripperCalibration.is_active.is_(True)))
    return ForceTable(row.profile) if row is not None else None
