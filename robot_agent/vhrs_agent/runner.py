"""Job runner: preflight, dry run, controlled writing, stop / pause, partial-job recovery.

Rules this module enforces (they come from the project brief, not from convenience):
  * one controller at a time: a lock file plus an in-process lock; a second run is refused, never queued;
  * REAL mode needs the operator's per-job authorization token and a finished pen-up dry run for the SAME plan;
  * a motion command is never re-sent after a stop, a fault or a lost link; the interrupted stroke is recorded and the
    operator decides explicitly where to resume (never silently from zero: that would write strokes on top of each other);
  * nothing from the AI reaches the robot: the plan is rebuilt here from the approved trajectory and validated again;
  * every command, state change and fault goes to the run log (jsonl) first, the backend second.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

from app.services.motion.frame import PaperFrame, build_frame, sheet_mismatch, sheet_mismatch_text
from app.services.motion.plan import OPTIONAL, MotionConfig, Move, PagePlan
from app.services.motion.validate import Workspace, validate
from app.services.stroke_ai.trajectory import Page

from vhrs_agent.force_watch import ForceRecorder, ForceStats, ForceWatch
from vhrs_agent.gripper import FLAG_INVALID, FLAG_OVERFORCE, FLAG_THRESHOLD, FLAG_TOUCH, STALE_AFTER_S, Fault, ForceLimits, GripperPort, SafetyMonitor, classify
from vhrs_agent import __version__, proc
from vhrs_agent.ops import OpsReporter
from vhrs_agent.port import CommunicationLost, Control, Mode, RobotError, RobotPort, StopRequested, not_ready

REST_FORCE_TOL_N = 0.05          # docs 5: zero drift beyond 0.05 N means "recalibrate"
REACH_SAMPLE_MM = 5.0            # SRS S8: inverse kinematics every 5 mm
CONTACT_GRACE_POINTS = 6         # no contact-loss judgement for the first ~1 mm of a stroke
_PROCESS_LOCK = threading.Lock()


@dataclass(frozen=True)
class Watchdogs:
    """Checks that look at what the robot REALLY does instead of trusting the commands we sent. Every number must be measured on
    the robot; None = UNCONFIGURED and REAL mode refuses to run (the software could not then tell you to press the E-Stop)."""
    stop_settle_s: float | None = None          # time the robot is allowed to need to stand still after a stop command
    stop_window_s: float | None = None          # how long we watch it afterwards
    stop_tolerance_mm: float | None = None      # movement in that window that still counts as standing still
    tracking_tolerance_mm: float | None = None  # largest allowed distance between the commanded and the real pen position
    tracking_grace_s: float | None = None       # how long it may exceed that before we stop

    # RB-03: software acceptance limits for the numbers above (not properties of the robot). A watchdog set to an absurd value is
    # a watchdog switched off: a tracking tolerance of 1e9 mm would pass "> 0" and never fire. A tolerance may not be larger than
    # two of the longest moves one command makes (5 mm), a time may not be longer than ten seconds.
    MAX_TOLERANCE_MM = 10.0
    MAX_SECONDS = 10.0

    def problems(self) -> list[str]:
        """Why these watchdogs cannot be trusted ([] = fine): a missing value, a value <= 0, or one beyond the acceptance limits."""
        out = []
        for name, limit in (("stop_settle_s", self.MAX_SECONDS), ("stop_window_s", self.MAX_SECONDS),
                            ("tracking_grace_s", self.MAX_SECONDS), ("stop_tolerance_mm", self.MAX_TOLERANCE_MM),
                            ("tracking_tolerance_mm", self.MAX_TOLERANCE_MM)):
            v = getattr(self, name)
            if v is None or not v > 0:
                out.append(f"{name}: chưa đặt")
            elif v > limit:
                out.append(f"{name} = {v:g} vượt mức chấp nhận {limit:g}")
        return out

    def configured(self) -> bool:
        return not self.problems()


@dataclass(frozen=True)
class StationLimits:
    """RB-02: hard limits of THIS workstation. They live in agent.json on the workstation and are never taken from the backend, the
    package or the calibration, so a mistyped probe height or a wrong spring figure cannot move them. None = UNCONFIGURED and
    REAL mode refuses to run."""
    z_floor_mm: float | None = None      # lowest height (robot base frame) the pen tip may ever be sent to: just under the paper surface
    max_press_mm: float | None = None    # the largest spring compression a plan may ask for

    def configured(self) -> bool:
        return self.z_floor_mm is not None and self.max_press_mm is not None and self.max_press_mm > 0


class RunRefused(Exception):
    def __init__(self, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details


# ---------------------------------------------------------------------------------------------- persistence
class RunLog:
    """Append-only jsonl: the local activity log of the robot (every command, state and fault)."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._seq, self._lock = 0, threading.Lock()

    def write(self, kind: str, **data: Any) -> None:
        with self._lock:
            self._seq += 1
            rec = {"seq": self._seq, "ts": time.time(), "kind": kind, **data}
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


