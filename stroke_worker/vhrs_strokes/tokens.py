"""InkSight's answer (text with <ink_token_N>) -> strokes in the 224 x 224 picture.

Same reading as `detokenize` in google-research/inksight (colab.ipynb): 450 starts a stroke; the others go in pairs, x = N1 and
y = N2 - 225; a pair outside 0..224 is dropped; an x followed by a stroke start (or by nothing) is dropped alone, so the next
stroke is still read from its beginning.
"""
from __future__ import annotations

import re

SIDE = 224
START = 450
_TOKEN = re.compile(r"<ink_token_(\d+)>")

Polyline = list[tuple[float, float]]


def tokens_of(text: str) -> list[int]:
    return [int(n) for n in _TOKEN.findall(text or "")]


def decode(text: str) -> list[Polyline]:
    """Strokes in the order the model wrote them; [] when it drew nothing. A stroke may be a single point (a dot)."""
    tokens = tokens_of(text)
    strokes: list[Polyline] = []
    current: Polyline = []
    i = 0
    while i < len(tokens):
        if tokens[i] == START:
            if current:
                strokes.append(current)
            current = []
            i += 1
        elif i + 1 < len(tokens) and tokens[i + 1] != START:
            x, y = tokens[i], tokens[i + 1] - (SIDE + 1)
            if 0 <= x <= SIDE and 0 <= y <= SIDE:
                current.append((float(x), float(y)))
            i += 2
        else:
            i += 1
    if current:
        strokes.append(current)
    return strokes
