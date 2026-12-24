"""Stroke recovery from a photo/scan of handwriting (OT-1, FR-33, FR-34).

Classic computer vision, no learned model:
  1. illumination flattening + Otsu binarisation, small-angle deskew, speckle removal
  2. Zhang-Suen thinning (the skeletonisation named in the project proposal)
  3. skeleton -> pixel graph -> edges between end/junction pixels, short spurs pruned
  4. at every junction edges are paired by direction continuity, so a pen path runs straight through
  5. polylines smoothed + simplified; start point chosen left-to-right (top-to-bottom for verticals)
  6. strokes ordered in reading order (lines -> words), small marks (tone marks, dots) written after
     the word they belong to, as the SRS asks for Vietnamese diacritics (S4)
  7. fitted onto the paper; similarity = IoU between the original ink and the recovered strokes redrawn
     at the measured pen width.

Limits (not validated on a Vietnamese handwriting test set yet; NFR-02 needs that benchmark):
the stroke ORDER and DIRECTION are heuristics (Doermann & Rosenfeld style), overlapping strokes and
heavy cursive loops can be traced in a different order than the writer used, and the similarity is a
pixel IoU, not the stroke-aligned IoU against ground-truth pen trajectories.
"""
import heapq
import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from app.core.errors import AppError
from app.services import image_guard
from app.services.handwriting_image import _apply_orientation
from app.services.stroke_ai.regions import RegionDraft, label_for
from app.services.stroke_ai.trajectory import sheet_mm, Page, Stroke

MAX_SIDE_PX = 1600
MAX_STROKES = 4000
_NEIGH = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


@dataclass
class RecoveryStats:
    similarity: float                 # 0..100, pixel IoU of ink vs redrawn strokes
    n_strokes: int
    mm_per_px: float
    stroke_width_mm: float
    deskew_deg: float
    warnings: list[str] = field(default_factory=list)
    regions: list[RegionDraft] = field(default_factory=list)      # U4: one per word, page_no left at 1


