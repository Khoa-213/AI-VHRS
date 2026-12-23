"""A long "word" cut into pieces the model can read.

The sketch groups strokes into words by the gaps between them, and in joined-up or tightly written text a whole line can come out as
one word (seen on real photos, 2026-12-23: 60 strokes, 114 mm wide). In a 224 x 224 picture such a line is a few pixels high and
InkSight writes other letters than the ones there. So each piece is about as wide as a few letters are high; the cuts go through the
widest gaps, and where there is none, between two strokes that overlap least. Pieces are read from left to right.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from vhrs_strokes.picture import box_of
from vhrs_strokes.thresholds import DEFAULT, Thresholds

Points = Sequence[Sequence[float]]


def cut(strokes: Sequence[Points], marks: Sequence[bool], t: Thresholds = DEFAULT) -> list[list[int]]:
    """Indices of the strokes of each piece, left to right, in the order given inside a piece. One piece: nothing to cut."""
    x0, y0, x1, y1 = box_of(strokes)
    height, widest = y1 - y0, t.piece_width * (y1 - y0)
    base = [i for i, m in enumerate(marks) if not m]
    if x1 - x0 <= widest or len(base) < 2 or height <= 0:
        return [list(range(len(strokes)))]
    span = {i: (min(p[0] for p in strokes[i]), max(p[0] for p in strokes[i])) for i in base}
    line = sorted(base, key=lambda i: (sum(span[i]), i))
    left, right = np.array([span[i][0] for i in line]), np.array([span[i][1] for i in line])
    n = len(line)
    gap = np.minimum.accumulate(left[::-1])[::-1][1:] - np.maximum.accumulate(right)[:-1]       # between k and k + 1
    price = 0.05 + np.clip(1.0 - gap / (t.free_gap * height), 0.0, 6.0)
    best, start = [0.0] + [np.inf] * n, [0] * (n + 1)               # best[k]: the first k strokes cut into pieces
    for k in range(1, n + 1):
        lo, hi = np.inf, -np.inf
        for a in range(k - 1, -1, -1):                              # the last piece is a .. k-1
            lo, hi = min(lo, left[a]), max(hi, right[a])
            if hi - lo > widest and a < k - 1:                      # one stroke wider than that stays whole
                break
            cost = best[a] + (price[a - 1] if a else 0.0)
            if cost < best[k]:
                best[k], start[k] = cost, a
    pieces, k = [], n
    while k:
        pieces.append(line[start[k]:k])
        k = start[k]
    pieces.reverse()
    middles = [np.concatenate([np.asarray(strokes[i], float)[:, :2] for i in p]) for p in pieces]
    owner = {i: n for n, p in enumerate(pieces) for i in p}
    for i in range(len(strokes)):
        if marks[i]:                                                # an accent goes with the letters it is closest to
            at = np.asarray(strokes[i], float)[:, :2].mean(axis=0)
            owner[i] = int(np.argmin([np.hypot(*(m - at).T).min() for m in middles]))
    return [[i for i in range(len(strokes)) if owner[i] == n] for n in range(len(pieces))]
