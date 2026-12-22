"""OT-2 (2026-12-05): boxes of a sample sheet that look written for the character next to them.

A writer who loses their place writes a letter one box early or late (style 580: "A" three times, "B" three times, so both
"C" boxes held a "B" and every "C" of an order came out as "B"). The reader only checks that a box holds clear strokes, it does
not recognise letters, so such a box passed as OK. This check flags it while the customer can still write it again, before the
Manager's review. It warns and never blocks: it compares shapes, it does not read letters.

A box of character c is flagged as "like n", n the character printed just before or after c on the sheet, when all hold:
  1. against the single-line reference (Hershey futural) it is much closer to n than to c (`FONT_RATIO`);
  2. it is about as close to one of the writer's own n boxes as two boxes of one letter usually are (`NEAR_OWN_N`);
  3. it is closer to that n box than to the other boxes of c, leaving out c boxes that themselves meet 1 and 2 (both "C"
     boxes of style 580 held a "B": each looked like the other);
  4. the product of 1 and 2 is small (`SCORE`).
A flag then runs on along the slip (`_spread`): to the other boxes of the letter, and to the next letter when every box of
one letter is flagged (style 618: "A" in both "B" boxes, "B" in both "C" boxes).
Shapes are compared size-free (each box scaled to its own bounding square) by the symmetric chamfer distance on a raster.
Measured on the four real sheets of 2026-12-05 (docs/benchmarks/O2_real_sheets_2026-12-05.md section 6): the three boxes
of style 580 scored 0.32-0.48, the closest box of a letter written in its own box 0.54 (a stray dot by an "h" of style
573): the margin is thin, so this stays a warning.
"""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

GRID = 64                 # raster side for the comparison
FONT_RATIO = 0.7          # 1.
NEAR_OWN_N = 1.3          # 2. times the writer's usual distance between two boxes of one letter
SCORE = 0.5               # 4.
USUAL_MIN = 0.025         # 1.6 raster cells: closer than that is the raster's rounding, not the hand
# Boxes with a sibling needed to know the writer's usual distance. Was 10 (owner 2026-12-07: "the feature does not work"):
# on the web pad the customer writes box by box and nothing was judged before the 11th box, so the first "b" written as an
# "a" (box 4) was only reported 7 boxes later. 3 = one letter written in its three boxes. Replayed box by box on the synthetic
# hand pages (20 seeds, usual and wobbly hands, docs/benchmarks/O2_real_sheets_2026-12-05.md section 6): every slip caught
# the moment the box is left (the box written for the letter after it: once that letter's first box exists), and the false
# alarms are the same pages as with 10 (0 usual, 1/20 wobbly).
MIN_PAIRS = 3


class _Shape:
    def __init__(self, strokes: list) -> None:
        pts = [np.asarray(s, float)[:, :2] for s in strokes if len(s)]
        a = np.vstack(pts)
        lo, hi = a.min(0), a.max(0)
        scale, mid = max(float((hi - lo).max()), 1e-6), (lo + hi) / 2
        img = np.full((GRID, GRID), 255, np.uint8)
        for p in pts:
            q = ((p - mid) / scale * (GRID * 0.9) + GRID / 2).round().astype(np.int32).clip(0, GRID - 1)
            if len(q) == 1:
                img[q[0, 1], q[0, 0]] = 0
            else:
                cv2.polylines(img, [q.reshape(-1, 1, 2)], False, 0, 1)
        self.on = img == 0
        self.dt = cv2.distanceTransform(img, cv2.DIST_L2, 3) / GRID

    def d(self, other: "_Shape") -> float:
        return 0.5 * float(other.dt[self.on].mean() + self.dt[other.on].mean())


@lru_cache(maxsize=256)
def _ref(ch: str) -> _Shape | None:
    from app.services.stroke_ai.text_to_stroke import HersheySource
    g = HersheySource("futural").char(ch)
    polys = [p for p in (g.base + g.marks if g else []) if len(p)]
    return _Shape([[(x, y) for x, y in p] for p in polys]) if polys else None


