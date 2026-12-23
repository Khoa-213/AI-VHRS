"""ORM mapping for payments, robots and production jobs (existing tables; schema owned by SQL migrations).

Only the columns the web/API side reads or writes are mapped. The Technical Staff phase (4a) adds the job's package,
simulation and progress columns plus Calibration, JobEvent and Incident. No schema change.
"""
import enum
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (BigInteger, Boolean, DateTime, Enum, FetchedValue, ForeignKey, Integer, Numeric, String, Text,
                        text)
from sqlalchemy.dialects.postgresql import ARRAY, ENUM, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base
from app.models.catalog import PaperSize


class PaymentType(str, enum.Enum):
    DEPOSIT = "DEPOSIT"
    FINAL = "FINAL"
    SHIPPING = "SHIPPING"
    REFUND = "REFUND"


class PaymentStatus(str, enum.Enum):
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class PaymentGateway(str, enum.Enum):
    VNPAY = "VNPAY"
    MOMO = "MOMO"
    PAYOS = "PAYOS"


class RobotStatus(str, enum.Enum):
    AVAILABLE = "AVAILABLE"
    BUSY = "BUSY"
    MAINTENANCE = "MAINTENANCE"
    BROKEN = "BROKEN"


class JobStatus(str, enum.Enum):
    SCHEDULED = "SCHEDULED"
    PREPARING = "PREPARING"
    WRITING = "WRITING"
    PAUSED = "PAUSED"
    WRITTEN = "WRITTEN"
    PHOTO_UPLOADED = "PHOTO_UPLOADED"
    DONE = "DONE"
    FAILED = "FAILED"
    REWRITE_REQUIRED = "REWRITE_REQUIRED"
    CANCELLED = "CANCELLED"


class JobEventType(str, enum.Enum):
    DOWNLOADED = "DOWNLOADED"
    HASH_MISMATCH = "HASH_MISMATCH"
    CALIBRATED = "CALIBRATED"
    SIMULATED = "SIMULATED"
    START = "START"
    PROGRESS = "PROGRESS"
    PAUSE = "PAUSE"
    RESUME = "RESUME"
    ESTOP = "ESTOP"
    OVER_FORCE = "OVER_FORCE"
    STROKE_LOST = "STROKE_LOST"
    SENSOR_LOST = "SENSOR_LOST"
    INCIDENT = "INCIDENT"
    WRITTEN = "WRITTEN"
    FORCE_SUMMARY = "FORCE_SUMMARY"


class PhotoKind(str, enum.Enum):
    OVERALL = "OVERALL"
    CLOSE_UP = "CLOSE_UP"
    OTHER = "OTHER"


class QcResult(str, enum.Enum):
    PASS = "PASS"
    FAIL = "FAIL"


class IncidentType(str, enum.Enum):
    ROBOT = "ROBOT"
    MATERIAL = "MATERIAL"
    FORCE_MODULE = "FORCE_MODULE"
    OTHER = "OTHER"


class Carrier(str, enum.Enum):
    GHN = "GHN"
    GHTK = "GHTK"


class ShipmentStatus(str, enum.Enum):
    CREATED = "CREATED"
    PICKED_UP = "PICKED_UP"
    DELIVERING = "DELIVERING"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    RETURNED = "RETURNED"
    CANCELLED = "CANCELLED"


# Statuses in which a job occupies its robot / technician (mirrors the EXCLUDE constraint ex_job_robot_overlap).
ACTIVE_JOB_STATUSES = (JobStatus.SCHEDULED, JobStatus.PREPARING, JobStatus.WRITING, JobStatus.PAUSED)


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    type: Mapped[PaymentType] = mapped_column(Enum(PaymentType, name="payment_type", create_type=False))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    deposit_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    gateway: Mapped[PaymentGateway] = mapped_column(Enum(PaymentGateway, name="payment_gateway", create_type=False))
    gateway_txn_id: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, name="payment_status", create_type=False), default=PaymentStatus.PENDING)
    refund_of_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))
    refund_reason: Mapped[str | None] = mapped_column(Text)
    confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))     # Staff who confirmed a refund (UC-28)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    gateway_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue(),
                                                 server_onupdate=FetchedValue())


