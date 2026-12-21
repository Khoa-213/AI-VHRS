"""Which way the hand draws a line: the direction of a traced path, learnt from real pen strokes.

A traced path has a shape but no direction. The first rule (`recovery._orient`: left to right, or downwards when the
path is upright) agrees with real writers on 84% of strokes, and on closed loops no better than a coin (56%).
The weights below were fitted (2026-12-19) on the pen strokes of UJI Pen Characters, Version 2 (F. Prat, M. J. Castro,
D. Llorens, A. Marzal, J. M. Vilar, 2008, UCI Machine Learning Repository, https://doi.org/10.24432/C5FG8S, CC BY 4.0):
17 218 strokes of 97 Latin characters, 60 writers. Fitted on the 11 "trn" writers' share and checked on the others:
the writer's direction for 94.5% of strokes (96.7% of the length drawn), 89.6% of closed loops.

The model is a logistic score of five numbers that all change sign when the path is turned round, so the score of a
path is minus the score of its reverse and the path is simply kept or turned. Nothing is recognised: no letter is
looked up, the rule is about shapes (downstrokes, left to right, loops counter-clockwise).
A closed loop starts where writers start it: at its top (median 0.18 of its height from the top in the data)."""
from __future__ import annotations

import numpy as np

# score = W . (dx, dy, area, dy of the ends, dx of the ends); y grows downwards, lengths in units of the path's length
W = np.array([2.09, -2.65, -12.95, 8.30, 3.98])
CLOSED = 0.15               # a path whose ends are closer than this share of its length is a closed loop


def _features(p: np.ndarray) -> tuple[np.ndarray, float]:
    d = np.diff(p, axis=0)
    length = float(np.linalg.norm(d, axis=1).sum()) or 1.0
    e = (p[-1] - p[0]) / length
    area = 0.5 * float(np.sum(p[:-1, 0] * p[1:, 1] - p[1:, 0] * p[:-1, 1])
                       + p[-1, 0] * p[0, 1] - p[0, 0] * p[-1, 1]) / length ** 2
    n = max(2, len(p) // 5)
    first, last = p[:n].mean(0), p[-n:].mean(0)
    return np.array([e[0], e[1], area, (last[1] - first[1]) / length, (last[0] - first[0]) / length]), length


def orient(pts: np.ndarray, close_px: float = 0.0) -> np.ndarray:
    """The path in the direction a writer would draw it. `close_px`: a path whose ends meet within this distance is a
    closed loop and is also begun at its top (0: the starting point is never moved)."""
    p = np.asarray(pts, np.float64)
    if len(p) < 2:
        return pts
    f, length = _features(p)
    gap = float(np.linalg.norm(p[-1] - p[0]))
    if close_px > 0 and len(p) >= 8 and gap <= close_px and gap < CLOSED * length:
        ring = p[:-1] if gap < 1e-6 else p
        k = int(np.argmin(ring[:, 1]))
        p = np.concatenate([ring[k:], ring[:k + 1]])        # begins and ends at the top
        f, _ = _features(p)
    return p[::-1] if float(W @ f) < 0 else p
