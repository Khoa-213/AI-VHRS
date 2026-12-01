"""What the robots really did (owner 2026-11-30: "ghi nhận khi robot chạy thật ... không biết được robot đã làm được những gì").

One timeline, read from what is already recorded (no new table):

- `robot_runs`: every run of the Robot Agent on a job (writing, pen-up rehearsal, refused attempts), with its result, strokes and
  duration; runs the agent recorded only on the workstation are sent later (`backfill`, marked as such);
- `robot_commands` ALIGN_START: the pen brought to a job's start, or down to a sheet corner for mounting the pen (real motion
  outside a run);
- a RUN / DRY_RUN command the agent refused before any run began (no run row: only the command says why).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.account import Account, RoleCode
from app.models.ops import ProductionJob, Robot, RobotCommand, RobotRun, TechnicianRobot
from app.models.order import Order

LOCAL_TZ = ZoneInfo("Asia/Ho_Chi_Minh")       # the workshop's day, for "what happened on the 29th"
MAX_DAYS = 366
MAX_ROWS = 2000                               # per source and request: a window that large is a report, not a screen
MOTION_COMMANDS = ("ALIGN_START",)
RUN_COMMANDS = ("RUN", "DRY_RUN")


def _seconds(a: datetime | None, b: datetime | None) -> float | None:
    return round((b - a).total_seconds(), 1) if a and b else None


class RobotActivityService:
    def __init__(self, session: Session, actor: Account):
        self.session, self.actor = session, actor
        self.is_manager = actor.role.code == RoleCode.MANAGER.value

    def _window(self, since: date | None, until: date | None) -> tuple[datetime, datetime, date, date]:
        today = datetime.now(LOCAL_TZ).date()
        until = until or today
        since = since or (until - timedelta(days=29))
        if since > until:
            raise AppError(422, "DATE_RANGE_INVALID", "Ngày bắt đầu sau ngày kết thúc.")
        if (until - since).days >= MAX_DAYS:
            raise AppError(422, "DATE_RANGE_TOO_LONG", f"Chỉ xem tối đa {MAX_DAYS} ngày một lần.")
        start = datetime.combine(since, time.min, LOCAL_TZ).astimezone(timezone.utc)
        end = datetime.combine(until + timedelta(days=1), time.min, LOCAL_TZ).astimezone(timezone.utc)
        return start, end, since, until

    def _scope(self, robot_col, job_tech_col):
        """A Manager sees every robot. A technician: the robots the Manager gave them (0032) and their own jobs."""
        if self.is_manager:
            return None
        given = select(TechnicianRobot.robot_id).where(TechnicianRobot.technician_id == self.actor.id)
        return or_(robot_col.in_(given), job_tech_col == self.actor.id)

    def timeline(self, *, robot_id: int | None, job_id: int | None, real_only: bool, since: date | None,
                 until: date | None, offset: int, limit: int) -> dict[str, Any]:
        start, end, since_d, until_d = self._window(since, until)
        items = self._runs(start, end, robot_id, job_id, real_only) + self._commands(start, end, robot_id, job_id, real_only)
        items.sort(key=lambda it: (it["at"], it["key"]), reverse=True)
        return {"since": since_d, "until": until_d, "summary": _summary(items), "total": len(items),
                "items": items[offset:offset + limit]}

    # ------------------------------------------------------------------ sources
    def _runs(self, start, end, robot_id, job_id, real_only) -> list[dict[str, Any]]:
        stmt = (select(RobotRun, Robot.code, ProductionJob.order_id, Order.code, Account.full_name)
                .join(Robot, Robot.id == RobotRun.robot_id)
                .join(ProductionJob, ProductionJob.id == RobotRun.job_id)
                .join(Order, Order.id == ProductionJob.order_id)
                .join(Account, Account.id == RobotRun.created_by)
                .where(RobotRun.started_at >= start, RobotRun.started_at < end))
        scope = self._scope(RobotRun.robot_id, ProductionJob.technician_id)
        if scope is not None:
            stmt = stmt.where(scope)
        if robot_id is not None:
            stmt = stmt.where(RobotRun.robot_id == robot_id)
        if job_id is not None:
            stmt = stmt.where(RobotRun.job_id == job_id)
        if real_only:
            stmt = stmt.where(RobotRun.mode == "REAL")
        out = []
        for run, robot_code, order_id, order_code, who in self.session.execute(
                stmt.order_by(RobotRun.started_at.desc()).limit(MAX_ROWS)):
            summary = run.summary or {}
            kind = "REFUSED" if run.result == "REFUSED" else ("DRY_RUN" if run.dry_run else "WRITE")
            out.append({
                "key": f"run:{run.run_id}", "kind": kind, "at": run.started_at, "ended_at": run.ended_at,
                "duration_s": summary.get("duration_s") if isinstance(summary.get("duration_s"), (int, float))
                else _seconds(run.started_at, run.ended_at),
                "robot_id": run.robot_id, "robot_code": robot_code, "job_id": run.job_id, "order_id": order_id,
                "order_code": order_code, "mode": run.mode, "result": run.result or "OPEN",
                "completed_strokes": run.completed_strokes, "total_strokes": run.total_strokes,
                "reason": (summary.get("reason") or summary.get("fault") or None) if run.result not in ("DONE", "DRY_RUN_DONE") else None,
                "by": who, "run_id": run.run_id, "command_id": None, "corner": None, "distance_mm": None,
                "backfilled": bool(summary.get("backfilled")),
                "writing_s": summary.get("writing_s") if isinstance(summary.get("writing_s"), (int, float)) else None,
            })
        return out

    def _commands(self, start, end, robot_id, job_id, real_only) -> list[dict[str, Any]]:
        stmt = (select(RobotCommand, Robot.code, ProductionJob.order_id, Order.code, Account.full_name)
                .join(Robot, Robot.id == RobotCommand.robot_id)
                .outerjoin(ProductionJob, ProductionJob.id == RobotCommand.job_id)
                .outerjoin(Order, Order.id == ProductionJob.order_id)
                .join(Account, Account.id == RobotCommand.created_by)
                .where(RobotCommand.created_at >= start, RobotCommand.created_at < end,
                       or_(RobotCommand.kind.in_(MOTION_COMMANDS),
                           RobotCommand.kind.in_(RUN_COMMANDS) & (RobotCommand.status == "FAILED"))))
        scope = self._scope(RobotCommand.robot_id, ProductionJob.technician_id)
        if scope is not None:
            stmt = stmt.where(scope)
        if robot_id is not None:
            stmt = stmt.where(RobotCommand.robot_id == robot_id)
        if job_id is not None:
            stmt = stmt.where(RobotCommand.job_id == job_id)
        out = []
        for cmd, robot_code, order_id, order_code, who in self.session.execute(
                stmt.order_by(RobotCommand.created_at.desc()).limit(MAX_ROWS)):
            params, result = cmd.params or {}, cmd.result or {}
            mode = str(params.get("mode") or result.get("mode") or "").upper() or None
            if real_only and mode != "REAL":
                continue
            if cmd.kind in MOTION_COMMANDS:
                corner = params.get("corner") or result.get("corner")
                kind = "PEN_TO_CORNER" if corner else "PEN_TO_START"
                status = {"DONE": "DONE" if result.get("moved", True) else "NOT_MOVED"}.get(cmd.status, cmd.status)
            else:
                kind, status, corner = "COMMAND_REFUSED", cmd.status, None
            dist = result.get("distance_mm")
            out.append({
                "key": f"cmd:{cmd.id}", "kind": kind, "at": cmd.created_at, "ended_at": cmd.finished_at,
                "duration_s": _seconds(cmd.delivered_at or cmd.created_at, cmd.finished_at),
                "robot_id": cmd.robot_id, "robot_code": robot_code, "job_id": cmd.job_id, "order_id": order_id,
                "order_code": order_code, "mode": mode, "result": status, "completed_strokes": None, "total_strokes": None,
                "reason": ((f"{cmd.error_code}: " if cmd.error_code else "") + (cmd.error_message or "")).strip() or None,
                "by": who, "run_id": None, "command_id": cmd.id, "corner": corner,
                "distance_mm": round(float(dist), 1) if isinstance(dist, (int, float)) else None,
                "backfilled": params.get("source") == "workstation", "writing_s": None,
                "kind_detail": None if kind != "COMMAND_REFUSED" else cmd.kind,
            })
        return out


def _summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Real motion only (a SIM / MOCK run moved no arm), per workshop day and in total."""
    days: dict[str, dict[str, Any]] = defaultdict(lambda: {"write_runs": 0, "strokes_written": 0, "write_seconds": 0.0,
                                                          "dry_runs": 0, "pen_moves": 0, "refused": 0, "faults": 0})
    for it in items:
        if it["mode"] != "REAL":
            continue
        d = days[it["at"].astimezone(LOCAL_TZ).date().isoformat()]
        if it["kind"] == "WRITE":
            d["write_runs"] += 1
            d["strokes_written"] += it["completed_strokes"] or 0
            d["write_seconds"] += float(it["duration_s"] or 0.0)
            if it["result"] in ("FAULT", "UNKNOWN"):
                d["faults"] += 1
        elif it["kind"] == "DRY_RUN":
            d["dry_runs"] += 1
        elif it["kind"] in ("PEN_TO_START", "PEN_TO_CORNER"):
            d["pen_moves"] += it["result"] == "DONE"
        else:
            d["refused"] += 1
    by_day = [{"date": k, **{f: (round(v, 1) if isinstance(v, float) else v) for f, v in days[k].items()}}
              for k in sorted(days, reverse=True)]
    total = {f: sum(day[f] for day in by_day) for f in ("write_runs", "strokes_written", "dry_runs", "pen_moves", "refused", "faults")}
    total["write_seconds"] = round(sum(day["write_seconds"] for day in by_day), 1)
    return {"real": total, "by_day": by_day}


