"""Saved paper positions belong to a paper SIZE, not a paper type (owner request 2026-11-29, follows 0036).

Where a sheet lies on the table depends on its size and the stops it is pushed against, not on the brand of the paper.
With 0036 every A4 paper type had to be measured on its own. Now a robot has at most one position in use per size (A4,
A5, A6): measured once, taken by the job of any order whose paper has that size. A size can be measured before any paper
type of that size is on sale.

* `paper_positions.paper_size` (the existing `paper_size` enum): the size the corners were measured for. Filled from the
  paper type of the rows 0036 wrote; NOT NULL after that.
* `paper_positions.paper_type_id` becomes optional: kept when the client still sends a paper type (it is turned into its
  size), NULL when a size is measured directly.
* The "one in use" rule moves from (robot, paper type) to (robot, size). If a robot had positions in use for two paper
  types of the same size, the newest stays in use and the others are retired (`retired_at` set, row kept).

No row is deleted and no value of an existing column changes, except `is_active` / `retired_at` on such duplicates
(none on Supabase when this was written: the table was empty). Rollback: `alembic downgrade 0036` restores the old
index and NOT NULL; it first deletes the rows that have no paper type (measured by size only), which 0036 cannot hold.

Revision ID: 0037
Revises: 0036
"""
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE paper_positions ADD COLUMN IF NOT EXISTS paper_size public.paper_size",
    """UPDATE paper_positions p SET paper_size = t.size FROM paper_types t
       WHERE t.id = p.paper_type_id AND p.paper_size IS NULL""",
    # Two positions in use for one robot and one size: keep the newest.
    """UPDATE paper_positions p SET is_active = FALSE, retired_at = now()
       WHERE p.is_active AND EXISTS (
           SELECT 1 FROM paper_positions q
           WHERE q.robot_id = p.robot_id AND q.paper_size = p.paper_size AND q.is_active
             AND (q.created_at, q.id) > (p.created_at, p.id))""",
    "ALTER TABLE paper_positions ALTER COLUMN paper_size SET NOT NULL",
    "ALTER TABLE paper_positions ALTER COLUMN paper_type_id DROP NOT NULL",
    "DROP INDEX IF EXISTS uq_paper_positions_in_use",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_positions_size_in_use ON paper_positions (robot_id, paper_size) WHERE is_active",
    "COMMENT ON TABLE paper_positions IS 'Measured position of one paper size on one robot table; a job on a paper of that size takes it as its calibration'",
    "COMMENT ON COLUMN paper_positions.paper_size IS 'Sheet size the corners were measured for (A4/A5/A6); one row in use per robot and size'",
    "COMMENT ON COLUMN paper_positions.paper_type_id IS 'Paper type the technician picked when measuring, if any (informational since 0037)'",
    "COMMENT ON COLUMN paper_positions.is_active IS 'The row in use for this robot and size; measuring again or retiring sets it to false'",
]
DOWNGRADE = [
    "DROP INDEX IF EXISTS uq_paper_positions_size_in_use",
    "DELETE FROM paper_positions WHERE paper_type_id IS NULL",
    "ALTER TABLE paper_positions ALTER COLUMN paper_type_id SET NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_positions_in_use ON paper_positions (robot_id, paper_type_id) WHERE is_active",
    "ALTER TABLE paper_positions DROP COLUMN IF EXISTS paper_size",
    "COMMENT ON TABLE paper_positions IS 'Measured position of one paper type on one robot table; a job on that paper takes it as its calibration'",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
