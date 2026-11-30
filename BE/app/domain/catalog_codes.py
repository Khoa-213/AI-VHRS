"""Codes the system gives to new catalogue rows (owner request 2026-11-30: the Manager types only what the system cannot know).

The format, chosen by the owner: a three-letter English prefix, what tells the row apart, and a running number per group.

    paper      PAP-<size>-001        PAP-A8-001, PAP-SQ150-002
    pen        PEN-<category>-001    PEN-GEL-001, PEN-FTN-002
    template   TPL-001
    robot      ROB-01

Codes typed by hand before (GEL05, A4-80) are kept: a code never changes once given. The number is one more than the
largest number already used in the group, so a gap left by hand is never filled in.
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