# ---------------------------------------------------------------------------------------------- writing time of a job
def _seconds_of(summary: dict[str, Any], key: str) -> float | None:
    v = summary.get(key)
    return round(float(v), 2) if isinstance(v, (int, float)) else None


def job_writing_time(session: Session, job_id: int) -> dict[str, Any]:
    """How long the robot wrote this job (owner 2026-11-30: "ghi thời gian viết thôi ... đừng tính thời gian lúc bắt đầu job").

    Only the writing runs (no rehearsal, no refused attempt, no pen move), each with what the agent measured around every move:
    `writing_s` pen on the paper, `pen_up_s` lifting / travelling / lowering between strokes, `wait_s` the rest of the run
    (checks, a pause, a paper change); `duration_s` the whole run. A run reported before the agent measured this has only its
    duration (`measured: false`). The totals count what moved a real arm (REAL, or any run on a robot marked simulated)."""
    rows = session.execute(select(RobotRun, Robot.is_simulated).join(Robot, Robot.id == RobotRun.robot_id).where(
        RobotRun.job_id == job_id, RobotRun.dry_run.is_(False), or_(RobotRun.result.is_(None), RobotRun.result != "REFUSED"))
        .order_by(RobotRun.started_at)).all()
    runs, tot = [], {"runs": 0, "measured_runs": 0, "strokes_written": 0, "duration_s": 0.0, "writing_s": 0.0, "pen_up_s": 0.0,
                     "wait_s": 0.0}
    first = last = None
    for run, simulated in rows:
        s = run.summary or {}
        writing = _seconds_of(s, "writing_s")
        duration = _seconds_of(s, "duration_s")
        if duration is None and run.ended_at is not None:
            duration = round((run.ended_at - run.started_at).total_seconds(), 2)
        counts = run.mode == "REAL" or bool(simulated)
        item = {"run_id": run.run_id, "mode": run.mode, "counts": counts, "result": run.result or "OPEN",
                "started_at": run.started_at, "ended_at": run.ended_at, "completed_strokes": run.completed_strokes,
                "total_strokes": run.total_strokes, "duration_s": duration, "writing_s": writing,
                "pen_up_s": _seconds_of(s, "pen_up_s"), "wait_s": _seconds_of(s, "wait_s"),
                "first_write_at": s.get("first_write_at"), "last_write_at": s.get("last_write_at"),
                "measured": writing is not None, "backfilled": bool(s.get("backfilled")), "reason": s.get("reason") or None}
        runs.append(item)
        if not counts:
            continue
        tot["runs"] += 1
        tot["strokes_written"] += run.completed_strokes or 0
        tot["duration_s"] += duration or 0.0
        if writing is not None:
            tot["measured_runs"] += 1
            tot["writing_s"] += writing
            tot["pen_up_s"] += item["pen_up_s"] or 0.0
            tot["wait_s"] += item["wait_s"] or 0.0
        a = _when(item["first_write_at"]) or run.started_at
        b = _when(item["last_write_at"]) or run.ended_at
        first = a if first is None or a < first else first
        last = b if b is not None and (last is None or b > last) else last
    for k in ("duration_s", "writing_s", "pen_up_s", "wait_s"):
        tot[k] = round(tot[k], 1)
    tot["strokes_per_min"] = round(tot["strokes_written"] / (tot["writing_s"] / 60), 1) if tot["writing_s"] > 0 else None
    iso = lambda d: d.astimezone(timezone.utc).isoformat() if d else None    # noqa: E731
    return {"job_id": job_id, "runs": runs, "total": tot, "first_write_at": iso(first), "last_write_at": iso(last)}


def _when(v: Any) -> datetime | None:
    if not isinstance(v, str):
        return None
    try:
        d = datetime.fromisoformat(v)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
