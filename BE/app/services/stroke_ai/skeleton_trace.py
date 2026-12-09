"""OT-1 stroke tracing, second version (2026-12-09; owner: "tách nét và làm mảnh nét đang kém").

Same contract as `recovery.trace` (binary ink -> pen paths in pixels, skeleton piece of each path, pen width), used by the
OT-1 v2 recovery. `recovery.trace` stays as it was for v1 and the OT-2 sample sheet reader.

What the first tracer did wrong, seen on `scripts/bench_ot1_strokes.py`:
  * thinning the raw binary mask: its ragged outline grows a spur at every bump, and each spur turns a plain line into
    a junction, so the line is cut there and the spur becomes a stroke of its own (a real letter came out in 5-10 pieces);
  * spurs were pruned only when shorter than 1.2 pen widths and only twice, junction blobs were left as they came out of
    the thinning (an X crossing is two Y junctions joined by a short bridge, so neither passes straight through);
  * at a junction only branches turning by 60 degrees or less were joined, measured on the first 10 pixels, which are
    bent towards the junction by the thinning itself;
  * a stroke cut by a removed ruling line or a faint spot stayed cut;
  * a loop (o, the bowl of a, d, the eye of e) started wherever the pixel scan met it.

What this one does:
  1. the ink outline is smoothed (blur at a tenth of the pen width, threshold at half) and holes smaller than half the
     pen's square are filled before thinning when the ink around them is a blot (a small o's bowl has a ring of ink one
     pen wide around it and stays open);
  2. Zhang-Suen thinning (as before), pixel graph (`recovery._graph`); a short piece standing alone that is far thinner
     than the pen (a bit of a removed grid line, a paper fibre) is dropped, and so is a column of small pieces stacked a few
     pen widths apart (what the ruling removal leaves of a vertical printed line);
  3. spurs: a branch from a junction to a free end is dropped when its tip stays inside the junction's own ink disc or
     when it is a hairline far thinner than the pen (a remnant of a removed grid line), repeated until nothing changes;
     junctions left with two branches are dissolved;
  4. junctions joined by a branch shorter than 1.5 pen widths are one junction (X crossings, thick joins); a loop shorter
     than 2.5 pen widths around, through ink thicker than the pen, is a pinhole in a blot, not a bowl, and is closed; a short rung between two strokes that
     touch side by side (the two sides of a narrow h or l loop) is taken out;
  5. at each junction the branches are paired by direction, measured past the junction's own ink over two pen widths:
     the pairing with the most pairs, then the least turning, each pair turning by at most 70 degrees (130 into or out of
     a loop hanging on the junction: the eye of e); a three-way junction continues through its best pair when that turns
     by 110 degrees or less (a stroke written through, the third branch is the one that ends there); 2-pixel dots, which
     have no edge in the graph, are kept as dots;
  6. stroke ends facing each other across a gap in the ink of up to one pen width (two when they face each other on one
     line) are joined (a stroke cut by a removed ruling line or a faint spot);
  7. Gaussian smoothing along the path (sigma a quarter of the pen width, ends kept), Douglas-Peucker;
  8. a closed loop starts at its top right and runs counter-clockwise, as o and a are written; open strokes left to
     right (top to bottom for upright ones), as before.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from app.core.errors import AppError
from app.services.stroke_ai import recovery as v1

SMOOTH_PEN = 0.1           # 1. outline blur, sigma in pen widths (off under 0.6 px; 0.16 cost 2 F1 points on thick pens)
HOLE_PEN2 = 0.5            # 1. holes smaller than this many pen-width squares are filled
BLOT_PEN = 0.9             #    when the ink around them is thicker than this many pen widths (half-width), a blot
SPUR_OUT_PEN = 0.3         # 3. spur: its tip sticks out of the junction's ink disc by less than this many pen widths,
HAIR_PEN = 0.18            #    or it is a hairline (half-width under this many pen widths)
HAIR_LEN_PEN = 3.0         #    shorter than this many pen widths;
DOT_W_PEN, DOT_H_PEN = 1.5, 3.0   # 2. a column of small pieces (at most this wide and high, in pen widths),
DOT_X_PEN = 0.7            #    centres within this many pen widths across,
DOT_SPAN_PEN = 12.0        #    at least DOT_COLUMN of them within this many pen widths up and down,
DOT_COLUMN = 3             #    is what is left of a vertical printed line, and is dropped
HAIR_ISO_PEN = 6.0         # 2. a piece of its own that thin and shorter than this many pen widths is dropped
RUNG_PEN = 2.0             # 4. a rung between two strokes that touch: shorter than this many pen widths,
RUNG_TURN = 45.0           #    both sides turning by at most this at its ends, the rung across them within this
SMALL_LOOP_PEN = 2.5       # 4. a loop shorter than this many pen widths around is a pinhole, not a bowl
SPUR_MAX_PEN = 1.5         #    never longer than the junction's radius plus this many pen widths
CROSS_BAR = True           # 3. two spurs across a stroke are a short cross bar and stay: within CROSS_BAR_APART_PEN pen
CROSS_BAR_APART_PEN = 1.0  #    widths of each other along the stroke, pointing apart within CROSS_BAR_ANGLE degrees of
CROSS_BAR_ANGLE = 35.0     #    a straight line, each at least CROSS_BAR_MIN_PEN pen widths long
CROSS_BAR_MIN_PEN = 0.5
UP_SPUR_MIN_PEN = 0.8      # 3. a spur at least this long that rises within UP_SPUR_ANGLE degrees of straight up stays:
UP_SPUR_ANGLE = 60.0       #    the horn of ư / ơ, an accent fused with its letter
CONTRACT_PEN = 1.5         # 4. junctions joined by a branch shorter than this many pen widths are one
TANGENT_PEN = 2.0          # 5. branch direction measured over this many pen widths
TURN_MAX = 70.0            # 5. a pair at a junction turns by at most this many degrees
TURN_MAX_3 = 110.0         # 5. ... at a three-way junction, the best pair by at most this
TURN_MAX_LOOP = 130.0      # 5. ... into or out of a loop that starts and ends at the junction (the eye of e, l)
GAP_PEN = 1.0              # 6. gaps in the ink up to this many pen widths are bridged
GAP_ANGLE = 40.0           # 6. ... when both ends point at each other within this many degrees,
GAP_FAR_PEN = 2.0          # 6. and up to this many when both are within GAP_FAR_ANGLE (a stroke across a removed
GAP_SIDE_PEN = 1.25        #    ends at most this many pen widths off each other's line (a slanted cut shifts them),
GAP_FAR_ANGLE = 22.0       #    grid line: the gap is the line's width plus the dark rim taken with it)
SIGMA_PEN = 0.7            # 7. smoothing along the path, in pen widths
SMOOTH_FLAT = True         # 7. smooth with 2 G - G G instead of G (see `_round`)
EPS_PEN = 0.035            # 7. Douglas-Peucker tolerance, in pen widths (at least MIN_EPS px)
MIN_EPS = 0.12


# ------------------------------------------------------------------------------------------------------------- 1. ink
def _pen_estimate(ink: np.ndarray) -> float:
    """Pen width from the distance transform's ridge (twice the median half-width), before any thinning."""
    m = (ink > 0).astype(np.uint8)
    dt = cv2.distanceTransform(m, cv2.DIST_L2, 5)
    ridge = (dt > 0) & (dt >= cv2.dilate(dt, np.ones((3, 3), np.uint8)))
    vals = dt[ridge]
    return max(2.0 * float(np.median(vals)) - 0.5, 1.0) if vals.size else 1.0


