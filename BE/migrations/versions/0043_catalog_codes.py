"""The catalogue's old hand-typed codes become the system's format (owner request 2026-11-30: "sửa các mã cũ trong DB theo
mã mới").

New papers, pens, templates and robots get a code from the system (domain/catalog_codes.py): PAP-<size>-001,
PEN-<category>-001, TPL-001, ROB-01. The rows entered before kept codes typed by hand (PLAIN80_A4, GEL05, HERSHEY_SIMPLEX,
FR3-01). This renames them once, numbered per group in the order the rows were created (the table below; the same table is
`catalog_codes.LEGACY_CODES`, used by the scripts and photo folders that still name a row by its old code).

Nothing refers to these rows by code: orders, quotations, stock, positions and jobs hold ids. Locked production packages
and quotation snapshots keep the code they were made with (a record of that moment). Rows left by the test runner
(`orphan_pytest_*`, switched off) are not touched.

Only a row that still has its old code is renamed, and only when the new code is free, so the migration can run on any
database (an empty one, one seeded later, Supabase) and twice. One audit row lists what was renamed.

Data only, no schema change. Rollback: `alembic downgrade 0042` gives the old codes back (same rules, reversed).

Revision ID: 0043
Revises: 0042
"""
import json

from alembic import op
from sqlalchemy import text

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

RENAMES = {
    "paper_types": {
        "PLAIN80_A4": "PAP-A4-001", "ART120_A4": "PAP-A4-002", "COATED150_A4": "PAP-A4-003", "MAU_CAM_A4": "PAP-A4-004",
        "MAU_DO_A4": "PAP-A4-005", "MAU_HONGPHAN_A4": "PAP-A4-006", "MAU_TIM_A4": "PAP-A4-007",
        "MAU_VANGNHAT_A4": "PAP-A4-008", "MAU_XAM_A4": "PAP-A4-009", "MAU_XANHDUONG_A4": "PAP-A4-010",
        "MAU_XANHNGOC_A4": "PAP-A4-011",
        "PLAIN80_A5": "PAP-A5-001", "ART120_A5": "PAP-A5-002", "CARD250_A5": "PAP-A5-003", "PHIENVAICAC_A5": "PAP-A5-004",
        "THU_LAVENDER_A5": "PAP-A5-005", "THU_HOAHONG_A5": "PAP-A5-006", "KRAFT_VINTAGE1_A5": "PAP-A5-007",
        "KRAFT_VINTAGE2_A5": "PAP-A5-008", "KRAFT_VINTAGE3_A5": "PAP-A5-009", "VINTAGE_CO1_A5": "PAP-A5-010",
        "VINTAGE_CO2_A5": "PAP-A5-011",
        "CARD250_A6": "PAP-A6-001", "THIEP_CMSN1_A6": "PAP-A6-002",
    },
    "pen_types": {"BALL07": "PEN-BAL-001", "GEL05": "PEN-GEL-001", "FINE03": "PEN-FIN-001", "FOUNT": "PEN-FTN-001",
                  "BRUSH": "PEN-BRS-001"},
    "templates": {
        "HERSHEY_SIMPLEX": "TPL-001", "HERSHEY_ROMAN": "TPL-002", "HERSHEY_SCRIPT": "TPL-003", "HERSHEY_CURSIVE": "TPL-004",
        "PLAYPEN_SANS": "TPL-005", "PANGOLIN": "TPL-006", "PATRICK_HAND": "TPL-007", "MALI_LIGHT": "TPL-008",
        "ITIM": "TPL-009", "MERIENDA": "TPL-010", "GREAT_VIBES": "TPL-011", "DANCING_SCRIPT": "TPL-012",
        "MS_MADI": "TPL-013", "PACIFICO": "TPL-014", "ALLURA": "TPL-015",
    },
    "robots": {"FR3-01": "ROB-01"},
}


def _rename(pairs_of) -> None:
    bind = op.get_bind()
    done: dict[str, dict[str, str]] = {}
    for table, pairs in RENAMES.items():
        for old, new in pairs_of(pairs):
            # only the row that still has `old`, and only while `new` is free (table names are the constants above)
            row = bind.execute(text(f"UPDATE {table} SET code = :new WHERE code = :old "
                                    f"AND NOT EXISTS (SELECT 1 FROM {table} WHERE code = :new) RETURNING id"),
                               {"old": old, "new": new}).first()
            if row is not None:
                done.setdefault(table, {})[old] = new
    if done:
        bind.execute(text("INSERT INTO audit_logs (actor_id, action, entity_type, new_value, reason) "
                          "VALUES (NULL, 'CATALOG_CODE_RENAME', 'catalog', CAST(:v AS jsonb), :r)"),
                     {"v": json.dumps(done, ensure_ascii=False),
                      "r": f"migration {revision}: mã cũ đổi sang định dạng mã hệ thống (chủ dự án yêu cầu 2026-11-30)"})


def upgrade() -> None:
    _rename(lambda pairs: pairs.items())


def downgrade() -> None:
    _rename(lambda pairs: ((new, old) for old, new in pairs.items()))
