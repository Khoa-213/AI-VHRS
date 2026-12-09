"""Request / response models for robot operations: runs, alerts, heartbeat, robot status, health, compliance."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Mode = Literal["MOCK", "SIM", "REAL"]
RunResult = Literal["DONE", "STOPPED", "FAULT", "UNKNOWN", "DRY_RUN_DONE", "REFUSED"]
Short = Annotated[str, StringConstraints(max_length=80)]


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _bounded(v: Any, limit: int = 20_000) -> None:
    import json
    if v is not None and len(json.dumps(v, default=str)) > limit:
        raise ValueError("dữ liệu quá lớn")


class RunOpenIn(BaseModel):
    """The agent opens a run before it moves anything (also for dry runs; a refused attempt is recorded closed)."""
    run_id: Annotated[str, StringConstraints(min_length=6, max_length=40, pattern=r"^[A-Za-z0-9_.:-]+$")]
    mode: Mode
    dry_run: bool = False
    authorized: bool = Field(default=False, description="The operator typed the authorization for this job and plan (REAL only).")
    plan_digest: Annotated[str, StringConstraints(max_length=64)] | None = None
    total_strokes: int = Field(default=0, ge=0, le=1_000_000)
    agent_version: Short | None = None
    robot_info: dict[str, Any] | None = None
    refused_reason: Annotated[str, StringConstraints(max_length=500)] | None = Field(
        default=None, description="Set when the preflight refused to start: the run is stored already closed as REFUSED.")

    @model_validator(mode="after")
    def _size(self) -> "RunOpenIn":
        _bounded(self.robot_info)
        return self


class RunCloseIn(BaseModel):
    result: RunResult
    completed_strokes: int = Field(default=0, ge=0, le=1_000_000)
    total_strokes: int | None = Field(default=None, ge=0, le=1_000_000)
    summary: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _size(self) -> "RunCloseIn":
        _bounded(self.summary)
        return self


class RunBackfillIn(BaseModel):
    """2026-11-30: a run the Robot Agent recorded only on the workstation, sent later from its run log (history only)."""
    run_id: Annotated[str, StringConstraints(min_length=6, max_length=40, pattern=r"^[A-Za-z0-9_.:-]+$")]
    mode: Mode
    dry_run: bool = False
    started_at: datetime
    ended_at: datetime
    result: RunResult
    completed_strokes: int = Field(default=0, ge=0, le=1_000_000)
    total_strokes: int = Field(default=0, ge=0, le=1_000_000)
    plan_digest: Annotated[str, StringConstraints(max_length=64)] | None = None
    agent_version: Short | None = None
    summary: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _size(self) -> "RunBackfillIn":
        _bounded(self.summary)
        return self


class PenMoveBackfillIn(BaseModel):
    """2026-11-30: a pen move (to the start, or down to a sheet corner) made from the workstation's own console."""
    move_id: Annotated[str, StringConstraints(min_length=6, max_length=60, pattern=r"^[A-Za-z0-9_.:-]+$")]
    mode: Mode
    corner: Literal["TL", "TR", "BL", "BR"] | None = None
    started_at: datetime
    ended_at: datetime
    ok: bool
    error_code: Annotated[str, StringConstraints(max_length=40)] | None = None
    error_message: Annotated[str, StringConstraints(max_length=500)] | None = None
    distance_mm: float | None = Field(default=None, ge=0, le=5000)


class PenMoveBackfillOut(BaseModel):
    command_id: str
    created: bool


class RunBackfillOut(BaseModel):
    run: "RunOut"
    created: bool = Field(description="false: the backend already had this run_id (kept as it was)")


ActivityKind = Literal["WRITE", "DRY_RUN", "REFUSED", "PEN_TO_START", "PEN_TO_CORNER", "COMMAND_REFUSED"]


class ActivityItemOut(BaseModel):
    key: str = Field(description="run:<run_id> or cmd:<command id>")
    kind: ActivityKind
    at: datetime
    ended_at: datetime | None
    duration_s: float | None
    robot_id: int
    robot_code: str
    job_id: int | None
    order_id: int | None
    order_code: str | None
    mode: str | None = Field(description="REAL / SIM / MOCK; only REAL moved the arm")
    result: str = Field(description="runs: DONE / STOPPED / FAULT / UNKNOWN / DRY_RUN_DONE / REFUSED / OPEN; pen moves: DONE / "
                                    "NOT_MOVED / FAILED / PENDING / DELIVERED / EXPIRED")
    completed_strokes: int | None
    total_strokes: int | None
    reason: str | None
    by: str | None
    run_id: str | None
    command_id: str | None
    corner: str | None
    distance_mm: float | None
    backfilled: bool = Field(description="sent later from the workstation's run log (history only)")
    kind_detail: str | None = None
    writing_s: float | None = Field(default=None, description="writing runs: time with the pen on the paper (null: not measured)")


