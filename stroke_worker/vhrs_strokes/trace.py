"""The sketch written the way InkSight's pen went: its strokes cut and joined, without moving a point.

The sketch comes from a skeleton: its strokes end wherever lines meet, so a letter written in one go is several strokes and one
stroke can hold parts written at different moments. Here the letters of a word are a net of roads (the strokes, joined where they
meet or cross), and every stroke of InkSight's drawing is driven over it: at each moment the pen is at the place of the net that
fits best, and can only go on to the next place. As a hand does, it may go back over a line that is there already (the stem of
an "n", the "i" after an "h"). What InkSight left out is added where the pen passes, or written by itself.

A line of the answer is a list of spans `(stroke, from, to)`, places along the sketch's own strokes (3.25 = a quarter of the way
from point 3 to point 4; from > to = backwards). The backend builds the points from its own sketch and checks that all of it is
there, so nothing here can change the letters. Accents follow the letters, from left to right, as taught at school.
"""
from __future__ import annotations

import heapq
from typing import Sequence

import numpy as np

from vhrs_strokes.match import looping, sample
from vhrs_strokes.picture import scale_of
from vhrs_strokes.thresholds import DEFAULT, Thresholds

Span = tuple[int, float, float]
Path = list[int]                                                 # nodes of the net, one after the other


def between(p: np.ndarray, a: float, b: float) -> np.ndarray:
    """The points of a span, its two ends included."""
    lo, hi = min(a, b), max(a, b)
    at = [lo, *(k for k in range(int(np.floor(lo)) + 1, int(np.ceil(hi)))), hi]
    out = np.stack([np.interp(at, np.arange(len(p)), p[:, c]) for c in (0, 1)], axis=1)
    return out if a <= b else out[::-1]


