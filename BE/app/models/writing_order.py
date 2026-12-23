"""ORM mapping of the stroke order queue (migration 0047, services/writing_order.py)."""
import enum
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, FetchedValue, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class WritingOrderStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    READY = "READY"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class WritingOrder(Base):
    """One job: the order and direction of the strokes of one sketch version, found by InkSight on the GPU machine."""
    __tablename__ = "writing_orders"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    sketch_id: Mapped[int] = mapped_column(ForeignKey("sketches.id"))
    source_sha256: Mapped[str] = mapped_column(String(64))               # sketches.content_hash of that version
    model_name: Mapped[str] = mapped_column(String(80))
    model_revision: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    worker_name: Mapped[str | None] = mapped_column(String(80))
    lease_token: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))    # checked answer: stroke ids only
    ink_uri: Mapped[str | None] = mapped_column(Text)                    # level 2: storage path of InkSight's own strokes
    stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(Text)
    applied_sketch_id: Mapped[int | None] = mapped_column(ForeignKey("sketches.id"))    # version made from `result`
    adopted_sketch_id: Mapped[int | None] = mapped_column(ForeignKey("sketches.id"))    # level 2: version the Staff chose
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class StrokeWorker(Base):
    __tablename__ = "stroke_workers"
    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    model_revision: Mapped[str] = mapped_column(String(64))
    device: Mapped[str | None] = mapped_column(String(80))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
