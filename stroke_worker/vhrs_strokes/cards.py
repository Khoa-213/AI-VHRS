"""One sketch on several graphics cards. Every card has a process of its own with its own copy of the model, and takes the next
pictures as soon as it is free. With one card (or none) the model runs in the program itself, as before. A card may have more
than one process (`speed.py`): the model writes one token after the other and leaves much of a large card idle.

`CUDA_VISIBLE_DEVICES` limits the cards used, as in any other program."""
from __future__ import annotations

import logging
import multiprocessing as mp
import os
import signal
import subprocess
from collections import Counter, deque
from multiprocessing.connection import wait
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from vhrs_strokes import weights
from vhrs_strokes.picture import OUTSIDE

log = logging.getLogger(__name__)


class CardError(RuntimeError):
    """The model failed on a picture; the card itself still works."""


class NoCards(RuntimeError):
    """No card is left (or none started): the program cannot go on."""


def found(env: dict[str, str] | None = None) -> list[str]:
    """What to put in CUDA_VISIBLE_DEVICES for each card to be used."""
    chosen = (os.environ if env is None else env).get("CUDA_VISIBLE_DEVICES")
    if chosen is not None:
        return [c.strip() for c in chosen.split(",") if c.strip()]
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=index", "--format=csv,noheader"], capture_output=True, text=True,
                             timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [i for i in out.stdout.split() if i.isdigit()] if out.returncode == 0 else []


def names(gpus: Sequence[str]) -> str:
    """"2x NVIDIA GeForce RTX 4070 Ti" (the backend keeps 80 characters)."""
    return ", ".join(name if n == 1 else f"{n}x {name}" for name, n in Counter(gpus).items())[:80]


def _model(folder: Path | None, batch: int, xla: str | None = None):         # in the process of the card
    from vhrs_strokes.model import InkSight
    model = InkSight(folder, batch, xla)
    if not model.gpus:
        raise RuntimeError("TensorFlow does not see this card")
    model.warm_up()
    return model


def _serve(conn, card: str, folder: Path | None, batch: int, xla: str | None, make: Callable[..., Any]) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)                 # Ctrl+C reaches the whole group; the program stops this process
    os.environ.setdefault("CUDA_DEVICE_ORDER", "PCI_BUS_ID")     # the numbers nvidia-smi shows
    os.environ["CUDA_VISIBLE_DEVICES"] = card                    # before TensorFlow is imported
    try:
        model = make(folder, batch, xla)
    except Exception as exc:                                     # noqa: BLE001  told to the program, which goes on without it
        conn.send(("failed", f"{type(exc).__name__}: {exc}"))
        return
    conn.send(("ready", list(model.gpus)))
    while True:
        try:
            pictures = conn.recv()
        except EOFError:                                         # the program is gone
            return
        try:
            answer = ("drawn", model.derender(pictures))
        except Exception as exc:                                 # noqa: BLE001
            answer = ("memory" if "ResourceExhausted" in type(exc).__name__ else "error", f"{type(exc).__name__}: {exc}")
        conn.send(answer)


class Cards:
    """Used like `model.InkSight`: `gpus`, `batch`, `derender`."""

    def __init__(self, cards: Sequence[str], folder: Path | None = None, batch: int = 1, make: Callable[..., Any] = _model,
                 per_card: int = 1, xla: str | None = None):
        weights.check(folder or weights.default_dir())           # once, and with its own message
        self.batch = max(1, batch)
        self._cards: dict[Any, tuple[str, Any]] = {}             # connection -> (card, process)
        self._gpus: dict[Any, list[str]] = {}
        ctx = mp.get_context("spawn")                            # a forked TensorFlow does not work
        for card in [c for _ in range(max(1, per_card)) for c in cards]:
            ours, theirs = ctx.Pipe()
            process = ctx.Process(target=_serve, args=(theirs, card, folder, self.batch, xla, make), daemon=True, name=f"card-{card}")
            process.start()
            theirs.close()                                       # so that the end of the process ends the connection
            self._cards[ours] = (card, process)
        try:
            for conn in list(self._cards):
                try:
                    kind, what = conn.recv()
                except (EOFError, OSError):
                    kind, what = "failed", "its process ended"
                if kind == "ready":
                    self._gpus[conn] = what
                else:
                    self._drop(conn, f"did not start ({what})")
            if not self._cards:
                raise NoCards("no graphics card could be started, see the lines above")
        except BaseException:
            self.close()
            raise

    @property
    def gpus(self) -> list[str]:
        once = {card: self._gpus.get(conn, []) for conn, (card, _) in self._cards.items()}       # not once per process
        return [g for names in once.values() for g in names]

    def _drop(self, conn, why: str) -> None:
        card, process = self._cards.pop(conn)
        log.warning("card %s %s; going on with %d process(es)", card, why, len(self._cards))
        conn.close()
        process.terminate()

    def derender(self, pictures: Sequence[np.ndarray]) -> list[list]:
        """Pictures with much ink first: a long one started last would leave the other cards idle."""
        ink = [int(((p > OUTSIDE) & (p < 140)).sum()) for p in pictures]
        by_ink = sorted(range(len(pictures)), key=lambda i: -ink[i])
        todo = deque(by_ink[k:k + self.batch] for k in range(0, len(by_ink), self.batch))
        out: list[list] = [[] for _ in pictures]
        busy: dict[Any, list[int]] = {}
        error: str | None = None
        while busy or (todo and not error):
            for conn in [c for c in self._cards if c not in busy]:
                if not todo or error:
                    break
                part = todo.popleft()
                try:
                    conn.send([pictures[i] for i in part])
                    busy[conn] = part
                except OSError:
                    todo.appendleft(part)
                    self._drop(conn, "stopped")
            if not self._cards:
                raise NoCards("every graphics card has stopped")
            for conn in wait(list(busy)):
                part = busy.pop(conn)
                try:
                    kind, what = conn.recv()
                except (EOFError, OSError):
                    todo.appendleft(part)                        # another card does it
                    self._drop(conn, "stopped")
                    continue
                if kind == "memory" and len(self._cards) > 1:    # too many processes on this card: the others do it
                    todo.appendleft(part)
                    self._drop(conn, "has no memory left for this process")
                    continue
                if kind != "drawn":
                    error = what                                 # the answers under way are still fetched: none may be left over
                    continue
                for i, drawn in zip(part, what):
                    out[i] = drawn
        if error:
            raise CardError(error)
        return out

    def close(self) -> None:
        for conn, (_, process) in self._cards.items():
            conn.close()
            process.terminate()
        self._cards.clear()
