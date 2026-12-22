"""Reading a flat picture of one sheet of paper (owner request 2026-11-30): its colour and its printed ruling.

Used when the Manager uploads a sheet picture (services/manager_catalog.set_face) and by the one-off loader of the sellers'
photos (scripts/prepare_paper_looks.py). What comes out of a PICTURE is an estimate, never a measurement: the caller stores
it with source ASSUMED and never over a value somebody measured.

  * `tone_of`: the colour most of the sheet has;
  * `ruling_of`: the evenly spaced horizontal printed lines, in millimetres of the sheet (the picture must show the whole
    sheet upright, so that its height is the sheet's height);
  * `specs_from`: the layout specs of a ruled sheet (domain/material_specs.py: line pitch, first line, margins);
  * `flatten`: the picture with its printed lines made straight and level (a photograph is never quite flat).
"""
from __future__ import annotations

import cv2
import numpy as np

from app.services.stroke_ai.trajectory import sheet_mm


def tone_of(bgr: np.ndarray) -> str:
    """The sheet's colour: the colour most of the photo has. A seller's mark, a pen lying on the sheet and the shade towards
    a corner are a minority of the pixels and far from that colour."""
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    centre = np.median(lab, axis=0)
    near = np.linalg.norm(lab - centre, axis=1) < 14.0
    mean = lab[near].mean(axis=0) if near.sum() > len(lab) * 0.2 else centre
    b, g, r = cv2.cvtColor(np.uint8([[mean]]), cv2.COLOR_LAB2BGR)[0, 0]
    return f"#{int(r):02X}{int(g):02X}{int(b):02X}"


def ruling_of(face: np.ndarray, size: str) -> dict | None:
    """The horizontal printed lines of a flat sheet picture: {pitch_mm, first_mm, last_mm, left_mm, right_mm, lines}.
    A line is a row that is darker than the paper around it across most of the middle of the sheet; the lines must be
    evenly spaced (their gaps agree within 12%), or nothing is returned."""
    grid = _grid(face)
    if grid is None:
        return None
    dark, level, first_px, pitch_px, lines = grid
    w_mm, h_mm = sheet_mm(size)
    h, w = dark.shape
    rows = np.stack([_along_line(dark, int(round(first_px + i * pitch_px)), pitch_px, level) for i in range(lines)])
    ends = _line_ends(np.median(rows, axis=0), max(level * 0.5, 1.0))       # where most of the lines are printed
    mm = h_mm / h
    left, right = ends if ends else (None, None)
    return {"pitch_mm": round(float(pitch_px * mm), 2), "first_mm": round(float(first_px * mm), 1),
            "last_mm": round(float((first_px + (lines - 1) * pitch_px) * mm), 1), "lines": lines,
            "left_mm": round(left * w_mm / w, 1) if left is not None else None,
            "right_mm": round((w - 1 - right) * w_mm / w, 1) if right is not None else None}


def _grid(face: np.ndarray) -> tuple[np.ndarray, float, float, float, int] | None:
    """The evenly spaced printed lines of a sheet picture, found in the middle of the sheet: (darkness of thin dark rows,
    the darkness a line has at least, first line's row, pitch in px, number of lines); None without such lines."""
    h, w = face.shape[:2]
    grey = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY).astype(np.float32)
    k = max(9, int(round(h * 0.012)) | 1)
    around = cv2.morphologyEx(grey, cv2.MORPH_CLOSE, np.ones((k, 1), np.uint8))      # the paper without thin dark rows
    dark = np.clip(around - grey, 0, None)
    band = dark[:, int(w * 0.3):int(w * 0.7)]
    profile = cv2.GaussianBlur(np.median(band, axis=1).reshape(-1, 1), (1, 5), 0).ravel()
    level = max(profile.mean() + 1.5 * profile.std(), 2.0)
    peaks = [i for i in range(2, h - 2) if profile[i] >= level and profile[i] == profile[i - 2:i + 3].max()]
    merged: list[int] = []
    for p in peaks:                                   # one line, a few rows thick
        if merged and p - merged[-1] <= 3:
            if profile[p] > profile[merged[-1]]:
                merged[-1] = p
        else:
            merged.append(p)
    if len(merged) < 4:
        return None
    gaps = np.diff(merged)
    pitch = float(np.median(gaps))
    if pitch < h * 0.015:
        return None
    # keep the longest run of lines whose gaps agree with the median pitch (a decoration can add stray rows)
    best, cur = [], [merged[0]]
    for a, b in zip(merged, merged[1:]):
        if abs((b - a) - pitch) <= 0.12 * pitch:
            cur.append(b)
        else:
            best, cur = max(best, cur, key=len), [b]
    run = max(best, cur, key=len)
    if len(run) < 4:
        return None
    idx = np.arange(len(run))
    pitch_px, first_px = np.polyfit(idx, np.array(run, np.float64), 1)       # the evenly spaced grid closest to the lines
    return dark, float(level), float(first_px), float(pitch_px), len(run)