def _clean(ink: np.ndarray, pen: float) -> np.ndarray:
    m = (ink > 0).astype(np.uint8)
    sigma = SMOOTH_PEN * pen
    if sigma >= 0.6:
        m = (cv2.GaussianBlur(m.astype(np.float32), (0, 0), sigma) >= 0.5).astype(np.uint8)
    # fill pinholes: a speck of paper inside a blot thins into a tiny loop. The bowl of a small o has a hole as small,
    # but its ink is a ring one pen wide; a blot around a pinhole is thicker than the pen
    contours, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is not None:
        small = HOLE_PEN2 * pen * pen
        holes = [c for c, h in zip(contours, hier[0]) if h[3] >= 0 and cv2.contourArea(c) < small]
        if holes:
            dt = cv2.distanceTransform(m, cv2.DIST_L2, 5)
            reach = max(2, int(round(pen)))
            fill = []
            for c in holes:
                x, y, bw, bh = cv2.boundingRect(c)
                x0, y0 = max(x - reach, 0), max(y - reach, 0)
                if float(dt[y0:y + bh + reach, x0:x + bw + reach].max()) > BLOT_PEN * pen:
                    fill.append(c)
            if fill:
                cv2.drawContours(m, fill, -1, 1, cv2.FILLED)
    return m * 255