class Robot(Base):
    __tablename__ = "robots"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(30))
    robot_type: Mapped[str] = mapped_column(String(50), default="FAIRINO_FR3")
    station: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[RobotStatus] = mapped_column(
        Enum(RobotStatus, name="robot_status", create_type=False), default=RobotStatus.AVAILABLE)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    supported_pen_categories: Mapped[list[str] | None] = mapped_column(
        ARRAY(ENUM("BALLPOINT", "GEL", "FINELINER", "FOUNTAIN", "BRUSH", "MARKER", name="pen_category",
                   create_type=False)))
    note: Mapped[str | None] = mapped_column(Text)
    # robot operations (migration 0008): what the Robot Agent last reported
    controller_version: Mapped[str | None] = mapped_column(String(60))
    firmware_version: Mapped[str | None] = mapped_column(String(80))
    sdk_version: Mapped[str | None] = mapped_column(String(60))
    agent_version: Mapped[str | None] = mapped_column(String(30))
    connection_state: Mapped[str] = mapped_column(String(10), default="UNKNOWN", server_default="UNKNOWN")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_mode: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue(),
                                                 server_onupdate=FetchedValue())


class TechnicianRobot(Base):
    """Fixed robot assignment (migration 0032): a robot belongs to at most one Technical Staff, set by the Manager."""
    __tablename__ = "technician_robots"
    robot_id: Mapped[int] = mapped_column(ForeignKey("robots.id"), primary_key=True)
    technician_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    assigned_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class ProductionJob(Base):
    __tablename__ = "production_jobs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    sketch_id: Mapped[int] = mapped_column(ForeignKey("sketches.id"))
    robot_id: Mapped[int | None] = mapped_column(ForeignKey("robots.id"))     # NULL until the technician picks a robot (0032)
    technician_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    scheduled_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    status: Mapped[JobStatus] = mapped_column(Enum(JobStatus, name="job_status", create_type=False),
                                              default=JobStatus.SCHEDULED)
    is_rewrite: Mapped[bool] = mapped_column(Boolean, default=False)
    copies: Mapped[int | None] = mapped_column(Integer)             # 0046: copies this job writes; NULL = the whole order
    copies_rejected: Mapped[int | None] = mapped_column(Integer)    # 0046: copies the QC rejected; NULL = no count
    slot_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    slot_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    estimated_duration_min: Mapped[int] = mapped_column(Integer)
    package_uri: Mapped[str | None] = mapped_column(Text)               # storage path of the approved trajectory JSON
    package_hash: Mapped[str | None] = mapped_column(String(64))        # SHA-256 of that file (FR-38)
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("production_snapshots.id"))   # U1; NULL = legacy job
    packaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    simulation_passed: Mapped[bool | None] = mapped_column(Boolean)    # FR-45; DB refuses WRITING unless TRUE
    simulation_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    progress_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 0048: the slot is enforced (services/slot_guard.py)
    start_exception: Mapped[dict[str, Any] | None] = mapped_column(JSONB)       # started early / out of order, with the reason
    late_reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    late_alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    missed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    overrun_alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue(),
                                                 server_onupdate=FetchedValue())


class ProductionSnapshot(Base):
    """Signed, immutable production package (upgrade U1, migration 0016). Only revoked_at / revoked_reason may change, once."""
    __tablename__ = "production_snapshots"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    package_id: Mapped[str] = mapped_column(UUID(as_uuid=False))
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    sketch_id: Mapped[int] = mapped_column(ForeignKey("sketches.id"))
    quotation_id: Mapped[int | None] = mapped_column(ForeignKey("quotations.id"))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))
    schema_version: Mapped[str] = mapped_column(String(40))
    payload: Mapped[str] = mapped_column(Text)              # the exact canonical text that was signed
    payload_sha256: Mapped[str] = mapped_column(String(64))
    signature: Mapped[str] = mapped_column(Text)
    key_id: Mapped[str] = mapped_column(String(40))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(Text)


