"""The strokes of a word cut and joined into the lines a hand writes (level 1 of the stroke order step, format /3).

The sketch comes from a skeleton: its strokes end wherever lines meet. The GPU machine answers with pen lines, each a list of
spans `[stroke id, from, to]`: places along OUR strokes (3.25 = a quarter of the way from point 3 to point 4; from > to =
backwards). It sends no coordinates. `lines_of` builds the points from the sketch, and `check_same_ink` then compares the two
documents without looking at the answer: every bit of the old ink is there, nothing new is further from it than the width of a
pen line, and the pen does not go over the same lines again and again. Going back over a line once is allowed: a hand does it at
the stem of an "n".

A word that fails here is not an error: it keeps its own strokes, in the order the same answer gives them.
"""
from __future__ import annotations

import copy
from typing import Any

import numpy as np

from app.services import sketch_geometry as geo

MAX_GAP_MM = 0.5                         # between two spans of a line: strokes that meet; `touch_mm` of the worker is 0.45
MAX_NEW_MM = 0.3                         # the new ink off the old one: at most the middle of such a gap
MAX_LOST_MM = 0.03                       # the old ink off the new one: rounding to 0.01 mm only
MAX_LENGTH_RATIO = 1.6                   # how much longer the pen's way may be than the strokes of the word
MAX_EXTRA_MM = 1.0                       # ... and what is always allowed: a short stem gone over twice in a tiny word
END = 0.002                              # places are sent with three decimals
STEP_MM = 0.2
Key = tuple[int, str]


