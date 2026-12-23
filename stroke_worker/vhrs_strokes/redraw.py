"""InkSight's own strokes as lines a pen can follow (level 2: the version the Staff may choose instead of the sketch).

InkSight draws on a 224 x 224 grid, so a slanted line comes out as small steps. Each stroke is sampled evenly, smoothed a
little with its two ends held, and thinned to the points that matter. Nothing is judged here: the backend compares every word
with the sketch and decides which ones may be used.
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np

from vhrs_strokes.match import looping, sample
from vhrs_strokes.picture import long_side
from vhrs_strokes.thresholds import DEFAULT, Thresholds

FORMAT = "vhrs-ink/1"


def _thin(p: np.ndarray, tolerance: float) -> np.ndarray:
    """Douglas-Peucker, without recursion."""
    keep = np.zeros(len(p), bool)
    keep[[0, -1]] = True
    todo = [(0, len(p) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        d, q = p[b] - p[a], p[a + 1:b] - p[a]
        length = float(np.hypot(*d))
        off = np.abs(d[0] * q[:, 1] - d[1] * q[:, 0]) / length if length > 1e-9 else np.hypot(*q.T)
        k = int(off.argmax())
        if off[k] > tolerance:
            keep[a + 1 + k] = True
            todo += [(a, a + 1 + k), (a + 1 + k, b)]
    return p[keep]


def smooth(stroke: Sequence[Sequence[float]], side: float, t: Thresholds = DEFAULT) -> list[list[float]]:
    """One stroke in mm -> its smooth line in mm (0.01 mm). A dot becomes a line of `dot_mm`, as the sketch draws dots."""
    p = np.asarray(stroke, float)[:, :2]
    if float(np.hypot(*np.diff(p, axis=0).T).sum()) < t.dot_mm:
        x, y = p.mean(axis=0)
        p = np.array([[x - t.dot_mm / 2, y], [x + t.dot_mm / 2, y]])
    else:
        p = sample(p, t.smooth_step * side)
        for _ in range(t.smooth_rounds):
            if len(p) > 2:
                p[1:-1] = (p[:-2] + 2 * p[1:-1] + p[2:]) / 4
        p = _thin(p, t.thin * side)
    return [[round(float(x), 2), round(float(y), 2)] for x, y in p]


def words(ink: dict[tuple[int, str], tuple[float, list]], t: Thresholds = DEFAULT) -> dict[str, Any]:
    """`ink`: (page, word id) -> (long side of the word in mm, InkSight's strokes in mm)."""
    out = []
    for (page, word), (side, strokes) in ink.items():
        kept = [s for s in strokes if len(s) and not looping(np.asarray(s, float)[:, :2], t)]
        if kept and len(kept) == len(strokes):                 # stuck on one spot: what else it drew is not trusted either
            out.append({"page": page, "word": word, "strokes": [smooth(s, side, t) for s in kept]})
    return {"format": FORMAT, "words": out}


def of_sketch(document: dict[str, Any], ink: dict[tuple[int, str], list], t: Thresholds = DEFAULT) -> dict[str, Any]:
    """`ink`: what `order_sketch(..., seen=)` was told, per (page, word id)."""
    sides = {}
    for n, page in enumerate(document["pages"], start=1):
        by_id = {s["id"]: s["points"] for s in page["strokes"]}
        for w in page.get("words") or []:
            if (page.get("no", n), w["id"]) in ink:
                sides[page.get("no", n), w["id"]] = long_side([by_id[i] for i in w["stroke_ids"]])
    return words({key: (sides[key], strokes) for key, strokes in ink.items()}, t)