class ProgressStore:
    """What is physically on the paper, written BEFORE the next stroke starts."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any] | None:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else None

    def mark_dry_run_ok(self, job_id: int, digest: str, mode: str = "SIM", execution_signature: str | None = None) -> None:
        """A rehearsal finished. It must never touch what is recorded about the paper: only note that THIS plan was rehearsed, and in which
        mode. `dry_run_ok` holds the mode ("REAL" wins): a rehearsal in the simulator does not qualify a REAL run."""
        cur = self.load()
        if not cur:
            self.save({"digest": digest, "job_id": job_id, "state": "IDLE", "completed": 0, "interrupted": None,
                       "dry_run_ok": mode, "execution_signature": execution_signature})
        elif cur.get("digest") == digest:
            signature = cur.get("execution_signature") if cur.get("dry_run_ok") == "REAL" and mode != "REAL" else execution_signature
            self.save({**cur, "dry_run_ok": "REAL" if "REAL" in (cur.get("dry_run_ok"), mode) else mode,
                       "execution_signature": signature})
        elif int(cur.get("completed") or 0) == 0 and cur.get("state") in (None, "IDLE"):
            # RB-06: the plan changed (new calibration, new package) and nothing of the old plan is on the paper. Without this
            # branch the new rehearsal was never recorded, REAL kept answering DRY_RUN_REQUIRED for ever, and the only ways out
            # were to waive the rehearsal or delete the file by hand. Ink already on the paper is never rewritten here.
            self.save({"digest": digest, "job_id": job_id, "state": "IDLE", "completed": 0, "interrupted": None,
                       "dry_run_ok": mode, "execution_signature": execution_signature})

    def save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)


class _NullStore:
    """A dry run writes nothing about the paper: the pen never touches it."""

    def save(self, data: dict[str, Any]) -> None:
        return None


class ControllerLock:
    """Only one source may command the robot. Exclusive file create.

    S4 (2026-12-03): the file names its process (id and creation moment, `proc.start_mark`). A file left by a process that is
    certainly gone (killed mid-run, power cut) is removed and the lock taken; `cleared` then says whose it was, for the run log.
    When the owner may still be alive, or the file cannot be read, a person must still remove it as before."""

    def __init__(self, path: Path):
        self.path, self.held = path, False
        self.cleared: dict[str, Any] | None = None

    def _create(self) -> None:
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, "pid={}\nstarted={}\n".format(os.getpid(), proc.start_mark(os.getpid()) or 0).encode())
        finally:
            os.close(fd)

    def _owner_gone(self) -> dict[str, Any] | None:
        try:
            fields = dict(line.split("=", 1) for line in self.path.read_text(encoding="ascii").split() if "=" in line)
            pid = int(fields["pid"])
            mark = int(fields["started"]) if fields.get("started", "0") not in ("", "0") else None
        except (OSError, ValueError, KeyError, UnicodeDecodeError):
            return None
        if pid == os.getpid():
            return None                                          # this process: a lock it still holds elsewhere
        return {"pid": pid, "started": mark} if proc.owner_state(pid, mark) == proc.GONE else None

    def __enter__(self) -> "ControllerLock":
        if not _PROCESS_LOCK.acquire(blocking=False):
            raise RunRefused("CONTROLLER_BUSY", "Agent này đang điều khiển robot cho một job khác.")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                self._create()
            except FileExistsError:
                gone = self._owner_gone()
                if gone is None:
                    raise
                self.path.unlink(missing_ok=True)
                self._create()
                self.cleared = gone
            self.held = True
        except FileExistsError:
            _PROCESS_LOCK.release()
            raise RunRefused("CONTROLLER_BUSY", f"Có tiến trình khác đang giữ quyền điều khiển ({self.path}). "
                             "Nếu chắc chắn không còn, người vận hành xoá file khoá.") from None
        except BaseException:
            _PROCESS_LOCK.release()
            raise
        return self

    def __exit__(self, *exc: Any) -> None:
        if self.held:
            self.path.unlink(missing_ok=True)
            _PROCESS_LOCK.release()
            self.held = False


# ---------------------------------------------------------------------------------------------- plan digest
def plan_digest(package_hash: str, probes: list[Any], cfg: MotionConfig, ws: Workspace) -> str:
    # an optional field left off (U7 jerk limit) is not part of the plan, so digests and AUTHORIZE codes stay as before
    params = {k: v for k, v in cfg.__dict__.items() if not (k in OPTIONAL and v is None)}
    blob = json.dumps({"hash": package_hash, "probes": probes, "cfg": params, "ws": ws.__dict__},
                      sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def authorization_token(job_id: int, digest: str) -> str:
    """What the operator must type for a REAL run. It binds the approval to this job and this exact plan."""
    return f"AUTHORIZE-{job_id}-{digest[:8]}"


# ---------------------------------------------------------------------------------------------- the runner
@dataclass
class RunResult:
    state: str                       # DONE | STOPPED | FAULT | UNKNOWN | DRY_RUN_DONE
    reason: str = ""
    completed_strokes: int = 0
    total_strokes: int = 0
    interrupted_stroke: int | None = None
    fault: str | None = None
    force_summary: dict[str, float] | None = None
    duration_s: float = 0.0
    # Writing time (owner 2026-11-30: "thời gian robot viết từng job ... ghi thời gian viết thôi"): measured around every move of
    # the arm. writing_s = pen on the paper (write moves); pen_up_s = lifting, travelling, lowering between strokes (and the
    # approach); wait_s = the rest of the run (checks, a pause, a paper change). Clock times of the first and last pen-down.
    writing_s: float = 0.0
    pen_up_s: float = 0.0
    wait_s: float = 0.0
    first_write_at: float | None = None
    last_write_at: float | None = None


@dataclass
class Snapshot:
    """What the viewer shows right now."""
    state: str = "IDLE"
    mode: str = ""
    job_id: int | None = None
    tcp: list[float] | None = None
    move_kind: str = ""
    stroke: int = 0
    total_strokes: int = 0
    progress_pct: float = 0.0
    force_n: float | None = None                    # None = no trustworthy force right now (see force_state), never "0 N"
    force_state: str | None = None                  # NORMAL | LOW_FORCE | HIGH_FORCE | CRITICAL_FORCE | SENSOR_* | CALIBRATION_* | UNKNOWN
    touching: bool = False
    fault: str | None = None
    message: str = ""
    joints_deg: list | None = None                  # joint angles for the 3D viewer (None when the robot has no joint model)
    level: int = 1                                  # highest open alert level (4 = press the E-Stop now)
    alerts: list = field(default_factory=list)      # [{code, level, title_vi, action_vi, estop_advised}]
    # The run so far, for the desktop app's writing-time card (owner 2026-12-22): the same three times the run is closed with.
    run_id: str = ""
    writing_s: float | None = None
    pen_up_s: float | None = None
    wait_s: float | None = None


class JobRunner:
    def __init__(self, robot: RobotPort, gripper: GripperPort | None, *, run_dir: Path, limits: ForceLimits,
                 bridge: Any = None, wait_for_paper: Callable[[int], bool] | None = None,
                 on_snapshot: Callable[[Snapshot], None] | None = None, clock: Callable[[], float] = time.monotonic,
                 ops: OpsReporter | None = None, watchdogs: Watchdogs | None = None, unsensed: bool = False,
                 waive_dry_run: bool = False, station: StationLimits | None = None, hall: Any = None,
                 record_force: bool = False):
        """`unsensed`: the owner chose to write with a plain spring gripper that has no force sensor. Without it a write needs gripper data."""
        self.clock = clock
        self.unsensed = unsensed
        self.waive_dry_run = waive_dry_run          # the person at the workstation waived the REAL pen-up rehearsal for this job (real-enable --waive-dry-run)
        self.ops = ops or OpsReporter(None, robot_id=None)
        self.watchdogs = watchdogs
        self.station = station
        self.hall = hall                            # HallStation when the gripper is the real ESP32 sensor: phase context + recording
        self.record_force = record_force
        self._stats = ForceStats()
        self._monitor: SafetyMonitor | None = None
        self._stop_request_s: float | None = None
        self._verify_thread: threading.Thread | None = None
        self.robot, self.gripper, self.run_dir, self.limits = robot, gripper, Path(run_dir), limits
        self.bridge, self.wait_for_paper, self.on_snapshot = bridge, wait_for_paper, on_snapshot
        self.ctl = Control()
        self.snap = Snapshot(mode=robot.mode.value)
        self.log: RunLog | None = None
        self._forces: list[float] = []
        self.info = None
        self.run_id = ""
        self._run_t0: float | None = None            # the run's start (monotonic) while it executes, else None
        self._moving: tuple[str, float] | None = None  # (kind, start) of the move going on
        self._stop_lock = threading.Lock()
        self._bg: queue.Queue = queue.Queue()        # PROGRESS events waiting to be sent to the backend, in order
        self._bg_thread: threading.Thread | None = None

    # ---- helpers
    def _emit(self, **kw: Any) -> None:
        for k, v in kw.items():
            setattr(self.snap, k, v)
        self._emit_times()
        if self.on_snapshot:
            self.on_snapshot(self.snap)

    def _emit_times(self) -> None:
        """The run's times so far, the move going on included. Left as they are when no run executes."""
        t0, moving, now = self._run_t0, self._moving, time.monotonic()
        if t0 is None:
            return
        write, up = self._times["writing_s"], self._times["pen_up_s"]
        if moving is not None:
            if moving[0] == "write":
                write += now - moving[1]
            else:
                up += now - moving[1]
        self.snap.writing_s, self.snap.pen_up_s = round(write, 2), round(up, 2)
        self.snap.wait_s = round(max(0.0, now - t0 - write - up), 2)

    def _event(self, kind: str, **payload: Any) -> None:
        if self.log:
            self.log.write("event", type=kind, **payload)
        if self.bridge is None:
            return
        job_id = self.snap.job_id
        if kind == "PROGRESS":
            # owner 2026-12-08, less time between strokes: the arm used to stand still above the paper for the whole round trip
            # to the backend after EVERY stroke (median 0.14 s, 26 s of a 152-stroke job). What is on the paper is already in
            # progress.json before the next stroke; the backend only shows it, so it is sent from a thread, in the same order.
            self._bg.put((job_id, kind, payload))
            if self._bg_thread is None or not self._bg_thread.is_alive():
                self._bg_thread = threading.Thread(target=self._send_queued, daemon=True)
                self._bg_thread.start()
            return
        self._drain_events()                               # a pause, a stop or a fault never overtakes the progress before it
        self._send_event(job_id, kind, payload)

    def _send_event(self, job_id: Any, kind: str, payload: dict[str, Any]) -> None:
        try:
            self.bridge.event(job_id, kind, **payload)
        except Exception as exc:                           # the run must not depend on the network
            if self.log:
                self.log.write("bridge_error", type=kind, error=str(exc))

    def _send_queued(self) -> None:
        while True:
            job_id, kind, payload = self._bg.get()
            try:
                self._send_event(job_id, kind, payload)
            finally:
                self._bg.task_done()

    def _drain_events(self, timeout_s: float = 5.0) -> None:
        """Wait (bounded) until every queued PROGRESS event has been sent. Only called with the arm already stopped or paused,
        or after the run's last move."""
        end = time.monotonic() + timeout_s
        with self._bg.all_tasks_done:
            while self._bg.unfinished_tasks:
                left = end - time.monotonic()
                if left <= 0:
                    break
                self._bg.all_tasks_done.wait(left)

    # ---- stop / pause controls (called from the viewer or CLI threads)
    def pause(self) -> None:
        self.ctl.paused.set()
        self._emit(state="PAUSED")
        self._event("PAUSE", by="operator")

    def pause_after_stroke(self, reason: str = "") -> None:
        """Finish the stroke being written, then hold with the pen lifted (used when the link to the backend is lost)."""
        self.ctl.pause_after_stroke.set()
        if self.log:
            self.log.write("pause_after_stroke", reason=reason)

    def resume(self) -> None:
        self.ctl.pause_after_stroke.clear()
        self.ctl.paused.clear()
        self._emit(state="WRITING")
        self._event("RESUME", by="operator")

    def _raise(self, code: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        """Name an alert: the backend's catalogue gives level and wording, a built-in copy covers a dead network."""
        self.ops.log = self.log
        alert = self.ops.alert(code, job_id=self.snap.job_id, run_id=self.run_id or None, details=details)
        alerts = [a for a in self.snap.alerts if a["code"] != code] + [alert]
        alerts.sort(key=lambda a: -a["level"])
        self._emit(alerts=alerts, level=max(a["level"] for a in alerts))
        if alert["level"] >= 4:
            self._emit(state="DANGER", message=alert["title_vi"])
        return alert

    def _software_stop(self, reason: str) -> None:
        """Stop command + a check that the robot really stands still. This is NOT the hardware E-Stop."""
        with self._stop_lock:
            self.ctl.request_stop(reason)
            self.robot.stop()
            if self.log:
                self.log.write("software_stop", reason=reason)
        w = self.watchdogs
        if w is not None and w.configured():
            self._verify_thread = threading.Thread(target=self._verify_stopped, args=(reason,), daemon=True)
            self._verify_thread.start()

    def wait_stop_verified(self) -> None:
        """RB-05: block until the check "did the robot really stop?" has finished. Whoever owns the robot connection calls this
        before disconnecting: the check reads the TCP twice, and a connection closed under it made it report a red
        LINK_LOST_MOVING for a robot that had simply stopped (or never told anybody about one that had not)."""
        t, w = self._verify_thread, self.watchdogs
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=(w.stop_settle_s + w.stop_window_s if w and w.configured() else 0.0) + 5.0)

    def _verify_stopped(self, reason: str) -> None:
        w = self.watchdogs
        try:
            time.sleep(w.stop_settle_s)
            p0 = np.asarray(self.robot.read_tcp(), dtype=np.float64)
            time.sleep(w.stop_window_s)
            p1 = np.asarray(self.robot.read_tcp(), dtype=np.float64)
        except Exception as exc:                                   # noqa: BLE001 - not being able to look is itself a warning
            if self.log:
                self.log.write("stop_verify_error", error=str(exc))
            self._raise("LINK_LOST_MOVING", {"after_stop": reason, "error": str(exc)})
            return
        moved = float(np.linalg.norm(p1 - p0))
        if self.log:
            self.log.write("stop_verified", moved_mm=round(moved, 3), tolerance_mm=w.stop_tolerance_mm, reason=reason)
        if moved > w.stop_tolerance_mm:
            self._raise("STOP_NOT_EFFECTIVE", {"moved_mm": round(moved, 2), "after_stop": reason})
        elif self.gripper is not None:
            s = self.gripper.latest()
            if s is not None and s.flags & FLAG_THRESHOLD:
                if s.flags & FLAG_OVERFORCE:                       # threshold-only mode: still pushed in past the stop level
                    self._raise("OVER_FORCE_STILL", {"signal": s.signal, "mode": "THRESHOLD"})
            elif s is not None and s.force_n > self.limits.f_hard:
                self._raise("OVER_FORCE_STILL", {"force_n": round(s.force_n, 3)})

    def stop(self, reason: str = "operator stop") -> None:
        self._software_stop(reason)

    # ---- preflight
    def preflight(self, *, job_id: int, pages: list[Page], package_hash: str, probes: list[Any], cfg: MotionConfig,
                  ws: Workspace, dry_run: bool, authorization: str | None) -> tuple[list[PagePlan], PaperFrame, str]:

        def fail(code: str, msg: str, details: Any = None) -> None:
            if self.log:
                self.log.write("preflight_fail", code=code, message=msg)
            raise RunRefused(code, msg, details)

        info = self.robot.connect()
        self.info = info
        if self.log:
            self.log.write("robot_info", **info.as_dict())
        if info.mode != self.robot.mode:
            fail("MODE_MISMATCH", "Chế độ robot báo về khác chế độ yêu cầu.")
        if not self.robot.heartbeat():
            fail("ROBOT_NOT_READY", *not_ready(self.robot))
        if self.robot.mode == Mode.REAL and not (self.watchdogs and self.watchdogs.configured()):
            fail("WATCHDOG_UNCONFIGURED", "Chưa cấu hình ngưỡng kiểm tra dừng thật và lệch đường (stop/tracking); "
                 "không chạy robot thật khi phần mềm chưa thể tự phát hiện robot không dừng.",
                 self.watchdogs.problems() if self.watchdogs else None)
        if self.robot.mode == Mode.REAL:
            if not (self.station and self.station.configured()):
                fail("STATION_LIMITS_UNCONFIGURED", "Chưa đặt giới hạn cứng của máy trạm trong agent.json (station_limits: z_floor_mm, "
                     "max_press_mm). Không chạy robot thật khi độ cao thấp nhất của đầu bút chỉ dựa vào điểm dò nhập tay.")
            if len(probes) < 4:
                fail("PROBE_CHECK_POINT_REQUIRED", "Chạy robot thật cần ít nhất 4 điểm dò: ba điểm luôn nằm trên một mặt phẳng nên "
                     "không phát hiện được điểm nào đo hoặc nhập sai. Dò thêm một điểm trên tờ giấy (ví dụ góc dưới-phải).",
                     {"probes": len(probes)})
        if len(pages) > 1 and not dry_run and self.wait_for_paper is None:
            fail("PAPER_CHANGE_UNSUPPORTED", "Job nhiều trang cần người vận hành xác nhận thay giấy giữa các trang.")
        report, plans = validate(pages, probes, cfg, ws, require_box=self.robot.mode == Mode.REAL)
        if not report.passed:
            fail("VALIDATION_FAILED", "Kiểm chứng quỹ đạo không đạt; không chạy.", report.error_texts())
        frame = build_frame(probes)
        digest = plan_digest(package_hash, probes, cfg, ws)

        if self.robot.mode == Mode.REAL:
            if frame.mirrored:                                   # TP-09
                fail("PROBE_ORDER_MIRRORED", "P0, P1, P2 quay ngược chiều: chữ viết ra sẽ bị soi gương. Kiểm tra lại P1 (góc trên-phải) "
                     "và P2 (góc dưới-trái) rồi hiệu chuẩn lại.")
            for page in pages:
                # The frame never scales: corners measured on another sheet size pass every other check, and the writing lands
                # where that other sheet was (on the table when the smaller sheet is clamped elsewhere).
                wrong = sheet_mismatch(probes, page.width_mm, page.height_mm)
                if wrong is not None:
                    fail("SHEET_SIZE_MISMATCH", sheet_mismatch_text(wrong, page.paper_size) + " Đo lại các góc của đúng tờ giấy "
                         "này, hoặc dùng toạ độ đã lưu của loại giấy trong đơn.", wrong)
            if cfg.press_mm > self.station.max_press_mm:
                fail("PRESS_ABOVE_STATION_LIMIT", f"Kế hoạch nén lò xo {cfg.press_mm:.2f} mm, vượt giới hạn máy trạm "
                     f"{self.station.max_press_mm:g} mm (station_limits.max_press_mm).",
                     {"press_mm": round(float(cfg.press_mm), 3), "max_press_mm": self.station.max_press_mm})
            lowest = float(min(float(np.min(p.all_points()[:, 2])) for p in plans))
            if lowest < self.station.z_floor_mm:
                fail("BELOW_Z_FLOOR", f"Kế hoạch đưa đầu bút xuống z = {lowest:.2f} mm, thấp hơn sàn của máy trạm "
                     f"{self.station.z_floor_mm:g} mm (station_limits.z_floor_mm). Kiểm tra lại các điểm dò.",
                     {"lowest_z_mm": round(lowest, 3), "z_floor_mm": self.station.z_floor_mm})
            cur = np.asarray(self.robot.read_tcp(), dtype=float)
            if cur.shape != (3,) or not np.all(np.isfinite(cur)):
                fail("INVALID_START_POSE", "Không đọc được vị trí TCP hợp lệ.")
            if np.any(cur < np.asarray(ws.box_min_mm)) or np.any(cur > np.asarray(ws.box_max_mm)):
                fail("START_OUTSIDE_WORKSPACE", "TCP hiện tại nằm ngoài vùng chạy đã cấu hình. Đưa robot về tư thế khởi đầu bằng jog tại máy.",
                     {"actual_mm": cur.tolist(), "box_min_mm": list(ws.box_min_mm), "box_max_mm": list(ws.box_max_mm)})
            rel = cur - frame.origin
            clearance = float(rel @ frame.normal) - float(frame.height(rel @ frame.x_axis, rel @ frame.y_axis))
            if clearance < cfg.pen_up_clearance_mm - 0.5:
                fail("START_POSE_UNSAFE", f"Đầu bút cao {clearance:.1f} mm so với giấy; cần nâng ít nhất {cfg.pen_up_clearance_mm:g} mm.")
            try:
                self.robot.check_start_ready()
            except RobotError as exc:
                fail(exc.code, exc.message, exc.details)

        pts = np.concatenate([p.all_points() for p in plans])
        keep, last = [0], pts[0]
        for i in range(1, len(pts)):
            if np.linalg.norm(pts[i] - last) >= REACH_SAMPLE_MM:
                keep.append(i)
                last = pts[i]
        problems = self.robot.check_reachable(pts[keep])
        if problems:
            fail("NOT_REACHABLE", "Bộ điều khiển báo có điểm ngoài tầm với hoặc không có nghiệm IK.", problems[:20])

        if self.gripper is not None:
            if hasattr(self.gripper, "observe"):          # the model needs the current pose; real hardware streams by itself
                self.gripper.observe(self.robot.read_tcp())
            s = self.gripper.latest()
            st = self.gripper.status() if hasattr(self.gripper, "status") else {}
            if st.get("simulated") and self.robot.mode == Mode.REAL:
                fail("GRIPPER_SIMULATED", "Cảm biến lực đang là bản mô phỏng (gripper_port sim:...): không dùng cho robot thật.")
            if s is None or self.clock() - s.rx_time > STALE_AFTER_S and not hasattr(self.gripper, "observe"):
                fail("GRIPPER_NO_DATA", "Chưa nhận dữ liệu từ gripper." + (f" {st['error']}" if st.get("error") else ""),
                     {k: st.get(k) for k in ("connection", "device_id", "expected_device", "port")} if st else None)
            elif s.flags & 8:
                fail("GRIPPER_UNCALIBRATED", "Gripper chưa hiệu chuẩn lực (bảng Hall -> N) và chưa có file ngưỡng dừng."
                     + (" Hồ sơ hiệu chuẩn thuộc thiết bị khác." if st.get("calibration") == "CALIBRATION_INVALID" else ""))
            elif s.flags & FLAG_THRESHOLD:
                # Threshold-only mode: no newtons. With the pen lifted the signal must sit in the measured rest band.
                thr = getattr(self.gripper, "threshold", None)
                if s.flags & FLAG_INVALID or s.signal is None or thr is None:
                    fail("GRIPPER_INVALID_READING", "Số đo cảm biến Hall lúc nhấc bút không hợp lệ (lỗi đọc, nguồn, hoặc tín hiệu "
                         "lệch ra ngoài điểm nghỉ): kiểm tra dây, nam châm, rồi đo lại ngưỡng.", {"flags": s.flags, "signal": s.signal})
                elif not thr.at_rest(s.signal):
                    fail("GRIPPER_ZERO_DRIFT", f"Tín hiệu Hall lúc nhấc bút {s.signal:.5f} lệch khỏi điểm nghỉ {thr.rest:.5f} quá "
                         f"{thr.rest_tol:.5f}: con trượt chưa về hết, hoặc nam châm / cảm biến đã xê dịch. Kiểm tra rồi đo lại ngưỡng.",
                         {"signal": s.signal, "rest": thr.rest, "rest_tol": thr.rest_tol})
                elif self.log:
                    self.log.write("threshold_only", version=thr.version, rest=thr.rest, warn=thr.warn, stop=thr.stop,
                                   note="force is NOT measured in this run: only the warning and stop levels of the Hall signal are watched")
            elif not s.force_known:
                fail("GRIPPER_INVALID_READING", "Số đo cảm biến Hall lúc nhấc bút không hợp lệ hoặc ngoài dải đã hiệu chuẩn: "
                     "kiểm tra dây, nam châm, rồi hiệu chuẩn lại.", {"flags": s.flags, "signal": s.signal})
            elif abs(s.force_n) > REST_FORCE_TOL_N:
                fail("GRIPPER_ZERO_DRIFT", f"Lực lúc nhấc bút {s.force_n:.3f} N lệch quá {REST_FORCE_TOL_N} N: cần TARE/hiệu chuẩn lại.")
        elif not dry_run and not self.unsensed:
            fail("GRIPPER_REQUIRED", "Viết cần dữ liệu lực từ gripper.")
        if self.gripper is None and self.unsensed and not dry_run:
            if self.log:
                self.log.write("no_force_sensing", note="writing without a force sensor: pen pressure follows the spring model only; "
                               "no over-force or lost-contact detection. The operator watches and holds the E-Stop.")
            self._emit(message="KHÔNG có cảm biến lực: áp lực bút chỉ theo mô hình lò xo. Người vận hành giữ E-Stop.")

        stored = ProgressStore(self.run_dir / f"job{job_id}" / "progress.json").load()
        if self.robot.mode == Mode.REAL:
            if authorization != authorization_token(job_id, digest):
                fail("AUTHORIZATION_REQUIRED", "Chưa có xác nhận của người vận hành cho job và kế hoạch này.",
                     {"expected_format": "AUTHORIZE-<job>-<8 ký tự đầu của digest>"})
            if not dry_run and not self.waive_dry_run and not (stored and stored.get("dry_run_ok") == "REAL" and stored.get("digest") == digest
                                                              and stored.get("execution_signature") == self.robot.execution_signature()):
                fail("DRY_RUN_REQUIRED", "Chưa chạy thử pen-up thành công bằng robot THẬT cho đúng kế hoạch này "
                     "(chạy thử trong mô phỏng không thay được).")
        if not dry_run and self.robot.mode == Mode.REAL and self.waive_dry_run and self.log:
            self.log.write("dry_run_waived", note="the operator at the workstation waived the REAL pen-up rehearsal for this job")
        return plans, frame, digest

    # ---- the run
    def run(self, *, job_id: int, pages: list[Page], package_hash: str, probes: list[Any], cfg: MotionConfig,
            ws: Workspace, dry_run: bool = False, authorization: str | None = None, resume_from: int | None = None,
            confirm_unknown: bool = False, restart: bool = False) -> RunResult:
        job_dir = self.run_dir / f"job{job_id}"
        run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-j{job_id}-{uuid.uuid4().hex[:6]}"
        self.run_id = run_id
        self.log = RunLog(job_dir / f"run-{run_id}.jsonl")
        self.ctl = Control()
        self._forces = []
        self._stats, self._monitor, self._stop_request_s = ForceStats(), None, None
        self._times = {"writing_s": 0.0, "pen_up_s": 0.0, "first_write_at": None, "last_write_at": None}
        self._run_t0 = self._moving = None
        self.snap = Snapshot(mode=self.robot.mode.value, job_id=job_id, state="PREFLIGHT", run_id=run_id)
        store = ProgressStore(job_dir / "progress.json")
        with ControllerLock(self.run_dir / "agent.lock") as lock:
            if lock.cleared is not None:
                self.log.write("stale_lock_cleared", **lock.cleared)
            try:
                plans, frame, digest = self.preflight(job_id=job_id, pages=pages, package_hash=package_hash,
                                                      probes=probes, cfg=cfg, ws=ws, dry_run=dry_run,
                                                      authorization=authorization)
            except RunRefused as exc:
                self._emit(state="REFUSED", message=exc.message)
                self.ops.log = self.log
                self.ops.open_run(job_id, run_id=run_id, mode=self.robot.mode.value, dry_run=dry_run, authorized=False,
                                  digest=None, total=0, robot_info=self.info.as_dict() if self.info else None,
                                  agent_version=__version__, refused_reason=f"{exc.code}: {exc.message}"[:500])
                self._raise("PREFLIGHT_REFUSED", {"code": exc.code, "reason": exc.message})
                raise
            prog = store.load() or {}
            if prog.get("digest") not in (None, digest):
                # the approved package or the calibration changed: whatever is on the paper belongs to another plan
                if prog.get("completed", 0) > 0 and not dry_run and not restart:
                    raise RunRefused("PLAN_CHANGED", "Kế hoạch khác với lần chạy dở trước đó; cần giấy mới và xác nhận.",
                                     {"completed": int(prog.get("completed", 0))})
                prog = {}
            if not dry_run:
                prog = self._check_resume(prog, resume_from, confirm_unknown, restart)
            moves_by_stroke = self._group(plans)
            total = len(moves_by_stroke)
            start = prog.get("resume_at", 0) if not dry_run else 0
            self.ops.log = self.log
            if not self.ops.open_run(job_id, run_id=run_id, mode=self.robot.mode.value, dry_run=dry_run,
                                     authorized=self.robot.mode == Mode.REAL, digest=digest, total=total,
                                     robot_info=self.info.as_dict() if self.info else None, agent_version=__version__):
                if self.robot.mode == Mode.REAL:
                    raise RunRefused("BACKEND_UNREACHABLE", "Không ghi được lần chạy lên máy chủ (cần cho chạy robot thật): "
                                     + (self.ops.last_error or ""))
            self.ops.start_heartbeat(self.robot, self.robot.mode.value,
                                     {"controller_version": getattr(self.info, "controller_version", None),
                                      "firmware_version": getattr(self.info, "firmware_version", None),
                                      "sdk_version": getattr(self.info, "sdk_version", None), "agent_version": __version__})
            self._emit(total_strokes=total, state="DRY_RUN" if dry_run else "WRITING")
            self.log.write("run_start", job_id=job_id, mode=self.robot.mode.value, dry_run=dry_run, digest=digest,
                           start_stroke=start, total=total, restart=bool(restart and not dry_run))
            if not dry_run:
                self._event("PROGRESS", stroke_index=start, progress_pct=100.0 * start / max(total, 1),
                            agent_run={"run_id": run_id, "digest": digest, "total_strokes": total, "start_stroke": start,
                                       "robot": self.info.as_dict() if self.info else None,
                                       "estimated_seconds": round(sum(p.duration_s for p in plans), 1)})
            monitor = self._monitor = SafetyMonitor(self.limits, self.clock)
            recorder = None
            if self.hall is not None:
                self.hall.gripper.touch_mn = 300.0 * self.limits.f_min        # "touching" = the same 0.3 * F_min as the contact rule
                self.hall.context.update(phase="idle", stroke=None, job_id=job_id, run_id=run_id, mode=self.robot.mode.value,
                                         limits=self.limits)
                if self.record_force and not dry_run:
                    recorder = self.hall.recorder = ForceRecorder(job_dir / f"force-{run_id}.csv")
            t0 = self._run_t0 = time.monotonic()
            try:
                result = self._execute(job_id, moves_by_stroke, frame, cfg, monitor, dry_run, start, total, digest, store, prog)
            except RunRefused as exc:                             # e.g. the pen starts too low: refused, nothing moved
                self.ops.close_run(run_id, result="REFUSED", completed=0, total=total,
                                   summary={"reason": f"{exc.code}: {exc.message}"[:500]})
                self._raise("PREFLIGHT_REFUSED", {"code": exc.code, "reason": exc.message})
                self._emit(state="REFUSED", message=exc.message)
                raise
            except BaseException:                                 # an unexpected crash is still a run that must be closed
                self.ops.close_run(run_id, result="UNKNOWN", completed=0, total=total, summary={"reason": "agent crashed"})
                raise
            finally:
                self._run_t0 = None
                self.ops.stop_heartbeat()
                self._drain_events()                              # the last strokes' progress reaches the backend before the run is closed
                if self.hall is not None:
                    self.hall.context.update(phase="idle", stroke=None, job_id=None, run_id=None, mode=None, limits=None)
                    self.hall.recorder = None
                record = recorder.close() if recorder is not None else None
            if result.force_summary is None and not dry_run:
                result.force_summary = self._force_summary()      # a stopped run still says what the force was while it wrote
            result.duration_s = round(time.monotonic() - t0, 2)
            tm = self._times
            result.writing_s, result.pen_up_s = round(tm["writing_s"], 2), round(tm["pen_up_s"], 2)
            result.wait_s = round(max(0.0, result.duration_s - result.writing_s - result.pen_up_s), 2)
            result.first_write_at, result.last_write_at = tm["first_write_at"], tm["last_write_at"]
            self.log.write("run_end", **{k: v for k, v in result.__dict__.items()})
            self.ops.close_run(run_id, result=result.state, completed=result.completed_strokes, total=result.total_strokes,
                               summary={**(result.force_summary or {}), "duration_s": result.duration_s,
                                        "writing_s": result.writing_s, "pen_up_s": result.pen_up_s, "wait_s": result.wait_s,
                                        "first_write_at": _iso(result.first_write_at), "last_write_at": _iso(result.last_write_at),
                                        "reason": result.reason, "fault": result.fault, "force_sensing": self.gripper is not None,
                                        **self._force_provenance(dry_run, result, record),
                                        "dry_run_waived": bool(self.waive_dry_run and not dry_run and self.robot.mode == Mode.REAL)})
            return result

    def _check_resume(self, prog: dict[str, Any], resume_from: int | None, confirm_unknown: bool,
                      restart: bool = False) -> dict[str, Any]:
        done = int(prog.get("completed", 0))
        state = prog.get("state")
        if done == 0 and state not in ("STOPPED", "UNKNOWN", "RUNNING", "FAULT"):
            return {**prog, "resume_at": 0}
        if restart:
            # owner 2026-12-03: "viết lại từ đầu" = the operator put a NEW sheet in and asked for it by name (`restart`), never a
            # side effect of resume_from; the half-written sheet is not written on again. Owner 2026-12-08: also after a run that
            # wrote every stroke (a bad copy, or the next copy of the order), on a new sheet, asked for the same way.
            if resume_from not in (None, 0):
                raise RunRefused("RESTART_WITH_RESUME", "Viết lại từ đầu không đi cùng resume_from khác 0.")
            return {**prog, "resume_at": 0, "completed": 0, "restarted_from": done, "restarted_after_done": state == "DONE"}
        if state == "DONE":
            raise RunRefused("JOB_ALREADY_WRITTEN", "Job này đã viết xong; chạy lại sẽ viết chồng nét. Muốn viết lại thì đặt tờ giấy "
                             "MỚI rồi chọn Viết lại từ đầu (restart=true).", {"completed": done})
        if state in ("RUNNING", "UNKNOWN") and not confirm_unknown:
            raise RunRefused("OUTCOME_UNKNOWN", "Lần chạy trước kết thúc không rõ (mất kết nối hoặc agent tắt đột ngột). "
                             "Kiểm tra bản viết trên giấy rồi xác nhận bằng confirm_unknown.", {"completed": done})
        allowed = {done, done + 1}
        if resume_from is None or resume_from not in allowed:
            raise RunRefused("PARTIAL_JOB_EXISTS", f"Đã viết {done} nét. Chọn resume_from={done} (viết lại nét dở) hoặc "
                             f"{done + 1} (bỏ qua nét dở) sau khi xem tờ giấy, hoặc restart=true để viết lại từ đầu trên tờ giấy mới.",
                             {"completed": done, "allowed": sorted(allowed)})
        return {**prog, "resume_at": int(resume_from)}

    @staticmethod
    def _group(plans: list[PagePlan]) -> list[list[tuple[int, Any]]]:
        """One entry per stroke: its moves, with the page index (strokes keep their global order)."""
        out: list[list[tuple[int, Any]]] = []
        for pi, plan in enumerate(plans):
            cur: list[tuple[int, Any]] = []
            for mv in plan.moves:
                if mv.kind == "travel":
                    cur.append((pi, mv))
                    continue
                cur.append((pi, mv))
                if mv.kind == "retract":
                    out.append(cur)
                    cur = []
        return out

    def _timed(self, kind: str, fn, *args):
        """One move of the arm, its time added to the run's writing time (pen down) or pen-up time, even when it is stopped."""
        start, wall = time.monotonic(), time.time()
        self._moving = (kind, start)
        try:
            return fn(*args)
        finally:
            self._moving = None
            spent = time.monotonic() - start
            if kind == "write":
                self._times["writing_s"] += spent
                self._times["first_write_at"] = self._times["first_write_at"] or wall
                self._times["last_write_at"] = wall + spent
            else:
                self._times["pen_up_s"] += spent

    def _execute(self, job_id: int, strokes: list[list[tuple[int, Any]]], frame: PaperFrame, cfg: MotionConfig,
                 monitor: SafetyMonitor, dry_run: bool, start: int, total: int, digest: str, store: ProgressStore,
                 prog: dict[str, Any]) -> RunResult:
        real_store = store
        if dry_run:
            store = _NullStore()                                # type: ignore[assignment]
        lift_dry = frame.normal * (cfg.press_mm + cfg.pen_up_clearance_mm)
        state: dict[str, Any] = {"kind": "", "idx": 0, "n": 0, "last_emit": 0.0, "fault": None, "last_poll": 0.0,
                                "last_health": 0.0, "track_since": None}
        # A real sensor streams by itself and is watched on its own thread (ForceWatch); the spring MODEL only has a value when the
        # motion loop feeds it a position, so it keeps being judged here, in step with the motion.
        streaming = self.gripper is not None and not hasattr(self.gripper, "observe")
        fault_lock = threading.Lock()

        def handle_fault(fault: Fault, sample: Any = None, at: float | None = None, threaded: bool = False) -> None:
            """The one place a fault becomes an action. ORDER MATTERS: the stop / pause goes out first; telling the backend (a
            network round trip) comes after, and never on the watching thread while the arm may still be writing."""

            def report(fn: Callable[[], None]) -> None:
                if threaded:
                    threading.Thread(target=fn, daemon=True, name="fault-report").start()
                else:
                    fn()

            details = {"reason": fault.reason, "stroke": state["idx"]}
            with fault_lock:
                if state["fault"] is not None:
                    return
                if fault.warn:
                    self.log.write("force_warning", code=fault.code, reason=fault.reason, stroke=state["idx"])
                    report(lambda: self._raise(fault.code, details))
                    return
                age = None if sample is None or at is None else round(at - sample.rx_time, 4)
                if fault.stop:
                    state["fault"] = fault
                    t_req = time.monotonic()
                    self._software_stop(f"{fault.code}: {fault.reason}")
                    self._stop_request_s = round(time.monotonic() - t_req, 4)
                    self.log.write("fault", code=fault.code, reason=fault.reason, stop=True, stroke=state["idx"],
                                   sample_age_s=age, stop_request_s=self._stop_request_s, watcher=threaded)
                    self._raise(fault.code, details)
                    return
                self.ctl.paused.set()                               # the motion loop blocks in checkpoint() until resumed
                self.log.write("fault", code=fault.code, reason=fault.reason, stop=False, stroke=state["idx"], sample_age_s=age,
                               watcher=threaded)
                monitor.reset_contact()                             # a fresh window after the operator resumes

                def tell() -> None:
                    self._raise(fault.code, details)
                    self._emit(state="PAUSED", fault=fault.code, message=fault.reason)
                    self._event(fault.code, stroke_index=state["idx"], reason=fault.reason)

                report(tell)

        watch: ForceWatch | None = None
        if streaming:
            watch = ForceWatch(self.gripper, monitor, lambda f, s, at: handle_fault(f, s, at, threaded=True),
                               stats=self._stats, clock=self.clock)

        def on_tcp(p: np.ndarray, _t: float) -> None:
            if self.gripper is not None and hasattr(self.gripper, "observe"):
                self.gripper.observe(p)
            state["n"] += 1
            sample = self.gripper.latest() if self.gripper is not None else None
            writing = state["kind"] == "write" and not dry_run and state["n"] > CONTACT_GRACE_POINTS
            fault = None
            now = time.monotonic()
            if self.gripper is not None:
                if dry_run and sample is not None and sample.flags & FLAG_TOUCH:
                    fault = Fault("OVER_FORCE", "Bút chạm giấy trong lúc chạy thử pen-up", True)
                elif watch is not None:
                    watch.judge_contact = writing                   # past the first millimetre of the stroke
                    if state["kind"] == "write" and not dry_run:
                        self._stats.add(sample, now)                # also here: a short stroke may end between two looks of the watcher
                else:
                    fault = monitor.evaluate(sample, writing=writing)
                    if state["kind"] == "write" and not dry_run:
                        self._stats.add(sample, now)
            if now - state["last_emit"] > 0.1:
                state["last_emit"] = now
                known = sample is not None and sample.force_known
                self._emit(tcp=[round(float(v), 3) for v in p], joints_deg=self.robot.read_joints(), move_kind=state["kind"], stroke=state["idx"],
                           force_n=round(sample.force_n, 3) if known else None,
                           force_state=None if self.gripper is None else classify(sample, self.limits, phase=state["kind"], now=self.clock()),
                           touching=bool(sample and sample.touching))
            w = self.watchdogs
            tc = self.clock()                                       # watchdog timing follows the injectable clock (tests)
            if fault is None and w is not None and w.configured() and not self.ctl.stop.is_set() and tc - state["last_poll"] >= 0.1:
                state["last_poll"] = tc
                err = float(np.linalg.norm(np.asarray(self.robot.read_tcp(), dtype=np.float64) - np.asarray(p, dtype=np.float64)))
                if err > w.tracking_tolerance_mm:
                    state["track_since"] = state["track_since"] if state["track_since"] is not None else tc
                    if tc - state["track_since"] > w.tracking_grace_s:
                        fault = Fault("TRACKING_ERROR", f"Đầu bút lệch {err:.1f} mm so với lệnh", True)
                else:
                    state["track_since"] = None
                if fault is None and tc - state["last_health"] >= 1.0:
                    state["last_health"] = tc
                    if not self.robot.heartbeat():
                        fault = Fault("CONTROLLER_SAFETY_FAULT", "Controller báo lỗi hoặc dừng khẩn", True)
            if fault is not None:
                handle_fault(fault, sample, self.clock())

        def run_move(kind: str, pts: np.ndarray, speeds: np.ndarray, si: int) -> bool:
            """One move of the arm, logged and supervised. False when it was stopped."""
            state["kind"], state["n"] = kind, 0
            monitor.reset_contact()
            if watch is not None:
                watch.set_phase(kind, writing=kind == "write" and not dry_run, judge_contact=False)
            if self.hall is not None:
                self.hall.context.update(phase=kind if not dry_run else "dry_run", stroke=si)
            self.log.write("command", move=kind, stroke=si, n_points=len(pts), mode=self.robot.mode.value)
            self.robot.move_kind = kind
            try:
                # a rehearsal never puts the pen down: its "write" moves are pen-up time
                self._timed("travel" if dry_run else kind, self.robot.execute, pts, speeds, self.ctl, on_tcp)
            except StopRequested:
                return False
            stats = getattr(self.robot, "motion_stats", None)
            if stats:                                               # how stop-and-go the controller-planned moves were
                self.log.write("motion_stats", move=kind, stroke=si, **stats)
                self.robot.motion_stats = None
            if state["fault"] is not None and not state["fault"].stop:
                state["fault"] = None                               # it was a pause: the operator resumed
            return True

        join_retract = not dry_run and bool(getattr(getattr(self.robot, "cfg", None), "linear_join_retract", True))
        pending_retract: Any = None                                 # the previous stroke's retract, run with this stroke's travel (G1)
        completed = start
        first_move, cur_page = True, strokes[start][0][0] if start < total else 0
        if watch is not None:
            watch.start()
        try:
            for si in range(start, total):
                state["idx"] = si
                if pending_retract is not None and self.ctl.pause_after_stroke.is_set():
                    # a pause between strokes always has the pen up: lift it on its own first
                    rt, pending_retract = pending_retract, None
                    if not run_move("retract", rt.points, rt.speeds, si - 1):
                        return self._stopped(job_id, si, completed, state, store, prog, digest, total)
                if self.ctl.pause_after_stroke.is_set() and not self.ctl.paused.is_set():
                    self.ctl.paused.set()                               # between strokes: the previous stroke ended with the pen up
                    self._emit(state="PAUSED", message="Mất kết nối hệ thống: đã viết xong nét, robot tạm dừng.")
                    self._event("PAUSE", by="link_lost")
                store.save({**prog, "digest": digest, "job_id": job_id, "state": "RUNNING", "completed": completed,
                            "interrupted": si, "dry_run_ok": prog.get("dry_run_ok", False)})
                moves_si = _join_air_moves(strokes[si], cfg) if not dry_run else strokes[si]
                if pending_retract is not None:
                    moves_si = [(moves_si[0][0], _prepend_retract(pending_retract, moves_si[0][1]))] + moves_si[1:]
                    pending_retract = None
                for pi, mv in moves_si:
                    if (join_retract and mv.kind == "retract" and si + 1 < total and _can_join_retract(mv, pi, strokes[si + 1])
                            and not self.ctl.pause_after_stroke.is_set()):
                        pending_retract = mv                                # runs with the next stroke's travel: no stop at the top
                        continue
                    if mv.kind == "travel" and first_move:
                        continue                                            # replaced by the approach from the real pose
                    if pi != cur_page and mv.kind in ("travel", "plunge"):
                        if not dry_run and (self.wait_for_paper is None or not self.wait_for_paper(pi)):
                            self.ctl.request_stop("Chưa xác nhận đã thay giấy cho trang mới")
                            return self._stopped(job_id, si, completed, state, store, prog, digest, total)
                        cur_page = pi
                    pts = mv.points
                    if first_move:
                        first_move = False
                        pts_first = self._approach(frame, cfg, pts[0] if mv.kind == "plunge" else None, strokes[si], dry_run)
                        pts_first, joined_plunge = (pts_first, False) if dry_run else _approach_on(pts_first, mv, frame, cfg)
                        state["kind"], state["n"] = "travel", 0
                        self.log.write("command", move="approach", stroke=si, n_points=len(pts_first), mode=self.robot.mode.value)
                        self.robot.move_kind = "travel"                     # tells a blending adapter what this move is
                        try:
                            self._timed("travel", self.robot.execute, pts_first, np.full(len(pts_first), cfg.travel_speed_mm_s),
                                        self.ctl, on_tcp)
                        except StopRequested:
                            return self._stopped(job_id, si, completed, state, store, prog, digest, total)
                        if joined_plunge:
                            continue                                        # the fast plunge was the end of the approach
                    if dry_run:
                        if mv.kind in ("plunge", "retract"):
                            continue                                        # no vertical moves while the pen stays up
                        if mv.kind == "write":
                            pts = pts + lift_dry
                        elif mv.kind == "travel":
                            pts = _at_least_clearance(pts, frame, cfg.pen_up_clearance_mm)   # a low hop (near_hop_mm) too
                    if not run_move(mv.kind, pts, mv.speeds, si):
                        return self._stopped(job_id, si, completed, state, store, prog, digest, total)
                completed = si + 1
                store.save({**prog, "digest": digest, "job_id": job_id, "state": "RUNNING", "completed": completed,
                            "interrupted": None, "dry_run_ok": prog.get("dry_run_ok", False)})
                pct = 100.0 * completed / max(total, 1)
                self._emit(stroke=completed, progress_pct=round(pct, 1))
                if not dry_run:
                    self._event("PROGRESS", stroke_index=si, progress_pct=round(pct, 2))
        except CommunicationLost as exc:
            store.save({**prog, "digest": digest, "job_id": job_id, "state": "UNKNOWN", "completed": completed,
                        "interrupted": state["idx"], "dry_run_ok": prog.get("dry_run_ok", False)})
            self.log.write("comm_lost", code=exc.code, error=exc.message, details=exc.details, stroke=state["idx"])
            self._raise("LINK_LOST_MOVING", {"stroke": state["idx"], "error": exc.message})
            self._raise("RUN_OUTCOME_UNKNOWN", {"stroke": state["idx"]})
            self._emit(state="UNKNOWN", message="Mất kết nối: không rõ lệnh cuối đã chạy đến đâu. KHÔNG tự chạy lại.")
            self._event("ESTOP", reason="communication lost", stroke_index=state["idx"])
            return RunResult("UNKNOWN", exc.message, completed, total, state["idx"], exc.code)
        except RobotError as exc:
            # A rejected SDK motion must terminate the visible run as well as
            # the worker; otherwise status misleadingly stays DRY_RUN/WRITING.
            self.robot.stop()
            store.save({**prog, "digest": digest, "job_id": job_id, "state": "FAULT", "completed": completed,
                        "interrupted": state["idx"], "dry_run_ok": prog.get("dry_run_ok", False)})
            self.log.write("robot_error", code=exc.code, error=exc.message, details=exc.details, stroke=state["idx"])
            self._raise("CONTROLLER_SAFETY_FAULT", {"code": exc.code, "reason": exc.message, "details": exc.details})
            self._emit(state="FAULT", fault=exc.code, message=exc.message)
            return RunResult("FAULT", exc.message, completed, total, state["idx"], exc.code)
        finally:
            if watch is not None:
                watch.stop()

        if dry_run:
            real_store.mark_dry_run_ok(job_id, digest, self.robot.mode.value, self.robot.execution_signature())
            self._emit(state="DRY_RUN_DONE", progress_pct=100.0)
            return RunResult("DRY_RUN_DONE", "", total, total)
        store.save({**prog, "digest": digest, "job_id": job_id, "state": "DONE", "completed": total, "interrupted": None,
                    "dry_run_ok": prog.get("dry_run_ok", False)})
        summary = self._force_summary()
        self._emit(state="DONE", progress_pct=100.0)
        if summary:
            # the job event keeps the five keys the backend's job rule has always accepted (NFR-05); the full statistics
            # (min, std, median, time out of band, counts, coverage) go with the run's closing summary
            legacy = {k: summary[k] for k in ("f_mean", "f_max", "rms_err_pct", "in_band_pct", "samples")}
            self._event("FORCE_SUMMARY", force_summary=legacy, run_id=self.run_id, mode=self.robot.mode.value)
        return RunResult("DONE", "", total, total, force_summary=summary)

    def _approach(self, frame: PaperFrame, cfg: MotionConfig, plunge_start: np.ndarray | None,
                  stroke_moves: list[tuple[int, Any]], dry_run: bool) -> np.ndarray:
        """From the robot's real pose to the point above the first stroke, never below the clearance height.
        Refuses when the pen is not already clear of the paper: no automatic guess about where the arm is."""
        cur = np.asarray(self.robot.read_tcp(), dtype=np.float64)
        rel = cur - frame.origin
        u, w, h = float(rel @ frame.x_axis), float(rel @ frame.y_axis), float(rel @ frame.normal)
        lift = h - float(frame.height(u, w))
        if lift < cfg.pen_up_clearance_mm - 0.5:
            raise RunRefused("START_POSE_UNSAFE", f"Đầu bút đang cao {lift:.1f} mm so với giấy, thấp hơn độ cao nâng "
                             f"{cfg.pen_up_clearance_mm:g} mm. Nâng bút lên trước khi chạy (không tự di chuyển).")
        first = next(mv for _, mv in stroke_moves if mv.kind in ("plunge", "write"))
        above = np.asarray(first.points[0], dtype=np.float64)
        if first.kind == "write":
            above = above + frame.normal * (cfg.press_mm + cfg.pen_up_clearance_mm)
        return np.stack([cur, above])

    def _stopped(self, job_id: int, si: int, completed: int, state: dict[str, Any], store: ProgressStore,
                 prog: dict[str, Any], digest: str, total: int) -> RunResult:
        fault = state["fault"]
        store.save({**prog, "digest": digest, "job_id": job_id, "state": "STOPPED", "completed": completed,
                    "interrupted": si, "dry_run_ok": prog.get("dry_run_ok", False)})
        reason = self.ctl.reason or "stop"
        self.log.write("stopped", stroke=si, reason=reason)
        self._emit(state="STOPPED", fault=fault.code if fault else None, message=reason)
        if fault is None:
            self._raise("STROKE_INTERRUPTED", {"stroke": si, "reason": reason})
        kind = fault.code if fault else "ESTOP"
        self._event(kind, stroke_index=si, reason=reason, source="agent_software_stop")   # not the hardware E-stop
        return RunResult("FAULT" if fault else "STOPPED", reason, completed, total, si, fault.code if fault else None)

    def _force_summary(self) -> dict[str, float] | None:
        extra = {"stop_request_s": self._stop_request_s} if self._stop_request_s is not None else None
        return self._stats.summary(self.limits, self._monitor, extra)

    def _force_provenance(self, dry_run: bool, result: RunResult, record: dict[str, Any] | None) -> dict[str, Any]:
        """Which sensor, which calibration and which limits this run used, and whether the force numbers mean anything."""
        if self.gripper is None:
            return {"force_data": "NO_SENSOR"}
        st = self.gripper.status() if hasattr(self.gripper, "status") else {}
        lim = self.limits
        threshold = st.get("mode") == "THRESHOLD"                # no newtons in this run: only two levels of the raw signal were watched
        data = "NOT_WRITING" if dry_run else "THRESHOLD_ONLY" if threshold else ("OK" if result.force_summary else "INSUFFICIENT_DATA")
        counts = self._monitor.counts if threshold and self._monitor is not None else None
        return {"force_data": data,
                "force_source": st.get("source"),
                "gripper": {k: st.get(k) for k in ("device_id", "firmware", "calibration", "calibration_version", "mode", "threshold", "stats")
                            if k in st},
                **({"threshold_counts": {"stop": counts["over_force"], "warning": counts["force_high"],
                                         "sensor_lost": counts["sensor_lost"]}} if counts else {}),
                "force_limits": {"f_min_n": lim.f_min, "f_target_n": lim.f_target, "f_max_n": lim.f_max, "f_hard_n": lim.f_hard},
                **({"force_record": record} if record else {})}