def crossings(p: np.ndarray, q: np.ndarray, same: bool = False) -> list[tuple[float, float]]:
    """(place on p, place on q) wherever the two lines cross; `same`: one line with itself."""
    r, s = np.diff(p, axis=0)[:, None], np.diff(q, axis=0)[None]
    w = q[None, :-1] - p[:-1, None]
    den = r[..., 0] * s[..., 1] - r[..., 1] * s[..., 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        u = (w[..., 0] * s[..., 1] - w[..., 1] * s[..., 0]) / den
        v = (w[..., 0] * r[..., 1] - w[..., 1] * r[..., 0]) / den
        hit = (np.abs(den) > 1e-12) & (u >= 0) & (u <= 1) & (v >= 0) & (v <= 1)
    return [(i + float(u[i, j]), j + float(v[i, j])) for i, j in zip(*np.nonzero(hit)) if not same or j > i + 1]


class Net:
    """The strokes as nodes at even distances, joined along each stroke and wherever two meet."""

    def __init__(self, strokes: list[np.ndarray], step: float, touch: float):
        self.strokes, self.step = strokes, step
        meet: list[tuple[int, float, int, float]] = []
        for i, p in enumerate(strokes):
            meet += [(i, a, i, b) for a, b in crossings(p, p, True)]
            for j, q in enumerate(strokes):
                if j > i:
                    meet += [(i, a, j, b) for a, b in crossings(p, q)]
                if j != i:
                    for end in (0, len(p) - 1):
                        gap, place = self._closest(q, p[end])
                        if gap <= touch:
                            meet.append((i, float(end), j, place))
            meet += self._with_itself(i, p, touch)
        self.first: list[int] = []
        places, owner = [], []
        for i, p in enumerate(strokes):
            run = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
            even = np.interp(np.linspace(0, run[-1], max(2, int(np.ceil(run[-1] / step)) + 1)), run, np.arange(len(p)))
            own = np.unique(np.concatenate([even, [a for k, a, _, _ in meet if k == i], [b for _, _, k, b in meet if k == i]]))
            self.first.append(sum(map(len, places)))
            places.append(own)
            owner.append(np.full(len(own), i))
        self.place, self.owner = np.concatenate(places), np.concatenate(owner)
        self.xy = np.concatenate([np.stack([np.interp(pl, np.arange(len(p)), p[:, c]) for c in (0, 1)], axis=1)
                                  for pl, p in zip(places, strokes)])
        along = [(n, n + 1) for i, pl in enumerate(places) for n in range(self.first[i], self.first[i] + len(pl) - 1)]
        over = {(self._node(i, a, places), self._node(j, b, places)) for i, a, j, b in meet}
        edges = np.array(along + [e for e in over if e[0] != e[1]], int)
        self.a, self.b = np.concatenate([edges.T, edges.T[::-1]], axis=1)
        self.turn = np.tile(np.arange(len(edges)) >= len(along), 2)          # from one stroke to another
        self.long = np.hypot(*(self.xy[self.a] - self.xy[self.b]).T)
        self.next: list[list[tuple[int, float]]] = [[] for _ in self.xy]
        for a, b, far in zip(self.a, self.b, self.long):
            self.next[a].append((int(b), float(far)))

    def _with_itself(self, i: int, p: np.ndarray, touch: float) -> list[tuple[int, float, int, float]]:
        """An end that comes back to its own stroke (the loop of an "h"); the way round has to be a real one."""
        run, out = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))]), []
        for end, line, first in ((0, p, 0), (len(p) - 1, p[::-1], len(p) - 1)):
            far = np.abs(run - run[end])[::1 if end == 0 else -1]
            k = int(np.searchsorted(far, 4 * touch))
            if len(line) - k >= 2:
                gap, place = self._closest(line[k:], p[end])
                if gap <= touch:
                    out.append((i, float(end), i, abs(first - (k + place))))
        return out

    @staticmethod
    def _closest(p: np.ndarray, q: np.ndarray) -> tuple[float, float]:
        d = np.diff(p, axis=0)
        f = np.clip(((q - p[:-1]) * d).sum(axis=1) / np.maximum((d ** 2).sum(axis=1), 1e-12), 0.0, 1.0)
        off = np.hypot(*(p[:-1] + d * f[:, None] - q).T)
        k = int(off.argmin())
        return float(off[k]), k + float(f[k])

    def _node(self, i: int, place: float, places: list[np.ndarray]) -> int:
        return self.first[i] + int(np.abs(places[i] - place).argmin())

    def drive(self, ink: np.ndarray, near: float, t: Thresholds) -> list[Path]:
        """The way of the pen over the net; more than one path where the ink goes where the sketch has no line."""
        pen = sample(ink, self.step / 2)                         # half steps: the pen can keep up on a longer way round
        n, m = len(pen), len(self.xy)
        gap = np.minimum(np.hypot(pen[:, None, 0] - self.xy[None, :, 0], pen[:, None, 1] - self.xy[None, :, 1]) / near, 3.0) ** 2
        order = np.argsort(self.b, kind="stable")
        a, b, price = self.a[order], self.b[order], np.where(self.turn[order], t.turn_price, t.go_price)
        starts = np.flatnonzero(np.concatenate([[True], b[1:] != b[:-1]]))
        ends, count = b[starts], np.diff(np.concatenate([starts, [len(b)]]))
        came, cost = np.empty((n, m), np.int32), gap[0]
        here = np.arange(m)
        for i in range(1, n):
            step = cost[a] + price
            low = np.minimum.reduceat(step, starts)
            which = np.flatnonzero(step == np.repeat(low, count))
            frm = np.empty(m, int)
            frm[b[which[::-1]]] = a[which[::-1]]
            best, back = cost, here.copy()
            moved = np.full(m, np.inf)
            moved[ends] = low
            better = moved < best
            best, back = np.where(better, moved, best), np.where(better, frm, back)
            k = int(cost.argmin())
            lift = cost[k] + t.lift_price
            back = np.where(lift < best, k, back)
            cost = np.minimum(best, lift) + gap[i]
            came[i] = back
        way = [int(cost.argmin())]
        for i in range(n - 1, 0, -1):
            way.append(int(came[i, way[-1]]))
        way.reverse()
        paths: list[Path] = [[way[0]]]
        for v in way[1:]:
            if v == paths[-1][-1]:
                continue
            if any(v == w for w, _ in self.next[paths[-1][-1]]):
                paths[-1].append(v)
            else:
                paths.append([v])
        return [p for p in paths if len(p) > 1]

    def length(self, path: Path) -> float:
        return float(np.hypot(*np.diff(self.xy[path], axis=0).T).sum()) if len(path) > 1 else 0.0

    def route(self, a: int, b: int, longest: float) -> Path | None:
        """The shortest way from one node to another, if there is one that short."""
        done, todo = {}, [(0.0, a, -1)]
        while todo:
            far, v, frm = heapq.heappop(todo)
            if v in done:
                continue
            done[v] = frm
            if v == b:
                out = [b]
                while done[out[-1]] != -1:
                    out.append(done[out[-1]])
                return out[::-1]
            for w, more in self.next[v]:
                if w not in done and far + more <= longest:
                    heapq.heappush(todo, (far + more, w, v))
        return None

    def way(self, path: Path, reach: float, end: bool = False) -> np.ndarray:
        """Direction of the pen at the start (or at the end) of a path."""
        q = self.xy[path[::-1] if end else path]
        far = np.hypot(*(q - q[0]).T)
        k = int(np.argmax(far >= reach)) if (far >= reach).any() else len(q) - 1
        d = (q[k] - q[0]) * (-1 if end else 1)
        return d / max(float(np.hypot(*d)), 1e-9)

    def spans(self, path: Path) -> list[Span]:
        out: list[Span] = []
        for v, w in zip(path, path[1:]):
            i, a, b = int(self.owner[v]), float(self.place[v]), float(self.place[w])
            if i != self.owner[w] or abs(v - w) != 1:            # over a meeting point
                continue
            if out and out[-1][0] == i and out[-1][2] == a and (out[-1][2] - out[-1][1]) * (b - a) > 0:
                out[-1] = (i, out[-1][1], b)
            else:
                out.append((i, a, b))
        return out