class WritingRunOut(BaseModel):
    run_id: str
    mode: str
    counts: bool = Field(description="moved a real arm (REAL, or a robot marked simulated): part of the totals")
    result: str
    started_at: datetime
    ended_at: datetime | None
    completed_strokes: int
    total_strokes: int
    duration_s: float | None = Field(description="the whole run")
    writing_s: float | None = Field(description="pen on the paper; null when the agent did not measure it yet")
    pen_up_s: float | None = Field(description="lifting, travelling and lowering between strokes")
    wait_s: float | None = Field(description="the rest of the run: checks, a pause, a paper change")
    first_write_at: str | None
    last_write_at: str | None
    measured: bool
    backfilled: bool
    reason: str | None


class WritingTotalOut(BaseModel):
    runs: int
    measured_runs: int
    strokes_written: int
    duration_s: float
    writing_s: float
    pen_up_s: float
    wait_s: float
    strokes_per_min: float | None = Field(description="strokes written per minute of pen-on-paper time")


class WritingTimeOut(BaseModel):
    job_id: int
    runs: list[WritingRunOut]
    total: WritingTotalOut
    first_write_at: str | None
    last_write_at: str | None


class ActivityDayOut(BaseModel):
    date: str
    write_runs: int
    strokes_written: int
    write_seconds: float
    dry_runs: int
    pen_moves: int
    refused: int
    faults: int


class ActivityTotalOut(BaseModel):
    write_runs: int
    strokes_written: int
    write_seconds: float
    dry_runs: int
    pen_moves: int
    refused: int
    faults: int


class ActivitySummaryOut(BaseModel):
    real: ActivityTotalOut
    by_day: list[ActivityDayOut]


class ActivityOut(BaseModel):
    since: date
    until: date
    summary: ActivitySummaryOut = Field(description="REAL motion only, over the whole window (not just this page)")
    items: list[ActivityItemOut]
    total: int
    page: int
    page_size: int


class RunCloseOrphanIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)]


class RunOut(_ORM):
    id: int
    run_id: str
    job_id: int
    robot_id: int
    mode: str
    dry_run: bool
    started_at: datetime
    ended_at: datetime | None
    result: str | None
    completed_strokes: int
    total_strokes: int
    plan_digest: str | None
    authorized_by: int | None
    authorized_at: datetime | None
    agent_version: str | None
    robot_info: dict[str, Any] | None
    summary: dict[str, Any] | None


class AlertRaiseIn(BaseModel):
    """The agent only names the alert. Level, sentence and action come from the catalogue, never from the agent."""
    robot_id: int
    code: Annotated[str, StringConstraints(min_length=3, max_length=40)]
    job_id: int | None = None
    run_id: Annotated[str, StringConstraints(max_length=40)] | None = Field(default=None, description="the agent's run_id string")
    details: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _size(self) -> "AlertRaiseIn":
        _bounded(self.details)
        return self


class AlertOut(_ORM):
    id: int
    robot_id: int
    robot_code: str = ""
    job_id: int | None
    run_id: int | None
    code: str
    level: int
    title_vi: str
    action_vi: str
    estop_advised: bool
    details: dict[str, Any] | None
    occurrences: int
    raised_at: datetime
    last_raised_at: datetime
    emailed_at: datetime | None
    acknowledged_by: int | None
    acknowledged_at: datetime | None
    resolved_by: int | None
    resolved_at: datetime | None
    resolution_note: str | None


class AlertResolveIn(BaseModel):
    note: Annotated[str, StringConstraints(min_length=3, max_length=500)]


class HeartbeatIn(BaseModel):
    mode: Mode
    controller_version: Short | None = None
    firmware_version: Short | None = None
    sdk_version: Short | None = None
    agent_version: Short | None = None


class GripperCalibrationIn(BaseModel):
    """The profile exactly as the workstation saved it (robot_agent `CalibrationProfile.as_dict()`)."""
    profile: dict[str, Any] = Field(description="{device_id, version, points [[signal, mN]...], rest_noise, method, quality, "
                                                "reference, firmware, sensor_model, gripper_id, calibrated_at}")


class GripperCalibrationOut(_ORM):
    id: int
    robot_id: int
    device_id: str
    version: str
    firmware: str | None
    sensor_model: str | None
    gripper_id: str | None
    method: str
    profile: dict[str, Any]
    quality: dict[str, Any]
    max_force_n: float
    reference: str
    is_active: bool
    retired_at: datetime | None
    retired_reason: str | None
    calibrated_by: int
    calibrated_at: datetime
    created_at: datetime


class CatalogOut(_ORM):
    code: str
    level: int
    title_vi: str
    action_vi: str
    estop_advised: bool
    notify_roles: list[str]
    send_email: bool
    threshold: dict[str, Any] | None
    is_active: bool
    updated_at: datetime


class CatalogPatch(BaseModel):
    """The Manager changes wording, who is told, e-mail on/off, thresholds and on/off. The level never changes."""
    title_vi: Annotated[str, StringConstraints(min_length=3, max_length=300)] | None = None
    action_vi: Annotated[str, StringConstraints(min_length=3, max_length=600)] | None = None
    notify_roles: list[Literal["TECHNICAL_STAFF", "MANAGER", "STAFF"]] | None = None
    send_email: bool | None = None
    threshold: dict[str, Any] | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _size(self) -> "CatalogPatch":
        _bounded(self.threshold, 2000)
        return self


