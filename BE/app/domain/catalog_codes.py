"""Codes the system gives to new catalogue rows (owner request 2026-11-30: the Manager types only what the system cannot know).

The format, chosen by the owner: a three-letter English prefix, what tells the row apart, and a running number per group.

    paper      PAP-<size>-001        PAP-A8-001, PAP-SQ150-002
    pen        PEN-<category>-001    PEN-GEL-001, PEN-FTN-002
    template   TPL-001
    robot      ROB-01

The number is one more than the largest number already used in the group, so a gap is never filled in.

The codes typed by hand before this format were renamed once, by the owner's request of 2026-11-30 (migration 0043,
LEGACY_CODES below, numbered per group in the order the rows were created). Scripts and photo folders that still name a
row by its old code go through `current()`.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

PEN_ABBR = {"BALLPOINT": "BAL", "GEL": "GEL", "FINELINER": "FIN", "FOUNTAIN": "FTN", "BRUSH": "BRS", "MARKER": "MRK"}


def paper_prefix(size: str) -> str:
    return f"PAP-{size}-"


def pen_prefix(category: str) -> str:
    return f"PEN-{PEN_ABBR.get(category, category[:3].upper())}-"


TEMPLATE_PREFIX = "TPL-"
ROBOT_PREFIX = "ROB-"
WIDTH = {"PAP-": 3, "PEN-": 3, TEMPLATE_PREFIX: 3, ROBOT_PREFIX: 2}


def next_code(prefix: str, taken: Iterable[str]) -> str:
    """`prefix` + the next running number of that group, zero-padded (3 digits; 2 for robots), wider when needed."""
    pattern = re.compile(re.escape(prefix) + r"(\d+)$", re.IGNORECASE)
    used = [int(m.group(1)) for code in taken if (m := pattern.match(code or ""))]
    width = next((w for p, w in WIDTH.items() if prefix.startswith(p)), 3)
    return f"{prefix}{(max(used) + 1 if used else 1):0{width}d}"


# 0043 (owner 2026-11-30: "sửa các mã cũ trong DB theo mã mới"): old code -> new code, per table. The same table is written
# in migrations/versions/0043_catalog_codes.py (tests/test_paper_sheet_and_forms.py checks they agree).
LEGACY_CODES: dict[str, dict[str, str]] = {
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
_ALL_LEGACY = {old.upper(): new for table in LEGACY_CODES.values() for old, new in table.items()}


def current(code: str) -> str:
    """The code a row has now: an old code (0043) gives its new one, anything else comes back as it is."""
    return _ALL_LEGACY.get((code or "").upper(), code)