def checked_order(content: list[str], skip: set[str]) -> list[str]:
    """The letters and digits of the sheet, in the order they are printed (what a writer can slip along)."""
    seen: list[str] = []
    for c in content:
        if c not in skip and c.isalnum() and c not in seen:
            seen.append(c)
    return seen


def misplaced(cells: list[dict], order: list[str]) -> dict[str, str]:
    """{box id: the neighbouring character it looks like}. `cells`: read boxes {cell, char, strokes} that count (status OK,
    not dropped by the Manager), strokes in any one unit for all."""
    pos = {c: i for i, c in enumerate(order)}
    shapes: dict[str, _Shape] = {}
    by: dict[str, list[str]] = {}
    char_of: dict[str, str] = {}
    for c in cells:
        if c["char"] in pos and c.get("strokes"):
            shapes[c["cell"]] = _Shape(c["strokes"])
            by.setdefault(c["char"], []).append(c["cell"])
            char_of[c["cell"]] = c["char"]
    nearest = lambda s, ids: min((s.d(shapes[i]) for i in ids), default=float("inf"))  # noqa: E731
    pairs = [nearest(shapes[i], [j for j in by[char_of[i]] if j != i]) for i in shapes if len(by[char_of[i]]) > 1]
    if len(pairs) < MIN_PAIRS:
        return {}
    usual = max(float(np.median(pairs)), USUAL_MIN)

    def font_ratio(s: _Shape, own: str, other: str) -> float:
        r_own, r_other = _ref(own), _ref(other)
        if r_own is None or r_other is None:
            return float("inf")
        return s.d(r_other) / max(s.d(r_own), 1e-6)

    out: dict[str, str] = {}
    for cid, s in shapes.items():
        ch = char_of[cid]
        best: tuple[float, str] | None = None
        for k in (pos[ch] - 1, pos[ch] + 1):
            if not 0 <= k < len(order) or order[k] not in by:
                continue
            n = order[k]
            fr = font_ratio(s, ch, n)
            near_n = nearest(s, by[n])
            if fr >= FONT_RATIO or near_n >= NEAR_OWN_N * usual:
                continue
            siblings = [j for j in by[ch] if j != cid
                        and not (font_ratio(shapes[j], ch, n) < FONT_RATIO and nearest(shapes[j], by[n]) < NEAR_OWN_N * usual)]
            score = fr * near_n / usual
            if near_n < nearest(s, siblings) and score < SCORE and (best is None or score < best[0]):
                best = (score, n)
        if best:
            out[cid] = best[1]
    return _spread(out, shapes, by, char_of, order, pos, usual, nearest, font_ratio)


def _spread(out, shapes, by, char_of, order, pos, usual, nearest, font_ratio) -> dict[str, str]:
    """A slip runs on (style 618: both "B" boxes held an "A", so both "C" boxes held a "B" and no box held a writer's own "B"
    to compare with). From a box already flagged: (a) another box of its letter that the reference puts with the same
    neighbour and that sits near what the writer wrote for that neighbour is flagged too; (b) when every box of a letter
    is flagged towards one side, the next letter on the other side, whose boxes the reference puts with that letter, is
    flagged as well. Only from a flag already made, so a clean sheet stays clean."""
    changed = True
    while changed:
        changed = False
        for ch, ids in by.items():
            for n in {out[i] for i in ids if i in out}:
                held = [j for j in by.get(n, []) if j not in out] + [j for j, v in out.items() if v == n]
                for j in ids:
                    if j not in out and font_ratio(shapes[j], ch, n) < FONT_RATIO and nearest(shapes[j], held) < NEAR_OWN_N * usual:
                        out[j] = n
                        changed = True
        for n, ids in by.items():
            sides = {out.get(i) for i in ids}
            if len(sides) != 1 or None in sides:
                continue
            m = sides.pop()
            k = 2 * pos[n] - pos[m]                      # the letter on n's other side: m, n, c in a row
            if not 0 <= k < len(order) or order[k] not in by:
                continue
            c = order[k]
            for j in by[c]:
                if j not in out and font_ratio(shapes[j], c, n) < FONT_RATIO:
                    out[j] = n
                    changed = True
    return out