class RobotStatusOut(BaseModel):
    robot_id: int
    robot_code: str
    state: Literal["OFFLINE", "IDLE", "PREPARING", "WRITING", "PAUSED_SAFE", "DANGER"]
    headline_vi: str
    level: int = Field(description="Highest open alert level (1 when none).")
    mode: str | None
    connection_state: str
    last_seen_at: datetime | None
    seconds_since_seen: float | None
    controller_version: str | None
    firmware_version: str | None
    sdk_version: str | None
    agent_version: str | None
    job_id: int | None
    job_status: str | None
    open_run: RunOut | None
    open_alerts: list[AlertOut]
    calibration_age_minutes: float | None
    robot_status: str = Field(default="AVAILABLE", description="Manager's status: AVAILABLE | BUSY | MAINTENANCE | BROKEN.")
    station: str | None = None
    is_simulated: bool = False
    supported_pen_categories: list[str] | None = None
    technician_id: int | None = Field(default=None, description="Technical Staff the robot is given to (0032).")
    active: bool = Field(default=False, description="Working now: a run is open or its job is WRITING / PAUSED.")
    enabled_modes: list[str] = Field(default=[], description="Modes the online agent allows (MOCK / SIM / REAL); [] when offline.")
    agent_busy: bool = Field(default=False, description="The online agent is executing a command.")
    real_enabled: dict | None = Field(default=None, description=(
        "REAL switch set at the workstation (desktop button or CLI; never by a backend command): "
        "{job_id, expires_at (unix s), enabled_by, waive_dry_run}; null when off, expired or offline."))


class MyRobotsOut(BaseModel):
    total: int = Field(description="Robots given to me.")
    online: int = Field(description="Of those, how many have their Robot Agent connected (heartbeat within 15 s).")
    active: int = Field(description="Of those, how many are working now.")
    robots: list[RobotStatusOut]


class ChooseRobotIn(BaseModel):
    robot_id: int


class HealthOut(BaseModel):
    robot: RobotStatusOut
    since: datetime
    runs_by_result: dict[str, int]
    runs_by_mode: dict[str, int]
    run_seconds: float
    safety_stops: int
    alerts_by_level: dict[str, int]
    in_band_pct_avg: float | None
    open_incidents: int
    unresolved_red: int


class ComplianceStep(BaseModel):
    key: str
    label_vi: str
    status: Literal["PASS", "FAIL", "PENDING", "NOT_APPLICABLE"]
    at: datetime | None = None
    detail: str | None = None


class ComplianceOut(BaseModel):
    job_id: int
    order_code: str
    robot_code: str
    job_status: str
    steps: list[ComplianceStep]
    exceptions: list[str]
    followed_process: bool


# ---------------------------------------------------------------- charts (owner request 2026-11-27)
class ChartRuns(BaseModel):
    total: int
    done: int = Field(description="DONE + DRY_RUN_DONE")
    by_result: dict[str, int]


class ChartStrokes(BaseModel):
    written: int = Field(description="PROGRESS events = strokes the robot reported written")
    completed: int = Field(description="Sum of completed_strokes over real (not dry) runs")
    planned: int = Field(description="Sum of total_strokes over real (not dry) runs")


class ChartCommandKind(BaseModel):
    kind: str
    done: int
    failed: int
    total: int


class ChartCommands(BaseModel):
    total: int
    done: int
    failed: int
    by_kind: list[ChartCommandKind]


class ChartAlertCode(BaseModel):
    code: str
    title_vi: str
    level: int
    count: int


class ChartAlertItem(BaseModel):
    id: int
    robot_id: int
    robot_code: str
    code: str
    level: int
    title_vi: str
    occurrences: int
    raised_at: datetime
    acknowledged: bool
    resolved: bool


class ChartAlerts(BaseModel):
    total: int
    open: int
    resolved: int
    by_level: dict[str, int]
    top_codes: list[ChartAlertCode]
    items: list[ChartAlertItem] = Field(description="Newest first, at most 200")


class ChartDay(BaseModel):
    date: str
    runs: dict[str, int]
    strokes: int
    alerts: dict[str, int]


class ChartSlots(BaseModel):
    strokes: list[int] = Field(description="144 ten-minute slots of today (local time), index 0 = 00:00")
    commands_done: list[int]
    commands_failed: list[int]


class ChartsOut(BaseModel):
    scope: Literal["ALL", "MINE"]
    robot_id: int | None
    days: int
    tz: str
    since: datetime
    today: str
    slot_minutes: int
    now_slot: int
    runs: ChartRuns
    strokes: ChartStrokes
    commands: ChartCommands
    alerts: ChartAlerts
    daily: list[ChartDay] = Field(description="One entry per day, oldest first")
    today_slots: ChartSlots