# ---------------------------------------------------------------------------------------------
# 1. preprocessing
# ---------------------------------------------------------------------------------------------
def _flatten(gray: np.ndarray) -> np.ndarray:
    k = max(15, (min(gray.shape) // 30) | 1)
    background = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    flat = cv2.divide(gray, np.maximum(background, 1), scale=255)           # flatten uneven light / yellowed paper
    return cv2.GaussianBlur(flat, (3, 3), 0)


FAINT_ALPHA = 0.5       # second threshold half-way between Otsu and the paper level (U3 benchmark 2026-11-12)
FAINT_FILL_MAX = 0.5    # a faint piece must look like a pen line (thin), not a blotch / shadow


def _binarise(gray: np.ndarray) -> np.ndarray:
    """Otsu on the flattened image, plus FAINT ink: pieces darker than a second, lighter threshold that do not touch the
    strong ink, are big enough and thin like a pen line. Without them washed-out words vanished silently (U3: 91% of the
    regions in a faded box were lost); kept, they come out of recovery with low `contrast` and so are labelled RESTORED."""
    flat = _flatten(gray)
    t, strong = cv2.threshold(flat, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if not strong.any() or strong.all():
        return strong
    paper = float(np.median(flat[strong == 0]))
    weak = ((flat < t + (paper - t) * FAINT_ALPHA) & (cv2.dilate(strong, np.ones((5, 5), np.uint8)) == 0)).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(weak, connectivity=8)
    h, w = gray.shape
    min_area = max(12, int(0.00003 * h * w))
    keep = np.zeros(n, bool)
    for i in range(1, n):
        a, bw, bh = stats[i, cv2.CC_STAT_AREA], stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]
        keep[i] = a >= min_area and a / (bw * bh) <= FAINT_FILL_MAX and max(bw, bh) >= 8
    return np.where(keep[lab], 255, strong).astype(np.uint8)


def _deskew(ink: np.ndarray) -> tuple[np.ndarray, float]:
    """Rotate by the angle in [-5, 5] deg that makes text lines most horizontal (projection profile)."""
    small = cv2.resize(ink, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA) if max(ink.shape) > 800 else ink
    h, w = small.shape
    centre = (w / 2, h / 2)

    def score(angle: float) -> float:
        m = cv2.getRotationMatrix2D(centre, angle, 1.0)
        rot = cv2.warpAffine(small, m, (w, h), flags=cv2.INTER_NEAREST)
        return float(np.var(rot.sum(axis=1, dtype=np.float64)))

    base = score(0.0)
    best, best_angle = base, 0.0
    for a in np.arange(-5.0, 5.01, 0.5):
        s = score(float(a))
        if s > best:
            best, best_angle = s, float(a)
    if best_angle == 0.0 or best < base * 1.05:
        return ink, 0.0
    hh, ww = ink.shape
    m = cv2.getRotationMatrix2D((ww / 2, hh / 2), best_angle, 1.0)
    return cv2.warpAffine(ink, m, (ww, hh), flags=cv2.INTER_NEAREST), best_angle


def _remove_specks(ink: np.ndarray) -> np.ndarray:
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    h, w = ink.shape
    keep = np.zeros(n, bool)
    min_area = max(6, int(0.000012 * h * w))
    for i in range(1, n):
        a = stats[i, cv2.CC_STAT_AREA]
        keep[i] = min_area <= a <= 0.3 * h * w
    return (keep[lab] * 255).astype(np.uint8)


# ---------------------------------------------------------------------------------------------
# 2. Zhang-Suen thinning (vectorised)
# ---------------------------------------------------------------------------------------------
def _zhang_suen_luts() -> tuple[np.ndarray, np.ndarray]:
    """For each of the 256 neighbourhoods (bit i = neighbour p2..p9, clockwise from north), whether Zhang-Suen deletes
    the centre in sub-step 0 / 1. The same rules as the textbook loop, looked up instead of recomputed per pixel."""
    luts = []
    for step in (0, 1):
        t = np.zeros(256, bool)
        for code in range(256):
            p2, p3, p4, p5, p6, p7, p8, p9 = ((code >> i) & 1 for i in range(8))
            b = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            seq = (p2, p3, p4, p5, p6, p7, p8, p9, p2)
            a = sum(seq[i] == 0 and seq[i + 1] == 1 for i in range(8))
            if step == 0:
                cond = p2 * p4 * p6 == 0 and p4 * p6 * p8 == 0
            else:
                cond = p2 * p4 * p8 == 0 and p2 * p6 * p8 == 0
            t[code] = 2 <= b <= 6 and a == 1 and cond
        luts.append(t)
    return luts[0], luts[1]


_ZS_LUTS = _zhang_suen_luts()


def zhang_suen(ink: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning. Neighbourhoods are packed into one byte and looked up (`_ZS_LUTS`): the same result as the
    per-pixel rules, about 3x faster on a 2000 px page (test_stroke_ai keeps the reference loop)."""
    img = np.pad((ink > 0).astype(np.uint8), 1)
    while True:
        changed = False
        for step in (0, 1):
            p = img
            code = (p[:-2, 1:-1] | (p[:-2, 2:] << 1) | (p[1:-1, 2:] << 2) | (p[2:, 2:] << 3)
                    | (p[2:, 1:-1] << 4) | (p[2:, :-2] << 5) | (p[1:-1, :-2] << 6) | (p[:-2, :-2] << 7))
            centre = p[1:-1, 1:-1]
            mask = (centre == 1) & _ZS_LUTS[step][code]
            if mask.any():
                centre[mask] = 0
                changed = True
        if not changed:
            return img[1:-1, 1:-1].astype(bool)


def _drop_corner_pixels(sk: np.ndarray) -> np.ndarray:
    """Remove L-shaped redundant pixels left by thinning so that chains are 1 pixel wide (deg 2)."""
    pad = np.pad(sk.astype(np.uint8), 1)
    for _ in range(3):
        n8 = sum(np.roll(np.roll(pad, dy, 0), dx, 1) for dy, dx in _NEIGH)
        cand = np.argwhere((pad == 1) & (n8 == 2))
        removed = False
        for y, x in cand:
            if pad[y, x] != 1:
                continue
            n, s, w, e = pad[y - 1, x], pad[y + 1, x], pad[y, x - 1], pad[y, x + 1]
            diag = pad[y - 1, x - 1] + pad[y - 1, x + 1] + pad[y + 1, x - 1] + pad[y + 1, x + 1]
            total = int(n + s + w + e + diag)
            if total == 2 and int(n + s + w + e) == 2 and not (n and s) and not (w and e):
                pad[y, x] = 0
                removed = True
        if not removed:
            break
    return pad[1:-1, 1:-1].astype(bool)


# ---------------------------------------------------------------------------------------------
# 3-4. skeleton -> graph -> strokes
# ---------------------------------------------------------------------------------------------
BLOB_MIN = 6             # `_graph`: node pixels in one cluster from which a meeting of lines is a stretch, not a point


@dataclass
class _Edge:
    pts: np.ndarray              # (n, 2) float x, y; first/last are node centroids when the edge has nodes
    a: int | None                # node cluster at the start (None for a closed loop)
    b: int | None


def _graph(sk: np.ndarray) -> tuple[list[_Edge], dict[int, list[tuple[int, int]]], list[np.ndarray]]:
    ys, xs = np.nonzero(sk)
    n = len(ys)
    idmap = -np.ones((sk.shape[0] + 2, sk.shape[1] + 2), np.int32)
    idmap[ys + 1, xs + 1] = np.arange(n, dtype=np.int32)
    adj: list[list[int]] = [[] for _ in range(n)]
    for dy, dx in _NEIGH:
        nb = idmap[ys + 1 + dy, xs + 1 + dx]
        ok = nb >= 0
        for i, j in zip(np.nonzero(ok)[0].tolist(), nb[ok].tolist()):
            adj[i].append(j)
    deg = np.array([len(a) for a in adj])
    coord = np.stack([xs, ys], axis=1).astype(np.float64)
    is_node = deg != 2

    # cluster adjacent node pixels (junction blobs) into one node
    cluster = -np.ones(n, np.int32)
    centroids: list[np.ndarray] = []
    inward: dict[int, int] = {}                       # in a long blob: node pixel -> the next one towards its middle
    for s in np.nonzero(is_node)[0].tolist():
        if cluster[s] >= 0:
            continue
        cid = len(centroids)
        stack, members = [s], []
        cluster[s] = cid
        while stack:
            u = stack.pop()
            members.append(u)
            for v in adj[u]:
                if is_node[v] and cluster[v] < 0:
                    cluster[v] = cid
                    stack.append(v)
        centre = coord[members].mean(axis=0)
        if len(members) >= BLOB_MIN:
            # A long meeting of lines (two strokes running into each other along a stretch, traced enlarged) is not a
            # point: tied to its middle by straight pieces, every path through it cut a chord across the curve (owner
            # 2026-12-20, order 20761: "the strokes are not decisive"). Its node is the pixel nearest the middle, and
            # each path walks to it through the blob's own pixels (`inward`), so the pen stays on the line of the ink.
            mid = members[int(np.argmin(np.linalg.norm(coord[members] - centre, axis=1)))]
            centre = coord[mid]
            queue, inward[mid] = [mid], mid
            for u in queue:
                for v in adj[u]:
                    if is_node[v] and v not in inward:
                        inward[v] = u
                        queue.append(v)
        centroids.append(centre)

    def walk(u: int) -> list[np.ndarray]:
        """The pixels from node pixel `u` to the middle of its blob, both left out (the edge has `u`'s neighbour, the
        node itself ends it); nothing for a small node."""
        out: list[np.ndarray] = []
        while u in inward and inward[u] != u:
            out.append(coord[u])
            u = inward[u]
        return out

    visited = np.zeros(n, bool)
    edges: list[_Edge] = []
    for u in np.nonzero(is_node)[0].tolist():
        for v in adj[u]:
            if is_node[v] or visited[v]:
                continue
            chain, prev, cur = [v], u, v
            visited[v] = True
            end_cluster = None
            last = -1
            while True:
                nxt = [w for w in adj[cur] if w != prev]
                if not nxt:
                    break
                w = nxt[0]
                if is_node[w]:
                    end_cluster = int(cluster[w])
                    last = w
                    break
                if visited[w]:
                    break
                visited[w] = True
                chain.append(w)
                prev, cur = cur, w
            a = int(cluster[u])
            pts = ([centroids[a]] + walk(u)[::-1] + [coord[i] for i in chain]
                   + (walk(last) + [centroids[end_cluster]] if end_cluster is not None else []))
            edges.append(_Edge(np.array(pts), a, end_cluster))

    closed: list[np.ndarray] = []                     # isolated loops, dots
    for s in range(n):
        if visited[s] or is_node[s]:
            continue
        chain, prev, cur = [s], -1, s
        visited[s] = True
        while True:
            nxt = [w for w in adj[cur] if w != prev and not visited[w]]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            visited[cur] = True
            chain.append(cur)
        closed.append(coord[chain])
    for u in np.nonzero(is_node & (deg == 0))[0].tolist():     # isolated pixel = a dot
        x, y = coord[u]
        closed.append(np.array([[x - 0.6, y], [x + 0.6, y]]))

    ends: dict[int, list[tuple[int, int]]] = {}
    for i, e in enumerate(edges):
        if e.a is not None:
            ends.setdefault(e.a, []).append((i, 0))
        if e.b is not None:
            ends.setdefault(e.b, []).append((i, 1))
    return edges, ends, closed


def _edge_len(e: _Edge) -> float:
    return float(np.sum(np.linalg.norm(np.diff(e.pts, axis=0), axis=1))) if len(e.pts) > 1 else 0.0


def _prune_spurs(edges: list[_Edge], ends: dict[int, list[tuple[int, int]]], max_len: float) -> set[int]:
    removed: set[int] = set()
    for _ in range(2):
        changed = False
        for i, e in enumerate(edges):
            if i in removed or e.a is None or e.b is None or e.a == e.b:
                continue
            da = sum(1 for j, _ in ends[e.a] if j not in removed)
            db = sum(1 for j, _ in ends[e.b] if j not in removed)
            if ((da == 1 and db >= 3) or (db == 1 and da >= 3)) and _edge_len(e) < max_len:
                removed.add(i)
                changed = True
        if not changed:
            break
    return removed


def _prune_covered(edges: list[_Edge], ends: dict[int, list[tuple[int, int]]], removed: set[int], reach: float,
                   max_len: float) -> int:
    """Twigs the pen has no need of (owner 2026-12-20, order 20761: small knots where strokes meet and a fork at every
    blunt end). With short twigs kept for the feet of stems (`spur`), the middle line of a thick meeting of lines, and
    of a blunt end (one twig to each of its two corners), keeps twigs too: the pen went out along each and back, a knot.
    A twig shorter than `max_len` whose tip lies within `reach` of the middle line of a line that is no twig is dropped
    (added to `removed`): the pen passing there inks that spot already. The two twigs of a blunt end are near each
    other only, so they stay: dropping one left a triangle at the foot. Returns how many were dropped."""
    spurs = []
    for i, e in enumerate(edges):
        if i in removed or e.a is None or e.b is None or e.a == e.b:
            continue
        da = sum(1 for j, _ in ends[e.a] if j not in removed)
        db = sum(1 for j, _ in ends[e.b] if j not in removed)
        if ((da == 1 and db >= 3) or (db == 1 and da >= 3)) and _edge_len(e) < max_len:
            spurs.append((_edge_len(e), i, e.pts[0] if da == 1 else e.pts[-1]))
    if not spurs:
        return 0
    twig = {i for _, i, _ in spurs}
    live = [i for i in range(len(edges)) if i not in removed and i not in twig]
    if not live:
        return 0
    pts = np.concatenate([edges[i].pts[1:-1] if len(edges[i].pts) > 2 else edges[i].pts for i in live])
    owner = np.concatenate([np.full(max(len(edges[i].pts) - 2, 0) or len(edges[i].pts), i) for i in live])
    dropped = 0
    for _, i, tip in sorted(spurs, key=lambda t: t[0]):
        near = np.abs(pts - tip).max(axis=1) <= reach
        if near.any() and float(np.min(np.linalg.norm(pts[near] - tip, axis=1))) <= reach:
            removed.add(i)
            dropped += 1
    return dropped


def _outgoing(e: _Edge, end: int, k: int = 10) -> np.ndarray:
    pts = e.pts if end == 0 else e.pts[::-1]
    j = min(k, len(pts) - 1)
    v = pts[j] - pts[0]
    norm = float(np.linalg.norm(v))
    return v / norm if norm > 1e-9 else v


FAR_LOOK = 2.2           # `_heading`: a line's direction away from a meeting of lines is read up to this many pen widths from it,
FAR_SKIP = 0.6           # ... leaving out the first of them, where the ink of the lines runs together and bends each middle line
FAR_TIE = 25.0           # `_pair_edges`: the far reading decides between pairs of lines this close (degrees) in the near one,
FAR_CLEAR = 160.0        # ... and over any near one when it finds a line this straight (180 = dead straight)
FAR_BETTER = 20.0        # ... and this much straighter than the pair the near reading would take


def _heading(edges: list[_Edge], ends: dict[int, list[tuple[int, int]]], removed: set[int], i: int, end: int,
             width: float) -> np.ndarray:
    """Which way the line that leaves a junction by edge `i` goes, read past the junction itself (owner 2026-12-23, order
    20833). Where two lines touch along a stretch the middle line falls into pieces a few pixels long, and the direction
    of such a piece says nothing: the bowl of an "a" was taken for the rest of its stem. A piece that is too short is
    followed on, at each further junction into the line that goes straightest on."""
    skip, look = FAR_SKIP * width, FAR_LOOK * width
    pts = edges[i].pts if end == 0 else edges[i].pts[::-1]
    seen = {i}
    while float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()) < look:
        node = edges[i].b if end == 0 else edges[i].a
        on = [(j, e) for j, e in ends.get(node, []) if j not in removed and j not in seen] if node is not None else []
        if not on:
            break
        back = pts[max(len(pts) - 1 - int(round(width)), 0)] - pts[-1]
        i, end = min(on, key=lambda x: float(back @ _outgoing(edges[x[0]], x[1], max(4, int(round(width))))))
        seen.add(i)
        pts = np.concatenate([pts, (edges[i].pts if end == 0 else edges[i].pts[::-1])[1:]])
    step = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    far = min(look, float(step[-1]))
    near = min(skip, 0.4 * far)
    v = np.array([np.interp(far, step, pts[:, k]) - np.interp(near, step, pts[:, k]) for k in (0, 1)])
    norm = float(np.linalg.norm(v))
    return v / norm if norm > 1e-9 else v


BUMP_STRAIGHT = 150.0    # `_prune_bumps`: the line goes straight on past the twig when its two sides make this angle


BUMP_FAR = 0.9           # ... and a twig that shows as a bump only past the junction is shorter than this many pen widths: a longer
                         # one is written (the top of an "n")


def _prune_bumps(edges: list[_Edge], ends: dict[int, list[tuple[int, int]]], removed: set[int], max_len: float,
                 look: int, far: float = 0.0) -> int:
    """Side twigs of a line that goes straight on (owner 2026-12-20, order 20763: the stem of an "l" pressed thick came
    out with branches). With short twigs kept for the feet of stems (`spur`), a bump on the edge of a thick line keeps
    its twig too. A foot is where the pen turns: the stem and the stroke that leaves it make a corner, and the twig
    carries one of them on. Where the two other lines at the junction are one straight line (BUMP_STRAIGHT), the twig
    is a bump on its side and is dropped. `far` (the pen width): the two lines are read past the junction as well
    (`_heading`), so a bump between two short pieces of one line is seen too. Returns how many were dropped."""
    dropped = 0
    for i, e in enumerate(edges):
        if i in removed or e.a is None or e.b is None or e.a == e.b or _edge_len(e) >= max_len:
            continue
        da = [(j, end) for j, end in ends[e.a] if j not in removed]
        db = [(j, end) for j, end in ends[e.b] if j not in removed]
        node = db if len(da) == 1 and len(db) == 3 else da if len(db) == 1 and len(da) == 3 else None
        if node is None:
            continue
        others = [(j, end) for j, end in node if j != i]
        if len(others) != 2:
            continue
        u, v = (_outgoing(edges[j], end, look) for j, end in others)
        straight = float(np.degrees(np.arccos(np.clip(float(u @ v), -1.0, 1.0)))) >= BUMP_STRAIGHT
        if not straight and far > 0 and _edge_len(e) < BUMP_FAR * far:
            u, v = (_heading(edges, ends, removed | {i}, j, end, far) for j, end in others)
            straight = float(np.degrees(np.arccos(np.clip(float(u @ v), -1.0, 1.0)))) >= BUMP_STRAIGHT
        if straight:
            removed.add(i)
            dropped += 1
    return dropped


def _pair_edges(edges, ends, removed, look: int = 10, far: float = 0.0) -> dict[tuple[int, int], tuple[int, int]]:
    """Which line goes on in which at each junction: the straightest pair first. `far` (the pen width, 0 = off): pairs
    nearly as straight as the best one (FAR_TIE) are told apart by where the lines go past the junction (`_heading`), and
    a line clearly straight there goes on whatever the first pixels say (FAR_CLEAR, FAR_BETTER)."""
    pair: dict[tuple[int, int], tuple[int, int]] = {}
    for node, lst in ends.items():
        live = [(i, end) for i, end in lst if i not in removed]
        if len(live) < 2:
            continue
        vecs = {x: _outgoing(edges[x[0]], x[1], look) for x in live}
        cands = []
        for ai in range(len(live)):
            for bi in range(ai + 1, len(live)):
                a, b = live[ai], live[bi]
                if a[0] == b[0]:
                    continue
                cos = float(np.clip(np.dot(vecs[a], vecs[b]), -1, 1))
                cands.append((math.degrees(math.acos(cos)), a, b))
        cands.sort(key=lambda t: -t[0])
        if far > 0 and len(live) > 2 and len(cands) > 1:
            head = {x: _heading(edges, ends, removed, x[0], x[1], far) for x in live}
            wide = {c[1:]: math.degrees(math.acos(float(np.clip(head[c[1]] @ head[c[2]], -1, 1)))) for c in cands}
            best = max(cands, key=lambda c: wide[c[1:]])
            if wide[best[1:]] >= FAR_CLEAR and wide[best[1:]] - wide[cands[0][1:]] >= FAR_BETTER:
                cands = [(wide[best[1:]], *best[1:])] + [c for c in cands if c is not best]
            elif cands[0][0] - cands[1][0] < FAR_TIE:
                tied = [c for c in cands if cands[0][0] - c[0] < FAR_TIE and c[0] >= 120.0]
                tied.sort(key=lambda t: -wide[t[1:]])
                cands = tied + [c for c in cands if c not in tied]
        used: set[tuple[int, int]] = set()
        for angle, a, b in cands:
            if a in used or b in used:
                continue
            if len(live) == 2 or angle >= 120.0:      # straight enough (turn <= 60 deg), or no choice
                pair[a], pair[b] = b, a
                used.update((a, b))
    return pair


def _assemble(edges, pair, removed) -> list[np.ndarray]:
    seen: set[int] = set()
    strokes: list[np.ndarray] = []
    for i in range(len(edges)):
        if i in removed or i in seen:
            continue
        seen.add(i)
        forward = [edges[i].pts]
        nxt = pair.get((i, 1))
        while nxt and nxt[0] not in seen:
            j, end = nxt
            seen.add(j)
            forward.append(edges[j].pts if end == 0 else edges[j].pts[::-1])
            nxt = pair.get((j, 1 - end))
        backward = []
        prv = pair.get((i, 0))
        while prv and prv[0] not in seen:
            j, end = prv
            seen.add(j)
            backward.append(edges[j].pts[::-1] if end == 0 else edges[j].pts)
            prv = pair.get((j, 1 - end))
        parts = backward[::-1] + forward
        merged = [parts[0]]
        for p in parts[1:]:
            merged.append(p[1:] if np.allclose(merged[-1][-1], p[0], atol=1e-6) else p)
        strokes.append(np.concatenate(merged))
    return strokes


# ---------------------------------------------------------------------------------------------
# 5. polish
# ---------------------------------------------------------------------------------------------
def _rejoin(raw: list[np.ndarray], sk: np.ndarray, reach: float, tip_reach: float = 0.0,
            max_turn: float = 0.0, look: int = 6) -> tuple[list[np.ndarray], int]:
    """Fewer pen lifts inside a letter: two path ends that the INK itself joins within `reach` pixels become one path,
    the pen going back over the line between them, as the hand does (up to the tip of an "i" and down again, twice along
    the wall an "o" and an "a" share). Pairing at a junction (`_pair_edges`) only lets a path run straight on, so every
    place where three lines meet ended a path: 80 lifts on four lines of writing (order 20710, 2026-12-19).
    The pen only goes where ink is, so nothing is added to the drawing. Returns the paths and how many joins were made.
    `tip_reach` (at least `reach`): how far the pen goes back when one of the two ends is the free tip of a line, the
    stem of a "u" or an "n": up to its top and down again on the same line (owner 2026-12-19: the second stem of every
    "u" was a path of its own, begun at the top).
    `max_turn` (degrees, 0 = off): a join is refused when the pen would turn more than this at either end of it, read
    over `look` pixels: going back over the line it has just drawn. The robot stops at such a turn, inks the line
    twice and, in blended writing, rounds the tip off (order 20778, 2026-12-21: 266 such turns on one page, against none
    in the strokes of typed text, which the robot writes well). With it the pen makes no out-and-back at all, so
    `_detours` is skipped as well: such a line is a stroke of its own."""
    tip_reach = max(tip_reach, reach)
    cos_min = math.cos(math.radians(max_turn)) if max_turn > 0 else None

    def turns_back(first: np.ndarray, way: np.ndarray, second: np.ndarray) -> bool:
        """`first` ends where `way` starts, `way` ends where `second` starts: does the pen turn back at either joint?"""
        whole = np.concatenate([first, way[1:-1], second]) if len(way) > 2 else np.concatenate([first, second])
        for k in (len(first) - 1, len(whole) - len(second)):
            a, b = whole[max(k - look, 0)], whole[min(k + look, len(whole) - 1)]
            u, v = whole[k] - a, b - whole[k]
            nu, nv = float(np.linalg.norm(u)), float(np.linalg.norm(v))
            if nu > 1e-9 and nv > 1e-9 and float(u @ v) / (nu * nv) < cos_min:
                return True
        return False
    h, w = sk.shape

    def pixel(p: np.ndarray) -> tuple[int, int] | None:
        x, y = int(round(float(p[0]))), int(round(float(p[1])))
        best = None
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and sk[yy, xx] and (best is None or dy * dy + dx * dx < best[0]):
                    best = (dy * dy + dx * dx, (yy, xx))
        return None if best is None else best[1]

    ends: list[tuple[int, int, tuple[int, int]]] = []          # (path, 0 start / 1 end, skeleton pixel)
    for i, p in enumerate(raw):
        if len(p) > 2 and float(np.linalg.norm(p[0] - p[-1])) < 1.5:
            continue                                           # a closed loop has no end
        for side in (0, 1):
            px = pixel(p[-side])
            if px is not None:
                ends.append((i, side, px))
    at: dict[tuple[int, int], list[int]] = {}
    for k, (_, _, px) in enumerate(ends):
        at.setdefault(px, []).append(k)
    # the tip of a line: the skeleton stops there (a line passing through has 5 pixels in this window, a junction more)
    free = [int(sk[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3].sum()) <= 3 for _, _, (y, x) in ends]
    cands: list[tuple[float, int, int, list[tuple[int, int]]]] = []
    for a, (i, _, src) in enumerate(ends):
        dist = {src: 0.0}
        parent: dict[tuple[int, int], tuple[int, int]] = {}
        heap = [(0.0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist[u]:
                continue
            for b in at.get(u, ()):
                if b > a and ends[b][0] != i and (d <= reach or free[a] != free[b]):
                    path, q = [u], u
                    while q in parent:
                        q = parent[q]
                        path.append(q)
                    cands.append((d, a, b, path[::-1]))
            for dy, dx in _NEIGH:
                v = (u[0] + dy, u[1] + dx)
                if 0 <= v[0] < h and 0 <= v[1] < w and sk[v]:
                    nd = d + (1.4142 if dy and dx else 1.0)
                    if nd <= tip_reach and nd < dist.get(v, 1e18):
                        dist[v], parent[v] = nd, u
                        heapq.heappush(heap, (nd, v))
    cands.sort(key=lambda c: c[0])
    chain = list(range(len(raw)))                              # union-find: never close a chain on itself

    def root(i: int) -> int:
        while chain[i] != i:
            chain[i] = chain[chain[i]]
            i = chain[i]
        return i

    link: dict[int, tuple[int, np.ndarray]] = {}               # end -> (the end it goes on to, the way there)
    for _, a, b, path in cands:
        if a in link or b in link:
            continue
        ra, rb = root(ends[a][0]), root(ends[b][0])
        if ra == rb:
            continue
        way = np.array([(x, y) for y, x in path], np.float64)
        if cos_min is not None:
            (i, si, _), (j, sj, _) = ends[a], ends[b]
            if turns_back(raw[i] if si == 1 else raw[i][::-1], way, raw[j] if sj == 0 else raw[j][::-1]):
                continue
        chain[ra] = rb
        link[a], link[b] = (b, way), (a, way[::-1])
    if not link:
        return (list(raw), 0) if cos_min is not None else _detours(list(raw), set(range(len(raw))), tip_reach, 0)
    end_of = {(i, side): k for k, (i, side, _) in enumerate(ends)}
    out: list[np.ndarray] = []
    done: set[int] = set()
    single: set[int] = set()                                   # paths of `out` that were joined to nothing
    for i in range(len(raw)):
        if i in done or (end_of.get((i, 0)) in link and end_of.get((i, 1)) in link):
            continue                                           # start a chain at a path with a free end
        side = 1 if end_of.get((i, 1)) in link else 0 if end_of.get((i, 0)) in link else None
        done.add(i)
        if side is None:
            out.append(raw[i])
            single.add(len(out) - 1)
            continue
        parts = [raw[i] if side == 1 else raw[i][::-1]]
        k = end_of[(i, side)]
        while k in link:
            b, way = link[k]
            j, s = ends[b][0], ends[b][1]
            done.add(j)
            parts += [way[1:-1], raw[j] if s == 0 else raw[j][::-1]]
            k = end_of.get((j, 1 - s), -1)
        out.append(np.concatenate([q for q in parts if len(q)]))
    return (out, len(link) // 2) if cos_min is not None else _detours(out, single, tip_reach, len(link) // 2)


def _detours(out: list[np.ndarray], single: set[int], reach: float, joins: int) -> tuple[list[np.ndarray], int]:
    """A short path that leaves the middle of another one and ends in the open (the tip over a peak, the tail of a
    letter): the pen goes out along it and back while drawing the other path, instead of coming back for it later."""
    gone: set[int] = set()
    for d in sorted(single, key=lambda k: len(out[k])):
        tip = out[d]
        if len(tip) < 2 or float(np.sum(np.linalg.norm(np.diff(tip, axis=0), axis=1))) > reach:
            continue
        best = None
        for side in (0, 1):
            foot, free = tip[-side], tip[side - 1]
            for q, path in enumerate(out):
                if q == d or q in gone or len(path) < 3:
                    continue
                dist = np.linalg.norm(path - foot, axis=1)
                k = int(np.argmin(dist))
                if dist[k] > 1.5 or k in (0, len(path) - 1):
                    continue                                   # not on the path, or at its end (`_rejoin` saw that)
                if float(np.min(np.linalg.norm(path - free, axis=1))) <= 1.5:
                    continue                                   # both ends on it: a bridge, not a tip
                if best is None or dist[k] < best[0]:
                    best = (float(dist[k]), q, k, side)
        if best is None:
            continue
        _, q, k, side = best
        there = tip if side == 0 else tip[::-1]
        out[q] = np.concatenate([out[q][:k + 1], there[1:], there[::-1][1:], out[q][k + 1:]])
        gone.add(d)
        joins += 1
    return [p for k, p in enumerate(out) if k not in gone], joins


KNOT_LONG = 5.0           # `_unknot`: a path that comes back on itself within this many pen widths,
KNOT_WIDE = 1.3           # ... having gone no farther than this many across: a pinhole or a rough edge in the ink, not a loop


def _unknot(raw: list[np.ndarray], width: float) -> tuple[list[np.ndarray], int]:
    """A tiny ring in a path (a pinhole in the blot at the end of a line gives the middle line one) is taken out: the
    path goes on from where it first passed. A loop the hand wrote, an "e" however narrow, is wider than its line."""
    near, least, most = max(1.5, 0.12 * width), max(6, int(1.0 * width)), max(12, int(KNOT_LONG * width))
    out, n = [], 0
    for p in raw:
        p = np.asarray(p, np.float64)
        if len(p) < least + 2:
            out.append(p)
            continue
        closed = float(np.linalg.norm(p[0] - p[-1])) < 2.0
        a = 0
        while a < len(p) - least:
            seg = p[a + least:a + most]
            d = np.linalg.norm(seg - p[a], axis=1)
            hit = np.nonzero(d < near)[0]
            if len(hit):
                b = a + least + int(hit[-1])
                ring = p[a:b + 1]
                whole = closed and b - a > 0.8 * len(p)         # the path IS the ring (a dot, a small o)
                if not whole and float(np.ptp(ring, axis=0).max()) <= KNOT_WIDE * width:
                    p = np.concatenate([p[:a + 1], p[b:]])
                    n += 1
                    continue
            a += 1
        out.append(p)
    return out, n


HOOK_TURN = 20.0          # `_unhook`: the end turns off at least this sharply (degrees, read over 0.7 pen widths each way)
HOOK_BACK = 1.8           # ... within this many pen widths of the end,
HOOK_STEM = 35.0          # ... of an upright stroke (degrees off upright): the tail of an "s" or a tilde turns there in earnest
HOOK_OFF = 0.75           # and the ink it went to lies at most this many pen widths beside the straight end


HOOK_BEHIND = 1.2         # a foot that turns back, away from the way the writing runs, may go this far (pen widths),
HOOK_CORNER = 40.0        # ... when it is a corner this sharp (degrees)
HOOK_LEG = 2.5            # ... at the end of a straight leg this many pen widths long: the tail of a "y" is round before it too
HOOK_LEG_OFF = 0.12       # ... that strays at most this far (pen widths) from its chord
LEAN_MAX = 60.0           # `_lean`: stems lean at most this far off upright (degrees); farther over, the lines are not stems


def _lean(raw: list[np.ndarray], width: float) -> np.ndarray | None:
    """The way the stems of the page run, downwards, when its writing lies aslant in the photo (order 20833: 45 degrees);
    None when they are about upright or no direction stands out. Read from the straight runs of the paths."""
    run = 2.5 * width
    angles = []
    for p in raw:
        p = np.asarray(p, np.float64)
        step = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        t = np.arange(0.0, float(step[-1]) + 1e-6, run)
        v = np.diff(np.c_[np.interp(t, step, p[:, 0]), np.interp(t, step, p[:, 1])], axis=0)
        v = v[np.linalg.norm(v, axis=1) > 0.98 * run]
        angles.append(np.degrees(np.arctan2(v[:, 1], v[:, 0])) % 180.0)
    a = np.concatenate(angles) if angles else np.empty(0)
    if len(a) < 12:
        return None
    near = np.array([int((np.abs((a - c + 90.0) % 180.0 - 90.0) <= 10.0).sum()) for c in range(180)])
    top = int(np.argmax(near))
    if near[top] < 0.3 * len(a) or not HOOK_STEM / 2 < abs(top - 90.0) <= LEAN_MAX:
        return None
    return np.array([math.cos(math.radians(top)), math.sin(math.radians(top))])


def _unhook(raw: list[np.ndarray], ink: np.ndarray, sk: np.ndarray, width: float) -> tuple[list[np.ndarray], int]:
    """A pen that rests at the end of a stroke leaves a blot a little wider than the line, and the middle line of the ink
    turns off into it: the foot of an "n" got a small hook, inwards as often as outwards. Such an end is cut back to
    before the turn and goes on straight. A tail the hand really wrote goes farther from the line and is kept; one that
    turns back, under the letter just written, is let go a little farther (HOOK_BEHIND)."""
    h, w = ink.shape
    arm, back = max(3, int(round(0.7 * width))), max(6, int(round(HOOK_BACK * width)))
    lean = _lean(raw, width)
    out, n = [], 0
    for p in raw:
        p = np.asarray(p, np.float64)
        for at_start in (True, False):
            if len(p) < 3:
                break
            q = p[::-1] if at_start else p
            y, x = int(round(q[-1][1])), int(round(q[-1][0]))
            if int(sk[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3].sum()) > 3:
                continue                                        # a junction, not the end of a line
            step = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
            total = float(step[-1])
            if total < back + 3 * arm:
                continue
            at = np.arange(total - back - 3 * arm, total + 1e-6, 1.0)
            t = np.c_[np.interp(at, step, q[:, 0]), np.interp(at, step, q[:, 1])]
            t = _smooth(t, 5)
            a, b = t[arm:-arm] - t[:-2 * arm], t[2 * arm:] - t[arm:-arm]
            cos = (a * b).sum(1) / np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-9)
            turn = np.degrees(np.arccos(np.clip(cos, -1, 1)))
            first = len(t) - back - arm                         # turns farther from the end than this are the letter's
            late = turn[max(first, 0):]
            if not len(late) or float(late.max()) < HOOK_TURN:
                continue
            k = int(np.argmax(late)) + max(first, 0) + arm - max(arm // 2, 1)     # cut a little before the turn
            d = t[k] - t[max(k - 2 * arm, 0)]
            norm = float(np.linalg.norm(d))
            if norm < 1e-6:
                continue
            d /= norm
            upright = max(abs(float(d[1])), abs(float(d @ lean)) if lean is not None else 0.0)
            if upright < math.cos(math.radians(HOOK_STEM)):
                continue                                        # not a stem
            if float(d[1]) <= 0:
                continue                                        # its top: the curl there is the letter's (the horn of "ơ", "ư")
            rest = t[k:] - t[k]
            aside = rest[:, 0] * d[1] - rest[:, 1] * d[0]       # > 0: on the side the writing runs to
            behind = HOOK_OFF
            if float(late.max()) >= HOOK_CORNER:
                end_at = total - (len(t) - 1 - k)
                s = np.linspace(max(end_at - HOOK_LEG * width, 0.0), end_at, 24)
                leg = np.c_[np.interp(s, step, q[:, 0]), np.interp(s, step, q[:, 1])] - t[k]
                chord = leg[0] / max(float(np.linalg.norm(leg[0])), 1e-9)
                if (end_at >= HOOK_LEG * width
                        and float(np.abs(leg[:, 0] * chord[1] - leg[:, 1] * chord[0]).max()) <= HOOK_LEG_OFF * width):
                    behind = HOOK_BEHIND
            if float(aside.max()) > HOOK_OFF * width or float(-aside.min()) > behind * width:
                continue                                        # it really goes somewhere
            far = 0.0
            for r in np.arange(0.5, back + width, 0.5):
                cy, cx = int(round(t[k][1] + r * d[1])), int(round(t[k][0] + r * d[0]))
                if not (0 <= cy < h and 0 <= cx < w) or ink[cy, cx] == 0:
                    break
                far = float(r)
            if float((rest @ d).max()) > far:
                continue                                        # straight on there is less ink than the hook covers
            far = max(far - 0.5 * width, 1.0)                   # `_to_tips` draws the rest of the way
            keep = q[:max(int(np.searchsorted(step, total - (len(t) - 1 - k))), 2)]
            q = np.concatenate([keep, _line(keep[-1], t[k] + far * d)[1:]])
            p = q[::-1] if at_start else q
            n += 1
        out.append(p)
    return out, n


THROUGH_SIDE = 0.8        # `_through`: how far before and after a meeting of lines the pull is felt (pen widths)
THROUGH_ARM = 1.0         # ... the line's own direction is read over this many pen widths beyond that,
THROUGH_TURN = 14.0       # ... and both must lie within this many degrees of the straight way between them
THROUGH_OFF = 0.8         # the middle line strayed at most this far from the straight way (pen widths)
THROUGH_LONG = 7.0        # and the stretch is at most this long (pen widths)


def _through(raw: list[np.ndarray], meets: list[np.ndarray], ink: np.ndarray, width: float) -> tuple[list[np.ndarray], int]:
    """A straight line stays straight where another touches it (owner 2026-12-23, order 20833: the stem of an "a" was
    crooked). Where a bowl leans on a stem the two are one thick piece of ink, and its middle line lies between them: the
    stem was pulled aside. A path that comes in and goes out in one direction takes the straight way through, where that
    is all ink; a path that turns there keeps its line."""
    if not meets:
        return raw, 0
    nodes = np.array(meets)
    h, w = ink.shape
    side, arm = THROUGH_SIDE * width, THROUGH_ARM * width
    out, n = [], 0
    for p in raw:
        p = np.asarray(p, np.float64)
        step = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        lo, hi = p.min(0) - 1.0, p.max(0) + 1.0
        at = []
        for q in nodes[((nodes >= lo) & (nodes <= hi)).all(1)]:
            d = np.linalg.norm(p - q, axis=1)
            if float(d.min()) <= 1.0:
                at.append(float(step[int(np.argmin(d))]))
        # a meeting close to an end (the top of an "a" just over its bowl): too short to read there, so the line is drawn
        # back to the end from its other side
        for flip in (False, True):
            full = float(step[-1])
            close = [full - s if flip else s for s in at]
            close = [s for s in close if 0.5 * width < s <= side + 0.5 * arm]
            if not close:
                continue
            q, qs = (p[::-1], full - step[::-1]) if flip else (p, step)
            t1 = max(close) + side
            if t1 + 1.5 * arm > full:
                continue
            b, b1 = (np.array([np.interp(t, qs, q[:, k]) for k in (0, 1)]) for t in (t1, t1 + 1.5 * arm))
            way = (b - b1) / max(float(np.linalg.norm(b - b1)), 1e-9)
            i1 = int(np.searchsorted(qs, t1))
            old = q[:i1] - b
            line = _line(b + max(float(old[0] @ way), 0.0) * way, b)
            c = np.round(line).astype(int)
            if (float(np.abs(old[:, 0] * way[1] - old[:, 1] * way[0]).max()) > THROUGH_OFF * width
                    or (c < 0).any() or (c[:, 0] >= w).any() or (c[:, 1] >= h).any() or (ink[c[:, 1], c[:, 0]] == 0).any()):
                continue
            q = np.concatenate([line, q[i1:]])
            moved = float(np.linalg.norm(np.diff(q, axis=0), axis=1).sum()) - full
            p = q[::-1] if flip else q
            at = at if flip else [s + moved for s in at]
            step = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
            n += 1
        at = [s for s in sorted(at) if side + 0.5 * arm < s < step[-1] - side - 0.5 * arm]
        spans: list[list[float]] = []
        done: set[tuple[float, float]] = set()
        for s in at:
            if spans and s - spans[-1][1] <= 2 * side + arm:
                spans[-1][1] = s
            else:
                spans.append([s, s])
        # the longer two lines lie on each other, the farther the pull is felt: the nearest reach that reads straight is taken
        for s0, s1, reach in [(a, b, r * side) for a, b in reversed(spans) for r in (1.0, 1.75, 2.5)]:
            if (s0, s1) in done:
                continue
            t0, t1 = s0 - reach, s1 + reach
            if t1 - t0 > THROUGH_LONG * width or t0 < 0.5 * arm or t1 > step[-1] - 0.5 * arm:
                continue
            a0, a, b, b1 = (np.array([np.interp(t, step, p[:, k]) for k in (0, 1)])
                            for t in (max(t0 - arm, 0.0), t0, t1, min(t1 + arm, float(step[-1]))))
            way = b - a
            long = float(np.linalg.norm(way))
            if long < 1e-6:
                continue
            way /= long
            turns = [float(v @ way) / max(float(np.linalg.norm(v)), 1e-9) for v in (a - a0, b1 - b)]
            if min(turns) < math.cos(math.radians(THROUGH_TURN)):
                continue
            i0, i1 = int(np.searchsorted(step, t0)), int(np.searchsorted(step, t1))
            mid = p[i0:i1] - a
            if not len(mid) or float(np.abs(mid[:, 0] * way[1] - mid[:, 1] * way[0]).max()) > THROUGH_OFF * width:
                continue
            line = _line(a, b)
            c = np.round(line).astype(int)
            if (c < 0).any() or (c[:, 0] >= w).any() or (c[:, 1] >= h).any() or (ink[c[:, 1], c[:, 0]] == 0).any():
                continue
            done.add((s0, s1))
            p = np.concatenate([p[:i0], line, p[i1:]])
            step = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
            n += 1
        out.append(p)
    return out, n


GAP_CLOSE = 1.5           # `_close_gaps`: two ends at most this many pen widths apart (`hand.orient` closes a loop over as much)
GAP_TURN = 60.0           # ... and going the same way within this many degrees
GAP_PATH = 3.0            # ... each the end of a path at least this many pen widths long


def _close_gaps(raw: list[np.ndarray], sk: np.ndarray, meets: list[np.ndarray], width: float) -> tuple[list[np.ndarray], int]:
    """A bowl with a nick in it is one stroke (owner 2026-12-23, order 20833, the "g" of "trong"). While the stem was part
    of the bowl's path, that path came back to its own beginning and `hand.orient` closed the nick; with the stem a
    stroke of its own the bowl is two paths, end to end across it. Two free ends of ONE piece of ink that face each other
    are joined when both paths come from a junction, the two halves of a bowl on its stem; the tail of a "t" beside the
    foot of an "h", or a dot over its stem, is not."""
    lab = cv2.connectedComponents(cv2.dilate(sk.astype(np.uint8), np.ones((3, 3), np.uint8)), connectivity=8)[1]
    h, w = sk.shape
    if not meets:
        return raw, 0
    nodes = np.array(meets)
    reach = GAP_CLOSE * width

    def piece(p: np.ndarray) -> int:
        x, y = np.round(p[len(p) // 2]).astype(int)
        near = lab[max(y - 2, 0):min(y + 3, h), max(x - 2, 0):min(x + 3, w)]
        return int(near.max()) if near.size else 0

    def heading(p: np.ndarray, at_start: bool) -> np.ndarray:
        q = p[::-1] if at_start else p
        v = q[-1] - q[max(len(q) - 1 - int(round(1.5 * width)), 0)]
        return v / max(float(np.linalg.norm(v)), 1e-9)

    out = [np.asarray(p, np.float64) for p in raw]
    n = 0
    while True:
        free = []
        for i, p in enumerate(out):
            if len(p) < 2 or float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) < GAP_PATH * width:
                continue
            held = [float(np.linalg.norm(nodes - e, axis=1).min()) <= width for e in (p[0], p[-1])]
            if held[0] != held[1]:
                free.append((i, held[1], p[0] if held[1] else p[-1]))
        best = None
        for a in range(len(free)):
            for b in range(a + 1, len(free)):
                (i, si, p), (j, sj, q) = free[a], free[b]
                gap = float(np.linalg.norm(p - q))
                if i == j or gap > reach or (best is not None and gap >= best[0]):
                    continue
                if float(heading(out[i], si) @ -heading(out[j], sj)) < math.cos(math.radians(GAP_TURN)):
                    continue
                if piece(out[i]) != piece(out[j]) or piece(out[i]) == 0:
                    continue
                best = (gap, i, si, j, sj)
        if best is None:
            return out, n
        _, i, si, j, sj = best
        first, second = out[i][::-1] if si else out[i], out[j] if sj else out[j][::-1]
        out[i] = np.concatenate([first, _line(first[-1], second[0])[1:-1], second])
        del out[j]
        n += 1


def _to_tips(raw: list[np.ndarray], ink: np.ndarray, sk: np.ndarray, width: float, reach: float) -> tuple[list[np.ndarray], int]:
    """Each path that ends at the free tip of a line is drawn on to where the two outlines of the line meet (owner
    2026-12-20): the skeleton stops about half a line width short of it, and a twig shorter than a line width is pruned,
    so every stroke came out short at both ends and small letters lost their tails. The path goes on straight, the way
    it was going, while it is on ink, at most `reach` pixels. An end at a junction is left where it is. An end that
    stops on the middle of another path (the bowl of a "d" running into its stem) is no foot: the ink that goes on
    there is the other line, and drawn on, the path stuck out across it (owner 2026-12-20, order 20761)."""
    h, w = ink.shape
    look = max(4, int(round(1.5 * width)))
    out, n = [], 0
    inner = [np.asarray(q, np.float64)[look:-look] for q in raw]
    mids = np.concatenate([q for q in inner if len(q)] or [np.zeros((0, 2))])
    owner = np.concatenate([np.full(len(q), k) for k, q in enumerate(inner) if len(q)] or [np.zeros(0)])
    for k, p in enumerate(raw):
        p = np.asarray(p, np.float64)
        for at_start in (True, False):
            if len(p) < 3:
                break
            q = p[::-1] if at_start else p
            e = q[-1]
            y, x = int(round(e[1])), int(round(e[0]))
            # an end at a junction (a stem that stops where the next stroke leaves it): drawn on only when the ink
            # itself ends within reach (the foot of the stem); ink that goes on is the other line
            free = int(sk[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3].sum()) <= 3
            d = e - q[max(len(q) - 1 - look, 0)]
            norm = float(np.linalg.norm(d))
            if norm < 1e-6:
                continue
            d /= norm
            far = 0.0
            for t in np.arange(0.5, reach + 0.5, 0.5):
                c = e + t * d
                cy, cx = int(round(c[1])), int(round(c[0]))
                if not (0 <= cy < h and 0 <= cx < w) or ink[cy, cx] == 0:
                    break
                far = t
            if not free:
                if far >= reach or far < 0.75 * width:
                    continue
                near = (np.abs(mids - e).max(axis=1) <= 0.6 * width) & (owner != k)
                rest = q[:-4 * look]                            # the same path, away from this end (bowl and stem in one)
                if near.any() or (len(rest) and float(np.abs(rest - e).max(axis=1).min()) <= 0.6 * width):
                    continue
                far -= 0.5 * width
            if far >= 1.0:
                q = np.concatenate([q, [e + far * d]])
                p = q[::-1] if at_start else q
                n += 1
        out.append(p)
    return out, n


CORNER_TURN = 70.0        # `_to_corners`: a turn at least this sharp (degrees, read over 1.2 pen widths each way)
CORNER_MIN = 0.75         # ... with ink going on outside it for at least this many pen widths (0.5 is the line itself)


def _to_corners(p: np.ndarray, ink: np.ndarray, width: float, reach: float,
                away: np.ndarray | None = None) -> tuple[np.ndarray, int]:
    """A path that turns sharply is drawn out to the point of the turn (owner 2026-12-20, order 20758: "the letters lack
    their ending"). The hand takes a stem of n / m / u / i / a down to the line and comes back up into the next stroke;
    the centre line of that ink cuts the corner, so the foot of every stem and the top of every hump was left out.
    At each sharp turn the ink is followed outwards (away from both arms): when it goes on for more than the line is
    wide, the path goes to half a pen width before its end and comes back. Ink that goes on for `reach` pixels or more
    is another stroke passing, not a foot: left alone. `away`: distance of every pixel to the nearest path; a point
    that another path already passes (the blob where strokes cross) is no foot either."""
    step = np.linalg.norm(np.diff(p, axis=0), axis=1)
    if float(step.max(initial=0.0)) > 1.5:
        # a turn is read over a number of points, so the points must be evenly close: an end drawn on to its tip and a
        # join made across a gap are single long steps (with one such step the whole path used to be skipped)
        p = np.concatenate([_line(a, b)[:-1] for a, b in zip(p[:-1], p[1:])] + [p[-1:]])
    n = len(p)
    arm = max(3, int(round(1.2 * width)))
    if n < 2 * arm + 3:
        return p, 0
    h, w = ink.shape
    a = p[arm:-arm] - p[:-2 * arm]
    b = p[2 * arm:] - p[arm:-arm]
    na, nb = np.linalg.norm(a, axis=1), np.linalg.norm(b, axis=1)
    ok = (na > 1e-6) & (nb > 1e-6)
    a, b = a / np.maximum(na, 1e-6)[:, None], b / np.maximum(nb, 1e-6)[:, None]
    turn = np.degrees(np.arccos(np.clip((a * b).sum(1), -1, 1))) * ok
    out, last, made = [p[:arm]], arm, 0
    order = np.argsort(-turn)
    taken = np.zeros(len(turn), bool)
    picks = []
    for j in order:
        if turn[j] < CORNER_TURN:
            break
        if taken[max(j - arm, 0):j + arm + 1].any():
            continue
        taken[j] = True
        picks.append(int(j))
    half = max(1, arm // 2)
    for j in sorted(picks):
        i = j + arm                                             # index in p
        if i - half < last:
            continue
        # the foot lies on along one of the two arms (the stem the pen came down, or the one it goes back up), or
        # between them when both lean: the way the ink goes on farthest and still ends
        far, u = 0.0, None
        for cand in (a[j], -b[j], a[j] - b[j]):
            nu = float(np.linalg.norm(cand))
            if nu < 1e-6:
                continue
            cand = cand / nu
            got = 0.0
            for t in np.arange(0.5, reach + 0.5, 0.5):
                c = p[i] + t * cand
                cy, cx = int(round(c[1])), int(round(c[0]))
                if not (0 <= cy < h and 0 <= cx < w) or ink[cy, cx] == 0:
                    break
                got = t
            if far < got < reach:
                far, u = got, cand
        if u is None or far < CORNER_MIN * width:
            continue
        tip = p[i] + (far - 0.5 * width) * u
        if away is not None:
            ty, tx = int(round(tip[1])), int(round(tip[0]))
            if away[min(max(ty, 0), h - 1), min(max(tx, 0), w - 1)] < 0.8 * (far - 0.5 * width):
                continue
        lo, hi = i - half, min(i + half, n - 1)
        out += [p[last:lo + 1], _line(p[lo], tip), _line(tip, p[hi])]
        last, made = hi, made + 1
    out.append(p[last:])
    return np.concatenate(out), made


JOIN_SKIP = 1.3           # `_straight_joins`: the last of a path before another line bends with the ink they share (pen widths),
JOIN_ARM = 1.5            # ... its own way is read over this much before that,
JOIN_BOW = 0.10           # ... where it is straight (strays at most this far from its chord),
JOIN_TURN = 15.0          # ... and the last bit turns off from it by more than this (degrees)
JOIN_NEAR = 0.3           # an end this close to another path runs into it (pen widths)
JOIN_LONG = 5.0           # it goes straight on to the other line, at most this far


def _straight_joins(paths: list[np.ndarray], ink: np.ndarray, width: float) -> tuple[list[np.ndarray], int]:
    """A straight stroke that runs into another at a narrow angle: the ink of the two is one wide line there, and the
    centre line hops across it. The slant of an "N" left its stem well below the top it was written from, the lead-in of
    a "b" lay down flat before it touched (owner 2026-12-24, order 20867). It goes straight on until it meets the line."""
    paths = [np.asarray(p, np.float64) for p in paths]
    h, w = ink.shape
    dense = [np.concatenate([_line(a, b)[:-1] for a, b in zip(p[:-1], p[1:])] + [p[-1:]]) if len(p) > 1 else p for p in paths]
    skip, arm, made = int(round(JOIN_SKIP * width)), int(round(JOIN_ARM * width)), 0
    for k in range(len(paths)):
        for end in (0, 1):
            p = dense[k] if end == 1 else dense[k][::-1]
            if len(p) < skip + arm + 2:
                continue
            e, c, b = p[-1], p[-1 - skip], p[-1 - skip - arm]
            others = [j for j, o in enumerate(dense) if j != k and float(np.hypot(o[:, 0] - e[0], o[:, 1] - e[1]).min()) <= max(1.5, JOIN_NEAR * width)]
            if not others:
                continue
            d = (c - b) / max(float(np.linalg.norm(c - b)), 1e-9)
            leg = p[-1 - skip - arm:-skip] - b
            if float(np.abs(leg[:, 0] * d[1] - leg[:, 1] * d[0]).max()) > JOIN_BOW * width:
                continue
            last = p[-1] - p[-1 - max(3, skip // 2)]
            cos = float(last @ d) / max(float(np.linalg.norm(last)), 1e-9)
            if not math.cos(math.radians(100.0)) < cos < math.cos(math.radians(JOIN_TURN)):
                continue
            mids = np.concatenate([dense[j] for j in others])
            for t in np.arange(1.0, JOIN_LONG * width, 0.5):
                q = c + t * d
                x, y = int(round(q[0])), int(round(q[1]))
                if not (0 <= y < h and 0 <= x < w) or ink[y, x] == 0:
                    break
                if float(np.hypot(mids[:, 0] - q[0], mids[:, 1] - q[1]).min()) <= 0.8:
                    new = np.concatenate([p[:-1 - skip], _line(c, q)])
                    dense[k] = paths[k] = new if end == 1 else new[::-1]
                    made += 1
                    break
    return paths, made


OUT_SIDE = 0.62           # `_fill_out`: ink farther than this many pen widths from every path is ink the pen does not reach,
OUT_DEEP = 0.85           # ... looked at when some of it lies this far out (0.5 is the edge of the line itself),
OUT_DEEP_BEND = 0.72      # ... or this far where a path bends
OUT_MAX = 3.0             # ... and no farther than this: a piece of its own
OUT_END = 0.9             # the end of a path within this many pen widths of the place may be drawn on to it,
OUT_END_TURN = 50.0       # ... turning at most this much (degrees)
OUT_END_MET = 25.0        # ... and at most this much when another path passes there: a wedge between two lines is not a line
OUT_BEND = 150.0          # a path that bends there, its two sides less than this apart (180 = straight), is drawn out to the point
OUT_ROUND = 12.0          # ... unless it is round: read over 2 pen widths each way instead of 1.2, its sides come closer by more
#                           than this (degrees), where those of a corner stay as they are. Then it is moved out, still round
OUT_CROWD = 1.3           # not where another path passes this near the point (pen widths): a wedge between two lines
OUT_OWN = 1.4             # what is left is a short line of its own when it stands out this many pen widths


def _fill_out(paths: list[np.ndarray], ink: np.ndarray, width: float) -> tuple[list[np.ndarray], int]:
    """The written letters must look like the customer's (owner 2026-12-24, orders 20867 to 20869). Drawn with a pen, the
    paths left bits of the ink bare: the point of every "^" (the robot wrote a flat bar), the corner where the bowl of an
    "a" meets the top or the foot of its stem (it read as an "o"), one half of the bar of a "t", the end of a grave. Each
    bit is given to the path it belongs to: an end that points at it is drawn on, a bend is drawn out to its point, and
    what stands out far from a straight line is a short line of its own."""
    paths = [np.asarray(p, np.float64) for p in paths]
    h, w = ink.shape
    arm, made = max(3, int(round(1.2 * width))), 0

    def on_ink(a: np.ndarray, b: np.ndarray) -> bool:
        q = np.round(_line(a, b)).astype(int)
        inside = (q[:, 0] >= 0) & (q[:, 0] < w) & (q[:, 1] >= 0) & (q[:, 1] < h)
        return bool(inside.all()) and float((ink[q[:, 1], q[:, 0]] > 0).mean()) >= 0.9

    drawn = np.full(ink.shape, 255, np.uint8)
    for p in paths:
        cv2.polylines(drawn, [np.round(p).astype(np.int32)], False, 0, 1)
    away = cv2.distanceTransform(drawn, cv2.DIST_L2, 5)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(((ink > 0) & (away > OUT_SIDE * width)).astype(np.uint8), connectivity=8)
    spots = []
    for k in range(1, n):
        x, y, bw, bh = (int(v) for v in stats[k, :4])
        part = np.where(lab[y:y + bh, x:x + bw] == k, away[y:y + bh, x:x + bw], 0.0)
        iy, ix = np.unravel_index(int(part.argmax()), part.shape)
        if OUT_DEEP_BEND * width <= part[iy, ix] <= OUT_MAX * width:
            spots.append((float(part[iy, ix]), np.array([x + ix, y + iy], float)))
    for _, f in sorted(spots, key=lambda v: -v[0]):
        dense = [np.concatenate([_line(a, b)[:-1] for a, b in zip(p[:-1], p[1:])] + [p[-1:]]) if len(p) > 1 else p for p in paths]
        gaps = [np.hypot(p[:, 0] - f[0], p[:, 1] - f[1]) for p in dense]
        s = int(np.argmin([g.min() for g in gaps]))
        i = int(gaps[s].argmin())
        q, deep = dense[s][i], float(gaps[s][i])
        if deep < OUT_DEEP_BEND * width:
            continue                                        # reached by what an earlier spot added
        tip = q + (f - q) * (1.0 - 0.5 * width / deep)
        best, turn = None, OUT_END_TURN
        for k, p in enumerate(dense if deep >= OUT_DEEP * width else []):
            if len(p) <= arm or float(np.linalg.norm(p[0] - p[-1])) <= GAP_CLOSE * width:
                continue                                    # a loop has no end to draw on
            for end in (0, 1):
                e, back = (p[0], p[arm]) if end == 0 else (p[-1], p[-1 - arm])
                go = tip - e
                far = float(np.linalg.norm(go))
                if float(np.linalg.norm(e - q)) > OUT_END * width or far < 1.0 or not on_ink(e, tip):
                    continue
                d = e - back
                c = float(d @ go) / max(float(np.linalg.norm(d)) * far, 1e-9)
                t = math.degrees(math.acos(min(1.0, max(-1.0, c))))
                met = any(j != k and float(np.hypot(o[:, 0] - e[0], o[:, 1] - e[1]).min()) <= 0.6 * width
                          for j, o in enumerate(dense))
                if t < min(turn, OUT_END_MET if met else turn):
                    best, turn = (k, end), t
        if best is not None:
            k, end = best
            p = dense[k]
            paths[k] = np.concatenate([_line(tip, p[0])[:-1], p]) if end == 0 else np.concatenate([p, _line(p[-1], tip)[1:]])
            made += 1
            continue
        p = dense[s]
        if arm <= i < len(p) - arm:
            a, b = p[i - arm] - q, p[i + arm] - q
            a, b = a / max(float(np.linalg.norm(a)), 1e-9), b / max(float(np.linalg.norm(b)), 1e-9)
            out = -(a + b)
            spread = math.degrees(math.acos(min(1.0, max(-1.0, float(a @ b)))))
            go = tip - q
            bends = (spread < OUT_BEND and float(out @ go) >= 0.6 * float(np.linalg.norm(out) * np.linalg.norm(go))
                     and not any(k != s and float(np.hypot(o[:, 0] - tip[0], o[:, 1] - tip[1]).min()) <= OUT_CROWD * width
                                 for k, o in enumerate(dense)))
            long_ = int(round(2.0 * width))
            if float(np.linalg.norm(p[0] - p[-1])) <= GAP_CLOSE * width and not long_ <= i < len(p) - long_:
                continue                                    # where an "o" closes: one of its two sides cannot be read
            a, b = p[max(i - long_, 0)] - q, p[min(i + long_, len(p) - 1)] - q
            wide = math.degrees(math.acos(min(1.0, max(-1.0, float(a @ b) / max(float(np.linalg.norm(a) * np.linalg.norm(b)), 1e-9)))))
            if bends and wide < spread - OUT_ROUND:
                p = p.copy()
                p[i - arm:i + arm + 1] += np.cos(np.linspace(-math.pi / 2, math.pi / 2, 2 * arm + 1))[:, None] ** 2 * go
                paths[s] = p
                made += 1
                continue
            side = next((r for r in (arm, 3 * arm // 4, arm // 2) if on_ink(p[i - r], tip) and on_ink(tip, p[i + r])), 0)
            if side and bends:
                paths[s] = np.concatenate([p[:i - side], _line(p[i - side], tip)[:-1], _line(tip, p[i + side]), p[i + side + 1:]])
                made += 1
                continue
        if deep >= OUT_OWN * width and on_ink(q, tip):
            paths.append(_line(q, tip))
            made += 1
    return paths, made


def _line(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    k = max(2, int(np.ceil(float(np.linalg.norm(b - a)))) + 1)
    return a + (b - a) * np.linspace(0.0, 1.0, k)[:, None]


def _smooth(pts: np.ndarray, window: int = 5) -> np.ndarray:
    if len(pts) < window + 2:
        return pts
    k = window // 2
    padded = np.concatenate([np.repeat(pts[:1], k, 0), pts, np.repeat(pts[-1:], k, 0)])
    kernel = np.ones(window) / window
    out = np.stack([np.convolve(padded[:, c], kernel, mode="valid") for c in range(2)], axis=1)
    out[0], out[-1] = pts[0], pts[-1]
    return out


def _simplify(pts: np.ndarray, eps: float) -> np.ndarray:
    if len(pts) < 3:
        return pts
    approx = cv2.approxPolyDP(pts.astype(np.float32).reshape(-1, 1, 2), eps, False).reshape(-1, 2)
    return approx.astype(np.float64) if len(approx) >= 2 else pts


def _orient(pts: np.ndarray) -> np.ndarray:
    dx, dy = pts[-1, 0] - pts[0, 0], pts[-1, 1] - pts[0, 1]
    if abs(dx) < 0.3 * abs(dy):
        flip = dy < 0
    else:
        flip = dx < 0
    return pts[::-1] if flip else pts


# ---------------------------------------------------------------------------------------------
# 6. reading order
# ---------------------------------------------------------------------------------------------
def _foot(strokes: list[np.ndarray]) -> float:
    """The bottom of the letters of a piece, without a tail that hangs down (y, g): four fifths of its ink lie above it."""
    y = np.concatenate([(p[:-1, 1] + p[1:, 1]) / 2 for p in strokes])
    ink = np.concatenate([np.hypot(*np.diff(p[:, :2], axis=0).T) for p in strokes])
    if ink.sum() <= 0:
        return float(max(p[:, 1].max() for p in strokes))
    order = np.argsort(y)
    share = np.cumsum(ink[order])
    return float(y[order][np.searchsorted(share, 0.8 * share[-1])])


def _bottom(my: float, foot: float, y1: float, ref_h: float) -> float:
    """Where a word ends for an accent at height `my`: at the end of its ink, but for one far below its letters, beside a tail,
    at the letters. Such an accent stands over a word of the next line (order 20871, 2026-12-24: the "~" of "vẫn" went to the
    word above it, the tail of whose "y" came closer than the letters below). A dot under a letter is not that far down."""
    return min(y1, foot) if my > foot + 0.5 * ref_h else y1


def _reading_order(strokes: list[np.ndarray], comp_of: list[int]) -> list[tuple[int, str, int]]:
    """Return [(stroke index, kind, word index)] in writing order; kind is 'base' or 'mark'. A word's strokes are
    contiguous (bases, then its marks), which the restoration regions (U4) rely on."""
    comps: dict[int, list[int]] = {}
    for i, c in enumerate(comp_of):
        comps.setdefault(c, []).append(i)
    boxes: dict[int, tuple[float, float, float, float]] = {}
    for c, idx in comps.items():
        allp = np.concatenate([strokes[i] for i in idx])
        boxes[c] = (allp[:, 0].min(), allp[:, 1].min(), allp[:, 0].max(), allp[:, 1].max())
    heights = sorted(b[3] - b[1] for b in boxes.values())
    ref_h = max(heights[int(0.75 * (len(heights) - 1))], 4.0)
    is_base = {c: (b[3] - b[1]) >= 0.35 * ref_h or (b[2] - b[0]) >= 0.8 * ref_h for c, b in boxes.items()}
    if not any(is_base.values()):
        is_base = {c: True for c in boxes}

    bases = sorted((c for c in boxes if is_base[c]), key=lambda c: (boxes[c][1] + boxes[c][3]) / 2)
    lines: list[list[int]] = []
    line_cy: list[float] = []
    for c in bases:
        cy = (boxes[c][1] + boxes[c][3]) / 2
        for li, ly in enumerate(line_cy):
            if abs(cy - ly) < 0.6 * ref_h:
                lines[li].append(c)
                line_cy[li] = (ly * (len(lines[li]) - 1) + cy) / len(lines[li])
                break
        else:
            lines.append([c])
            line_cy.append(cy)
    words: list[list[int]] = []
    for li in sorted(range(len(lines)), key=lambda i: line_cy[i]):
        cur: list[int] = []
        right = -1e9
        for c in sorted(lines[li], key=lambda c: boxes[c][0]):
            if cur and boxes[c][0] - right > 0.45 * ref_h:
                words.append(cur)
                cur = []
            cur.append(c)
            right = max(right, boxes[c][2])
        if cur:
            words.append(cur)

    word_marks: dict[int, list[int]] = {wi: [] for wi in range(len(words))}
    owner = {c: wi for wi, w in enumerate(words) for c in w}
    foot = {c: _foot([strokes[i] for i in comps[c]]) for c in owner}
    for c in boxes:
        if is_base[c]:
            continue
        mx, my = (boxes[c][0] + boxes[c][2]) / 2, (boxes[c][1] + boxes[c][3]) / 2

        def dist(b: int) -> float:
            x0, y0, x1, y1 = boxes[b]
            dx = max(x0 - mx, 0.0, mx - x1)
            dy = max(y0 - my, 0.0, my - _bottom(my, foot[b], y1, ref_h))
            return math.hypot(dx, dy)

        nearest = min(owner, key=dist)
        word_marks[owner[nearest]].append(c)

    order: list[tuple[int, str, int]] = []
    for wi, w in enumerate(words):
        for c in sorted(w, key=lambda c: boxes[c][0]):
            for i in sorted(comps[c], key=lambda i: strokes[i][0, 0]):
                order.append((i, "base", wi))
        for c in sorted(word_marks[wi], key=lambda c: boxes[c][0]):
            for i in sorted(comps[c], key=lambda i: strokes[i][0, 0]):
                order.append((i, "mark", wi))
    return order


# ---------------------------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------------------------
def trace(ink: np.ndarray, smooth_window: int = 5, simplify_eps: float = 0.7, rejoin: float = 0.0, rejoin_tip: float = 0.0,
          tips: float = 0.0, note: dict[str, Any] | None = None,
          spur: float = 1.2, corners: float = 0.0, covered: float = 0.0,
          no_back: float = 0.0, unhook: bool = False, look: float = 0.0, far: bool = False) -> tuple[list[np.ndarray], list[int], float]:
    """Binary ink (uint8, ink > 0) -> (pen paths in pixels, skeleton component of each path, pen width in pixels).

    Steps 2-5 of the module docstring. Shared by the page recovery (OT-1) and the OT-2 sample sheet reader (one box).
    `smooth_window` / `simplify_eps`: the final polish (OT-1 v2 uses a lighter one; the defaults are v1's, unchanged)."""
    h, w = ink.shape
    sk = _drop_corner_pixels(zhang_suen(ink))
    sk_len = int(sk.sum())
    width_px = max(float((ink > 0).sum()) / max(sk_len, 1), 1.0)      # ink area / skeleton length

    edges, ends, closed = _graph(sk)
    # `spur`: a twig of the centre line shorter than this many pen widths is dropped. On a clean picture a short twig is
    # the foot of a stem (n, m, u, i, a: the pen goes down to the line, then back up into the next stroke), not noise
    removed = _prune_spurs(edges, ends, max_len=max(4.0, spur * width_px))
    if covered > 0:                                         # `covered`: a twig whose tip another line inks, in pen widths
        bumps = _prune_bumps(edges, ends, removed, 1.2 * width_px, max(4, int(round(1.5 * width_px))),
                             width_px if far else 0.0)
        if note is not None:
            note["bumps_dropped"] = bumps
        twigs = _prune_covered(edges, ends, removed, covered * width_px, 2.0 * width_px)
        if note is not None:
            note["twigs_dropped"] = twigs
    # `look`: the direction at a junction is read over this many pen widths (a followed map is traced enlarged: ten pixels
    # of a line fifteen wide say nothing about where it goes); 0 = ten pixels, or 1.3 widths when paths are joined
    reach = look or (1.3 if rejoin > 0 else 0.0)
    pair = _pair_edges(edges, ends, removed, max(10, int(round(reach * width_px))), width_px if far else 0.0)
    raw = _assemble(edges, pair, removed) + closed
    raw = [p for p in raw if len(p) >= 2]
    if far and raw:
        meets = [edges[lst[0][0]].pts[0 if lst[0][1] == 0 else -1] for lst in ends.values()
                 if len([1 for i, _ in lst if i not in removed]) > 2]
        raw, straightened = _through(raw, meets, ink, width_px)
        if note is not None:
            note["straight_through"] = straightened
    if rejoin > 0 and raw:                                  # `rejoin`: how far the pen may go back over a line, in pen widths
        lifts = len(raw)
        raw, joins = _rejoin(raw, sk, rejoin * width_px, rejoin_tip * width_px, no_back,
                             max(6, int(round(1.3 * width_px))))
        if note is not None:
            note.update({"paths_before_joining": lifts, "joins": joins})
    if unhook and raw:
        raw, rings = _unknot(raw, width_px)
        raw, straightened = _unhook(raw, ink, sk, width_px)
        if note is not None:
            note.update({"rings_dropped": rings, "ends_unhooked": straightened})
    if tips > 0 and raw:                                    # `tips`: how far an end may be drawn on to the tip, in pen widths
        raw, grown = _to_tips(raw, ink, sk, width_px, tips * width_px)
        if note is not None:
            note["ends_to_tip"] = grown
    if far and raw:
        raw, closed_gaps = _close_gaps(raw, sk, meets, width_px)
        if note is not None:
            note["gaps_closed"] = closed_gaps
    if not raw:
        raise AppError(422, "NO_STROKES_FOUND", "Không tìm thấy nét chữ trong ảnh. Hãy kiểm tra độ tương phản.")
    if len(raw) > MAX_STROKES:
        raise AppError(422, "IMAGE_TOO_NOISY", "Ảnh quá nhiễu hoặc quá phức tạp để phục dựng tự động.")

    labels = cv2.connectedComponents(sk.astype(np.uint8), connectivity=8)[1]
    lab_max = cv2.dilate(labels.astype(np.uint8) if labels.max() < 256 else labels.astype(np.uint16),
                         np.ones((3, 3), np.uint8))
    comp_of = []
    for p in raw:
        comp = 0
        for q in p[:: max(1, len(p) // 6)]:
            x, y = int(round(q[0])), int(round(q[1]))
            if 0 <= y < h and 0 <= x < w and lab_max[y, x] > 0:
                comp = int(lab_max[y, x])
                break
        comp_of.append(comp)

    done = [_smooth(np.asarray(p, np.float64), smooth_window) if smooth_window > 1 else np.asarray(p, np.float64) for p in raw]
    if corners > 0:                                         # `corners`: how far a sharp turn is drawn out, in pen widths
        drawn = np.full(ink.shape, 255, np.uint8)
        for p in done:
            cv2.polylines(drawn, [np.round(p).astype(np.int32)], False, 0, 1)
        away = cv2.distanceTransform(drawn, cv2.DIST_L2, 3)
        pulled = [_to_corners(p, ink, width_px, corners * width_px, away) for p in done]
        done = [p for p, _ in pulled]
        if note is not None:
            note["corners_drawn_out"] = int(sum(k for _, k in pulled))
    if far:
        before = len(done)
        done, joined = _straight_joins(done, ink, width_px)
        done, filled = _fill_out(done, ink, width_px)
        for p in done[before:]:                             # a short line of its own: part of the piece it stands on
            x, y = int(round(p[0, 0])), int(round(p[0, 1]))
            comp_of.append(int(lab_max[y, x]) or comp_of[int(np.argmin([np.hypot(*(q - p[0]).T).min() for q in done[:before]]))])
        if note is not None:
            note.update({"joins_straight": joined, "ink_filled_out": filled})
    return [_orient(_simplify(p, simplify_eps)) for p in done], comp_of, width_px


def recover_page(data: bytes, *, paper_size: str, rotation_deg: int = 0, crop_box: dict[str, Any] | None = None,
                 margin_mm: float = 10.0) -> tuple[Page, RecoveryStats]:
    img = image_guard.decode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh. Vui lòng tải lại file jpg/png.")
    img = _apply_orientation(img, rotation_deg, crop_box)
    scale = MAX_SIDE_PX / max(img.shape)
    if scale < 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = img.shape

    ink = _remove_specks(_binarise(img))
    ink, angle = _deskew(ink)
    flat = _flatten(img)                                    # U4: ink darkness per region, same rotation as `ink`
    if angle:
        rot = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        flat = cv2.warpAffine(flat, rot, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)
    ink = _remove_specks(ink)
    if not ink.any():
        raise AppError(422, "NO_STROKES_FOUND", "Không tìm thấy nét chữ trong ảnh. Hãy kiểm tra độ tương phản.")

    strokes_px, comp_of, width_px = trace(ink)
    order = _reading_order(strokes_px, comp_of)

    # similarity: redraw at the measured pen width, IoU with the cleaned ink
    canvas = np.zeros_like(ink)
    thick = max(1, int(round(width_px)))
    for p in strokes_px:
        cv2.polylines(canvas, [np.round(p).astype(np.int32).reshape(-1, 1, 2)], False, 255, thick)
    inter = int(np.logical_and(canvas > 0, ink > 0).sum())
    union = int(np.logical_or(canvas > 0, ink > 0).sum())
    similarity = round(100.0 * inter / union, 2) if union else 0.0

    # fit onto the paper, centred
    pw, ph = sheet_mm(paper_size)
    s = min((pw - 2 * margin_mm) / w, (ph - 2 * margin_mm) / h)
    ox, oy = (pw - w * s) / 2, (ph - h * s) / 2
    page = Page(paper_size)
    for i, kind, _ in order:
        pts = [(ox + float(x) * s, oy + float(y) * s) for x, y in strokes_px[i]]
        page.strokes.append(Stroke(pts, kind))

    # U4: one region per word, with the local fit of the redrawn strokes against the ink inside its box
    runs: dict[int, list[int]] = {}
    for pos, (_, _, wi) in enumerate(order):
        runs.setdefault(wi, []).append(pos)
    page_dark = float(np.median(255 - flat[ink > 0])) if ink.any() else 1.0
    measured = []
    for wi in sorted(runs, key=lambda w: runs[w][0]):
        pos = runs[wi]
        allp = np.concatenate([strokes_px[order[k][0]] for k in pos])
        x0, y0 = np.floor(allp.min(axis=0)).astype(int) - thick
        x1, y1 = np.ceil(allp.max(axis=0)).astype(int) + thick + 1
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)
        c, k = canvas[y0:y1, x0:x1] > 0, ink[y0:y1, x0:x1] > 0
        u = int(np.logical_or(c, k).sum())
        fit = round(float(np.logical_and(c, k).sum()) / u, 3) if u else 0.0
        dark = float(np.median(255 - flat[y0:y1, x0:x1][k])) if k.any() else 0.0
        contrast = round(min(dark / max(page_dark, 1.0), 1.0), 3)       # faded ink compared with the rest of the page
        measured.append((pos, fit, contrast))
    # Both cues are relative to the same page (U3 benchmark, 2026-11-12): on real pen ink the absolute IoU of a
    # uniform-width redraw sits around 0.65 even when the tracing is right, so an absolute threshold flagged clean words.
    page_fit = float(np.median([m[1] for m in measured])) if measured else 1.0
    regions = []
    for n, (pos, fit, contrast) in enumerate(measured, start=1):
        fit_rel = round(min(fit / max(page_fit, 1e-6), 1.0), 3)
        conf = min(fit_rel, contrast)
        mm = [page.strokes[k2] for k2 in range(pos[0], pos[-1] + 1)]
        bx = (min(p[0] for st in mm for p in st.points), min(p[1] for st in mm for p in st.points),
              max(p[0] for st in mm for p in st.points), max(p[1] for st in mm for p in st.points))
        regions.append(RegionDraft(1, n, pos[0], pos[-1] + 1, tuple(round(v, 2) for v in bx), label_for(conf), conf,
                                   metrics={"fit": fit, "fit_rel": fit_rel, "contrast": contrast}))

    # SIMILARITY_BELOW_80 switched off (owner, 2026-11-12): on real pen ink this uniform-width IoU sits at 62-69 even when
    # the tracing is right (U3 benchmark), so the warning fired on every real image. Back once a better measure exists.
    warnings: list[str] = []
    return page, RecoveryStats(similarity=similarity, n_strokes=len(page.strokes), mm_per_px=round(s, 5),
                               stroke_width_mm=round(width_px * s, 3), deskew_deg=angle, warnings=warnings,
                               regions=regions)