# ------------------------------------------------------------------------------------------------------------ graph
class _Graph:
    """Skeleton graph: edges are pixel chains (first / last point at their node's position), nodes are junctions or
    free ends."""

    def __init__(self, edges: list, closed: list[np.ndarray]) -> None:
        self.pts: dict[int, np.ndarray] = {}
        self.a: dict[int, int] = {}
        self.b: dict[int, int] = {}
        self.ends: dict[int, list[tuple[int, int]]] = {}
        self.pos: dict[int, np.ndarray] = {}
        self.closed = list(closed)
        self._next_node = 0
        self._next_edge = 0
        remap: dict[int, int] = {}
        for e in edges:
            if len(e.pts) < 2:
                continue
            if e.a not in remap:
                remap[e.a] = self._new_node(e.pts[0])
            a = remap[e.a]
            if e.b is None:
                b = self._new_node(e.pts[-1])                  # chain ran into itself: a free end
            else:
                if e.b not in remap:
                    remap[e.b] = self._new_node(e.pts[-1])
                b = remap[e.b]
            self._add_edge(np.asarray(e.pts, float), a, b)

    def _new_node(self, p) -> int:
        n = self._next_node
        self._next_node += 1
        self.pos[n] = np.asarray(p, float)
        self.ends[n] = []
        return n

    def _add_edge(self, pts: np.ndarray, a: int, b: int) -> int:
        i = self._next_edge
        self._next_edge += 1
        self.pts[i], self.a[i], self.b[i] = pts, a, b
        self.ends[a].append((i, 0))
        self.ends[b].append((i, 1))
        return i

    def remove_edge(self, i: int) -> None:
        a, b = self.a.pop(i), self.b.pop(i)
        del self.pts[i]
        self.ends[a] = [x for x in self.ends[a] if x[0] != i]
        self.ends[b] = [x for x in self.ends[b] if x[0] != i]

    def deg(self, n: int) -> int:
        return len(self.ends[n])

    def away(self, i: int, end: int) -> np.ndarray:
        """Points of edge i starting at its `end`."""
        return self.pts[i] if end == 0 else self.pts[i][::-1]

    def length(self, i: int) -> float:
        return float(np.linalg.norm(np.diff(self.pts[i], axis=0), axis=1).sum())

    def dissolve(self) -> None:
        """Nodes with exactly two branches are not junctions: join the two edges (a lone loop becomes closed)."""
        for n in list(self.ends):
            if self.deg(n) != 2:
                continue
            (i, ei), (j, ej) = self.ends[n]
            if i == j:                                         # a loop hanging on nothing
                self.closed.append(self.pts[i])
                self.remove_edge(i)
                continue
            p = self.away(i, ei)[::-1]                         # ... -> n
            q = self.away(j, ej)                               # n -> ...
            start = self.a[i] if ei == 1 else self.b[i]
            stop = self.b[j] if ej == 0 else self.a[j]
            self.remove_edge(i)
            self.remove_edge(j)
            self._add_edge(np.concatenate([p, q[1:]]), start, stop)
        for n in [n for n in self.ends if not self.ends[n]]:
            del self.ends[n]
            del self.pos[n]

    def contract(self, max_len: float) -> None:
        """Junctions joined by a short branch become one junction (at their mean position)."""
        parent = {n: n for n in self.ends}

        def find(n: int) -> int:
            while parent[n] != n:
                parent[n] = parent[parent[n]]
                n = parent[n]
            return n

        short = [i for i in self.pts if self.a[i] != self.b[i] and self.deg(self.a[i]) >= 3
                 and self.deg(self.b[i]) >= 3 and self.length(i) < max_len]
        if not short:
            return
        for i in short:
            ra, rb = find(self.a[i]), find(self.b[i])
            if ra != rb:
                parent[rb] = ra
        groups: dict[int, list[int]] = {}
        for n in self.ends:
            groups.setdefault(find(n), []).append(n)
        for i in short:
            if i in self.pts and find(self.a[i]) == find(self.b[i]):
                self.remove_edge(i)
        for root, members in groups.items():
            if len(members) < 2:
                continue
            centre = np.mean([self.pos[m] for m in members], axis=0)
            new = self._new_node(centre)
            for m in members:
                for i, end in self.ends[m]:
                    pts = self.pts[i].copy()
                    if end == 0:
                        pts[0] = centre
                        self.a[i] = new
                    else:
                        pts[-1] = centre
                        self.b[i] = new
                    self.pts[i] = pts
                    self.ends[new].append((i, end))
                del self.ends[m]
                del self.pos[m]


