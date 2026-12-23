"""Order and direction of a word's strokes, read off InkSight's drawing of the same word.

Every sketch stroke is sampled and laid along InkSight's whole drawing twice, once as given and once turned round: each sample
is matched to a place of the ink, and the places have to move forward the way InkSight wrote, a jump elsewhere having a price.
The cheaper way round is the direction; it stays unknown if both cost about the same, or if the cheaper one is not clean
either: the sketch then joins pieces the hand wrote in opposite ways, and no direction is right for all of it. The "time" of a place is how far along
the drawing it lies, and a stroke comes where the median of its times comes. Following the whole stroke matters: where a pen goes
up and comes down close by (the loop of an "l"), the closest place of each point by itself changes from one line to the other.
The sketch's points are only read: the answer is an order and a set of strokes to turn round.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from vhrs_strokes.picture import scale_of
from vhrs_strokes.thresholds import DEFAULT, Thresholds

APPLIED, KEPT = "APPLIED", "KEPT"


@dataclass(frozen=True)
class Match:
    status: str
    reason: str | None = None                      # why the word keeps its order (KEPT)
    order: list[int] = field(default_factory=list)  # new position -> index of the stroke given
    reversed: list[int] = field(default_factory=list)   # indices (as given) written the other way
    distance: float | None = None                  # median distance to the ink, share of the size of the writing
    covered: float | None = None                   # share of the points with ink near them
    unclear: int = 0                               # strokes whose direction could not be told (kept)
    unmatched: int = 0                             # marks without a counterpart in the ink (written last)
    pieces_kept: int = 0                           # pieces of a long line that kept their order (sketch.py)


def sample(points: np.ndarray, step: float) -> np.ndarray:
    """Points at even distances along the polyline, both ends included."""
    seg = np.hypot(*np.diff(points, axis=0).T)
    run = np.concatenate([[0.0], np.cumsum(seg)])
    if run[-1] <= 0:
        return points[:1]
    at = np.linspace(0.0, run[-1], max(2, int(np.ceil(run[-1] / step)) + 1))
    return np.stack([np.interp(at, run, points[:, 0]), np.interp(at, run, points[:, 1])], axis=1)


def looping(stroke: np.ndarray, t: Thresholds) -> bool:
    """The model got stuck and went over the same few places again and again (seen on real handwriting, 2026-12-23)."""
    size = float(np.ptp(stroke, axis=0).sum())
    return float(np.hypot(*np.diff(stroke, axis=0).T).sum()) > t.loop_length * size if len(stroke) > t.loop_points else False


class Guide:
    """InkSight's strokes as places at even distances, with the time of each and the stroke it belongs to."""

    def __init__(self, ink: Sequence[np.ndarray], side: float, t: Thresholds):
        self.t, self.side = t, side
        parts = [sample(s, t.sample_step * side) for s in ink]
        self.at = np.concatenate(parts)
        stroke = np.repeat(np.arange(len(parts)), [len(p) for p in parts])
        run, times = 0.0, []
        for p in parts:
            along = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
            times.append(run + along)
            run += along[-1]
        self.time = np.concatenate(times)
        # moving on by k places without a jump is possible only inside one ink stroke
        self.moves = [np.concatenate([np.zeros(k, bool), stroke[k:] == stroke[:-k]]) if len(stroke) > k
                      else np.zeros(len(stroke), bool) for k in (1, 2, 3)]

    def distances(self, points: np.ndarray) -> np.ndarray:
        """Every point to every place, in units of the "near" distance."""
        return np.hypot(points[:, None, 0] - self.at[None, :, 0], points[:, None, 1] - self.at[None, :, 1]) / (
            self.t.near * self.side)

    def nearest(self, points: np.ndarray) -> np.ndarray:
        """Every place to the closest of the points, in the same units."""
        return np.concatenate([self.distances(points[i:i + 512]).min(axis=0)[None] for i in range(0, len(points), 512)]).min(axis=0)

    def lay(self, dist: np.ndarray) -> tuple[float, np.ndarray]:
        """The cheapest way to write these points along the ink, forward: (cost per point, place of each point)."""
        gap = np.minimum(dist, 1.0)
        n, m = gap.shape
        here = np.arange(m)
        came = np.empty((n, m), np.int32)
        cost = gap[0]
        for i in range(1, n):
            best, frm = cost + self.t.stay_price, here
            for k, open_ in enumerate(self.moves, start=1):
                moved = np.full(m, np.inf)
                moved[k:] = cost[:-k] if m > k else moved[k:]
                better = open_ & (moved < best)
                best, frm = np.where(better, moved, best), np.where(better, here - k, frm)
            low = int(cost.argmin())
            jump = cost[low] + self.t.jump_price
            came[i] = np.where(jump < best, low, frm)
            cost = np.minimum(best, jump) + gap[i]
        path = np.empty(n, int)
        path[-1] = int(cost.argmin())
        for i in range(n - 1, 0, -1):
            path[i - 1] = came[i, path[i]]
        return float(cost.min()) / n, path


