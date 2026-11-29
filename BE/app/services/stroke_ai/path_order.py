"""Stroke order of a generated page: the reading order, never reordered for travel (owner 2026-11-29).

History: upgrade U7 (docs/UPGRADE_AI_ROBOT_PLAN.md 3.6) reordered whole words by nearest neighbour + 2-opt so the pen travelled
less in the air. The robot then wrote words in a jumping order ("không viết theo thứ tự từ trái qua phải từ trên xuống dưới"),
and the owner asked for the reading order: lines from top to bottom, words from left to right. The generators already produce
that order (text layout for OT-2 / OT-3, `recovery._reading_order` for OT-1), so this module now keeps it and only reports the
pen-up travel. `group` (one value per word) is still set by the generators; it is no longer used to reorder.

Pure computation, no I/O. Travel is the straight distance from one stroke's end to the next stroke's start on the paper
(the same figure as trajectory.compute_metrics), not a robot simulation.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.services.stroke_ai.trajectory import Page, Stroke

METHOD = "reading-order-v1"


@dataclass(frozen=True)
class OrderResult:
    order: list[int]             # new position -> old stroke index (always the identity now)
    reversed: frozenset[int]     # old stroke indices drawn the other way (always empty now)
    travel_before_mm: float
    travel_after_mm: float
    clusters: int


def travel_mm(strokes: list[Stroke]) -> float:
    pts = [s for s in strokes if len(s.points) >= 2]
    return sum(math.dist(a.points[-1], b.points[0]) for a, b in zip(pts, pts[1:]))


def _clusters(strokes: list[Stroke]) -> int:
    n, prev = 0, object()
    for s in strokes:
        if s.group is None or s.group != prev:
            n += 1
        prev = s.group
    return n


def keep(strokes: list[Stroke]) -> OrderResult:
    """The reading order as generated; travel reported for the engine metadata."""
    t = round(travel_mm(strokes), 2)
    return OrderResult(list(range(len(strokes))), frozenset(), t, t, _clusters(strokes))


def apply(strokes: list[Stroke], order: list[int], reversed_: frozenset[int]) -> list[Stroke]:
    return [Stroke(list(reversed(strokes[i].points)), strokes[i].kind, strokes[i].group) if i in reversed_
            else strokes[i] for i in order]


def optimise_pages(pages: list[Page]) -> tuple[list[OrderResult], dict]:
    """Every page keeps its reading order; returns the per-page results and the summary that goes into engine metadata."""
    results = []
    for page in pages:
        results.append(keep(page.strokes))
    summary = {"method": METHOD,
               "travel_mm_before": round(sum(r.travel_before_mm for r in results), 2),
               "travel_mm_after": round(sum(r.travel_after_mm for r in results), 2),
               "clusters": sum(r.clusters for r in results),
               "reversed_strokes": sum(len(r.reversed) for r in results)}
    return results, summary
