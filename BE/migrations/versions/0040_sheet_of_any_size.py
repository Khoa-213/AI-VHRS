"""Paper of any size (owner request 2026-11-30, follows 0037 and 0039).

Some papers are not a whole A4 / A5 / A6: a small kraft letter, a card. The robot must know the real sheet to put the
text on it, and the corners it measures must match that sheet.

* `paper_types.sheet_width_mm`, `paper_types.sheet_height_mm` NUMERIC(5,1), NULL: the real sheet when it is not its
  `size`. Both NULL (every existing row) = the sheet is `size` itself; `size` stays the standard size that holds the
  sheet (price, stock, parcel). Each side 30..297 mm.
* `paper_positions.sheet` VARCHAR(16): the sheet the corners were measured for, "A4" / "A5" / "A6" or "WxH" in mm
  (stroke_ai.trajectory.sheet_key). Filled from `paper_size` for the existing rows; NOT NULL after that. `paper_size`
  stays (the standard size that holds the sheet). A BEFORE INSERT trigger fills `sheet` from `paper_size` when a client
  of the 0039 code leaves it out, so the server keeps saving positions until its new code is deployed.
* The "one in use" rule moves from (robot, paper_size) to (robot, sheet): an A5 and a 112 x 165 mm letter both fit in
  an A5 size but lie differently on the table, so each has its own position. Two papers of the same real size share one.

The margins and the printed ruling a sheet asks for stay in `paper_types.specs` (margin_*_mm, line_pitch_mm,
first_line_mm, 0039): no column for them.

No row is deleted and no existing value changes. Rollback: `alembic downgrade 0039` takes the positions of a sheet that
is not a whole standard size out of use (is_active false, retired_at set: kept, not deleted), restores the 0037 index
and drops the new columns.

Revision ID: 0040
Revises: 0039
"""
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

SHEET_RE = r"^(A4|A5|A6|[0-9]{2,3}(\.5)?x[0-9]{2,3}(\.5)?)$"

UPGRADE = [
    "ALTER TABLE paper_types ADD COLUMN IF NOT EXISTS sheet_width_mm NUMERIC(5,1)",
    "ALTER TABLE paper_types ADD COLUMN IF NOT EXISTS sheet_height_mm NUMERIC(5,1)",
    """ALTER TABLE paper_types ADD CONSTRAINT ck_paper_types_sheet CHECK (
           (sheet_width_mm IS NULL AND sheet_height_mm IS NULL)
           OR (sheet_width_mm BETWEEN 30 AND 297 AND sheet_height_mm BETWEEN 30 AND 297))""",
    "COMMENT ON COLUMN paper_types.sheet_width_mm IS 'Real sheet width (mm) when the sheet is not its whole size; NULL = the size itself'",
    "COMMENT ON COLUMN paper_types.sheet_height_mm IS 'Real sheet height (mm) when the sheet is not its whole size; NULL = the size itself'",
    "ALTER TABLE paper_positions ADD COLUMN IF NOT EXISTS sheet VARCHAR(16)",
    "UPDATE paper_positions SET sheet = paper_size::text WHERE sheet IS NULL",
    # A server still on 0039 code (Render before its deploy) inserts without `sheet`: it gets the size's name.
    """CREATE OR REPLACE FUNCTION paper_positions_fill_sheet() RETURNS trigger LANGUAGE plpgsql AS $$
       BEGIN
           IF NEW.sheet IS NULL THEN NEW.sheet := NEW.paper_size::text; END IF;
           RETURN NEW;
       END $$""",
    """CREATE TRIGGER trg_paper_positions_fill_sheet BEFORE INSERT ON paper_positions
       FOR EACH ROW EXECUTE FUNCTION paper_positions_fill_sheet()""",
    "ALTER TABLE paper_positions ALTER COLUMN sheet SET NOT NULL",
    f"ALTER TABLE paper_positions ADD CONSTRAINT ck_paper_positions_sheet CHECK (sheet ~ '{SHEET_RE}')",
    "DROP INDEX IF EXISTS uq_paper_positions_size_in_use",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_positions_sheet_in_use ON paper_positions (robot_id, sheet) WHERE is_active",
    "COMMENT ON COLUMN paper_positions.sheet IS 'Sheet the corners were measured for: A4/A5/A6 or WxH in mm; one row in use per robot and sheet'",
    "COMMENT ON COLUMN paper_positions.paper_size IS 'Standard size that holds the sheet (A4/A5/A6)'",
]
DOWNGRADE = [
    "DROP INDEX IF EXISTS uq_paper_positions_sheet_in_use",
    """UPDATE paper_positions SET is_active = FALSE, retired_at = COALESCE(retired_at, now())
       WHERE is_active AND sheet <> paper_size::text""",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_positions_size_in_use ON paper_positions (robot_id, paper_size) WHERE is_active",
    "DROP TRIGGER IF EXISTS trg_paper_positions_fill_sheet ON paper_positions",
    "DROP FUNCTION IF EXISTS paper_positions_fill_sheet()",
    "ALTER TABLE paper_positions DROP CONSTRAINT IF EXISTS ck_paper_positions_sheet",
    "ALTER TABLE paper_positions DROP COLUMN IF EXISTS sheet",
    "COMMENT ON COLUMN paper_positions.paper_size IS 'Sheet size the corners were measured for (A4/A5/A6); one row in use per robot and size'",
    "ALTER TABLE paper_types DROP CONSTRAINT IF EXISTS ck_paper_types_sheet",
    "ALTER TABLE paper_types DROP COLUMN IF EXISTS sheet_height_mm",
    "ALTER TABLE paper_types DROP COLUMN IF EXISTS sheet_width_mm",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
