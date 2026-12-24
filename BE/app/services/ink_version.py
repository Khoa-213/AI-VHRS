"""Level 2 of the stroke order step: a version drawn with InkSight's own strokes, which the Staff may choose (OT-1, ASSISTED).

The machine sends the strokes it drew for each word (`stroke_worker/vhrs_strokes/redraw.py`); they are untrusted. Here every
word is compared with the sketch and only used when it is the same writing: close to it both ways, no stroke lost or added,
every accent, dot and dash there. A word that is not keeps the sketch's strokes, in the order of level 1. Nothing here
changes a sketch: `build` returns a new document and `SketchService.adopt_ink` saves it, when the Staff ask for it.
"""
from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.services import sketch_geometry as geo, writing_order

FORMAT = "vhrs-ink/1"
SOURCE = "AI"                          # sketch_regions.source (migration 0047)


@dataclass(frozen=True)
class Rules:
    """STARTING VALUES, not measured on real handwriting yet. Lengths are shares of the size of the writing (`_scale`)."""
    step: float = 0.01                 # distance between two compared points
    max_median: float = 0.03           # both ways
    max_p95: float = 0.08              # both ways
    near: float = 0.06                 # a point has the other drawing "near" it within this distance ...
    min_near: float = 0.95             # ... and this share of the points must, both ways
    # every single stroke must be found in the other drawing: nearness for one stroke goes with its own size, so that the bar
    # of a "đ" or a dot, close to the stem anyway, is still missed when it is not there
    own_near: float = 0.25             # share of the stroke's own long side,
    own_near_min: float = 0.02         # but never less than this
    own_near_max: float = 0.05         # nor more than this
    own_covered: float = 0.75
    max_length_ratio: float = 1.6      # a drawing much longer than the other goes over the same lines again


RULES = Rules()


def _sample(points: list[list[float]], step: float) -> np.ndarray:
    p = np.asarray(points, float)
    run = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    if run[-1] <= 0:
        return p[:1]
    at = np.linspace(0.0, run[-1], max(2, int(np.ceil(run[-1] / step)) + 1))
    return np.stack([np.interp(at, run, p[:, 0]), np.interp(at, run, p[:, 1])], axis=1)


def _side(points: np.ndarray) -> float:
    return float(np.ptp(points, axis=0).max())


def _scale(strokes: list[np.ndarray]) -> float:
    """The size of the writing: the long side of a short word, but for a line 1.5 times its height. By the length of a line the
    limits would be as large as its letters. Same rule as `scale_of` in stroke_worker/vhrs_strokes/picture.py."""
    w, h = np.ptp(np.concatenate(strokes), axis=0)
    return float(min(max(w, h), max(1.5 * min(w, h), 0.5 * max(_side(s) for s in strokes))))


