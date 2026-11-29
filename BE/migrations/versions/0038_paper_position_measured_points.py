"""Saved paper positions keep the corners as measured beside the corrected ones (owner request 2026-11-29, follows 0037).

Corners measured by hand are 1-3 mm off and do not form a rectangle. From now on a saved position stores, in
`probe_points`, the rectangle of the sheet's real size that fits the four measured corners best
(`motion.frame.fit_sheet`); the corners as the technician measured them go to the new column, so the correction can be
checked or redone later.

* `paper_positions.measured_points` JSONB, NULL: the corners as measured. NULL on rows saved before this (their
  `probe_points` are the measured corners, uncorrected).

Only adds a column. Rollback: `alembic downgrade 0037` drops it (the corrected `probe_points` stay).

Revision ID: 0038
Revises: 0037
"""
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE paper_positions ADD COLUMN IF NOT EXISTS measured_points JSONB",
    "COMMENT ON COLUMN paper_positions.measured_points IS 'Corners as measured; probe_points holds the sheet-sized rectangle fitted to them (NULL = saved before 0038, uncorrected)'",
]
DOWNGRADE = [
    "ALTER TABLE paper_positions DROP COLUMN IF EXISTS measured_points",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