def _without_spurs(net: Net, path: Path, shortest: float) -> Path:
    """The pen shaking to and fro at a corner or a meeting point is not a way back: a turn whose way there and back is shorter
    than this goes. The whole way back is measured, so the tip of a long one is not eaten bit by bit."""
    k = 1
    while k < len(path) - 1:
        back = 0
        while k - back > 0 and k + back < len(path) - 1 and path[k - back - 1] == path[k + back + 1]:
            back += 1
        if back and net.length(path[k - back:k + 1]) < shortest:
            path = path[:k - back] + path[k + back:]
            k = max(1, k - back)
        else:
            k += 1
    return path


def _links(path: Path) -> set[tuple[int, int]]:
    return {(min(a, b), max(a, b)) for a, b in zip(path, path[1:])}


def _trimmed(path: Path, there: set[tuple[int, int]]) -> Path:
    """Without the first and last bits another line draws already."""
    a, b = 0, len(path) - 1
    while a < b and (min(path[a:a + 2]), max(path[a:a + 2])) in there:
        a += 1
    while b > a and (min(path[b - 1:b + 1]), max(path[b - 1:b + 1])) in there:
        b -= 1
    return path[a:b + 1]


def _left_out(net: Net, paths: list[Path]) -> list[Path]:
    """The stretches of the strokes no path goes over, each as a path along its stroke."""
    there = set().union(*map(_links, paths)) if paths else set()
    out: list[Path] = []
    for i in range(len(net.strokes)):
        last = net.first[i + 1] if i + 1 < len(net.first) else len(net.xy)
        for v in range(net.first[i], last - 1):
            if (v, v + 1) in there:
                continue
            if out and out[-1][-1] == v and net.owner[out[-1][0]] == i:
                out[-1].append(v + 1)
            else:
                out.append([v, v + 1])
    return out


