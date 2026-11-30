"""The flat picture of a sheet, drawn under the sketch (owner request 2026-11-30).

Until now a sketch was always drawn on near-white paper: the catalogue knew a paper's name and a product photo (0030), not
what the sheet itself looks like. The customer chose "orange paper" or a letter sheet with printed lines and flowers and
still saw black writing on white.

* `paper_types.face_path`: the path, in the public media bucket, of a flat upright picture of ONE whole sheet (a scan, or a
  photo straightened to the sheet). The sketch image is drawn on it. NULL: no picture, the sketch uses the paper's colour
  (`specs.tone_hex`) or, without one, the near-white of its surface as before.
* `paper_types.face_updated_at`: when it was last set.

The product photo (`image_path`) stays what it is, a photo for the shop page: a stack of sheets seen from the side, a
seller's mark across it. Where the printed lines are and how far the decoration reaches (so that the text stands on the
lines) are not columns: they are material specs with their source (`specs.line_pitch_mm`, `first_line_mm`,
`margin_*_mm`, domain/material_specs.py), like the paper's colour.

Additive: two nullable columns, no existing row changes. Rollback: `alembic downgrade 0038` (drops them).

Revision ID: 0039
Revises: 0038
"""
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE paper_types ADD COLUMN IF NOT EXISTS face_path TEXT",
    "ALTER TABLE paper_types ADD COLUMN IF NOT EXISTS face_updated_at TIMESTAMPTZ",
    "COMMENT ON COLUMN paper_types.face_path IS 'Flat upright picture of one whole sheet (public media bucket); the sketch is drawn on it. NULL = none'",
    "COMMENT ON COLUMN paper_types.face_updated_at IS 'When face_path was last set'",
]
DOWNGRADE = [
    "ALTER TABLE paper_types DROP COLUMN IF EXISTS face_updated_at",
    "ALTER TABLE paper_types DROP COLUMN IF EXISTS face_path",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
