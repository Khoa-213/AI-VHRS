"""What a paper looks like and asks of the layout (owner request 2026-11-30): the link between a catalogue row and the
picture of a sketch.

Read from the paper's row, nothing is guessed here:
  * `face_path` (migration 0039): the flat picture of one sheet, drawn under the sketch;
  * `specs.tone_hex`: the sheet's colour, used when there is no picture;
  * `specs.margin_top_mm` / `bottom` / `left` / `right`: how far the printed decoration reaches in from each edge;
  * `specs.line_pitch_mm`, `specs.first_line_mm`: the printed ruling.
Each spec carries its source (SUPPLIER / MEASURED / ASSUMED, domain/material_specs.py); a value worked out from a seller's
photo is ASSUMED until someone measures the real sheet.

`render_args` gathers everything `render_image` needs for one paper + pen + ink, so that the three places that draw a
sketch (the official one, the Staff's editor, the customer's preview in the studio) and the template preview draw alike.
"""
from __future__ import annotations

import logging
import math
import threading
from collections import OrderedDict
from typing import Any

import cv2
import numpy as np

from app.domain import text_layout
from app.domain.text_layout import Margins, PaperGrid
from app.services.stroke_ai import render_image
from app.services.stroke_ai.text_to_stroke import LINE_PITCH_FACTOR

log = logging.getLogger("app.paper")

FACE_MAX_SIDE = 1600                  # stored size of a sheet picture: enough for an A4 sketch (1050 x 1485 px)
_CACHE_SIZE = 24
_faces: OrderedDict[str, np.ndarray | None] = OrderedDict()
_lock = threading.Lock()                # sketches are drawn on worker threads


def _spec(row: Any, key: str) -> Any:
    item = (getattr(row, "specs", None) or {}).get(key)
    return item.get("value") if isinstance(item, dict) else None


def tone_hex(paper: Any) -> str | None:
    return _spec(paper, "tone_hex") if paper is not None else None


def grid_of(paper: Any) -> PaperGrid | None:
    """The printed sheet as the layout sees it, or None for a sheet that prints nothing the text must respect."""
    if paper is None:
        return None
    sides = {s: _spec(paper, f"margin_{s}_mm") for s in text_layout.SIDES}
    pitch, first = _spec(paper, "line_pitch_mm"), _spec(paper, "first_line_mm")
    ruled = pitch is not None and first is not None
    if not ruled and all(v is None for v in sides.values()):
        return None
    safe = None
    if any(v is not None for v in sides.values()):
        # a side nobody gave keeps the smallest margin the layout allows: the decoration is on the other sides
        safe = Margins(*(float(sides[s]) if sides[s] is not None else text_layout.MARGIN_MIN_MM for s in text_layout.SIDES))
    return PaperGrid(safe=safe, line_pitch_mm=float(pitch) if ruled else None, first_line_mm=float(first) if ruled else None)


def writing(paper: Any) -> dict[str, Any] | None:
    """For the web app: what of the sheet the text follows, and the largest letter size that still writes on EVERY printed
    line (larger sizes skip lines). None: a plain sheet."""
    grid = grid_of(paper)
    if grid is None:
        return None
    out = grid.to_json()
    if grid.ruled:
        # rounded DOWN: a size a hair above the limit already takes two printed lines per line of text
        out["font_size_every_line_mm"] = math.floor(grid.line_pitch_mm / LINE_PITCH_FACTOR * 10 + 1e-9) / 10
    return out


def _read_media(path: str) -> bytes | None:
    from app.integrations.storage import optional_media_storage
    store = optional_media_storage()
    return store.read(path) if store is not None else None


def face_of(paper: Any) -> np.ndarray | None:
    """The sheet's picture, decoded (kept for the next sketch: a path holds the hash of its file, so it never changes)."""
    path = getattr(paper, "face_path", None) if paper is not None else None
    if not path:
        return None
    with _lock:
        if path in _faces:
            _faces.move_to_end(path)
            return _faces[path]
    img = None
    try:
        data = _read_media(path)
        if data:
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except Exception as exc:                # noqa: BLE001 - storage away: the sketch is drawn on the colour instead
        log.warning("paper face %s not read: %s", path, type(exc).__name__)
        return None                         # not kept: the next sketch tries again
    with _lock:
        _faces[path] = img
        while len(_faces) > _CACHE_SIZE:
            _faces.popitem(last=False)
    return img


def forget_faces() -> None:
    with _lock:
        _faces.clear()


def look_of(paper: Any) -> render_image.PaperLook | None:
    if paper is None:
        return None
    return render_image.PaperLook(surface=getattr(paper, "surface", None), tone=render_image.tone_bgr(tone_hex(paper)),
                                  face=face_of(paper))


def render_args(paper: Any, pen: Any, ink: Any, profile: Any = None) -> dict[str, Any]:
    """Keyword arguments of `render_image.render*` for these materials. `profile`: the measured material profile of the
    three, when there is a usable one (its width, darkness and bleed replace the pen's nominal values)."""
    width = (profile.line_width_mm if profile is not None and profile.line_width_mm else
             pen.stroke_width_mm if pen is not None else None)
    return {
        "ink_hex": ink.hex_code if ink is not None else None,
        "stroke_width_mm": float(width) if width else None,
        "paper_surface": paper.surface if paper is not None else None,
        "look": look_of(paper),
        "pen_category": pen.category if pen is not None else None,
        "darkness": float(profile.darkness) if profile is not None and profile.darkness is not None else None,
        "bleed_mm": float(profile.bleed_mm) if profile is not None and profile.bleed_mm is not None else None,
        "opaque_ink": _spec(ink, "opacity") == "OPAQUE" if ink is not None else False,
    }
