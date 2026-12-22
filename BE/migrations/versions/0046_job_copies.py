"""How many copies a production job writes, and how many of them failed QC (owner 2026-12-22): when 3 of 100 copies are bad,
only those 3 are written again, not the whole order.

* `production_jobs.copies`: copies this job writes. NULL = a job from before this column, the whole order (`orders.quantity`).
* `production_jobs.copies_rejected`: copies the technician's QC rejected; the next job of the order writes that many.
  NULL = no such count (never failed QC, an older job, or the customer asked for the rewrite): the whole order again.

Additive, existing rows are not touched. Rollback: `alembic downgrade 0045` (drops the two columns).

Revision ID: 0046
Revises: 0045
"""
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("""ALTER TABLE production_jobs
        ADD COLUMN IF NOT EXISTS copies INTEGER,
        ADD COLUMN IF NOT EXISTS copies_rejected INTEGER,
        ADD CONSTRAINT chk_job_copies CHECK (copies >= 1),
        ADD CONSTRAINT chk_job_copies_rejected CHECK (copies_rejected >= 1 AND (copies IS NULL OR copies_rejected <= copies))""")
    conn.exec_driver_sql("COMMENT ON COLUMN production_jobs.copies IS 'Copies this job writes; NULL = the whole order'")
    conn.exec_driver_sql("COMMENT ON COLUMN production_jobs.copies_rejected IS "
                         "'Copies rejected by the technician QC, written again by the next job; NULL = no count'")


def downgrade() -> None:
    op.get_bind().exec_driver_sql("""ALTER TABLE production_jobs DROP CONSTRAINT IF EXISTS chk_job_copies_rejected,
        DROP CONSTRAINT IF EXISTS chk_job_copies, DROP COLUMN IF EXISTS copies_rejected, DROP COLUMN IF EXISTS copies""")
