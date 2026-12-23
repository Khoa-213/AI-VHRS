"""The slot of a production job is enforced (owner 2026-12-23, "đợt 1"): what the schedule watch and the start check remember.

* `production_jobs.start_exception`: why a job was started off its schedule (too early, or before an earlier job of the same
  robot): kinds, the technician's reason, the slot the Manager had planned. NULL = started as planned (or not started).
* `late_reminded_at` / `late_alerted_at`: when the technician / the Manager was told that the job had not started.
* `missed_at`: when the watch recorded that the slot passed without a start; the Manager must reschedule the job.
* `overrun_alerted_at`: when the Manager was told that a running job passes the end of its slot.

Additive, existing rows are not touched. Rollback: `alembic downgrade 0047` (drops the columns).

Revision ID: 0048
Revises: 0047
"""
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("""ALTER TABLE production_jobs
        ADD COLUMN IF NOT EXISTS start_exception JSONB,
        ADD COLUMN IF NOT EXISTS late_reminded_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS late_alerted_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS missed_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS overrun_alerted_at TIMESTAMPTZ""")
    conn.exec_driver_sql("COMMENT ON COLUMN production_jobs.start_exception IS "
                         "'Started off schedule: kinds, reason, planned slot; NULL = as planned'")
    conn.exec_driver_sql("COMMENT ON COLUMN production_jobs.missed_at IS "
                         "'The slot passed without a start; the Manager must reschedule'")


def downgrade() -> None:
    op.get_bind().exec_driver_sql("""ALTER TABLE production_jobs DROP COLUMN IF EXISTS overrun_alerted_at,
        DROP COLUMN IF EXISTS missed_at, DROP COLUMN IF EXISTS late_alerted_at, DROP COLUMN IF EXISTS late_reminded_at,
        DROP COLUMN IF EXISTS start_exception""")