def _is_spur(g: _Graph, i: int, junction: int, radius, pen: float) -> bool:
    """A branch from `junction` to a free end is a spur when its tip stays inside the junction's own ink (it only reaches
    the outline: a bump of a ragged edge, a corner) or when it is a hairline far thinner than the pen (a remnant of a
    removed grid line, a paper fibre). A short real tail (the halves of a t's cross bar) sticks out of the junction's disc
    by about half a pen width and has the pen's width, so it stays."""
    pts = g.away(i, 0 if g.a[i] == junction else 1)
    length = g.length(i)
    r = radius(pts[0])
    if length > r + SPUR_MAX_PEN * pen:
        return False
    if float(np.linalg.norm(pts[-1] - pts[0])) - r < SPUR_OUT_PEN * pen + 0.5:
        return True
    d = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    body = pts[(d > r) & (d < length - 0.5)]
    if len(body) >= 2 and length < HAIR_LEN_PEN * pen:
        return float(np.median([radius(q) for q in body])) < HAIR_PEN * pen
    return False


def _drop_rungs(g: _Graph, radius, pen: float) -> None:
    """Two strokes running side by side that touch (the two sides of a narrow loop, an h or l ascender) are joined in the
    skeleton by a short rung across: two three-way junctions whose other branches carry on straight. The rung is not
    written, so it is taken out and each side runs through."""
    for i in list(g.pts):
        if i not in g.pts:
            continue
        a, b = g.a[i], g.b[i]
        if a == b or g.deg(a) != 3 or g.deg(b) != 3 or g.length(i) >= RUNG_PEN * pen:
            continue
        rung = g.pts[i][-1] - g.pts[i][0]
        rung = rung / max(float(np.linalg.norm(rung)), 1e-9)
        ok = True
        for n in (a, b):
            others = [x for x in g.ends[n] if x[0] != i]
            if len(others) != 2:
                ok = False
                break
            r = radius(g.pos[n])
            u, v = (_tangent(g.away(*x), r, TANGENT_PEN * pen) for x in others)
            if np.dot(u, v) > -math.cos(math.radians(RUNG_TURN)):  # the side does not carry on straight
                ok = False
                break
            side = (v - u) / max(float(np.linalg.norm(v - u)), 1e-9)
            if abs(float(np.dot(side, rung))) > math.cos(math.radians(90 - RUNG_TURN)):
                ok = False                                     # the rung is not across the side
                break
        if ok:
            g.remove_edge(i)
    g.dissolve()


def _drop_small_cycles(g: _Graph, radius, pen: float) -> None:
    """A loop shorter than SMALL_LOOP_PEN pen widths around is a pinhole in a blot of ink, not the bowl of a letter: a
    loop on one junction loses its edge, two junctions joined twice lose the longer edge."""
    limit = SMALL_LOOP_PEN * pen

    def blot(*edges: int) -> bool:                             # the loop runs through ink thicker than the pen
        return float(np.median([radius(q) for i in edges for q in g.pts[i]])) > BLOT_PEN * pen * 0.8

    for i in [i for i in g.pts if g.a[i] == g.b[i] and g.deg(g.a[i]) >= 3 and g.length(i) < limit]:
        if blot(i):
            g.remove_edge(i)
    by_pair: dict[tuple[int, int], list[int]] = {}
    for i in g.pts:
        if g.a[i] != g.b[i]:
            by_pair.setdefault((min(g.a[i], g.b[i]), max(g.a[i], g.b[i])), []).append(i)
    for edges in by_pair.values():
        if len(edges) < 2:
            continue
        edges = sorted(edges, key=g.length)
        if g.length(edges[0]) + g.length(edges[1]) < limit and blot(edges[0], edges[1]):
            g.remove_edge(edges[1])
    g.dissolve()


def _without_cross_bars(g: _Graph, cut: list, pen: float) -> list:
    """Spurs that are the two halves of a short bar across a stroke are kept: two of them leaving the stroke at (nearly)
    the same place in opposite directions. In a small photo the bar of a t is a bump on either side of the stem, each
    inside the junction's own ink, so each alone is a spur ("trong" came out "lrong", 2026-12-09); a bump of a ragged
    outline has no partner across the stroke."""
    if not CROSS_BAR:
        return cut
    info = []
    for _, i, junction in cut:
        pts = g.away(i, 0 if g.a[i] == junction else 1)
        d = pts[-1] - pts[0]
        n = float(np.linalg.norm(d))
        info.append((pts[0], d / n if n > 0 else d, n))
    keep = set()
    lim = np.cos(np.radians(180.0 - CROSS_BAR_ANGLE))
    for x in range(len(cut)):
        for y in range(x + 1, len(cut)):
            (pa, da, na), (pb, db, nb) = info[x], info[y]
            if min(na, nb) < CROSS_BAR_MIN_PEN * pen or float(np.linalg.norm(pa - pb)) > CROSS_BAR_APART_PEN * pen:
                continue
            if float(da @ db) <= lim:
                keep.update((x, y))
    if UP_SPUR_MIN_PEN:
        # a short tail rising off the top of a letter is the horn of ư / ơ, or an accent the photo fused with its
        # letter ("người", "hướng" lost theirs, 2026-12-09): kept. Tails pointing down or sideways are the ragged
        # outline as before
        for k, (_, d, n) in enumerate(info):
            if n >= UP_SPUR_MIN_PEN * pen and d[1] <= -np.cos(np.radians(UP_SPUR_ANGLE)):
                keep.add(k)
    return [c for k, c in enumerate(cut) if k not in keep]