def _add(net: Net, paths: list[Path], bit: Path, touch: float, detour: float) -> bool:
    """Take a left-out bit along: at the start or the end of a path, or where the pen turns back; a short one also on the way."""
    for bit in (bit, bit[::-1]):
        for p in paths:
            if p[-1] == bit[0]:
                p += bit[1:]
                return True
            if p[0] == bit[-1]:
                p[:0] = bit[:-1]
                return True
    for bit in (bit, bit[::-1]):
        for p in paths:
            for k in range(1, len(p) - 1):
                if p[k] == bit[0] and (p[k - 1] == p[k + 1] or net.length(bit) <= detour):
                    p[k:k + 1] = bit + bit[-2::-1]
                    return True
    return False


def _by_itself(net: Net, bit: Path, ink: np.ndarray, time: np.ndarray) -> tuple[Path, float]:
    """A bit InkSight went past without a path of its own: when, and which way round."""
    q = net.xy[bit]
    near = np.hypot(q[:, None, 0] - ink[None, :, 0], q[:, None, 1] - ink[None, :, 1]).argmin(axis=1)
    d = q[-1] - q[0]
    back = d[0] < 0 if abs(d[0]) >= abs(d[1]) else d[1] < 0
    went = time[near[-1]] - time[near[0]]
    if abs(went) >= net.length(bit) / 2 and np.ptp(time[near]) <= 2 * net.length(bit):      # one stroke of the ink goes along it
        back = went < 0
    return (bit[::-1] if back else bit), float(np.median(time[near]))


def _left_to_right(net: Net, lines: list[tuple[float, Path]], gap: float) -> list[Path]:
    """In the order of the ink, but a letter does not come after one that lies wholly to its right (InkSight sometimes goes back
    for it). A line that has to move goes in front of all that have their middle further right."""
    out: list[Path] = []
    for _, path in sorted(lines, key=lambda x: x[0]):
        x = net.xy[path][:, 0]
        middle = [float(net.xy[q][:, 0].mean()) for q in out]
        k = len(out)
        if any(net.xy[q][:, 0].min() > x.max() + gap for q in out):
            while k and middle[k - 1] > x.mean():
                k -= 1
        out.insert(k, path)
    return out


def _outwards(net: Net, path: Path, before: list[Path]) -> Path:
    """A tail that leaves a line written already goes away from it, to the right (InkSight at times draws it towards the letter)."""
    x = net.xy[[path[0], path[-1]]][:, 0]
    there = {v for p in before for v in p}

    def meets(v: int) -> bool:
        return v in there or any(w in there for w, _ in net.next[v])
    furthest = max((float(net.xy[p][:, 0].max()) for p in before), default=np.inf)      # the hook of an "ơ" lies within its letter
    return path[::-1] if meets(path[-1]) and not meets(path[0]) and x[0] > max(x[1], furthest) else path


def _joined(net: Net, paths: list[Path], side: float, t: Thresholds) -> list[Path]:
    """The pen stays down where the next line goes on from the end of the last one in the same direction."""
    out: list[Path] = []
    for path in paths:
        if out:
            link = net.route(out[-1][-1], path[0], t.join * side)
            if link is not None:
                before, after = net.way(out[-1], t.corner_reach * side, end=True), net.way(path, t.corner_reach * side)
                d = net.xy[link[-1]] - net.xy[link[0]]
                far = float(np.hypot(*d))
                if before @ after >= t.go_on and (far < t.touch_mm or min(before @ d, after @ d) >= t.go_on * far):
                    out[-1] += link[1:] + path[1:] if len(link) > 1 else path[1:]
                    continue
        out.append(list(path))
    return out