class Refused(ValueError):
    """This word cannot be written that way; `code` is what is recorded."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _between(points: list[list[float]], a: float, b: float) -> list[list[float]]:
    def at(place: float) -> list[float]:
        k = min(int(place), len(points) - 2)
        f = place - k
        return [points[k][c] + (points[k + 1][c] - points[k][c]) * f for c in (0, 1)]
    lo, hi = min(a, b), max(a, b)
    out = [at(lo), *(list(points[k][:2]) for k in range(int(np.floor(lo)) + 1, int(np.ceil(hi)))), at(hi)]
    return out if a <= b else out[::-1]


def _length(points: list[list[float]]) -> float:
    return float(np.hypot(*np.diff(np.asarray(points, float)[:, :2], axis=0).T).sum())


def _record(strokes: list[dict[str, Any]]) -> dict[str, Any]:
    """What is kept about the strokes a line is made of: one the Staff have edited makes the line an edited one."""
    first = {k: v for k, v in strokes[0].items() if k not in ("id", "points")}
    if len(strokes) == 1:
        return copy.deepcopy(first)
    origins = {s.get("provenance") for s in strokes}
    if len({s["kind"] for s in strokes}) > 1 or len(origins - {"EDITED"}) > 1:
        raise Refused("MIXED_STROKES")
    if "EDITED" in origins:
        first["provenance"] = "EDITED"
    if any(s.get("edits") for s in strokes):
        first["edits"] = max(int(s.get("edits") or 0) for s in strokes)
    authors = [a for s in strokes for a in s.get("edited_by") or []]
    if authors:
        first["edited_by"] = list(dict.fromkeys(authors))
    return copy.deepcopy(first)


def lines_of(strokes: list[dict[str, Any]], lines: list[list[Any]], next_id: int) -> tuple[list[dict[str, Any]], int]:
    """(the new strokes of the word in writing order, the next free id). A stroke written whole, by itself, keeps its id."""
    by_id = {s["id"]: s for s in strokes}
    seen: dict[str, list[tuple[float, float]]] = {i: [] for i in by_id}
    out: list[dict[str, Any]] = []
    if not lines or any(not line for line in lines):
        raise Refused("EMPTY_LINE")
    for line in lines:
        points: list[list[float]] = []
        for stroke_id, a, b in line:
            s = by_id.get(stroke_id)
            if s is None:
                raise Refused("STROKE_UNKNOWN")
            last = len(s["points"]) - 1
            if last < 1 or a == b or not (-END <= min(a, b) and max(a, b) <= last + END):
                raise Refused("SPAN_OUTSIDE")
            a, b = (min(max(float(v), 0.0), float(last)) for v in (a, b))
            seen[stroke_id].append((min(a, b), max(a, b)))
            part = _between(s["points"], a, b)
            if points and float(np.hypot(part[0][0] - points[-1][0], part[0][1] - points[-1][1])) > MAX_GAP_MM:
                raise Refused("LINE_BROKEN")
            points += part
        ids = list(dict.fromkeys(i for i, _, _ in line))
        whole = len(line) == 1 and sum(i == line[0][0] for ln in lines for i, _, _ in ln) == 1
        if whole:                                                # the very same points, perhaps the other way
            s = by_id[line[0][0]]
            out.append({**copy.deepcopy(s), "points": copy.deepcopy(s["points"][:: 1 if line[0][1] < line[0][2] else -1])})
            continue
        rounded = [[geo._r(x), geo._r(y)] for x, y in points]
        kept = [p for n, p in enumerate(rounded) if n == 0 or p != rounded[n - 1]]
        if len(kept) < 2:
            raise Refused("LINE_TOO_SHORT")
        out.append({"id": f"s{next_id}", **_record([by_id[i] for i in ids]), "points": kept})
        next_id += 1
    for i, spans in seen.items():
        reach = 0.0
        for a, b in sorted(spans):
            if a > reach + END:
                break
            reach = max(reach, b)
        if reach < len(by_id[i]["points"]) - 1 - END:
            raise Refused("STROKE_LOST")
    return out, next_id


# ------------------------------------------------------------------------------------------------- the check on its own
def _dense(points: list[list[float]]) -> np.ndarray:
    p = np.asarray(points, float)[:, :2]
    parts = [p[:1]]
    for a, b in zip(p, p[1:]):
        n = max(1, int(np.ceil(np.hypot(*(b - a)) / STEP_MM)))
        parts.append(a + (b - a) * (np.arange(1, n + 1) / n)[:, None])
    return np.concatenate(parts)


def _furthest(points: np.ndarray, lines: list[np.ndarray]) -> float:
    """The largest distance of a point to the lines."""
    a, b = np.concatenate([p[:-1] for p in lines]), np.concatenate([p[1:] for p in lines])
    d = b - a
    size = np.maximum((d ** 2).sum(axis=1), 1e-12)
    worst = 0.0
    for i in range(0, len(points), 256):
        q = points[i:i + 256, None] - a[None]
        f = np.clip((q * d[None]).sum(axis=2) / size, 0.0, 1.0)
        off = q - d[None] * f[..., None]
        worst = max(worst, float(np.sqrt((off ** 2).sum(axis=2).min(axis=1)).max()))
    return worst


def same_ink(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> str | None:
    """Why the two groups of strokes are not the same writing; None = they are. Letters and accents are compared apart."""
    if {s["kind"] for s in old} != {s["kind"] for s in new}:
        return "KIND_CHANGED"
    for kind in {s["kind"] for s in old}:
        was, now = ([np.asarray(s["points"], float)[:, :2] for s in group if s["kind"] == kind] for group in (old, new))
        if any(len(p) < 2 for p in was + now):
            return "NO_LINE"
        long_was, long_now = sum(_length(p) for p in was), sum(_length(p) for p in now)
        if long_now > max(MAX_LENGTH_RATIO * long_was, long_was + MAX_EXTRA_MM):
            return "WRITTEN_TWICE"
        if _furthest(np.concatenate([_dense(p) for p in was]), now) > MAX_LOST_MM:
            return "INK_LOST"
        if _furthest(np.concatenate([_dense(p) for p in now]), was) > MAX_NEW_MM:
            return "INK_ADDED"
    return None


def _unit(stroke: dict[str, Any], movable: tuple[str, ...]) -> tuple[str, str]:
    return ("word", stroke["word"]) if stroke.get("word") and stroke["kind"] in movable else ("stroke", stroke["id"])


def units(page: dict[str, Any], movable: tuple[str, ...]) -> list[tuple[tuple[str, str], int, int]]:
    """The page as (word or fixed stroke, first place, place after the last one), in writing order."""
    out: list[tuple[tuple[str, str], int, int]] = []
    for n, s in enumerate(page["strokes"]):
        u = _unit(s, movable)
        if out and out[-1][0] == u:
            out[-1] = (u, out[-1][1], n + 1)
        else:
            out.append((u, n, n + 1))
    return out


def join(document: dict[str, Any], new: dict[str, Any], asked: dict[Key, list[list[Any]]], movable: tuple[str, ...]) -> dict[Key, str | None]:
    """Write the words of `new` (already in the order of the answer) in the lines asked for, in place. Says for every word asked
    for why it is not done (None = done). `document` = the sketch as it is stored, whose strokes the spans refer to."""
    verdict: dict[Key, str | None] = {}
    next_id = max([int(document.get("next_id") or 0), *(int(s["id"][1:]) + 1 for p in document["pages"] for s in p["strokes"]
                                                       if s["id"][1:].isdigit())])
    for before, page in zip(document["pages"], new["pages"]):
        for word in page.get("words") or []:
            key = (page["no"], word["id"])
            if key not in asked:
                continue
            places = [(a, b) for u, a, b in units(page, movable) if u == ("word", word["id"])]
            old = [s for s in before["strokes"] if s.get("word") == word["id"] and s["kind"] in movable]
            try:
                if len(places) != 1:                             # a stroke that may not move lies between them
                    raise Refused("NOT_TOGETHER")
                made, after = lines_of(old, asked[key], next_id)
                why = same_ink(old, made)
                if why:
                    raise Refused(why)
            except Refused as exc:
                verdict[key] = exc.code
                continue
            next_id = after
            a, b = places[0]
            page["strokes"][a:b] = made
            word["stroke_ids"] = [s["id"] for s in page["strokes"] if s.get("word") == word["id"]]
            verdict[key] = None
    new["next_id"] = next_id if any(v is None for v in verdict.values()) else document.get("next_id")
    if new["next_id"] is None:
        del new["next_id"]
    return verdict


def differences(before: dict[str, Any], after: dict[str, Any], movable: tuple[str, ...]) -> tuple[str, str] | None:
    """(code, where) of the first thing that differs between two versions other than how the words are cut into strokes."""
    if len(before["pages"]) != len(after["pages"]):
        return "PAGES_DIFFER", ""
    for a, b in zip(before["pages"], after["pages"]):
        where = f"page {a.get('no')}"
        if {k: v for k, v in a.items() if k not in ("strokes", "words")} != {k: v for k, v in b.items() if k not in ("strokes", "words")}:
            return "PAPER_DIFFERS", where
        ids = [s["id"] for s in b["strokes"]]
        if len(set(ids)) != len(ids):
            return "STROKE_TWICE", where
        ua, ub = units(a, movable), units(b, movable)
        if [u for u, _, _ in ua] != [u for u, _, _ in ub]:
            return "WORD_ORDER_CHANGED", where
        for (u, i, j), (_, k, m) in zip(ua, ub):
            if u[0] == "stroke" and a["strokes"][i:j] != b["strokes"][k:m]:
                return "FIXED_STROKE_MOVED", f"{where} stroke {u[1]}"
        words = [[{k: v for k, v in w.items() if k != "stroke_ids"} for w in p.get("words") or []] for p in (a, b)]
        if words[0] != words[1]:
            return "WORDS_CHANGED", where
        for w in b.get("words") or []:
            if w["stroke_ids"] != [s["id"] for s in b["strokes"] if s.get("word") == w["id"]]:
                return "WORDS_CHANGED", f"{where} word {w['id']}"
            old, new = ([s for s in p["strokes"] if s.get("word") == w["id"] and s["kind"] in movable] for p in (a, b))
            if old != new:
                why = same_ink(old, new)
                if why:
                    return why, f"{where} word {w['id']}"
    return None


def moved_range(before: dict[str, Any], after: dict[str, Any], start: int, end: int, movable: tuple[str, ...]) -> tuple[int, int] | None:
    """The places in `after` of the words and fixed strokes that lie in start..end of `before` (a region row is such a range);
    None when they are no longer one range, or a word that is cut otherwise now was only partly inside."""
    ua, ub = units(before, movable), units(after, movable)
    if len(ua) != len(ub):
        return None
    first = last = None
    for (u, i, j), (v, k, m) in zip(ua, ub):
        if j <= start or i >= end:
            continue
        lo, hi = max(i, start), min(j, end)
        if (lo, hi) == (i, j):
            a, b = k, m
        elif {s["id"] for s in before["strokes"][lo:hi]} == {s["id"] for s in after["strokes"][k + lo - i:k + hi - i]}:
            a, b = k + lo - i, k + hi - i                        # part of a word that keeps its strokes
        else:
            return None
        if u != v or (last is not None and a != last):
            return None
        first, last = a if first is None else first, b
    return None if first is None else (first, last)