def _prune_spurs(g: _Graph, radius, pen: float) -> None:
    for _ in range(6):
        cut = []
        for i in list(g.pts):
            a, b = g.a[i], g.b[i]
            if a == b:
                continue
            da, db = g.deg(a), g.deg(b)
            if (da == 1) == (db == 1):                         # both ends free (a piece of its own) or both junctions
                continue
            junction = b if da == 1 else a
            if g.deg(junction) >= 3 and _is_spur(g, i, junction, radius, pen):
                cut.append((g.length(i), i, junction))
        cut = _without_cross_bars(g, cut, pen)
        if not cut:
            return
        # shortest first, and never two from one junction in a round (a fork of two short tails keeps one)
        done: set[int] = set()
        for _, i, junction in sorted(cut):
            if junction in done or i not in g.pts or g.deg(junction) < 3:
                continue
            g.remove_edge(i)
            done.add(junction)
        g.dissolve()


# ------------------------------------------------------------------------------------------------------- 5. pairing
def _tangent(pts: np.ndarray, skip: float, span: float) -> np.ndarray:
    d = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    total = d[-1]
    if total < 1e-9:
        return np.zeros(2)
    s0 = min(skip, 0.4 * total)
    s1 = min(s0 + span, total)
    p0 = np.array([np.interp(s0, d, pts[:, 0]), np.interp(s0, d, pts[:, 1])])
    p1 = np.array([np.interp(s1, d, pts[:, 0]), np.interp(s1, d, pts[:, 1])])
    v = p1 - p0
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-9 else v


def _matching(n_ends: int, allowed: dict[tuple[int, int], float]) -> list[tuple[int, int]]:
    """The pairing of a junction's branches with the most pairs, then the least total turn (exhaustive: a junction has
    few branches)."""
    best: tuple[int, float, list] = (0, 0.0, [])

    def walk(free: list[int], chosen: list, turn: float) -> None:
        nonlocal best
        if (len(chosen), -turn) > (best[0], -best[1]):
            best = (len(chosen), turn, list(chosen))
        if len(free) < 2:
            return
        u, rest = free[0], free[1:]
        walk(rest, chosen, turn)                               # u stays an end
        for k, v in enumerate(rest):
            t = allowed.get((u, v))
            if t is not None:
                walk(rest[:k] + rest[k + 1:], chosen + [(u, v)], turn + t)

    walk(list(range(n_ends)), [], 0.0)
    return best[2]


def _pairs(g: _Graph, radius, pen: float) -> dict[tuple[int, int], tuple[int, int]]:
    pair: dict[tuple[int, int], tuple[int, int]] = {}
    for n, lst in g.ends.items():
        if len(lst) < 2:
            continue
        r = radius(g.pos[n])
        vec = [_tangent(g.away(*x), r, TANGENT_PEN * pen) for x in lst]
        loops = {i for i, _ in lst if g.a[i] == g.b[i]}
        turns: dict[tuple[int, int], float] = {}
        for u in range(len(lst)):
            for v in range(u + 1, len(lst)):
                if lst[u][0] == lst[v][0]:
                    continue                                   # the two ends of one loop: not a way through
                turns[(u, v)] = 180.0 - math.degrees(math.acos(float(np.clip(np.dot(vec[u], vec[v]), -1, 1))))
        if len(lst) == 2:
            allowed = turns
        else:
            limit = {k: TURN_MAX_LOOP if (lst[k[0]][0] in loops or lst[k[1]][0] in loops) else TURN_MAX
                     for k in turns}
            allowed = {k: t for k, t in turns.items() if t <= limit[k]}
            if len(lst) == 3 and not allowed and turns:
                k = min(turns, key=turns.get)
                if turns[k] <= TURN_MAX_3:
                    allowed = {k: turns[k]}
        if len(lst) > 8:                                       # never seen on handwriting; keep it cheap
            chosen, used = [], set()
            for k in sorted(allowed, key=allowed.get):
                if k[0] not in used and k[1] not in used:
                    chosen.append(k)
                    used.update(k)
        else:
            chosen = _matching(len(lst), allowed)
        for u, v in chosen:
            pair[lst[u]], pair[lst[v]] = lst[v], lst[u]
    return pair