def _nearest(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For every point of `a`: the distance to `b` and which point of it. In blocks: a big word is some thousand points."""
    dist, which = np.empty(len(a)), np.empty(len(a), int)
    for i in range(0, len(a), 512):
        d = np.hypot(a[i:i + 512, None, 0] - b[None, :, 0], a[i:i + 512, None, 1] - b[None, :, 1])
        which[i:i + 512] = d.argmin(axis=1)
        dist[i:i + 512] = d.min(axis=1)
    return dist, which


def compare_word(sketch: list[dict[str, Any]], ink: list[list[list[float]]], width: float, height: float,
                 r: Rules = RULES) -> tuple[str | None, list[str]]:
    """(why the word may not be used, None = it may; the kind of every ink stroke: "base" or "mark")."""
    if not ink or any(len(s) < 2 for s in ink):
        return "NO_INK", []
    edge = geo.EDGE_MM
    if any(not (edge <= x <= width - edge and edge <= y <= height - edge) for s in ink for x, y in s):
        return "OUTSIDE_PAPER", []
    side = _scale([np.asarray(s["points"], float) for s in sketch])
    if side <= 0:
        return "TOO_SMALL", []
    ours, theirs = [_sample(s["points"], r.step * side) for s in sketch], [_sample(s, r.step * side) for s in ink]
    if sum(map(len, theirs)) > 1.25 * r.max_length_ratio * sum(map(len, ours)) + 50:      # before anything big is computed
        return "DRAWN_TWICE", []
    all_ours, all_theirs = np.concatenate(ours), np.concatenate(theirs)
    gone, _ = _nearest(all_ours, all_theirs)
    new, nearest = _nearest(all_theirs, all_ours)
    for d in (gone, new):
        if np.median(d) > r.max_median * side or np.percentile(d, 95) > r.max_p95 * side:
            return "TOO_FAR", []
        if (d <= r.near * side).mean() < r.min_near:
            return "NOT_COVERED", []

    def found(parts: list[np.ndarray], dist: np.ndarray) -> list[bool]:
        out, i = [], 0
        for p in parts:
            near = min(max(r.own_near * _side(p), r.own_near_min * side), r.own_near_max * side)
            out.append(bool((dist[i:i + len(p)] <= near).mean() >= r.own_covered))
            i += len(p)
        return out
    lost = [s["kind"] for s, ok in zip(sketch, found(ours, gone)) if not ok]
    if lost:
        return "MARK_LOST" if "mark" in lost else "STROKE_LOST", []
    if not all(found(theirs, new)):
        return "STROKE_ADDED", []
    if len(all_theirs) > r.max_length_ratio * len(all_ours):
        return "DRAWN_TWICE", []
    # which sketch stroke each ink stroke follows: gives its kind, and shows that every accent has a stroke of its own
    owner = np.repeat(np.arange(len(ours)), [len(p) for p in ours])[nearest]
    follows, i = [], 0
    for p in theirs:
        follows.append(int(np.bincount(owner[i:i + len(p)]).argmax()))
        i += len(p)
    marks = [k for k, s in enumerate(sketch) if s["kind"] == "mark"]
    if any(k not in follows for k in marks):
        return "MARK_JOINED", []
    return None, [sketch[k]["kind"] for k in follows]


def build(document: dict[str, Any], result: dict[str, Any], ink: dict[str, Any], regions: list[Any],
          r: Rules = RULES) -> tuple[dict[str, Any], dict[str, Any], dict[tuple[int, str], int]]:
    """(the new document, {"words", "used", "kept_reasons"}, strokes gained per used word). `result` = the answer of level 1;
    a wrong one raises `writing_order.Rejected`, as on finalize."""
    if ink.get("format") != FORMAT:
        raise writing_order.Rejected("FORMAT_UNKNOWN")
    new = writing_order.apply_result(document, result)
    drawn = {(w["page"], w["word"]): w["strokes"] for w in ink["words"]}
    ranges = {(g.page_no, a, b) for g, (a, b) in zip(regions, writing_order.check_regions(document, new, regions))}
    sketch: dict[tuple[int, str], list[dict[str, Any]]] = {}     # compared with the sketch itself, not with lines gone over twice
    for p in document["pages"]:
        for s in p["strokes"]:
            sketch.setdefault((p["no"], s.get("word")), []).append(s)
    next_id = int(new["next_id"])
    moved = {p["no"]: 0 for p in new["pages"]}
    gained: dict[tuple[int, str], int] = {}
    why: Counter = Counter()
    for page in new["pages"]:
        for word in page.get("words") or []:
            key = (page["no"], word["id"])
            slots = [i for i, s in enumerate(page["strokes"]) if s.get("word") == word["id"]]
            old = [page["strokes"][i] for i in slots]
            if key not in drawn:
                why["NO_INK"] += 1
                continue
            if any(s["kind"] not in writing_order.MOVABLE for s in old):
                why["FIXED_STROKES"] += 1
                continue
            if (page["no"], slots[0] - moved[page["no"]], slots[-1] + 1 - moved[page["no"]]) not in ranges or len(slots) != slots[-1] + 1 - slots[0]:
                why["NO_REGION"] += 1                                       # its label could not be told to the customer
                continue
            strokes = [[[geo._r(x), geo._r(y)] for x, y in s] for s in drawn[key]]
            reason, kinds = compare_word(sketch[key], strokes, float(page["width_mm"]), float(page["height_mm"]), r)
            if reason:
                why[reason] += 1
                continue
            label = "INFERRED" if word.get("label") == "INFERRED" else "RESTORED"     # a guessed word stays a guess
            made = []
            for points, kind in zip(strokes, kinds):
                made.append({"id": f"s{next_id}", "kind": kind, "points": points, "word": word["id"], "provenance": label,
                             "edited_by": ["AI"]})
                next_id += 1
            page["strokes"][slots[0]:slots[-1] + 1] = made
            word.update(label=label, confidence=None)
            gained[key] = len(made) - len(sketch[key])
            moved[page["no"]] += len(made) - len(old)
        geo._refresh_words(page)
        geo._refresh_structure(page)
    new["next_id"] = next_id
    total = sum(len(p.get("words") or []) for p in document["pages"])
    return copy.deepcopy(new), {"words": total, "used": len(gained), "kept_reasons": dict(why)}, gained
