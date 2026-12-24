"""InkSight itself. The only module that needs TensorFlow; everything else runs and is tested without it."""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from vhrs_strokes import weights
from vhrs_strokes.picture import OUTSIDE, draw_word, jpeg
from vhrs_strokes.thresholds import BATCH
from vhrs_strokes.tokens import Polyline, decode

log = logging.getLogger(__name__)

PROMPT = "Recognize and derender."
SECOND_PROMPT = "Derender the ink."         # tried once, only for a picture the first one drew nothing for
XLA = "--xla_gpu_autotune_level=0 --xla_disable_hlo_passes=custom-kernel-fusion-rewriter,custom_kernel-fusion-autotuner"
SAMPLE = [[[0.0, 0.0], [0.0, 8.0]], [[-2.0, 3.0], [2.5, 3.0]], [[4.0, 3.0], [4.0, 8.0], [8.0, 8.0], [8.0, 3.0]]]


class ModelError(RuntimeError):
    pass


class InkSight:
    def __init__(self, folder: Path | None = None, batch: int = BATCH, xla: str | None = None):
        """`xla`: other flags for the compiler than `XLA` (speed.py)."""
        self.batch = max(1, batch)
        folder = folder or weights.default_dir()
        weights.check(folder)
        flags = os.environ.get("XLA_FLAGS", "")
        ours = XLA if xla is None else xla
        if ours not in flags:                                   # has to be there before TensorFlow is imported
            os.environ["XLA_FLAGS"] = f"{flags} {ours}".strip()
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        import tensorflow as tf
        import tensorflow_text  # noqa: F401  registers the operations the saved model needs
        self.tf = tf
        self.gpus = [str(tf.config.experimental.get_device_details(d).get("device_name", d.name))
                     for d in tf.config.list_physical_devices("GPU")]
        for d in tf.config.list_physical_devices("GPU"):
            tf.config.experimental.set_memory_growth(d, True)
        self._model = tf.saved_model.load(str(folder))          # kept: the signature does not hold it by itself
        self._run = self._model.signatures["serving_default"]

    def _ask(self, pictures: list[bytes], prompt: str) -> list[str]:
        answer: dict[str, Any] = self._run(**{"input_text": self.tf.constant([prompt] * len(pictures), self.tf.string),
                                              "image/encoded": self.tf.constant([[p] for p in pictures], self.tf.string)})
        return [a.decode("utf-8", "replace") for a in answer["output_0"].numpy().reshape(-1)]

    def _answers(self, pictures: list[bytes], prompt: str) -> list[str]:
        """Calls of one size only (the last one is filled up): the graph is compiled once per size. A card without the memory
        for it goes on with half of it, from then on."""
        out: list[str] = []
        while len(out) < len(pictures):
            part = pictures[len(out):len(out) + self.batch]
            try:
                out += self._ask(part + [part[-1]] * (self.batch - len(part)), prompt)[:len(part)]
            except self.tf.errors.ResourceExhaustedError:
                if self.batch == 1:
                    raise
                self.batch = max(1, self.batch // 2)
                log.warning("not enough memory on the card: %d pictures per call from now on", self.batch)
        return out

    def derender(self, pictures: Sequence[np.ndarray]) -> list[list[Polyline]]:
        """A call takes as long as its longest answer, so pictures with about as much ink go together."""
        by_ink = sorted(range(len(pictures)), key=lambda i: int(((pictures[i] > OUTSIDE) & (pictures[i] < 140)).sum()))
        data = [jpeg(pictures[i]) for i in by_ink]
        drawn = [decode(a) for a in self._answers(data, PROMPT)]
        again = [k for k, d in enumerate(drawn) if not d]
        for k, a in zip(again, self._answers([data[k] for k in again], SECOND_PROMPT)):
            drawn[k] = decode(a)
        out: list[list[Polyline]] = [[] for _ in pictures]
        for i, d in zip(by_ink, drawn):
            out[i] = d
        return out

    def warm_up(self) -> None:
        """The first call builds the graph and takes much longer; a model that draws nothing here is not usable."""
        if not self.derender([draw_word(SAMPLE)[0]])[0]:
            raise ModelError("InkSight drew nothing for the sample picture")