class ProductCertificate(Base):
    """U8 (migration 0020): the verification code the robot writes on the sheet and the certificate card links to."""
    __tablename__ = "product_certificates"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    code: Mapped[str] = mapped_column(String(9))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class Calibration(Base):
    """Paper / force calibration of one job (FR-44, BR-19). A new valid record supersedes the older ones."""
    __tablename__ = "calibrations"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("production_jobs.id"))
    robot_id: Mapped[int] = mapped_column(ForeignKey("robots.id"))
    technician_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    paper_type_id: Mapped[int | None] = mapped_column(ForeignKey("paper_types.id"))
    pen_type_id: Mapped[int | None] = mapped_column(ForeignKey("pen_types.id"))
    checklist: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    force_zero_offset: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    probe_points: Mapped[Any] = mapped_column(JSONB)
    frame_transform: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    height_map: Mapped[Any | None] = mapped_column(JSONB)
    force_curve: Mapped[Any | None] = mapped_column(JSONB)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class PaperPosition(Base):
    """0036/0037: where sheets of one size (A4 / A5 / A6) lie on one robot's table (measured corners + the motion / workspace
    block). The row with `is_active` is the one a job on a paper of that size takes as its calibration; measuring again
    retires it and adds a new row. `paper_type_id` is only the paper picked when measuring, if any."""
    __tablename__ = "paper_positions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    robot_id: Mapped[int] = mapped_column(ForeignKey("robots.id"))
    paper_size: Mapped[PaperSize] = mapped_column(Enum(PaperSize, name="paper_size", create_type=False))
    sheet: Mapped[str] = mapped_column(String(16))     # 0040: "A4" / "A5" / "A6" or "WxH" mm; one in use per robot + sheet
    paper_type_id: Mapped[int | None] = mapped_column(ForeignKey("paper_types.id"))
    probe_points: Mapped[Any] = mapped_column(JSONB)                    # 0038: the fitted rectangle (fit_sheet)
    measured_points: Mapped[Any | None] = mapped_column(JSONB)          # 0038: the corners as measured; NULL before 0038
    frame_transform: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    measured_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    retired_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Incident(Base):
    """Robot / material / force-module incident (FR-48, UC-37). Photos belong to a later step; the column stays empty."""
    __tablename__ = "incidents"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("production_jobs.id"))
    robot_id: Mapped[int | None] = mapped_column(ForeignKey("robots.id"))
    reported_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    type: Mapped[IncidentType] = mapped_column(Enum(IncidentType, name="incident_type", create_type=False))
    description: Mapped[str] = mapped_column(Text)
    photo_urls: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    robot_status_after: Mapped[RobotStatus | None] = mapped_column(Enum(RobotStatus, name="robot_status", create_type=False))
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class JobEvent(Base):
    """Append-only log of what happened to a job (FR-47, FR-48). actor_id NULL = Robot Agent / IoT device."""
    __tablename__ = "job_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("production_jobs.id"))
    event_type: Mapped[JobEventType] = mapped_column(Enum(JobEventType, name="job_event_type", create_type=False))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"))
    stroke_index: Mapped[int | None] = mapped_column(Integer)
    force_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class ProductPhoto(Base):
    """Photo of the written product with the technician's QC verdict (FR-49, BR-21). `url` is the storage path.
    A removed photo keeps its row (`deleted_at`) so the history stays; only live photos count for BR-21."""
    __tablename__ = "product_photos"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    job_id: Mapped[int] = mapped_column(ForeignKey("production_jobs.id"))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    kind: Mapped[PhotoKind] = mapped_column(Enum(PhotoKind, name="photo_kind", create_type=False))
    url: Mapped[str] = mapped_column(Text)
    overlay_url: Mapped[str | None] = mapped_column(Text)
    qc_result: Mapped[QcResult | None] = mapped_column(Enum(QcResult, name="qc_result", create_type=False))
    qc_note: Mapped[str | None] = mapped_column(Text)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class Shipment(Base):
    """One waybill of one order (FR-21..23). A failed or cancelled waybill stays as history; at most one is alive."""
    __tablename__ = "shipments"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    carrier: Mapped[Carrier] = mapped_column(Enum(Carrier, name="carrier", create_type=False))
    service_code: Mapped[str | None] = mapped_column(String(30))
    waybill_code: Mapped[str | None] = mapped_column(String(60))
    fee: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    is_fallback_fee: Mapped[bool] = mapped_column(Boolean, default=False)
    package_type: Mapped[str | None] = mapped_column(String(20))
    weight_g: Mapped[int | None] = mapped_column(Integer)
    to_address: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[ShipmentStatus] = mapped_column(Enum(ShipmentStatus, name="shipment_status", create_type=False),
                                                   default=ShipmentStatus.CREATED)
    carrier_status_raw: Mapped[str | None] = mapped_column(String(60))
    label_url: Mapped[str | None] = mapped_column(Text)               # storage path of the label PDF
    created_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue(),
                                                 server_onupdate=FetchedValue())


# A shipment in one of these still belongs to the order (FAILED may still be delivered by a second attempt).
LIVE_SHIPMENT_STATUSES = (ShipmentStatus.CREATED, ShipmentStatus.PICKED_UP, ShipmentStatus.DELIVERING, ShipmentStatus.FAILED)


