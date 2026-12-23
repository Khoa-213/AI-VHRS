"""Stroke order found by InkSight on the GPU machine (owner request 2026-12-23): the queue and the machines that serve it.

* `writing_orders`: one job per saved sketch version (and per model revision): which strokes of each word are written first
  and which way. A worker on another machine takes a job, holds it by a lease and sends the answer back; the backend checks
  the answer before it is kept (services/writing_order.py). `result` holds stroke ids only, never coordinates.
  `source_sha256` = `sketches.content_hash` of the version the job was made for. It is part of the key together with the
  sketch: two orders with the same text can have the same hash, and cancelling one must not cancel the other.
  `applied_sketch_id` / `adopted_sketch_id`: the version made from the answer (level 1 on finalize / level 2 by the Staff).
* `stroke_workers`: when each machine was last heard from, so that finalizing never waits for a machine that is off.
* `sketch_regions.source` may also be 'AI' (level 2: strokes drawn by InkSight that the Staff chose). Only widens the check.

Additive: no existing row changes. Rollback: `alembic downgrade 0046` (drops both tables; refused by Postgres while a
region with source 'AI' exists, which is the safe outcome).

Revision ID: 0047
Revises: 0046
"""
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

UPGRADE = [
    "SET LOCAL lock_timeout = '10s'",
    """CREATE TABLE IF NOT EXISTS writing_orders (
         id BIGSERIAL PRIMARY KEY,
         sketch_id BIGINT NOT NULL REFERENCES sketches(id) ON DELETE CASCADE,
         source_sha256 VARCHAR(64) NOT NULL,
         model_name VARCHAR(80) NOT NULL,
         model_revision VARCHAR(64) NOT NULL,
         status VARCHAR(10) NOT NULL DEFAULT 'PENDING',
         attempts INTEGER NOT NULL DEFAULT 0,
         worker_name VARCHAR(80),
         lease_token VARCHAR(64),
         lease_until TIMESTAMPTZ,
         result JSONB,
         ink_uri TEXT,
         stats JSONB,
         error TEXT,
         applied_sketch_id BIGINT REFERENCES sketches(id) ON DELETE SET NULL,
         adopted_sketch_id BIGINT REFERENCES sketches(id) ON DELETE SET NULL,
         queued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
         started_at TIMESTAMPTZ,
         finished_at TIMESTAMPTZ,
         created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
         CONSTRAINT writing_orders_status_check CHECK (status IN ('PENDING', 'RUNNING', 'READY', 'FAILED', 'CANCELLED')),
         CONSTRAINT uq_writing_order_source UNIQUE (sketch_id, source_sha256, model_revision)
       )""",
    "CREATE INDEX IF NOT EXISTS ix_writing_orders_queue ON writing_orders (status, queued_at)",
    "CREATE INDEX IF NOT EXISTS ix_writing_orders_applied ON writing_orders (applied_sketch_id) WHERE applied_sketch_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_writing_orders_adopted ON writing_orders (adopted_sketch_id) WHERE adopted_sketch_id IS NOT NULL",
    """CREATE TABLE IF NOT EXISTS stroke_workers (
         name VARCHAR(80) PRIMARY KEY,
         model_revision VARCHAR(64) NOT NULL,
         device VARCHAR(80),
         first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
         last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
       )""",
    "ALTER TABLE writing_orders ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE stroke_workers ENABLE ROW LEVEL SECURITY",
    "COMMENT ON TABLE writing_orders IS 'Jobs for the GPU machine: the order and direction a person writes the strokes of a "
    "sketch version in (InkSight); the answer names strokes by id and holds no coordinates'",
    "COMMENT ON TABLE stroke_workers IS 'GPU machines that take writing_orders jobs and when each was last heard from'",
    "ALTER TABLE sketch_regions DROP CONSTRAINT IF EXISTS sketch_regions_source_check",
    "ALTER TABLE sketch_regions ADD CONSTRAINT sketch_regions_source_check "
    "CHECK (source IN ('AUTO', 'STAFF', 'CUSTOMER', 'AI'))",
]

DOWNGRADE = [
    "SET LOCAL lock_timeout = '10s'",
    "ALTER TABLE sketch_regions DROP CONSTRAINT IF EXISTS sketch_regions_source_check",
    "ALTER TABLE sketch_regions ADD CONSTRAINT sketch_regions_source_check CHECK (source IN ('AUTO', 'STAFF', 'CUSTOMER'))",
    "DROP TABLE IF EXISTS stroke_workers",
    "DROP TABLE IF EXISTS writing_orders",
]


def upgrade() -> None:
    conn = op.get_bind()
    for stmt in UPGRADE:
        conn.exec_driver_sql(stmt)


def downgrade() -> None:
    conn = op.get_bind()
    for stmt in DOWNGRADE:
        conn.exec_driver_sql(stmt)
