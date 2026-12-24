"""How fast the model runs on this machine, without changing what it draws.

- `Remembered`: a picture seen before is not drawn again. After the Staff change one word, only that word is new.
- `bench`: tries the ways to run the model on the cards of this machine, one after the other, and keeps the fastest one whose
  answers are the same as those of the plain way, point by point (`speed.json`, read by `run`). Nothing is chosen unmeasured.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from vhrs_strokes import cards
from vhrs_strokes.model import XLA

log = logging.getLogger(__name__)
FILE = Path(__file__).resolve().parents[1] / "speed.json"
KEEP = 5000                              # pictures; an answer is a few kilobytes
WORTH = 0.95                             # a way has to be at least 5 % faster than the best one so far
# The model is one loop with many small steps on the card. With WHILE the card runs the loop by itself instead of being told
# every step (xla.proto CommandBufferCmdType; not on by default).
ON_CARD = f"{XLA} --xla_gpu_enable_command_buffer=FUSION,CUBLAS,CUSTOM_CALL,CUDNN,CONDITIONAL,WHILE --xla_gpu_graph_min_graph_size=1"


@dataclass(frozen=True)
class Way:
    per_card: int = 1                    # processes per card
    xla: str | None = None               # None: the flags of model.py

    def __str__(self) -> str:
        loop = {None: "", ON_CARD: ", loop on the card", "": ", autotuned"}.get(self.xla, ", own flags")
        return f"{self.per_card} process(es) per card{loop}"


def load(file: Path | None = None) -> Way:
    try:
        d = json.loads((file or FILE).read_text("utf-8"))
        return Way(max(1, min(8, int(d["per_card"]))), d["xla"] if isinstance(d.get("xla"), str) else None)
    except FileNotFoundError:
        return Way()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("speed.json is not used (%s): run `bench` again", exc)
        return Way()


class Remembered:
    """The model with a memory. The answer to a picture does not depend on the pictures around it (one per call)."""

    def __init__(self, derender: Callable[[Sequence[np.ndarray]], list], keep: int = KEEP):
        self.derender, self.keep = derender, keep
        self._known: OrderedDict[bytes, Any] = OrderedDict()

    def __call__(self, pictures: Sequence[np.ndarray]) -> list:
        keys = [hashlib.sha256(np.ascontiguousarray(p).tobytes()).digest() for p in pictures]
        new = {k: p for k, p in zip(keys, pictures) if k not in self._known}
        answers = {k: self._known[k] for k in keys if k in self._known}
        if new:
            answers.update(zip(new, self.derender(list(new.values())), strict=True))
        if len(new) < len(keys):
            log.info("%d of %d pictures known already", len(keys) - len(new), len(keys))
        for k in keys:
            if answers[k]:                                       # a picture nothing was drawn for is tried again
                self._known[k] = answers[k]
                self._known.move_to_end(k)
        while len(self._known) > self.keep:
            self._known.popitem(last=False)
        return [answers[k] for k in keys]


def pictures_of(document: dict[str, Any]) -> list[np.ndarray]:
    from vhrs_strokes.sketch import order_sketch
    seen: list[np.ndarray] = []

    def nothing(pictures):
        seen.extend(pictures)
        return [[] for _ in pictures]
    order_sketch(document, nothing)
    return seen


def _try(way: Way, pictures: list[np.ndarray], found: list[str], folder: Path | None, longest: float | None,
         make: Callable[..., Any]) -> tuple[float, list]:
    model = cards.Cards(found, folder, 1, make, per_card=way.per_card, xla=way.xla)
    if len(model._cards) < way.per_card * len(found):            # not what was to be measured
        model.close()
        raise cards.NoCards("not every process could start")
    late = threading.Timer(longest, lambda: [p.terminate() for _, p in list(model._cards.values())]) if longest else None
    try:
        if late:
            late.start()
        began = time.perf_counter()
        drawn = model.derender(pictures)
        took = time.perf_counter() - began
        if len(model._cards) < way.per_card * len(found):
            raise cards.NoCards("a process stopped on the way (memory)")
        return took, drawn
    finally:
        if late:
            late.cancel()
        model.close()


def bench(document: dict[str, Any], folder: Path | None, out: Path, file: Path | None = None,
          make: Callable[..., Any] = cards._model) -> int:
    lines: list[str] = []

    def say(text: str) -> None:
        print(text, flush=True)
        lines.append(text)
        out.write_text("\n".join(lines) + "\n", "utf-8")
    found, pictures = cards.found(), pictures_of(document)
    if not found or not pictures:
        print("bench needs a graphics card and a sketch with words")
        return 2
    say(f"{len(pictures)} pictures, {len(found)} card(s)")
    base, right = _try(Way(), pictures, found, folder, None, make)
    say(f"{base:7.1f} s  {Way()} (the plain way)")
    best, best_s = Way(), base

    def measure(way: Way) -> None:
        nonlocal best, best_s
        try:
            took, drawn = _try(way, pictures, found, folder, 2 * base + 60, make)
        except (cards.NoCards, cards.CardError) as exc:
            say(f"      -    {way}: does not work here ({str(exc)[:150]})")
            return
        differ = sum(a != b for a, b in zip(drawn, right))
        say(f"{took:7.1f} s  {way}: " + (f"{differ} pictures drawn differently, not used" if differ else "same answers"))
        if not differ and took < WORTH * best_s:
            best, best_s = way, took
    for xla in (ON_CARD, ""):
        measure(Way(1, xla))
    flags = best
    for n in (2, 3, 4):
        measure(replace(flags, per_card=n))
        if best.per_card < n:                                    # more processes no longer help
            break
    (file or FILE).write_text(json.dumps({**asdict(best), "seconds": round(best_s, 1), "plain_seconds": round(base, 1)}, indent=1), "utf-8")
    say(f"kept: {best}, {base / best_s:.2f} times as fast as the plain way; `run` uses it from its next start")
    return 0