class AlertCatalog(Base):
    """The fixed list of robot alerts: level, plain-Vietnamese sentence, action, who is told (migration 0008)."""
    __tablename__ = "alert_catalog"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    level: Mapped[int] = mapped_column(Integer)
    title_vi: Mapped[str] = mapped_column(Text)
    action_vi: Mapped[str] = mapped_column(Text)
    estop_advised: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_roles: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    send_email: Mapped[bool] = mapped_column(Boolean, default=False)
    threshold: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue(),
                                                 server_onupdate=FetchedValue())


class RobotRun(Base):
    """One run of the Robot Agent on a job, dry runs and refused attempts included."""
    __tablename__ = "robot_runs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40))
    job_id: Mapped[int] = mapped_column(ForeignKey("production_jobs.id"))
    robot_id: Mapped[int] = mapped_column(ForeignKey("robots.id"))
    mode: Mapped[str] = mapped_column(String(10))
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(String(20))
    completed_strokes: Mapped[int] = mapped_column(Integer, default=0)
    total_strokes: Mapped[int] = mapped_column(Integer, default=0)
    plan_digest: Mapped[str | None] = mapped_column(String(64))
    authorized_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agent_version: Mapped[str | None] = mapped_column(String(30))
    robot_info: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"))


class RobotAlert(Base):
    """A raised alert. Title and action are copied from the catalogue when raised, so edits never rewrite history."""
    __tablename__ = "robot_alerts"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    robot_id: Mapped[int] = mapped_column(ForeignKey("robots.id"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("production_jobs.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("robot_runs.id"))
    code: Mapped[str] = mapped_column(ForeignKey("alert_catalog.code"))
    level: Mapped[int] = mapped_column(Integer)
    title_vi: Mapped[str] = mapped_column(Text)
    action_vi: Mapped[str] = mapped_column(Text)
    estop_advised: Mapped[bool] = mapped_column(Boolean, default=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    raised_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    last_raised_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_note: Mapped[str | None] = mapped_column(Text)


class GripperCalibration(Base):
    """0045: one calibration of the Hall force sensor on a robot's gripper (signal -> mN), measured at the workstation against
    a reference force. At most one active row per robot. A run names the profile it used in `robot_runs.summary.gripper`."""
    __tablename__ = "gripper_calibrations"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    robot_id: Mapped[int] = mapped_column(ForeignKey("robots.id"))
    device_id: Mapped[str] = mapped_column(String(40))
    version: Mapped[str] = mapped_column(String(20))
    firmware: Mapped[str | None] = mapped_column(String(30))
    sensor_model: Mapped[str | None] = mapped_column(String(80))
    gripper_id: Mapped[str | None] = mapped_column(String(80))
    method: Mapped[str] = mapped_column(String(30))
    profile: Mapped[dict[str, Any]] = mapped_column(JSONB)
    quality: Mapped[dict[str, Any]] = mapped_column(JSONB)
    max_force_n: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    reference: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_reason: Mapped[str | None] = mapped_column(Text)
    calibrated_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    calibrated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class RobotAgent(Base):
    """The credential of the Robot Agent that sits next to one robot (migration 0010). Only the key's SHA-256 is stored."""
    __tablename__ = "robot_agents"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    robot_id: Mapped[int] = mapped_column(ForeignKey("robots.id"))
    key_hash: Mapped[str] = mapped_column(String(64))
    key_prefix: Mapped[str] = mapped_column(String(12))
    created_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # migration 0012: MANAGER = long-lived key issued by a Manager; SESSION = short-lived key of one technician's app instance
    kind: Mapped[str] = mapped_column(String(8), default="MANAGER", server_default="MANAGER")
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    instance_id: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # migration 0035 (D03 / 1a): the login session that asked for this SESSION key; REAL motion commands come from it only
    auth_session_id: Mapped[Any | None] = mapped_column(UUID(as_uuid=True))


class RobotCommand(Base):
    """A durable request to the agent. PENDING until pulled, never replayed after `expires_at`."""
    __tablename__ = "robot_commands"
    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    robot_id: Mapped[int] = mapped_column(ForeignKey("robots.id"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("production_jobs.id"))
    kind: Mapped[str] = mapped_column(String(20))
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(10), default="PENDING")
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class QualityEvaluation(Base):
    """Service G result for one product photo (migration 0011). Advisory: the technician's QC verdict is the decision."""
    __tablename__ = "quality_evaluations"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("product_photos.id"))
    job_id: Mapped[int] = mapped_column(ForeignKey("production_jobs.id"))
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    sketch_id: Mapped[int | None] = mapped_column(ForeignKey("sketches.id"))
    page_no: Mapped[int] = mapped_column(Integer, default=1)
    method: Mapped[str] = mapped_column(String(30))
    verdict: Mapped[str] = mapped_column(String(14))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    overlay_path: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