def _at_least_clearance(pts: np.ndarray, frame: PaperFrame, clearance: float) -> np.ndarray:
    """Pen-up rehearsal: the writing is rehearsed at the full clearance height, so a travel planned lower (the low hop between near
    strokes, `near_hop_mm`) is raised to it too, or it would not start where the rehearsed stroke ended."""
    pts = np.asarray(pts, dtype=np.float64)
    rel = pts - frame.origin
    lift = rel @ frame.normal - frame.height(rel @ frame.x_axis, rel @ frame.y_axis)
    return pts + np.outer(np.maximum(clearance - lift, 0.0), frame.normal)


def _join_air_moves(stroke_moves: list[tuple[int, Any]], cfg: MotionConfig) -> list[tuple[int, Any]]:
    """Owner 2026-11-30, faster writing: the pen-up travel and the FAST part of the plunge (`plunge_slow_mm`, at travel speed and
    entirely in the air) run as one move, so the arm does not stop above the stroke's start before going down. The slow part and
    the contact stay a move of their own, and so does the retract. Same points, same speeds: the validated plan is not changed,
    only how many commands carry it. A page change between them keeps them apart (the operator confirms the new sheet first)."""
    out: list[tuple[int, Any]] = []
    i = 0
    while i < len(stroke_moves):
        pi, mv = stroke_moves[i]
        if (mv.kind == "travel" and i + 1 < len(stroke_moves) and cfg.plunge_slow_mm is not None):
            pj, nxt = stroke_moves[i + 1]
            if (pj == pi and nxt.kind == "plunge" and np.allclose(nxt.speeds, cfg.travel_speed_mm_s)
                    and np.allclose(nxt.points[0], mv.points[-1])):
                joined = Move("travel", np.concatenate([mv.points, nxt.points[1:]]),
                              np.concatenate([mv.speeds, nxt.speeds[1:]]), mv.stroke_index)
                out.append((pi, joined))
                i += 2
                continue
        out.append((pi, mv))
        i += 1
    return out


