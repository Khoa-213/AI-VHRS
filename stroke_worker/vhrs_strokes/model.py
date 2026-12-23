"""InkSight itself. The only module that needs TensorFlow; everything else runs and is tested without it."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from vhrs_strokes import weights
from vhrs_strokes.picture import draw_word, jpeg
from vhrs_strokes.tokens import Polyline, decode

PROMPT = "Recognize and derender."
SECOND_PROMPT = "Derender the ink."         # tried once, only for a picture the first one drew nothing for
XLA = "--xla_gpu_autotune_level=0 --xla_disable_hlo_passes=custom-kernel-fusion-rewriter,custom_kernel-fusion-autotuner"
SAMPLE = [[[0.0, 0.0], [0.0, 8.0]], [[-2.0, 3.0], [2.5, 3.0]], [[4.0, 3.0], [4.0, 8.0], [8.0, 8.0], [8.0, 3.0]]]


class ModelError(RuntimeError):
    pass


class InkSight:
    def __init__(self, folder: Path | None = None):
        folder = folder or weights.default_dir()
        weights.check(folder)
        flags = os.environ.get("XLA_FLAGS", "")
        if XLA not in flags:                                    # has to be there before TensorFlow is imported
            os.environ["XLA_FLAGS"] = f"{flags} {XLA}".strip()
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

    def _answers(self, pictures: Sequence[bytes], prompt: str) -> list[str]:
        """One call per picture: the model's answer must not depend on which words happen to share a call with it."""
        out = []
        for data in pictures:
            answer: dict[str, Any] = self._run(**{"input_text": self.tf.constant([prompt], self.tf.string),
                                                  "image/encoded": self.tf.constant([[data]], self.tf.string)})
            out.append(answer["output_0"].numpy().reshape(-1)[0].decode("utf-8", "replace"))
        return out

    def derender(self, picture: np.ndarray) -> list[Polyline]:
        data = [jpeg(picture)]
        return decode(self._answers(data, PROMPT)[0]) or decode(self._answers(data, SECOND_PROMPT)[0])

    def warm_up(self) -> None:
        """The first call builds the graph and takes much longer; a model that draws nothing here is not usable."""
        if not self.derender(draw_word(SAMPLE)[0]):
            raise ModelError("InkSight drew nothing for the sample picture")
