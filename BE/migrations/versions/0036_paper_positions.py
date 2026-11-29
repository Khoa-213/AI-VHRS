"""Saved paper positions (owner request 2026-11-29): where each paper type lies on each robot's table.

Until now the corners of the sheet were measured again for every job (`calibrations`, one row per job): nothing was kept
per paper, so an order on another paper size meant measuring from scratch or re-using a file measured on another sheet.

* `paper_positions`: for one robot and one paper type, the measured corners (`probe_points`, robot base frame, mm; P0
  top-left, P1 top-right, P2 bottom-left, then check points) and the motion / workspace block that goes with them
  (`frame_transform`, the same shape as `calibrations.frame_transform`). The technician measures a paper once; the job
  of any order on that paper then takes these coordinates as its calibration.
* One row per robot and paper is in use (`is_active`); measuring again retires the old row and adds a new one, so what
  a past job was calibrated with can still be looked up.

Additive: one new table, no existing row changes. Rollback: `alembic downgrade 0035` (drops the table).

Revision ID: 0036
Revises: 0035
"""
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

UPGRADE = [
    """CREATE TABLE IF NOT EXISTS paper_positions (
        id               BIGSERIAL PRIMARY KEY,
        robot_id         BIGINT NOT NULL REFERENCES robots(id) ON DELETE CASCADE,
        paper_type_id    BIGINT NOT NULL REFERENCES paper_types(id) ON DELETE CASCADE,
        probe_points     JSONB NOT NULL,
        frame_transform  JSONB,
        note             TEXT,
        is_active        BOOLEAN NOT NULL DEFAULT TRUE,
        measured_by      BIGINT REFERENCES accounts(id) ON DELETE SET NULL,
        created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
        retired_by       BIGINT REFERENCES accounts(id) ON DELETE SET NULL,
        retired_at       TIMESTAMPTZ,
        CONSTRAINT chk_paper_position_points CHECK (jsonb_typeof(probe_points) = 'array' AND jsonb_array_length(probe_points) >= 4),
        CONSTRAINT chk_paper_position_retired CHECK (is_active = (retired_at IS NULL))
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_positions_in_use ON paper_positions (robot_id, paper_type_id) WHERE is_active",
    "CREATE INDEX IF NOT EXISTS ix_paper_positions_robot ON paper_positions (robot_id, created_at DESC)",
    "ALTER TABLE paper_positions ENABLE ROW LEVEL SECURITY",
    "COMMENT ON TABLE paper_positions IS 'Measured position of one paper type on one robot table; a job on that paper takes it as its calibration'",
    "COMMENT ON COLUMN paper_positions.probe_points IS '[{x,y,z}] in the robot base frame, mm: P0 top-left, P1 top-right, P2 bottom-left, then check points'",
    "COMMENT ON COLUMN paper_positions.frame_transform IS 'Motion and workspace block sent with the calibration (schema vhrs-motion/1); NULL = none saved'",
    "COMMENT ON COLUMN paper_positions.is_active IS 'The row in use for this robot and paper; measuring again or retiring sets it to false'",
]
DOWNGRADE = ["DROP TABLE IF EXISTS paper_positions"]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