def match_word(strokes: Sequence[Sequence[Sequence[float]]], ink: Sequence[Sequence[Sequence[float]]],
               marks: Sequence[bool] | None = None, t: Thresholds = DEFAULT) -> Match:
    """`strokes` (the sketch) and `ink` (InkSight) in the same coordinates; `marks[i]`: stroke i is an accent, not a letter.

    An accent InkSight did not draw is written after the matched strokes, in the sketch's own order (where the sketch puts
    accents anyway). A letter stroke it did not draw leaves nothing to go by: the word keeps its order."""
    ink = [p for p in (np.asarray(s, float)[:, :2] for s in ink if len(s)) if not looping(p, t)]
    if not ink:
        return Match(KEPT, "NO_INK")
    side = scale_of(strokes)
    if side <= 0:
        return Match(KEPT, "TOO_SMALL")
    marks = list(marks) if marks is not None else [False] * len(strokes)
    guide = Guide(ink, side, t)
    dists, nears, when, back = [], [], [], []
    laid = [sample(np.asarray(s, float)[:, :2], t.sample_step * side) for s in strokes]
    if len(guide.at) > t.max_length_ratio * sum(map(len, laid)) + 10:
        return Match(KEPT, "DRAWN_TWICE")
    for p in laid:
        gaps = guide.distances(p)
        dist = gaps.min(axis=1)
        near = dist <= 1.0
        found = bool(near.mean() >= t.min_stroke_covered)
        length = float(np.hypot(*np.diff(p, axis=0).T).sum())
        turned, middle = None, None
        if found:
            (ahead, path), (astern, path_back) = guide.lay(gaps), guide.lay(gaps[::-1])
            least = float(np.minimum(gaps.min(axis=1), 1.0).mean())      # what the distance alone costs, either way round
            win, lose = min(ahead, astern) - least, max(ahead, astern) - least
            if length >= t.min_direction_length * side and lose - win >= t.direction_margin and (
                    win <= t.max_mixed * (win + lose)):
                turned = astern < ahead
            use = path if ahead <= astern else path_back[::-1]
            middle = float(np.median(guide.time[use][near]))
        dists.append(dist)
        nears.append(near)
        when.append(middle)
        back.append(turned)
    distance = round(float(np.median(np.concatenate(dists))) * t.near, 4)
    covered = round(float(np.concatenate(nears).mean()), 4)
    lost = [i for i, w in enumerate(when) if w is None]
    why = ("FAR_FROM_INK" if distance > t.max_median_distance else
           "NOT_COVERED" if covered < t.min_covered else
           "STROKE_NOT_IN_INK" if any(not marks[i] for i in lost) else
           "OTHER_INK" if (guide.nearest(np.concatenate(laid)) <= 1.0).mean() < t.min_ink_covered else None)
    if why:
        return Match(KEPT, why, distance=distance, covered=covered, unmatched=len(lost))
    order = sorted((i for i in range(len(strokes)) if when[i] is not None), key=lambda i: (when[i], i)) + lost
    return Match(APPLIED, None, order, [i for i in range(len(strokes)) if back[i]], distance, covered,
                 sum(b is None for b in back), len(lost))