def lines(strokes: Sequence[Sequence[Sequence[float]]], ink: Sequence[Sequence[Sequence[float]]], marks: Sequence[bool],
          t: Thresholds = DEFAULT) -> list[list[Span]]:
    """The word as pen lines, in writing order. Only for a word `match_word` has accepted: nothing is judged here."""
    pts = [np.asarray(s, float)[:, :2] for s in strokes]
    side = scale_of(strokes)
    base = [i for i, m in enumerate(marks) if not m]
    accents = _marks(pts, marks)
    if not base:
        return accents
    drawn = [p for p in (np.asarray(s, float)[:, :2] for s in ink if len(s) > 1) if not looping(p, t)]
    net = Net([pts[i] for i in base], t.sample_step * side, t.touch_mm)
    accent = np.concatenate([sample(pts[i], net.step) for i, m in enumerate(marks) if m] or [np.full((1, 2), np.inf)])
    found: list[tuple[float, Path]] = []
    run, when, where = 0.0, [], []
    for p in drawn:
        q = sample(p, net.step)
        to_mark = np.hypot(q[:, None, 0] - accent[None, :, 0], q[:, None, 1] - accent[None, :, 1]).min(axis=1)
        to_net = np.hypot(q[:, None, 0] - net.xy[None, :, 0], q[:, None, 1] - net.xy[None, :, 1]).min(axis=1)
        long = float(np.hypot(*np.diff(q, axis=0).T).sum()) if len(q) > 1 else 0.0
        if long < t.min_direction_length * side or np.median(to_mark) < np.median(to_net):
            continue
        for n, path in enumerate(net.drive(p, t.near * side, t)):
            found.append((run + n * 1e-3 * side, _without_spurs(net, path, t.spur * side)))
        when.append(run + np.linspace(0, long, len(q)))
        where.append(q)
        run += long + side
    paths, there, kept = [], set(), []
    for begin, path in found:                                    # what is drawn already is not started or ended with again
        path = _trimmed(path, there)
        if net.length(path) > t.touch_mm:
            there |= _links(path)
            paths.append(path)
            kept.append(begin)
    alone = []
    for bit in sorted(_left_out(net, paths), key=net.length):
        if not _add(net, paths, bit, t.touch_mm, t.detour * side):
            alone.append(bit)
    timed = list(zip(kept, paths))
    for bit in alone:
        if when:
            path, begin = _by_itself(net, bit, np.concatenate(where), np.concatenate(when))
        else:                                                    # pragma: no cover - a word that matched has ink
            path, begin = bit, 0.0
        timed.append((begin, path))
    ordered: list[Path] = []
    for path in _left_to_right(net, timed, t.letter_gap * side):
        ordered.append(_outwards(net, path, ordered))
    ordered = _joined(net, ordered, side, t)
    letters = [[(base[i], a, b) for i, a, b in net.spans(path)] for path in ordered]
    last = _punctuation(net, ordered, side, t)
    return [ln for n, ln in enumerate(letters) if n not in last] + accents + [letters[n] for n in last]


def _punctuation(net: Net, paths: list[Path], side: float, t: Thresholds) -> list[int]:
    """A comma or a full stop behind the word is written after its accents."""
    foot, top = net.xy[:, 1].max(), net.xy[:, 1].min()
    out = []
    for n, path in enumerate(paths):
        rest = [net.xy[q] for k, q in enumerate(paths) if k != n]
        q = net.xy[path]
        if any(net.owner[w] not in net.owner[path] for v in path for w, _ in net.next[v]):    # the tail of a "y" or a "g"
            continue
        if rest and q[:, 0].min() > max(r[:, 0].max() for r in rest) and np.ptp(q, axis=0).max() < t.small * side and (
                q[:, 1].min() > (foot + top) / 2):
            out.append(n)
    return out


def _marks(pts: list[np.ndarray], marks: Sequence[bool]) -> list[list[Span]]:
    out = []
    for i in sorted((i for i, m in enumerate(marks) if m), key=lambda i: float(pts[i][:, 0].mean())):
        p, last = pts[i], float(len(pts[i]) - 1)
        d = p[-1] - p[0]
        back = d[0] < 0 if abs(d[0]) >= abs(d[1]) else d[1] < 0
        out.append([(i, last, 0.0) if back else (i, 0.0, last)])
    return out