def _assemble(g: _Graph, pair) -> list[np.ndarray]:
    seen: set[int] = set()
    out: list[np.ndarray] = []
    for i in list(g.pts):
        if i in seen:
            continue
        seen.add(i)
        forward = [g.pts[i]]
        nxt = pair.get((i, 1))
        while nxt and nxt[0] not in seen:
            j, end = nxt
            seen.add(j)
            forward.append(g.away(j, end))
            nxt = pair.get((j, 1 - end))
        backward = []
        prv = pair.get((i, 0))
        while prv and prv[0] not in seen:
            j, end = prv
            seen.add(j)
            backward.append(g.away(j, end)[::-1])
            prv = pair.get((j, 1 - end))
        parts = backward[::-1] + forward
        merged = [parts[0]]
        for p in parts[1:]:
            merged.append(p[1:] if np.allclose(merged[-1][-1], p[0], atol=1e-6) else p)
        out.append(np.concatenate(merged))
    return out


# ------------------------------------------------------------------------------------------------------ 6. gaps
def _end_dir(p: np.ndarray, at_end: bool, span: float, skip: float = 0.0) -> np.ndarray:
    """Direction the stroke is heading when it leaves through this end, measured from `skip` px back (thinning bends
    the last pen width of a stroke cut at a slant)."""
    q = p[::-1] if at_end else p
    return -_tangent(q, skip, span)


def _bridge(strokes: list[np.ndarray], pen: float) -> list[np.ndarray]:
    near, far = (GAP_PEN + 1.0) * pen, (GAP_FAR_PEN + 1.0) * pen      # thinning pulls each end in by half a pen
    cos_near, cos_far = math.cos(math.radians(GAP_ANGLE)), math.cos(math.radians(GAP_FAR_ANGLE))
    live = [s for s in strokes if len(s) >= 2]
    while True:
        open_ = [k for k, s in enumerate(live) if np.linalg.norm(s[0] - s[-1]) > 1.0 and _length(s) >= pen]
        ends = [(k, e) for k in open_ for e in (0, 1)]
        if len(ends) < 2:
            return live
        pos = np.array([live[k][-1] if e else live[k][0] for k, e in ends])
        dirs = [_end_dir(live[k], bool(e), TANGENT_PEN * pen, pen) for k, e in ends]
        best = None
        for u in range(len(ends)):
            d = np.linalg.norm(pos - pos[u], axis=1)
            for v in np.nonzero((d <= far) & (d > 0))[0].tolist():
                if v <= u or ends[u][0] == ends[v][0]:
                    continue
                gdir = (pos[v] - pos[u]) / d[v]
                c = min(float(np.dot(dirs[u], gdir)), float(np.dot(dirs[v], -gdir)))
                if d[v] <= near and c >= cos_near:
                    score = d[v] / pen + 2.0 * (1.0 - c)
                else:
                    # far: the two ends face each other and lie on one line (a cut across the stroke at a slant moves
                    # them sideways a little, so the gap itself may lean)
                    face = -float(np.dot(dirs[u], dirs[v]))
                    gap = pos[v] - pos[u]
                    side = max(abs(float(np.cross(dirs[u], gap))), abs(float(np.cross(dirs[v], gap))))
                    if face < cos_far or side > GAP_SIDE_PEN * pen or float(np.dot(dirs[u], gap)) <= 0:
                        continue
                    score = d[v] / pen + 2.0 * (1.0 - face) + 1.0
                if best is None or score < best[0]:
                    best = (score, u, v)
        if best is None:
            return live
        _, u, v = best
        (ku, eu), (kv, ev) = ends[u], ends[v]
        a = live[ku] if eu == 1 else live[ku][::-1]           # ... -> end u
        b = live[kv] if ev == 0 else live[kv][::-1]           # end v -> ...
        joined = np.concatenate([a, b])
        live = [s for k, s in enumerate(live) if k not in (ku, kv)] + [joined]