def _approach_on(approach: np.ndarray, mv: Any, frame: PaperFrame, cfg: MotionConfig) -> tuple[np.ndarray, bool]:
    """Owner 2026-12-09, a smoother first approach: the approach runs on, in the same move, down to where the slow plunge begins,
    instead of stopping at the clearance height first. Returns the path and whether `mv` (the fast plunge) is now part of it.
    - `mv` is the fast plunge (starts where the approach ends, at travel speed): its points are appended and it is not run again.
    - `mv` is the slow plunge (a resume: the fast part was joined into the skipped travel): the straight drop to its start is
      appended, or the slow plunge would start below the arm (a real controller refuses a move 0.5 mm off its start).
    Anything else is left as it was. Only a drop along the paper normal is added: never a sideways move near the paper."""
    if mv.kind != "plunge" or cfg.plunge_slow_mm is None:
        return approach, False
    end, start = np.asarray(approach[-1], float), np.asarray(mv.points[0], float)
    if np.allclose(start, end):
        if np.allclose(mv.speeds, cfg.travel_speed_mm_s):
            return np.concatenate([approach, np.asarray(mv.points[1:], float)]), True
        return approach, False
    d = start - end
    down = float(d @ frame.normal)
    if down < 0 and np.linalg.norm(d - down * frame.normal) < 1e-3:
        return np.vstack([approach, start]), False
    return approach, False


def _can_join_retract(retract: Any, page: int, next_stroke: list[tuple[int, Any]]) -> bool:
    """G1: the retract may run with the next stroke's first move when that is a pen-up travel on the same sheet starting exactly
    where the retract ends (a page change keeps them apart: the operator confirms the new sheet with the pen up)."""
    if not next_stroke:
        return False
    pj, nxt = next_stroke[0]
    return pj == page and nxt.kind == "travel" and bool(np.allclose(nxt.points[0], retract.points[-1]))


def _prepend_retract(retract: Any, travel: Any) -> Any:
    """Owner 2026-12-09 (G1): the previous stroke's retract and this stroke's travel (with the fast plunge already joined) as one
    pen-up move, so the arm does not stop at the top of the lift. Same points, same speeds: only how many commands carry them."""
    return Move("travel", np.concatenate([retract.points, travel.points[1:]]),
                np.concatenate([retract.speeds, travel.speeds[1:]]), travel.stroke_index)


def _iso(ts: float | None) -> str | None:
    from datetime import datetime, timezone
    return None if ts is None else datetime.fromtimestamp(ts, timezone.utc).isoformat()
