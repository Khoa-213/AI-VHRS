"""Sends the gripper's Hall signal to the backend over a WebSocket, for the people who watch from elsewhere (Manager).

DISPLAY ONLY. The stop rules run in this process on the USB samples (force_watch.py) and never wait for this link; when it
is down, slow or refused, nothing about the robot changes. The reader thread only drops a sample into a bounded box here;
all the network work is on this module's own thread.

A few samples a second go up (`hz`, default 20), not the sensor's 100 Hz. After a reconnect nothing old is sent: the box is
emptied, so the backend never shows a replay as "now". Needs the `websockets` package.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from typing import Any, Callable


def ingest_url(backend_url: str, robot_id: int) -> str:
    base = backend_url.rstrip("/")
    base = "wss://" + base[8:] if base.startswith("https://") else "ws://" + base.removeprefix("http://")
    return f"{base}/api/v1/technician/robots/{robot_id}/force/ingest"


def _connect(url: str) -> Any:  # pragma: no cover - real network
    from websockets.sync.client import connect
    return connect(url, open_timeout=5, close_timeout=2, max_size=64_000).__enter__()   # the connection itself; closed with .close()


class ForceRelay:
    def __init__(self, url: str, token: Callable[[], str | None], hall: Any, *, hz: float = 20.0,
                 connect: Callable[[str], Any] | None = None, clock: Callable[[], float] = time.monotonic, start: bool = True):
        self.url, self.token, self.hall, self.period = url, token, hall, 1.0 / max(1.0, min(float(hz), 50.0))
        self._connect, self.clock = connect or _connect, clock
        self._box: deque[list[Any]] = deque(maxlen=200)          # full = the oldest sample is dropped, the reader never waits
        self._last_offer = 0.0
        self._ws: Any = None
        self._hello: dict[str, Any] | None = None
        self.state, self.error = "IDLE", None                    # IDLE | CONNECTED | DOWN
        self.sent = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if start:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="force-relay")
            self._thread.start()

    # ---- called by the sensor's reader thread: must stay cheap
    def offer(self, sample: Any) -> None:
        now = self.clock()
        if now - self._last_offer < self.period:
            return
        self._last_offer = now
        self._box.append([round(time.time(), 3), sample.seq, None if sample.signal is None else round(sample.signal, 6),
                          sample.flags, self.hall.context.get("phase")])

    # ---- this module's thread
    def _hello_now(self) -> dict[str, Any]:
        g = self.hall.gripper
        return {"type": "hello", "device_id": g.hello.device_id if g.hello else None, "firmware": g.hello.firmware if g.hello else None,
                "rate_hz": g.hello.rate_hz if g.hello else None, "simulated": bool(self.hall.simulated),
                "calibration_version": g.profile.version if g.profile is not None and not self.hall.simulated else None,
                # THRESHOLD: no newtons at this station, the samples' flags carry "past the warning / stop level" (gripper.StopThreshold)
                "mode": g.mode() if hasattr(g, "mode") and not self.hall.simulated else None}

    def _drop(self, why: str | None) -> None:
        ws, self._ws, self._hello = self._ws, None, None
        self.state, self.error = ("DOWN" if why else "IDLE"), why
        self._box.clear()                                        # nothing measured before the next connection is sent after it
        if ws is not None:
            try:
                ws.close()
            except Exception:                                    # noqa: BLE001
                pass

    def step(self) -> float:
        """One turn; returns how long to wait before the next. Public so tests can drive it."""
        token = self.token()
        if not token or self.hall.gripper.hello is None:
            if self._ws is not None:
                self._drop(None)
            return 1.0                                           # no backend link, or the sensor has not said who it is
        try:
            if self._ws is None:
                self._ws = self._connect(self.url)
                self._ws.send(json.dumps({"type": "auth", "token": token}))
                self._box.clear()
            hello = self._hello_now()
            if hello != self._hello:                             # first time, another device, or a new calibration was saved
                self._ws.send(json.dumps(hello))
                answer = json.loads(self._ws.recv(timeout=5))
                if answer.get("type") != "ready":
                    raise RuntimeError(f"{answer.get('code')}: {answer.get('message')}")
                self._hello, self.state, self.error = hello, "CONNECTED", None
            items = []
            while self._box:
                items.append(self._box.popleft())
            if items:
                lim = self.hall.context.get("limits")
                self._ws.send(json.dumps({"type": "samples", "items": items, "limits": None if lim is None else {
                    "f_min_n": lim.f_min, "f_target_n": lim.f_target, "f_max_n": lim.f_max, "f_hard_n": lim.f_hard}}))
                self.sent += len(items)
            return 0.1
        except Exception as exc:                                 # noqa: BLE001 - offline, refused, an older backend: try again later
            self._drop(f"{type(exc).__name__}: {exc}"[:200])
            return 5.0

    def _loop(self) -> None:
        wait = 0.0
        while not self._stop.wait(wait):
            wait = self.step()

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "error": self.error, "sent": self.sent, "url": self.url}

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)
        self._drop(None)
