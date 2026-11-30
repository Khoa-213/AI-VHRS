"""Paper size classes and the orientation of the sheet (owner request 2026-11-30, builds on 0040).

0040 gave a paper its real sheet (`paper_types.sheet_width_mm / sheet_height_mm`) and keyed the robot's saved positions by
that sheet ("A4" / "A5" / "A6" or "WxH" mm). The owner then asked that the Manager files a paper under a size class, chooses
whether the sheet is written on upright or lying down BEFORE typing its measured size (so width and height are not swapped),
and that the classes include the common small sizes and a few special ones: a birthday card is an A8 (52 x 74 mm) that may
really measure 75 x 51 mm lying down.

* `paper_size` gains A7 (74 x 105), A8 (52 x 74), B5 (176 x 250), B6 (125 x 176), DL (99 x 210, the long card) and SQ150
  (150 x 150, the square card). All fit in A4 (BR-07). `paper_types.size` is the class; `paper_positions.paper_size` stays
  the standard size (A4 / A5 / A6) that holds the sheet, as 0040 made it.
* `paper_types.orientation` (`PORTRAIT` / `LANDSCAPE`, new type `paper_orientation`): how the sheet lies while written on.
  The measured size of 0040 is given that way round (width across). Not measured: the class's nominal size that way round.
  Every existing row is PORTRAIT, so every existing sheet stays what it was.

Additive: new enum values, a new type and a column whose default keeps every row as it was.
Rollback: `alembic downgrade 0040` drops the column and the type (enum values cannot be removed from a Postgres enum: they
stay, unused).

Revision ID: 0041
Revises: 0040
"""
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

NEW_SIZES = ("A7", "A8", "B5", "B6", "DL", "SQ150")

UPGRADE = [
    "DO $$ BEGIN CREATE TYPE paper_orientation AS ENUM ('PORTRAIT', 'LANDSCAPE'); EXCEPTION WHEN duplicate_object THEN NULL; END $$",
    "ALTER TABLE paper_types ADD COLUMN IF NOT EXISTS orientation paper_orientation NOT NULL DEFAULT 'PORTRAIT'",
    "COMMENT ON COLUMN paper_types.orientation IS 'How the sheet lies while written on (PORTRAIT / LANDSCAPE); "
    "sheet_width_mm / sheet_height_mm are given that way round'",
    "COMMENT ON COLUMN paper_types.size IS 'Size class the Manager files the paper under (A4, A5, A6, A7, A8, B5, B6, DL, SQ150)'",
]
DOWNGRADE = [
    "ALTER TABLE paper_types DROP COLUMN IF EXISTS orientation",
    "DROP TYPE IF EXISTS paper_orientation",
]


def upgrade() -> None:
    # ADD VALUE may not run inside a transaction block on every Postgres version, so leave it for the autocommit block.
    with op.get_context().autocommit_block():
        for size in NEW_SIZES:
            op.get_bind().exec_driver_sql(f"ALTER TYPE paper_size ADD VALUE IF NOT EXISTS '{size}'")
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
