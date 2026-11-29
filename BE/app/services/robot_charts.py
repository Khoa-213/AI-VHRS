"""Chart data for the robot monitoring screens (owner request 2026-11-27): Manager "Biểu đồ robot" and the technician's app.

Everything is read from what the Robot Agent already logs: `robot_runs`, `robot_commands`, `robot_alerts` and the PROGRESS
events in `job_events` (one per stroke). Nothing is stored or cached; days and 10-minute slots are in Asia/Ho_Chi_Minh.

Scopes:
- Manager: every robot, or one robot (`robot_id`).
- Technical Staff: only what they started themselves (runs and commands they created, strokes of their own jobs) and the
  alerts of the robots that are theirs (0032 assignment, or a robot they hold a live job on).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.ops import (ACTIVE_JOB_STATUSES, JobEvent, JobEventType, ProductionJob, Robot, RobotAlert, RobotCommand,
                            RobotRun, TechnicianRobot)
from app.services.robot_ops import RobotOpsService

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
SLOT_MINUTES = 10
SLOTS_PER_DAY = 24 * 60 // SLOT_MINUTES
DONE_RESULTS = ("DONE", "DRY_RUN_DONE")
ALERT_ITEMS_MAX = 200


def _now() -> datetime:
    return datetime.now(timezone.utc)


class RobotChartsService:
    def __init__(self, session: Session, actor: Account, ip: str | None = None):
        self.session = session
        self.actor = actor
        self.ops = RobotOpsService(session, actor, ip)

    def _my_robot_ids(self) -> list[int]:
        given = select(TechnicianRobot.robot_id).where(TechnicianRobot.technician_id == self.actor.id)
        live = select(ProductionJob.robot_id).where(ProductionJob.technician_id == self.actor.id,
                                                    ProductionJob.robot_id.is_not(None),
                                                    ProductionJob.status.in_(ACTIVE_JOB_STATUSES))
        return list(self.session.scalars(select(Robot.id).where(or_(Robot.id.in_(given), Robot.id.in_(live)))))

    def charts(self, *, days: int, robot_id: int | None, mine: bool, now: datetime | None = None) -> dict[str, Any]:
        if robot_id is not None:
            self.ops._robot(robot_id)                      # 404 ROBOT_NOT_FOUND, also when the robot is not the technician's
        now = (now or _now()).astimezone(TZ)
        today = now.date()
        first_day = today - timedelta(days=days - 1)
        since = datetime(first_day.year, first_day.month, first_day.day, tzinfo=TZ)
        day_start = datetime(today.year, today.month, today.day, tzinfo=TZ)

        run_q = select(RobotRun.started_at, RobotRun.result, RobotRun.dry_run, RobotRun.completed_strokes,
                       RobotRun.total_strokes).where(RobotRun.started_at >= since)
        cmd_q = select(RobotCommand.created_at, RobotCommand.kind, RobotCommand.status).where(RobotCommand.created_at >= since)
        stroke_q = (select(JobEvent.occurred_at).join(ProductionJob, ProductionJob.id == JobEvent.job_id)
                    .where(JobEvent.event_type == JobEventType.PROGRESS, JobEvent.occurred_at >= since))
        alert_q = select(RobotAlert, Robot.code).join(Robot, Robot.id == RobotAlert.robot_id).where(RobotAlert.raised_at >= since)

        if robot_id is not None:
            run_q = run_q.where(RobotRun.robot_id == robot_id)
            cmd_q = cmd_q.where(RobotCommand.robot_id == robot_id)
            stroke_q = stroke_q.where(ProductionJob.robot_id == robot_id)
            alert_q = alert_q.where(RobotAlert.robot_id == robot_id)
        if mine:
            run_q = run_q.where(RobotRun.created_by == self.actor.id)
            cmd_q = cmd_q.where(RobotCommand.created_by == self.actor.id)
            stroke_q = stroke_q.where(ProductionJob.technician_id == self.actor.id)
            if robot_id is None:
                alert_q = alert_q.where(RobotAlert.robot_id.in_(self._my_robot_ids() or [-1]))

        runs = self.session.execute(run_q).all()
        cmds = self.session.execute(cmd_q).all()
        strokes = [r[0] for r in self.session.execute(stroke_q).all()]
        alerts = self.session.execute(alert_q.order_by(RobotAlert.raised_at.desc())).all()

        day_keys = [(first_day + timedelta(days=i)).isoformat() for i in range(days)]
        day_runs: dict[str, Counter] = defaultdict(Counter)
        day_strokes: Counter = Counter()
        day_alerts: dict[str, Counter] = defaultdict(Counter)
        slot_strokes = [0] * SLOTS_PER_DAY
        slot_done = [0] * SLOTS_PER_DAY
        slot_failed = [0] * SLOTS_PER_DAY

        def slot(at: datetime) -> int | None:
            local = at.astimezone(TZ)
            if local < day_start:
                return None
            return min(SLOTS_PER_DAY - 1, (local.hour * 60 + local.minute) // SLOT_MINUTES)

        by_result: Counter = Counter()
        completed = planned = 0
        for started_at, result, dry_run, done_strokes, total_strokes in runs:
            key = result or "OPEN"
            by_result[key] += 1
            day_runs[started_at.astimezone(TZ).date().isoformat()][key] += 1
            if not dry_run:
                completed += done_strokes or 0
                planned += total_strokes or 0

        kinds: dict[str, Counter] = defaultdict(Counter)
        for created_at, kind, st in cmds:
            kinds[kind][st] += 1
            s = slot(created_at)
            if s is not None and st == "DONE":
                slot_done[s] += 1
            elif s is not None and st == "FAILED":
                slot_failed[s] += 1

        for at in strokes:
            day_strokes[at.astimezone(TZ).date().isoformat()] += 1
            s = slot(at)
            if s is not None:
                slot_strokes[s] += 1

        by_level: Counter = Counter()
        codes: dict[str, dict[str, Any]] = {}
        items = []
        for a, robot_code in alerts:
            by_level[str(a.level)] += 1
            day_alerts[a.raised_at.astimezone(TZ).date().isoformat()][str(a.level)] += 1
            c = codes.setdefault(a.code, {"code": a.code, "title_vi": a.title_vi, "level": a.level, "count": 0})
            c["count"] += 1
            if len(items) < ALERT_ITEMS_MAX:
                items.append({"id": a.id, "robot_id": a.robot_id, "robot_code": robot_code, "code": a.code, "level": a.level,
                              "title_vi": a.title_vi, "occurrences": a.occurrences, "raised_at": a.raised_at,
                              "acknowledged": a.acknowledged_at is not None, "resolved": a.resolved_at is not None})
        resolved = sum(1 for a, _ in alerts if a.resolved_at is not None)

        by_kind = sorted(({"kind": k, "done": c["DONE"], "failed": c["FAILED"], "total": sum(c.values())} for k, c in kinds.items()),
                         key=lambda r: (-r["failed"], -r["total"], r["kind"]))
        return {
            "scope": "MINE" if mine else "ALL", "robot_id": robot_id, "days": days, "tz": "Asia/Ho_Chi_Minh",
            "since": since, "today": today.isoformat(), "slot_minutes": SLOT_MINUTES,
            "now_slot": (now.hour * 60 + now.minute) // SLOT_MINUTES,
            "runs": {"total": len(runs), "done": sum(by_result[r] for r in DONE_RESULTS), "by_result": dict(by_result)},
            "strokes": {"written": len(strokes), "completed": completed, "planned": planned},
            "commands": {"total": len(cmds), "done": sum(c["DONE"] for c in kinds.values()),
                         "failed": sum(c["FAILED"] for c in kinds.values()), "by_kind": by_kind},
            "alerts": {"total": len(alerts), "open": len(alerts) - resolved, "resolved": resolved, "by_level": dict(by_level),
                       "top_codes": sorted(codes.values(), key=lambda c: (-c["count"], -c["level"], c["code"]))[:5],
                       "items": items},
            "daily": [{"date": d, "runs": dict(day_runs.get(d, {})), "strokes": day_strokes.get(d, 0),
                       "alerts": dict(day_alerts.get(d, {}))} for d in day_keys],
            "today_slots": {"strokes": slot_strokes, "commands_done": slot_done, "commands_failed": slot_failed},
        }
