"""Real robot work the backend never heard of, sent from the workstation's own logs (owner 2026-11-30: "ghi nhận khi robot chạy
thật ... không biết được robot đã làm được những gì").

Two sources, both written by this agent on the workstation:

- `job<N>/run-<run_id>.jsonl`: every run of the runner (`run_start` ... `run_end`). A run opened on the backend is closed through
  the CloseOutbox; this covers a run whose opening never reached it (sent again here; the backend keeps the first record of a
  run_id, so a run it already has is answered `created: false` and nothing changes);
- `motions.jsonl`: every pen move made from this computer's own console (`/api/jobs/{id}/align-start` here), which never went
  through the backend.

Only REAL motion is sent (a SIM / MOCK run moved no arm). What was sent, or refused for good, is remembered in
`backfill_sent.json` next to the logs; a failure of the link is retried at the next sync. Nothing here moves the robot.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger("vhrs.agent.backfill")

MAX_AGE_S = 89 * 86400              # the backend takes up to 90 days
EVERY_S = 600.0                     # a full look at the logs at most this often (the link syncs every few seconds)
# answers a retry cannot change: remembered as given up, with the reason, and never sent again
GIVE_UP = ("JOB_NOT_FOUND", "JOB_ROBOT_CHANGED", "JOB_OF_ANOTHER_TECHNICIAN", "RESULT_INVALID", "BACKFILL_TIME_INVALID",
           "RUN_EXISTS", "RUN_REPORT_WRONG_ROBOT", "VALIDATION_ERROR")


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


class MotionLog:
    """`motions.jsonl`: pen moves made from this computer's console. Append-only, one line per move."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def write(self, **rec: Any) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def read_run(path: Path) -> dict[str, Any] | None:
    """What one run log says about the run, as the backend's backfill takes it; None when it is not a run that moved the arm
    (refused before it started, or not REAL)."""
    start = end = None
    last_ts = None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue                                    # a line cut by a crash
        last_ts = rec.get("ts", last_ts)
        if rec.get("kind") == "run_start" and start is None:
            start = rec
        elif rec.get("kind") == "run_end":
            end = rec
    if start is None or str(start.get("mode", "")).upper() != "REAL" or last_ts is None:
        return None
    run_id = path.stem.removeprefix("run-")
    dry = bool(start.get("dry_run"))
    total = int(start.get("total") or 0)
    if end is not None:
        result = str(end.get("state") or "UNKNOWN")
        completed = int(end.get("completed_strokes") or 0)
        total = int(end.get("total_strokes") or total)
        summary = {k: end.get(k) for k in ("reason", "fault", "duration_s", "interrupted_stroke", "writing_s", "pen_up_s", "wait_s")
                   if end.get(k) not in (None, "")}
        for k in ("first_write_at", "last_write_at"):               # epoch seconds in the log, ISO for the backend
            if isinstance(end.get(k), (int, float)):
                summary[k] = _iso(float(end[k]))
        if isinstance(end.get("force_summary"), dict):
            summary.update(end["force_summary"])
    else:                                               # the agent stopped in the middle: nobody knows how it ended
        result, completed, summary = "UNKNOWN", 0, {"reason": "run log ends without run_end (agent stopped)"}
    if result not in ("DONE", "STOPPED", "FAULT", "UNKNOWN", "DRY_RUN_DONE", "REFUSED"):
        result = "UNKNOWN"
    if dry and result == "DONE":
        result = "DRY_RUN_DONE"
    if result == "DONE" and completed != total:
        result = "STOPPED"
    return {"job_id": int(start["job_id"]), "kind": "run", "key": f"run:{run_id}",
            "body": {"run_id": run_id, "mode": "REAL", "dry_run": dry, "started_at": _iso(float(start["ts"])),
                     "ended_at": _iso(float(last_ts)), "result": result, "completed_strokes": completed,
                     "total_strokes": total, "plan_digest": start.get("digest"),
                     "summary": {**summary, "source": "workstation_log"}}}


class Backfill:
    def __init__(self, run_dir: Path, clock=time.time):
        self.run_dir = Path(run_dir)
        self.state_path = self.run_dir / "backfill_sent.json"
        self.motions = MotionLog(self.run_dir / "motions.jsonl")
        self.clock = clock
        self._lock = threading.Lock()
        self._last = 0.0

    # ---- what was sent
    def _sent(self) -> dict[str, Any]:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _mark(self, sent: dict[str, Any], key: str, outcome: str) -> None:
        sent[key] = {"outcome": outcome, "at": round(self.clock(), 1)}
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(sent, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.state_path)

    # ---- what the logs hold
    def waiting(self) -> list[dict[str, Any]]:
        sent = self._sent()
        now = self.clock()
        out = []
        for path in sorted(self.run_dir.glob("job*/run-*.jsonl")):
            if f"run:{path.stem.removeprefix('run-')}" in sent:
                continue
            try:
                if now - path.stat().st_mtime < 120:      # still being written, or just closed: the live report covers it
                    continue
            except OSError:
                continue
            item = read_run(path)
            if item is not None and now - datetime.fromisoformat(item["body"]["started_at"]).timestamp() < MAX_AGE_S:
                out.append(item)
        try:
            lines = (self.run_dir / "motions.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            key = f"move:{m.get('move_id')}"
            if (key in sent or str(m.get("mode", "")).upper() != "REAL" or not m.get("job_id")
                    or now - float(m.get("started", 0)) >= MAX_AGE_S):
                continue
            out.append({"job_id": int(m["job_id"]), "kind": "move", "key": key,
                        "body": {"move_id": m["move_id"], "mode": "REAL", "corner": m.get("corner"),
                                 "started_at": _iso(float(m["started"])), "ended_at": _iso(float(m["ended"])),
                                 "ok": bool(m.get("ok")), "error_code": m.get("error_code"),
                                 "error_message": m.get("error_message"), "distance_mm": m.get("distance_mm")}})
        return out

    # ---- sending
    def flush(self, bridge: Any, *, force: bool = False) -> dict[str, int]:
        """Send what is waiting. At most every EVERY_S unless `force`. Returns counts (sent, kept, given_up, failed)."""
        counts = {"sent": 0, "known": 0, "given_up": 0, "failed": 0}
        with self._lock:
            if not force and self.clock() - self._last < EVERY_S:
                return counts
            self._last = self.clock()
            sent = self._sent()
            for item in self.waiting():
                try:
                    if item["kind"] == "run":
                        res = bridge.backfill_run(item["job_id"], **item["body"])
                    else:
                        res = bridge.backfill_pen_move(item["job_id"], **item["body"])
                except Exception as exc:                # noqa: BLE001 - one bad record never stops the others
                    code = getattr(exc, "code", None)
                    if code in GIVE_UP:
                        self._mark(sent, item["key"], f"given_up:{code}")
                        counts["given_up"] += 1
                    else:
                        counts["failed"] += 1           # the link, or a backend that is not there yet: next time
                        log.info("backfill of %s waits: %s", item["key"], exc)
                    continue
                created = bool((res or {}).get("created"))
                self._mark(sent, item["key"], "sent" if created else "known")
                counts["sent" if created else "known"] += 1
        return counts