def _length(p: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0


# ------------------------------------------------------------------------------------------------------ 7-8. polish
def _round(pts: np.ndarray, sigma: float, closed: bool) -> np.ndarray:
    """7. the path smoothed along itself. A plain Gaussian wide enough to round the pixel steps of the skeleton also
    pulls every curve inwards (bowls shrink, F1 falls); `2 G - G G` leaves gentle curves where they are and still
    removes the steps and kinks (SMOOTH_FLAT)."""
    once = _gauss(pts, sigma, closed)
    if not SMOOTH_FLAT or once is pts:
        return once
    return 2.0 * once - _gauss(once, sigma, closed)


def _gauss(pts: np.ndarray, sigma: float, closed: bool) -> np.ndarray:
    if sigma < 0.5 or len(pts) < 5:
        return pts
    r = int(math.ceil(2.5 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    if closed:
        body = pts[:-1]
        padded = np.concatenate([body[-r:], body, body[:r]]) if len(body) > r else None
        if padded is None:
            return pts
        out = np.stack([np.convolve(padded[:, c], k, mode="valid") for c in range(2)], 1)
        return np.concatenate([out, out[:1]])
    r = min(r, len(pts) - 1)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    head = 2 * pts[0] - pts[r:0:-1]                           # point reflection keeps the end and its direction
    tail = 2 * pts[-1] - pts[-2:-r - 2:-1]
    padded = np.concatenate([head, pts, tail])
    out = np.stack([np.convolve(padded[:, c], k, mode="valid") for c in range(2)], 1)
    out[0], out[-1] = pts[0], pts[-1]
    return out


def _start_loop(pts: np.ndarray) -> np.ndarray:
    """A closed loop starts at its top right and runs counter-clockwise on the page (y down)."""
    body = pts[:-1]
    x, y = body[:, 0], body[:, 1]
    area = 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))
    if area > 0:                                               # clockwise on the page
        body = body[::-1]
    h = max(float(np.ptp(body[:, 1])), 1.0)
    k = int(np.argmin(body[:, 1] - 0.5 * h * (body[:, 0] - body[:, 0].min()) / max(float(np.ptp(body[:, 0])), 1.0)))
    body = np.roll(body, -k, axis=0)
    return np.concatenate([body, body[:1]])


def _drop_hairlines(sk: np.ndarray, dt: np.ndarray, pen: float) -> np.ndarray:
    """A short piece standing alone that is far thinner than the pen is not writing: a bit of a removed grid line, a
    paper fibre. Dots of the pen (i, the dot under a) have the pen's width and stay."""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(sk.astype(np.uint8), connectivity=8)
    if n <= 1:
        return sk
    ys, xs = np.nonzero(sk)
    lab = labels[ys, xs]
    r = dt[ys, xs]
    count = np.bincount(lab, minlength=n)
    order = np.argsort(lab, kind="stable")
    starts = np.r_[0, np.cumsum(count)[:-1]]
    drop = np.zeros(n, bool)
    for i in range(1, n):
        if count[i] >= HAIR_ISO_PEN * pen:
            continue
        med = float(np.median(r[order[starts[i]:starts[i] + count[i]]]))
        drop[i] = med < HAIR_PEN * pen + 0.5
    return sk & ~drop[labels]


def _drop_dotted_lines(sk: np.ndarray, pen: float) -> np.ndarray:
    """A column of small pieces one above the other is what the ruling removal leaves of a vertical printed line that
    the writing hid in places (dots and dashes a few pen widths apart). Tone marks and dots of letters are never stacked
    like that: lines of writing are further apart. Only vertical (the page is deskewed): marks along a line of writing
    stand side by side at one height."""
    n, labels, stats, cents = cv2.connectedComponentsWithStats(sk.astype(np.uint8), connectivity=8)
    small = [i for i in range(1, n) if stats[i, cv2.CC_STAT_WIDTH] <= DOT_W_PEN * pen
             and stats[i, cv2.CC_STAT_HEIGHT] <= DOT_H_PEN * pen]
    if len(small) < 3:
        return sk
    c = cents[small]
    drop = np.zeros(n, bool)
    for k, i in enumerate(small):
        near = (np.abs(c[:, 0] - c[k, 0]) <= DOT_X_PEN * pen) & (np.abs(c[:, 1] - c[k, 1]) <= DOT_SPAN_PEN * pen)
        if int(near.sum()) - 1 >= DOT_COLUMN - 1:
            drop[i] = True
    return sk & ~drop[labels]


def _dots(sk: np.ndarray, g: _Graph) -> list[np.ndarray]:
    """Skeleton pieces with no edge (a dot of a few pixels, all of them ends) become a dot, as the robot taps them."""
    n, labels, stats, cents = cv2.connectedComponentsWithStats(sk.astype(np.uint8), connectivity=8)
    covered = np.zeros(n, bool)
    covered[0] = True
    h, w = sk.shape
    for p in list(g.pts.values()) + g.closed:
        for q in p[:: max(1, len(p) // 4)]:
            x, y = int(round(q[0])), int(round(q[1]))
            if 0 <= y < h and 0 <= x < w and labels[y, x]:
                covered[labels[y, x]] = True
    out = []
    for i in np.nonzero(~covered)[0].tolist():
        x, y = cents[i]
        out.append(np.array([[x - 0.6, y], [x + 0.6, y]]))
    return out


def trace(ink: np.ndarray, debug: dict | None = None) -> tuple[list[np.ndarray], list[int], float]:
    """Binary ink (uint8, ink > 0) -> (pen paths in pixels, skeleton component of each path, pen width in pixels)."""
    h, w = ink.shape
    pen = _pen_estimate(ink)
    clean = _clean(ink, pen)
    sk = v1._drop_corner_pixels(v1.zhang_suen(clean))
    if not sk.any():
        raise AppError(422, "NO_STROKES_FOUND", "Không tìm thấy nét chữ trong ảnh. Hãy kiểm tra độ tương phản.")
    width_px = max(float((ink > 0).sum()) / max(int(sk.sum()), 1), 1.0)      # as `recovery.trace`: ink area / length
    dt = cv2.distanceTransform((clean > 0).astype(np.uint8), cv2.DIST_L2, 5)

    def radius(p: np.ndarray) -> float:
        x, y = int(round(p[0])), int(round(p[1]))
        return float(dt[min(max(y, 0), h - 1), min(max(x, 0), w - 1)])

    sk = _drop_dotted_lines(_drop_hairlines(sk, dt, pen), pen)
    if not sk.any():
        raise AppError(422, "NO_STROKES_FOUND", "Không tìm thấy nét chữ trong ảnh. Hãy kiểm tra độ tương phản.")
    edges, _, closed = v1._graph(sk)
    g = _Graph(edges, closed)
    g.dissolve()
    _prune_spurs(g, radius, pen)
    _drop_rungs(g, radius, pen)
    g.contract(CONTRACT_PEN * pen)
    g.dissolve()
    _drop_small_cycles(g, radius, pen)
    _prune_spurs(g, radius, pen)
    pair = _pairs(g, radius, pen)
    raw = _bridge(_assemble(g, pair) + g.closed, pen) + _dots(sk, g)
    raw = [p for p in raw if len(p) >= 2]
    if not raw:
        raise AppError(422, "NO_STROKES_FOUND", "Không tìm thấy nét chữ trong ảnh. Hãy kiểm tra độ tương phản.")
    if len(raw) > v1.MAX_STROKES:
        raise AppError(422, "IMAGE_TOO_NOISY", "Ảnh quá nhiễu hoặc quá phức tạp để phục dựng tự động.")

    eps = max(MIN_EPS, EPS_PEN * pen)
    out = []
    for p in raw:
        closed_loop = len(p) > 4 and np.linalg.norm(p[0] - p[-1]) <= 1.5
        if closed_loop:
            p = np.concatenate([p[:-1], p[:1]]) if np.linalg.norm(p[0] - p[-1]) > 1e-9 else p
            p = _start_loop(_round(p, SIGMA_PEN * pen, True))
            # Douglas-Peucker on a path whose two ends coincide drops the closing piece: simplified as two halves
            k = int(np.argmax(np.linalg.norm(p - p[0], axis=1)))
            q = np.concatenate([v1._simplify(p[:k + 1], eps), v1._simplify(p[k:], eps)[1:]]) if 0 < k < len(p) - 1 else p
            out.append(q if len(q) >= 4 else p)
        else:
            out.append(v1._orient(v1._simplify(_round(p, SIGMA_PEN * pen, False), eps)))

    labels = cv2.connectedComponents(sk.astype(np.uint8), connectivity=8)[1]
    near = cv2.dilate(labels.astype(np.float32), np.ones((3, 3), np.uint8)).astype(np.int32)
    comp_of = []
    for p in out:
        comp = 0
        for q in p[:: max(1, len(p) // 6)]:
            x, y = int(round(q[0])), int(round(q[1]))
            if 0 <= y < h and 0 <= x < w and near[y, x] > 0:
                comp = int(near[y, x])
                break
        comp_of.append(comp)

    if debug is not None:
        debug["skeleton"] = sk
        debug["junctions"] = [g.pos[n] for n in g.ends if g.deg(n) >= 3]
        debug["ends"] = [g.pos[n] for n in g.ends if g.deg(n) == 1]
        debug["pen"] = pen
    return out, comp_of, width_px
