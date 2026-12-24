"""The worker's outbound link: it calls the backend over HTTPS, like the robot agent does. No port is opened here and no
fixed address is needed; the machine only has to reach the backend.

    POST /api/v1/stroke-worker/heartbeat           I am alive (and still on this job: its lease is extended)
    POST /api/v1/stroke-worker/claim               a job, or null
    POST /api/v1/stroke-worker/jobs/{id}/result    the order found; with InkSight's own strokes when the job asks for them
    POST /api/v1/stroke-worker/jobs/{id}/fail      why there is none

A job holds the strokes, words and ids of one sketch: no name, address, text or photo of the customer. A network error is
waited out; a lost job goes back to the queue by itself when its lease runs out.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

import httpx

from vhrs_strokes import redraw
from vhrs_strokes.cards import NoCards
from vhrs_strokes.config import Config
from vhrs_strokes.sketch import Derender, order_sketch
from vhrs_strokes.weights import MODEL, REVISION

log = logging.getLogger("vhrs_strokes.link")
MAX_WAIT_S = 60.0
SEND_TRIES = 5


class KeyRefused(RuntimeError):
    """401 / 403: trying again cannot help, somebody has to correct the key."""


class LostJob(RuntimeError):
    """The backend no longer wants this answer (a newer sketch, or the lease went to another worker)."""


class Link:
    def __init__(self, cfg: Config, derender: Derender, *, device: str = "", transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], Any] | None = None):
        self.cfg, self.derender = cfg, derender
        self.me = {"worker": cfg.name, "model": MODEL, "model_revision": REVISION, "device": device}
        self.http = httpx.Client(base_url=cfg.backend_url + "/api/v1/stroke-worker", timeout=30.0, transport=transport,
                                 headers={"Authorization": f"Bearer {cfg.key}"})
        self._stop = threading.Event()
        self._sleep = sleep or self._stop.wait
        self._job: dict[str, Any] | None = None
        self.failures = 0

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        r = self.http.post(path, json=body)
        if r.status_code in (401, 403):
            raise KeyRefused(f"the backend refused the worker key ({r.status_code})")
        if r.status_code in (404, 409, 410, 422) and path.startswith("/jobs/"):
            raise LostJob(f"{r.status_code} {r.text[:200]}")
        r.raise_for_status()
        return r.json()

    # ---- alive
    def beat(self) -> None:
        job = self._job
        busy = {"job_id": job["id"], "lease_token": job["lease_token"]} if job else {}
        self._post("/heartbeat", {**self.me, **busy})

    def _beating(self) -> None:                                  # pragma: no cover - thread body
        while not self._stop.wait(self.cfg.heartbeat_s):
            try:
                self.beat()
            except Exception as exc:                             # noqa: BLE001  the main loop decides what to do about it
                log.warning("heartbeat failed: %s", exc)

    # ---- jobs
    def once(self) -> bool:
        """Ask for one job and do it. True: there was one, ask again at once."""
        job = self._post("/claim", self.me).get("job")
        if not job:
            return False
        self._job = job
        try:
            self._do(job)
        finally:
            self._job = None
        return True

    def _do(self, job: dict[str, Any]) -> None:
        lease = {"lease_token": job["lease_token"], "source_sha256": job["source_sha256"]}
        began = time.monotonic()
        ink: dict[tuple[int, str], list] = {}
        try:
            result = order_sketch(job["document"], self.derender,
                                  seen=lambda page, word, strokes: ink.__setitem__((page, word), strokes))
            drawn = redraw.of_sketch(job["document"], ink) if job.get("want_ink") else None
        except NoCards:                                          # not the sketch's fault: its lease runs out, it is done again
            raise
        except Exception as exc:                                 # noqa: BLE001  one bad sketch must not stop the worker
            log.exception("job %s failed", job["id"])
            path, body = "fail", {**self.me, **lease, "error": f"{type(exc).__name__}: {exc}"[:500]}
        else:
            path, body = "result", {**self.me, **lease, "result": result, **({"ink": drawn} if drawn else {})}
            log.info("job %s: %s in %.1f s", job["id"], result["stats"], time.monotonic() - began)
        for n in range(SEND_TRIES):                              # minutes of GPU work are not thrown away for a short outage
            try:
                self._post(f"/jobs/{job['id']}/{path}", body)
                return
            except LostJob as exc:
                log.warning("job %s: the backend did not take the %s: %s", job["id"], path, exc)
                return
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("job %s: could not send the %s (try %d): %s", job["id"], path, n + 1, exc)
                self._sleep(min(2.0 ** n, MAX_WAIT_S))
        log.error("job %s: %s not sent; the backend will hand the job out again", job["id"], path)

    # ---- loop
    def run_forever(self) -> None:
        threading.Thread(target=self._beating, daemon=True, name="heartbeat").start()
        try:
            while not self._stop.is_set():
                self._sleep(self.step())
        finally:
            self.close()

    def step(self) -> float:
        """One round; how long to wait before the next one."""
        try:
            more = self.once()
        except KeyRefused:
            raise
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            self.failures += 1
            wait = min(self.cfg.poll_s * 2.0 ** min(self.failures, 6), MAX_WAIT_S)
            log.warning("no contact with the backend (%s), next try in %.0f s", exc, wait)
            return wait
        if self.failures:
            log.info("contact with the backend is back")
        self.failures = 0
        return 0.0 if more else self.cfg.poll_s

    def close(self) -> None:
        self._stop.set()
        self.http.close()
