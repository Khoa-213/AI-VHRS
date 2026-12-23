"""A whole sketch (`vhrs-sketch/2` document) -> the new order of the strokes inside each word.

Only `base` and `mark` strokes of a word move, and only between the places those same strokes had: canvas, manual and
watermark strokes, the order of the words and the order of the lines stay as they are. Whatever cannot be tied together
with certainty keeps its order. The answer names strokes by id; it holds no coordinates.
"""
from __future__ import annotations

import copy
import time
from collections import Counter
from typing import Any, Callable, Sequence

import numpy as np

from vhrs_strokes import match, pieces
from vhrs_strokes.picture import draw_word, long_side
from vhrs_strokes.thresholds import DEFAULT, Thresholds

FORMAT = "vhrs-stroke-order/2"          # 2: long lines in pieces, distances by the height of the writing; the backend takes no other
MOVABLE = ("base", "mark")
Strokes = list[list[tuple[float, float]]]
Derender = Callable[[Sequence[np.ndarray]], list[Strokes]]    # 224 x 224 grey pictures -> for each, strokes in its pixels


def _same_stroke(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a.get("kind") == b.get("kind") and len(a["points"]) == len(b["points"]) and all(
        round(float(p[0]), 2) == round(float(q[0]), 2) and round(float(p[1]), 2) == round(float(q[1]), 2)
        for p, q in zip(a["points"], b["points"]))


def _agreeing(page: dict[str, Any], written: dict[str, Any] | None) -> set[str]:
    """Ids of the document's strokes that are the same stroke at the same place of the trajectory file."""
    strokes = page["strokes"]
    if written is None:
        return {s["id"] for s in strokes}
    theirs = [s for s in written.get("strokes") or [] if s.get("kind") != "watermark"]    # added on save, not in the document
    if len(theirs) != len(strokes):
        return set()
    return {a["id"] for a, b in zip(strokes, theirs) if _same_stroke(a, b)}


def _why_not(word: dict[str, Any], by_id: dict[str, dict[str, Any]], owners: Counter, agreed: set[str]) -> str | None:
    ids = word.get("stroke_ids") or []
    if not ids or len(set(ids)) != len(ids) or any(i not in by_id or owners[i] != 1 for i in ids):
        return "WORD_UNCLEAR"
    if any(by_id[i].get("word") not in (None, word["id"]) for i in ids):
        return "WORD_UNCLEAR"
    return None if all(i in agreed for i in ids) else "TRAJECTORY_MISMATCH"


def _ordered(strokes: list, marks: list[bool], parts: list[list[int]], inks: list[list], t: Thresholds) -> match.Match:
    """One word from its pieces. They follow each other from left to right; a piece that cannot be told keeps the order it has.
    A word in one piece, or with no piece told, is `match_word`'s answer as it is."""
    found = [match.match_word([strokes[i] for i in p], ink, [marks[i] for i in p], t) for p, ink in zip(parts, inks)]
    good = [m for m in found if m.status == match.APPLIED]
    if len(found) == 1:
        return found[0]
    if not good:
        return match.Match(match.KEPT, Counter(m.reason for m in found).most_common(1)[0][0])
    order, back = [], []
    for p, m in zip(parts, found):
        order += [p[k] for k in m.order] if m.status == match.APPLIED else p
        back += [p[k] for k in m.reversed]
    return match.Match(match.APPLIED, None, order, back, max(m.distance for m in good), min(m.covered for m in good),
                       sum(m.unclear for m in found), sum(m.unmatched for m in found), len(found) - len(good))


def order_sketch(document: dict[str, Any], derender: Derender, trajectory: dict[str, Any] | None = None,
                 t: Thresholds = DEFAULT, clock: Callable[[], float] = time.perf_counter,
                 seen: Callable[[int, str, list], None] | None = None) -> dict[str, Any]:
    """`seen(page, word, ink)` is told what the model drew, in millimetres (for the offline pictures).
    `trajectory`: the `vhrs-trajectory/1` file of the same version, checked against the document when given. An error of
    the model is not caught here: the whole job fails and the sketch keeps its order."""
    began = clock()
    pages_written = (trajectory or {}).get("pages") or []
    words_out: list[dict[str, Any]] = []
    todo: list[tuple[dict[str, Any], list[str], list, list[bool], list[list[int]]]] = []
    pictures, places = [], []
    for n, page in enumerate(document["pages"]):
        written = None if trajectory is None else (pages_written[n] if n < len(pages_written) else {})
        by_id = {s["id"]: s for s in page["strokes"]}
        place = {s["id"]: i for i, s in enumerate(page["strokes"])}
        owners = Counter(i for w in page.get("words") or [] for i in w.get("stroke_ids") or [])
        agreed = _agreeing(page, written) if len(by_id) == len(page["strokes"]) else set()
        for word in page.get("words") or []:
            out: dict[str, Any] = {"page": page.get("no", n + 1), "word": word["id"], "status": match.KEPT}
            words_out.append(out)
            why = _why_not(word, by_id, owners, agreed)
            ids = [] if why else sorted((i for i in word["stroke_ids"] if by_id[i]["kind"] in MOVABLE), key=place.get)
            strokes = [by_id[i]["points"] for i in ids]
            if not why and not ids:
                why = "NOTHING_TO_ORDER"
            if not why and (any(len(s) < 2 for s in strokes) or long_side(strokes) < t.min_word_mm):
                why = "TOO_SMALL"
            out["reason"] = why
            if why:
                continue
            marks = [by_id[i]["kind"] == "mark" for i in ids]
            parts = pieces.cut(strokes, marks, t)
            for p in parts:
                picture, at = draw_word([strokes[i] for i in p])
                pictures.append(picture)
                places.append(at)
            todo.append((out, ids, strokes, marks, parts))
    asked = clock()
    drawn = derender(pictures) if pictures else []
    model_ms = round((clock() - asked) * 1000)
    if len(drawn) != len(pictures):
        raise ValueError(f"{len(pictures)} pictures, {len(drawn)} answers")
    answers = iter([[at.to_mm(s) for s in ink if len(s)] for at, ink in zip(places, drawn)])
    for out, ids, strokes, marks, parts in todo:
        inks = [next(answers) for _ in parts]
        if seen is not None:
            seen(out["page"], out["word"], [s for ink in inks for s in ink])
        result = _ordered(strokes, marks, parts, inks, t)
        out.update(status=result.status, reason=result.reason, distance=result.distance, covered=result.covered,
                   unclear=result.unclear, unmatched=result.unmatched, pieces=len(parts), pieces_kept=result.pieces_kept)
        if result.status == match.APPLIED:
            out["order"] = [ids[i] for i in result.order]
            out["reversed"] = [ids[i] for i in result.reversed]
            out["changed"] = out["order"] != ids or bool(out["reversed"])
    applied = [w for w in words_out if w["status"] == match.APPLIED]
    return {"format": FORMAT, "words": words_out, "stats": {
        "words": len(words_out), "applied": len(applied), "changed": sum(w["changed"] for w in applied),
        "kept": len(words_out) - len(applied),
        "kept_reasons": dict(Counter(w["reason"] for w in words_out if w["status"] == match.KEPT)),
        "pieces": len(pictures), "pieces_kept": sum(w.get("pieces_kept", 0) for w in applied),
        "model_ms": model_ms, "ms": round((clock() - began) * 1000)}}


def apply_order(document: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """A copy of the document in the new order, for the before / after pictures and the tests. The backend has its own
    version of this step and checks the outcome itself; it does not rely on this one."""
    new = copy.deepcopy(document)
    pages = {p.get("no", n + 1): p for n, p in enumerate(new["pages"])}
    for w in result["words"]:
        if w["status"] != match.APPLIED:
            continue
        page = pages[w["page"]]
        place = {s["id"]: i for i, s in enumerate(page["strokes"])}
        by_id = {s["id"]: s for s in page["strokes"]}
        for slot, sid in zip(sorted(place[i] for i in w["order"]), w["order"]):
            page["strokes"][slot] = by_id[sid]
        for sid in w["reversed"]:
            by_id[sid]["points"].reverse()
        place = {s["id"]: i for i, s in enumerate(page["strokes"])}
        for word in page["words"]:
            if word["id"] == w["word"]:
                word["stroke_ids"].sort(key=place.get)
    return new