def _along_line(dark: np.ndarray, y0: int, pitch_px: float, level: float) -> np.ndarray:
    """How dark one printed line is in every column, read along the line itself (`_line_path`), one pixel either side."""
    h, w = dark.shape
    path = _line_path(dark, y0, pitch_px, level)
    r = np.rint(path if path is not None else np.full(w, float(y0))).astype(int)
    cols = np.arange(w)
    return np.max([dark[np.clip(r + d, 0, h - 1), cols] for d in (-1, 0, 1)], axis=0)


def _line_path(dark: np.ndarray, y0: int, pitch_px: float, level: float) -> np.ndarray | None:
    """Where one printed line runs: its row in every column (float), or None when it is not found well enough.

    A photographed sheet is never quite flat: its printed lines slope and bow by a few pixels from one side to the other
    (paper 5270, 2026-12-21: 5 to 12 px across 1200 px, for lines 3 px thick). Read on one exact row, a line is missed over
    part of the width and that part was taken for a margin (35 mm on the left of a sheet ruled from 18 mm). So the line is
    found again in short pieces of the width, in a band of a fifth of the pitch around its row (the next line stays out),
    a smooth curve is fitted through the pieces where it shows, starting from the middle of the sheet and taking in the
    pieces that lie on it (a decoration at the side is not on it). Past the last piece on it, on either side, the curve
    is not carried on (a parabola runs away there): the line keeps the row of its last piece."""
    h, w = dark.shape
    reach = max(2, int(round(pitch_px * 0.2)))
    top, bottom = max(0, y0 - reach), min(h, y0 + reach + 1)
    band = dark[top:bottom]
    piece = max(8, w // 60)
    xs, ys = [], []
    for x0 in range(0, w - piece + 1, piece):
        profile = band[:, x0:x0 + piece].mean(axis=1)
        j = int(profile.argmax())
        if profile[j] >= level * 0.5:
            xs.append(x0 + piece / 2)
            ys.append(top + j)
    cols = np.arange(w)
    if len(xs) < 3:
        return None
    x, y = np.array(xs), np.array(ys, np.float64)
    keep = (x >= w * 0.3) & (x <= w * 0.7)            # the middle is ruling (_grid found the line there); grow from it
    if keep.sum() < 3:
        keep = np.ones(len(x), bool)
    for _ in range(4):
        fit = np.polyfit(x[keep], y[keep], 2 if keep.sum() >= 6 else 1)
        on = np.abs(np.polyval(fit, x) - y) <= max(2.0, reach * 0.25)
        if on.sum() < 3 or (on == keep).all():
            break
        keep = on
    lo, hi = float(x[keep].min()), float(x[keep].max())
    return np.clip(np.polyval(fit, np.clip(cols, lo, hi)), top, bottom - 1)


def _line_ends(along: np.ndarray, threshold: float) -> tuple[int, int] | None:
    """First and last column of the ruling, given how dark most lines are in each column: from the middle of the sheet
    outwards, as long as the lines go on. Gaps up to 1% of the width are bridged (printed lines are not perfectly even); a
    decoration past the end of the lines, beyond such a gap, is not ruling (with every dark column counted, the stamps at
    the ends of the lines of paper 5270 were read as ruling, 2026-12-21). None when the middle of the sheet is not ruled."""
    w = len(along)
    middle = along[int(w * 0.3):int(w * 0.7)]
    # also against the lines' own darkness: the paper's grain is near the plain threshold, and grain a few pixels apart
    # would carry the line on past its end once the gaps are bridged
    on = (along >= max(threshold, 0.4 * float(np.median(middle)))).astype(np.uint8)
    gap = max(3, int(round(w * 0.01)))
    on = cv2.morphologyEx(on.reshape(1, -1), cv2.MORPH_CLOSE, np.ones((1, gap), np.uint8)).ravel()
    printed = np.where(on[int(w * 0.3):int(w * 0.7)])[0]
    if not len(printed):
        return None
    seed = int(w * 0.3) + int(printed[np.argmin(np.abs(printed + int(w * 0.3) - w // 2))])
    off = np.where(on == 0)[0]
    left = int(off[off < seed].max()) + 1 if (off < seed).any() else 0
    right = int(off[off > seed].min()) - 1 if (off > seed).any() else w - 1
    return left, right


def specs_from(ruling: dict, size: str) -> dict[str, float]:
    """The layout specs of a ruled sheet. Text stands ON the lines, so the top margin only keeps the text off the edge;
    the bottom margin lets the last printed line be written on (room for the letters' tails under it)."""
    h_mm = sheet_mm(size)[1]
    tail = 0.33 * ruling["pitch_mm"] / 1.9
    out = {"line_pitch_mm": ruling["pitch_mm"], "first_line_mm": ruling["first_mm"],
           "margin_top_mm": 5.0, "margin_bottom_mm": round(max(5.0, h_mm - ruling["last_mm"] - tail - 1.0), 1)}
    if ruling["left_mm"] is not None:
        out["margin_left_mm"], out["margin_right_mm"] = max(5.0, ruling["left_mm"]), max(5.0, ruling["right_mm"])
    return out


def read(face: np.ndarray, size: str) -> dict[str, object]:
    """Everything a sheet picture tells: {spec key: value}. Always the colour; the ruling and its margins when the sheet has
    evenly spaced printed lines."""
    out: dict[str, object] = {"tone_hex": tone_of(face)}
    ruling = ruling_of(face, size)
    if ruling:
        out.update(specs_from(ruling, size))
    return out


FLATTEN_MIN_PX = 1.0         # lines straighter than this everywhere are left as they are


def flatten(face: np.ndarray) -> tuple[np.ndarray, float]:
    """The sheet picture with its printed lines straight and level, and how far (px) the most bent line was moved.

    Owner 2026-12-21: a photograph of a sheet is never flat, its lines slope and bow (paper 5270: up to 12 px across 1200 px),
    so the margins read from it were wrong and straight text drawn on it stood off the bent lines. Each printed line is
    followed across the width (`_line_path`) and every column is moved up or down so that the line lies on the row it
    has in the middle of the sheet; between two lines the move goes from one to the other, above the first line and
    below the last it fades out towards the edge of the picture, so the sheet's edges stay where they are. Only up and
    down: what lies along a line keeps its place. A picture without evenly spaced lines, whose lines cannot be followed,
    or that is already straight is returned as it is (moved 0). `face` may have an alpha channel."""
    colour = face if face.ndim == 3 and face.shape[2] == 3 else (
        cv2.cvtColor(face, cv2.COLOR_BGRA2BGR) if face.ndim == 3 else cv2.cvtColor(face, cv2.COLOR_GRAY2BGR))
    grid = _grid(colour)
    if grid is None:
        return face, 0.0
    dark, level, first_px, pitch_px, lines = grid
    h, w = dark.shape
    mid = slice(int(w * 0.3), int(w * 0.7))
    rows, moves = [], []
    for i in range(lines):
        path = _line_path(dark, int(round(first_px + i * pitch_px)), pitch_px, level)
        if path is None:
            continue
        row = float(np.median(path[mid]))
        rows.append(row)
        moves.append(path - row)
    if len(rows) < max(4, (lines + 1) // 2):           # too few lines followed: not sure enough to bend the picture
        return face, 0.0
    order = np.argsort(rows)
    at = np.array(rows)[order]
    move = np.stack(moves)[order]                      # (lines, w): how far each line lies below its straight row
    if float(np.abs(move).max()) < FLATTEN_MIN_PX:
        return face, 0.0
    ys = np.arange(h, dtype=np.float64)
    i = np.clip(np.searchsorted(at, ys) - 1, 0, len(at) - 2)
    a = np.clip((ys - at[i]) / (at[i + 1] - at[i]), 0.0, 1.0)
    field = move[i] * (1 - a)[:, None] + move[i + 1] * a[:, None]
    above, below = ys < at[0], ys > at[-1]
    field[above] = move[0] * (ys[above] / at[0])[:, None]
    field[below] = move[-1] * ((h - 1 - ys[below]) / max(1.0, h - 1 - at[-1]))[:, None]
    map_x = np.broadcast_to(np.arange(w, dtype=np.float32), (h, w))
    map_y = (ys[:, None] + field).astype(np.float32)
    flat = cv2.remap(face, np.ascontiguousarray(map_x), map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return flat, round(float(np.abs(move).max()), 1)
