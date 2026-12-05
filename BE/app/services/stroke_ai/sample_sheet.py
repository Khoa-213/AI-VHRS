"""OT-2 Phase O2 (owner approved 2026-11-20, docs/OT2_LEARNED_STYLE_PLAN.md section 9): the handwriting sample sheet.

A fixed A4 sheet (SHEET_V1, 3 pages) with one box per character. The writer writes each printed character in the box
under it; because the character of every box is known, nothing has to be read by an AI and the photo never leaves the
server. Reading a photo of a page:
  1. find the four black corner squares, warp the page to the sheet's own millimetres (PX_PER_MM);
  2. check the page number printed as filled slots next to the header (a photo of page 2 sent as page 1 is refused);
  3. binarise the whole page once (the OT-1 binarisation), cut every box a little inside its printed border;
  4. trace the ink of each box with the OT-1 tracer (`recovery.trace`) and express it in x-height units from the box's
     printed baseline: x / XH_MM, (y - baseline) / XH_MM. Nothing is guessed about the writer's size.
A box is EMPTY (no ink), OVERFLOW (ink runs under the border, so the letter is cut) or OK. Carrier boxes (á à ả ã ạ ă â
ê ô) also give the mark alone: the marks are the pieces above the x-height band (or below the baseline for the dot) when
their count matches the marks the character needs; otherwise the box is MARKS_UNCLEAR. Nothing is repaired: flagged
boxes are shown to the Staff, who drop bad samples before approving the style.

The layout sizes are design values, not validated with real writers yet (the O2 measurement on real sheets does that).
"""
from __future__ import annotations

import unicodedata
from typing import Any
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from app.core.errors import AppError
from app.services import image_guard
from app.services.stroke_ai import recovery

SHEET_VERSION = "SHEET_V1"
PAGE_W, PAGE_H = 210.0, 297.0
PX_PER_MM = 10.0
MARK = 8.0                                  # corner square side (mm)
MARK_AT = ((8.0, 8.0), (PAGE_W - 16.0, 8.0), (8.0, PAGE_H - 16.0), (PAGE_W - 16.0, PAGE_H - 16.0))   # top-left corners
SLOT = 4.0                                  # page-number slots: page k fills slot k
SLOTS_AT = [(150.0 + 7.0 * i, 10.0) for i in range(3)]
BOX = 20.0                                  # writing box side (mm)
LABEL_H = 5.0                               # printed character above the box
COLS, ROWS = 8, 9
GRID_X0, GRID_Y0 = (PAGE_W - COLS * BOX - (COLS - 1) * 2.0) / 2, 30.0
COL_STEP, ROW_STEP = BOX + 2.0, BOX + LABEL_H + 2.0
BASELINE, XH_MM = 14.0, 6.0                 # baseline 14 mm below the box top; x-height 6 mm (ticks on both sides)
INSET = 1.2                                 # cut inside the printed border (mm)

TONES = {"̀": "grave", "́": "acute", "̉": "hook", "̃": "tilde", "̣": "dot_below"}
HATS = {"̆": "breve", "̂": "circumflex"}
MARK_NAMES = ("acute", "grave", "hook", "tilde", "dot_below", "breve", "circumflex")

LOWER = list("abcdefghijklmnopqrstuvwxyz") + ["ơ", "ư", "đ"]
UPPER = [c.upper() for c in LOWER]
DIGITS = list("0123456789")
PUNCT = list('.,?!:;-()"\'')
CARRIERS = ["á", "à", "ả", "ã", "ạ", "ă", "â", "ê", "ô"]


@dataclass(frozen=True)
class Cell:
    id: str          # "p1c07" (page, index on the page)
    page: int        # 1-based
    index: int       # 0-based on the page
    char: str
    x: float         # box top-left (mm)
    y: float


def _content() -> list[str]:
    return ([c for c in LOWER for _ in range(3)] + [c for c in UPPER for _ in range(2)] + [c for c in DIGITS for _ in range(2)]
            + PUNCT + [c for c in CARRIERS for _ in range(2)])


@lru_cache(maxsize=1)
def layout() -> tuple[Cell, ...]:
    per_page = COLS * ROWS
    cells = []
    for k, ch in enumerate(_content()):
        page, i = k // per_page + 1, k % per_page
        r, c = divmod(i, COLS)
        cells.append(Cell(f"p{page}c{i:02d}", page, i, ch, GRID_X0 + c * COL_STEP, GRID_Y0 + LABEL_H + r * ROW_STEP))
    return tuple(cells)


def pages() -> int:
    return max(c.page for c in layout())


def targets() -> list[str]:
    """What a complete style covers: every character of the sheet (carriers excluded) and every mark."""
    seen: list[str] = []
    for c in _content():
        if c not in CARRIERS and c not in seen:
            seen.append(c)
    return seen + list(MARK_NAMES)


def marks_of(ch: str) -> list[str]:
    d = unicodedata.normalize("NFD", ch)
    return [HATS[m] for m in d[1:] if m in HATS] + [TONES[m] for m in d[1:] if m in TONES]


# ---------------------------------------------------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------------------------------------------------
FONT = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "DejaVuSans.ttf"


def sheet_pdf() -> bytes:
    from fpdf import FPDF
    pdf = FPDF(unit="mm", format="A4")
    pdf.set_auto_page_break(False)
    pdf.add_font("dv", "", str(FONT))
    for p in range(1, pages() + 1):
        pdf.add_page()
        pdf.set_fill_color(0, 0, 0)
        for x, y in MARK_AT:
            pdf.rect(x, y, MARK, MARK, style="F")
        for i, (x, y) in enumerate(SLOTS_AT):
            pdf.set_draw_color(0, 0, 0)
            pdf.set_line_width(0.3)
            pdf.rect(x, y, SLOT, SLOT, style="F" if i + 1 == p else "D")
        pdf.set_font("dv", size=11)
        pdf.set_xy(20, 9)
        pdf.cell(120, 5, f"AI-VHRS - Phiếu mẫu chữ {SHEET_VERSION} - trang {p}/{pages()}")
        pdf.set_font("dv", size=7.5)
        pdf.set_xy(20, 15)
        pdf.multi_cell(170, 3.4, "Viết mỗi chữ in nhỏ vào ô bên dưới nó, bằng bút sẽ dùng thường ngày, cỡ chữ bình thường. "
                       "Chân chữ đặt ở vạch dưới, thân chữ thường cao tới vạch trên; nét không chạm viền ô. "
                       "Chụp thẳng cả trang, thấy đủ 4 ô vuông đen ở góc.")
        for cell in (c for c in layout() if c.page == p):
            pdf.set_font("dv", size=9)
            pdf.set_xy(cell.x, cell.y - LABEL_H)
            pdf.cell(BOX, LABEL_H - 0.5, cell.char, align="C")
            pdf.set_draw_color(150, 150, 150)
            pdf.set_line_width(0.25)
            pdf.rect(cell.x, cell.y, BOX, BOX)
            pdf.set_draw_color(0, 0, 0)
            for yy in (cell.y + BASELINE, cell.y + BASELINE - XH_MM):            # ticks outside the box only
                pdf.line(cell.x - 1.5, yy, cell.x, yy)
                pdf.line(cell.x + BOX, yy, cell.x + BOX + 1.5, yy)
    return bytes(pdf.output())


# ---------------------------------------------------------------------------------------------------------------------
# reading a photo
# ---------------------------------------------------------------------------------------------------------------------
def _corner_squares(gray: np.ndarray) -> np.ndarray | None:
    """Centres of the four corner squares (TL, TR, BL, BR) in image pixels, or None."""
    h, w = gray.shape
    _, bw = cv2.threshold(cv2.GaussianBlur(gray, (5, 5), 0), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # RETR_LIST: a dark table / background around the paper must not swallow the squares as holes of one big contour
    contours, _ = cv2.findContours(bw, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cands = []
    for c in contours:
        a = cv2.contourArea(c)
        if a < 0.00004 * h * w or a > 0.01 * h * w:
            continue
        (cx, cy), (rw, rh), _ = cv2.minAreaRect(c)
        # 1.6: a square smeared by a shaken photo grows on one side (1.47 measured on a real sheet, 2026-12-05)
        if min(rw, rh) <= 0 or max(rw, rh) / min(rw, rh) > 1.6 or a / (rw * rh) < 0.8:
            continue
        bx, by, bw_, bh_ = cv2.boundingRect(c)
        inner = bw[by + bh_ // 4:by + 3 * bh_ // 4, bx + bw_ // 4:bx + 3 * bw_ // 4]
        if inner.size == 0 or float(np.mean(inner > 0)) < 0.9:      # filled, not a printed box outline
            continue
        cands.append((cx, cy, a))
    if len(cands) < 4:
        return None
    pts = np.array([(x, y) for x, y, _ in cands], float)
    picks = [np.argmin(pts[:, 0] + pts[:, 1]), np.argmax(pts[:, 0] - pts[:, 1]),
             np.argmax(pts[:, 1] - pts[:, 0]), np.argmax(pts[:, 0] + pts[:, 1])]
    if len(set(int(i) for i in picks)) < 4:
        return None
    quad = pts[picks]
    areas = [cands[i][2] for i in picks]
    if max(areas) > 3 * min(areas):                     # four squares of one sheet are about the same size
        return None
    return quad


def warp(data: bytes) -> np.ndarray:
    img = image_guard.decode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise AppError(422, "INVALID_IMAGE", "Không đọc được ảnh. Vui lòng tải lại file jpg/png.")
    scale = 2400 / max(img.shape)
    if scale < 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    quad = _corner_squares(img)
    if quad is None:
        raise AppError(422, "SHEET_CORNERS_NOT_FOUND",
                       "Không thấy đủ 4 ô vuông đen ở góc phiếu. Hãy chụp thẳng cả trang, đủ sáng, không che góc.")
    dst = np.array([(x + MARK / 2, y + MARK / 2) for x, y in MARK_AT], float) * PX_PER_MM
    m = cv2.getPerspectiveTransform(quad.astype(np.float32), dst.astype(np.float32))
    size = (int(PAGE_W * PX_PER_MM), int(PAGE_H * PX_PER_MM))
    return cv2.warpPerspective(img, m, size, flags=cv2.INTER_LINEAR, borderValue=255)


def _px(v: float) -> int:
    return int(round(v * PX_PER_MM))


# Owner's real sheets (2026-12-05): the four corners alone do not flatten a bent sheet photographed by a phone; in the
# middle rows the boxes came out up to ~2 mm from where the layout puts them, the printed border entered the cut and
# 55 of 72 boxes of a page were flagged OVERFLOW with the writing well inside. Each box is therefore found again on the
# flattened page: its two horizontal and two vertical printed lines, near the expected place and about one box apart
# (so the neighbour's border, 2 mm away, is never taken), and the cut and the units follow the box as found.
SNAP_MM = 5.0                               # how far from the layout a box may have moved (rows are 7 mm apart)
SIZE_TOL_MM = 0.8                           # how much its printed side may differ from BOX (the neighbour's line is 2 mm off)
LINE_MIN = 0.35                             # share of a side that must be dark to count as the printed line


def _dark(page_gray: np.ndarray) -> np.ndarray:
    """Printed lines and ink, as 0 / 1 (the grey border is far darker than the paper around it)."""
    bw = cv2.adaptiveThreshold(page_gray, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 12)
    return bw


def _pair(profile: np.ndarray, first: int, size: int) -> tuple[int, int] | None:
    """(a, b): the two printed lines of one side pair, a near `first`, b about `size` after it; None when not found."""
    r, tol = _px(SNAP_MM), _px(SIZE_TOL_MM)
    p = np.maximum.reduce([np.roll(profile, k) for k in (-1, 0, 1)])          # a line drawn over 2-3 rows
    best, at = -1.0, None
    for a in range(max(first - r, 0), min(first + r, len(p) - 1) + 1):
        lo, hi = a + size - tol, min(a + size + tol, len(p) - 1)
        if lo > hi:
            continue
        b = lo + int(np.argmax(p[lo:hi + 1]))
        score = p[a] + p[b] - 0.02 * abs(b - a - size)                     # the nearer to one box apart, the better
        if p[a] >= LINE_MIN and p[b] >= LINE_MIN and score > best:
            best, at = score, (a, b)
    return at


def _locate(dark: np.ndarray, cell: "Cell", hint: tuple[int, int] = (0, 0)) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of the box's printed border on the flattened page, in px; the layout's (moved by
    `hint`) where a side cannot be found. `hint` is how far the neighbour already found had moved (px): a bent sheet
    drifts little from one box to the next but up to 5-6 mm across the page."""
    size = _px(BOX)
    left, top = _px(cell.x) + hint[0], _px(cell.y) + hint[1]
    right, bottom = left + size, top + size
    margin = _px(3.0)
    for _ in range(2):                           # rows, then columns with the rows found, then again
        band = dark[max(top - _px(SNAP_MM), 0):bottom + _px(SNAP_MM) + 1, left + margin:right - margin]
        rows = band.mean(axis=1) if band.size else np.zeros(0)
        found = _pair(rows, top - max(top - _px(SNAP_MM), 0), size) if rows.size else None
        if found:
            off = max(top - _px(SNAP_MM), 0)
            top, bottom = found[0] + off, found[1] + off
        band = dark[top + margin:bottom - margin, max(left - _px(SNAP_MM), 0):right + _px(SNAP_MM) + 1]
        cols = band.mean(axis=0) if band.size else np.zeros(0)
        found = _pair(cols, left - max(left - _px(SNAP_MM), 0), size) if cols.size else None
        if found:
            off = max(left - _px(SNAP_MM), 0)
            left, right = found[0] + off, found[1] + off
    return left, top, right, bottom


# Dots (2026-12-05, real sheets): thinning turns a pen dot into a point and the tracer drops it, so a full stop, the
# dots of ":" / ";" / "!" / "?" / "i" / "j" and the dot below of "ạ" were lost (the box EMPTY, or MARKS_UNCLEAR). A blob
# of ink no traced path passes through is kept as a dot: a short stroke across its centre, as long as the blob is wide.
DOTTY = set(".,:;'\"")
DOT_MIN_MM2 = 0.12


def _dots(ink: np.ndarray, paths: list[np.ndarray]) -> list[np.ndarray]:
    n, lab, stats, cent = cv2.connectedComponentsWithStats((ink > 0).astype(np.uint8), connectivity=8)
    covered = set()
    for p in paths:
        for x, y in np.round(p).astype(int):
            if 0 <= y < lab.shape[0] and 0 <= x < lab.shape[1] and lab[y, x]:
                covered.add(int(lab[y, x]))
    out = []
    for i in range(1, n):
        if i in covered:
            continue
        w = stats[i, cv2.CC_STAT_WIDTH]
        cx, cy = cent[i]
        half = max(0.5, (w - 1) / 2)
        out.append(np.array([[cx - half, cy], [cx + half, cy]], float))
    return out


def _boxes(dark: np.ndarray, page_no: int) -> dict[str, tuple[int, int, int, int]]:
    """Every box of a page as found, in reading order, each search starting from its left (else upper) neighbour."""
    found: dict[tuple[int, int], tuple[int, int, int, int]] = {}
    out: dict[str, tuple[int, int, int, int]] = {}
    for cell in (c for c in layout() if c.page == page_no):
        r, c = divmod(cell.index, COLS)
        hint = (0, 0)
        for nr, nc in ((r, c - 1), (r - 1, c)):
            if (nr, nc) in found:
                ref = next(x for x in layout() if x.page == page_no and x.index == nr * COLS + nc)
                box = found[(nr, nc)]
                hint = (box[0] - _px(ref.x), box[1] - _px(ref.y))
                break
        box = _locate(dark, cell, hint)
        found[(r, c)] = out[cell.id] = box
    return out


def page_number(page_gray: np.ndarray) -> int | None:
    dark = []
    for x, y in SLOTS_AT:
        a = page_gray[_px(y + 0.8):_px(y + SLOT - 0.8), _px(x + 0.8):_px(x + SLOT - 0.8)]
        dark.append(float(np.mean(a < 128)) if a.size else 0.0)
    filled = [i for i, d in enumerate(dark) if d > 0.6]
    return filled[0] + 1 if len(filled) == 1 else None


def _pieces(strokes: list[np.ndarray], touch: float) -> list[list[int]]:
    n = len(strokes)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i in range(n):
        for j in range(i + 1, n):
            d = np.min(np.linalg.norm(strokes[i][:, None, :] - strokes[j][None, :, :], axis=2))
            if d <= touch:
                parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def _carrier_marks(strokes: list[np.ndarray], need: list[str]) -> list[dict] | None:
    """Split a carrier box (x-height units, y down, baseline 0) into its marks; None when they cannot be told apart.

    Measured against the letter as written, not against the printed guides (2026-12-05, real sheets: both writers wrote
    the "a" about 0.5-0.6 x-height tall, so tone marks in the right place sat under the printed x-height line and the dot
    below sat on the baseline). The body is the lowest piece of some height (at least half the tallest) and what overlaps it in height; a mark is a piece wholly
    above the body (hats and tones) or wholly under it and small (the dot below), near it across. Specks far from the
    letter are left out; a mark that touches the letter still makes the box unclear."""
    groups = _pieces(strokes, touch=0.08)
    boxes = [(min(strokes[i][:, 0].min() for i in g), min(strokes[i][:, 1].min() for i in g),
              max(strokes[i][:, 0].max() for i in g), max(strokes[i][:, 1].max() for i in g)) for g in groups]
    # the letter is the lowest piece of some height: a tilde can be wider than a small "a", a dot below lower than it
    tallest = max(b[3] - b[1] for b in boxes)
    main = max((k for k, b in enumerate(boxes) if b[3] - b[1] >= 0.5 * tallest), key=lambda k: boxes[k][3])
    top, bot = boxes[main][1], boxes[main][3]
    body = [k for k, b in enumerate(boxes)
            if k == main or min(b[3], bot) - max(b[1], top) > 0.5 * max(b[3] - b[1], 1e-6)]
    hb = (min(boxes[k][0] for k in body), min(boxes[k][1] for k in body), max(boxes[k][2] for k in body),
          max(boxes[k][3] for k in body))

    def near(b: tuple) -> bool:                                          # across, within half an x-height of the letter
        cx = (b[0] + b[2]) / 2
        return hb[0] - 0.5 <= cx <= hb[2] + 0.5

    rest = [k for k in range(len(groups)) if k not in body]
    upper = [k for k in rest if boxes[k][3] <= hb[1] + 0.05 and near(boxes[k])
             and max(boxes[k][2] - boxes[k][0], boxes[k][3] - boxes[k][1]) >= 0.06]       # a speck is no hat or tone
    lower = [k for k in rest if boxes[k][1] >= hb[3] - 0.05 and (boxes[k][3] - boxes[k][1]) < 0.6 and near(boxes[k])]
    want_up = [m for m in need if m != "dot_below"]
    want_low = [m for m in need if m == "dot_below"]
    if len(upper) != len(want_up) or len(lower) != len(want_low):
        return None
    upper.sort(key=lambda k: -boxes[k][3])                               # the hat sits under the tone mark
    out = []
    for name, k in list(zip(want_up, upper)) + list(zip(want_low, lower)):
        b = boxes[k]
        out.append({"mark": name, "strokes": [_round(strokes[i] - (b[0], b[3])) for i in groups[k]],
                    "dx": round(((b[0] + b[2]) - (hb[0] + hb[2])) / 2, 4), "dy": round(b[3] - hb[1], 4)})
    return out


def _round(a: np.ndarray) -> list[list[float]]:
    return [[round(float(x), 4), round(float(y), 4)] for x, y in a]


# A piece of ink no traced stroke passes over, longer than this, is a part of the letter the tracer lost (a tail, a loop):
# the box is INCOMPLETE rather than OK. Measured on the two real sets of sheets (387 read boxes, 2026-12-05,
# docs/benchmarks/O2_real_sheets_2026-12-05.md section 5): the ends the tracer shortens leave pieces up to 1.7 mm; the two boxes
# that lost part of their letter (the tail of an "s", a piece of an "Ơ") left 1.9 and 2.8 mm. Found with it: the tracer loses the
# upper arm of a "K" / "k" drawn as two straight strokes meeting the stem (the test's synthetic sheet).
MISSED_MAX_MM = 1.8
# A thick pen leaves longer cut ends (a sharp turn of an "M" or a "w" written 0.8-1 mm wide): the limit grows with the pen,
# 2.4 pen widths (the real sheets' pens are 0.5-0.7 mm, so 1.8 mm holds there; the test's 0.8-0.9 mm pen cut its "M" / "w"
# ends at 1.85 mm while the tracer's lost arm of a "K" / "k" left 2.3-5.8 mm).
MISSED_MAX_WIDTHS = 2.4


def _missed_mm(ink: np.ndarray, paths: list[np.ndarray], width_px: float, px_per_mm: float) -> float:
    """The longest piece of the box's ink (its bounding box diagonal, mm) that no traced stroke covers."""
    covered = np.zeros(ink.shape, np.uint8)
    w = max(1, int(round(width_px))) + 4
    for p in paths:
        cv2.polylines(covered, [np.round(p).astype(np.int32).reshape(-1, 1, 2)], False, 255, w)
    miss = ((ink > 0) & (covered == 0)).astype(np.uint8)
    k, _, stats, _ = cv2.connectedComponentsWithStats(miss, connectivity=8)
    return max((float(np.hypot(stats[i, 2], stats[i, 3])) / px_per_mm for i in range(1, k)), default=0.0)


def read_page(data: bytes, page_no: int) -> dict:
    """Read one photographed page. Returns {"page", "sheet_version", "cells": [...]}; raises AppError when the page
    cannot be located or is another page of the sheet."""
    if not 1 <= page_no <= pages():
        raise AppError(422, "SHEET_PAGE_INVALID", f"Phiếu có {pages()} trang.")
    g = warp(data)
    found = page_number(g)
    if found is None:
        raise AppError(422, "SHEET_PAGE_UNREADABLE", "Không đọc được số trang in trên phiếu. Hãy chụp lại rõ hơn.")
    if found != page_no:
        raise AppError(422, "SHEET_PAGE_MISMATCH", f"Ảnh này là trang {found} của phiếu, không phải trang {page_no}.")
    ink_page = recovery._binarise(g)
    boxes = _boxes(_dark(g), page_no)
    cells = []
    for cell in (c for c in layout() if c.page == page_no):
        left, top, right, bottom = boxes[cell.id]
        sx, sy = (right - left) / _px(BOX), (bottom - top) / _px(BOX)          # px of this box per px of the layout
        x0, y0 = left + int(round(_px(INSET) * sx)), top + int(round(_px(INSET) * sy))
        x1, y1 = right - int(round(_px(INSET) * sx)), bottom - int(round(_px(INSET) * sy))
        ink = recovery._remove_specks(ink_page[y0:y1, x0:x1].copy())
        out = {"cell": cell.id, "char": cell.char, "status": "OK", "strokes": [], "pen_width_mm": None}
        # less than ~0.6 mm2 of ink is an empty box; a full stop or a colon is a dot or two of about 0.2-0.4 mm2
        least = DOT_MIN_MM2 if cell.char in DOTTY else 0.6
        if int((ink > 0).sum()) < least * PX_PER_MM * PX_PER_MM:
            out["status"] = "EMPTY"
            cells.append(out)
            continue
        edge = np.concatenate([ink[0, :], ink[-1, :], ink[:, 0], ink[:, -1]])
        try:
            paths, _, width_px = recovery.trace(ink)
        except AppError as exc:
            if exc.code != "NO_STROKES_FOUND":
                out["status"] = "NOISY"
                cells.append(out)
                continue
            paths, width_px = [], max(1.0, float(np.sqrt((ink > 0).sum())) / 2)    # only dots: thinning leaves no path
        paths = paths + _dots(ink, paths)
        if not paths:
            out["status"] = "EMPTY"
            cells.append(out)
            continue
        # crop px -> mm of the box as found (its own scale), from the box top-left; then baseline origin, x-height units
        scale = np.array([sx, sy]) * PX_PER_MM
        corner = np.array([x0 - left, y0 - top], float)
        strokes = [((p + corner) / scale - np.array([0.0, BASELINE])) / XH_MM for p in paths]
        out["strokes"] = [_round(s) for s in strokes]
        out["pen_width_mm"] = round(width_px / PX_PER_MM, 3)
        if int((edge > 0).sum()) > 2:
            out["status"] = "OVERFLOW"
        elif (missed := _missed_mm(ink, paths, width_px, float(np.mean(scale)))) > max(
                MISSED_MAX_MM, MISSED_MAX_WIDTHS * width_px / float(np.mean(scale))):
            out["status"] = "INCOMPLETE"                  # the tracer lost a piece of the letter (2026-12-05)
            out["missed_mm"] = round(missed, 2)
        need = marks_of(cell.char)
        if cell.char in CARRIERS and out["status"] == "OK":
            marks = _carrier_marks(strokes, need)
            if marks is None:
                out["status"] = "MARKS_UNCLEAR"
            else:
                out["marks"] = marks
        cells.append(out)
    return {"page": page_no, "sheet_version": SHEET_VERSION, "cells": cells}


def misplaced(page_results: list[dict], rejected: set[str] | frozenset[str] = frozenset()) -> dict[str, str]:
    """2026-12-05: {box: the neighbouring character it looks written for} (`sheet_check`): a warning, the box stays OK."""
    from app.services.stroke_ai import sheet_check
    cells = [c for p in page_results for c in p["cells"] if c["status"] == "OK" and c["cell"] not in rejected]
    return sheet_check.misplaced(cells, sheet_check.checked_order(_content(), set(CARRIERS)))


def summary(page_results: list[dict], rejected: set[str] | frozenset[str] = frozenset()) -> dict:
    """Coverage of a style from its read pages: which characters / marks have at least one usable sample."""
    have: dict[str, int] = {}
    issues = []
    for p in page_results:
        for c in p["cells"]:
            if c["status"] != "OK":
                issues.append({"cell": c["cell"], "char": c["char"], "status": c["status"]})
                continue
            if c["cell"] in rejected:
                continue
            if c["char"] not in CARRIERS:
                have[c["char"]] = have.get(c["char"], 0) + 1
            for m in c.get("marks", []):
                key = f"{c['cell']}:{m['mark']}"
                if key not in rejected:
                    have[m["mark"]] = have.get(m["mark"], 0) + 1
    t = targets()
    missing = [x for x in t if x not in have]
    return {"coverage_pct": round(100.0 * (len(t) - len(missing)) / len(t), 2), "missing": missing, "issues": issues,
            "samples": have}


def glyph_set(page_results: list[dict], rejected: set[str] | frozenset[str] = frozenset()) -> dict:
    """The stored glyph set of an approved style (`handwriting_styles.glyph_set_uri`)."""
    glyphs: dict[str, list] = {}
    marks: dict[str, list] = {}
    for p in page_results:
        for c in p["cells"]:
            if c["status"] != "OK" or c["cell"] in rejected:
                continue
            if c["char"] not in CARRIERS:
                glyphs.setdefault(c["char"], []).append({"id": c["cell"], "strokes": c["strokes"],
                                                          "pen_width_mm": c["pen_width_mm"],
                                                          "ordered": bool(c.get("ordered"))})
            for m in c.get("marks", []):
                if f"{c['cell']}:{m['mark']}" in rejected:
                    continue
                marks.setdefault(m["mark"], []).append({"id": f"{c['cell']}:{m['mark']}", "strokes": m["strokes"],
                                                        "dx": m["dx"], "dy": m["dy"]})
    s = summary(page_results, rejected)
    return {"format": "ot2-glyphs/1", "sheet_version": SHEET_VERSION, "units": "x-height, y down, baseline 0",
            "x_height_mm": XH_MM, "glyphs": glyphs, "marks": marks, "coverage_pct": s["coverage_pct"],
            "missing": s["missing"]}


def page_png(page_gray: np.ndarray) -> bytes:
    return cv2.imencode(".png", page_gray)[1].tobytes()


def cell_png(data: bytes, page_no: int, cell_id: str) -> bytes:
    """The photographed box of a cell (for the Staff review), cut from the warped page."""
    cell = next((c for c in layout() if c.id == cell_id and c.page == page_no), None)
    if cell is None:
        raise AppError(404, "CELL_NOT_FOUND", "Không có ô này trên phiếu.")
    g = warp(data)
    left, top, right, bottom = _boxes(_dark(g), page_no)[cell.id]        # the box as found, as `read_page` cuts it
    pad = _px(2.0)
    crop = g[max(top - pad, 0):bottom + pad, max(left - pad, 0):right + pad]
    return cv2.imencode(".png", crop)[1].tobytes()



# ---------------------------------------------------------------------------------------------------------------------
# a page written on the web with a pen (owner 2026-12-05: iPad + Apple Pencil, or any pointer)
# ---------------------------------------------------------------------------------------------------------------------
DRAWN_FORMAT = "sheet-drawn/1"
MAX_DRAWN_STROKES = 60                      # per box
MAX_DRAWN_POINTS = 3000                     # per box


def layout_out() -> dict:
    """The sheet for a screen: the same boxes as the printed one, so a page drawn on the web is read like a photographed
    one (`read_drawn`). Millimetres; the box is BOX square, its baseline BASELINE under the top, x-height XH_MM above."""
    return {"sheet_version": SHEET_VERSION, "pages": pages(), "box_mm": BOX, "baseline_mm": BASELINE, "x_height_mm": XH_MM,
            "cols": COLS, "cells": [{"id": c.id, "page": c.page, "index": c.index, "char": c.char,
                                     "row": c.index // COLS, "col": c.index % COLS} for c in layout()]}


def _drawn_strokes(raw: Any) -> list[np.ndarray]:
    """Strokes of one box as sent: [[[x, y], ...], ...] in mm from the box's top-left (extra values, e.g. pressure,
    dropped). Refused when malformed, too many, or not finite numbers."""
    if not isinstance(raw, list) or len(raw) > MAX_DRAWN_STROKES:
        raise AppError(422, "INVALID_STROKES", "Nét vẽ không hợp lệ.")
    out, n = [], 0
    for s in raw:
        if not isinstance(s, list) or not s:
            raise AppError(422, "INVALID_STROKES", "Nét vẽ không hợp lệ.")
        try:
            pts = np.array([[float(p[0]), float(p[1])] for p in s], float)
        except (TypeError, IndexError, ValueError) as exc:
            raise AppError(422, "INVALID_STROKES", "Nét vẽ không hợp lệ.") from exc
        if not np.all(np.isfinite(pts)):
            raise AppError(422, "INVALID_STROKES", "Nét vẽ không hợp lệ.")
        n += len(pts)
        if n > MAX_DRAWN_POINTS:
            raise AppError(422, "INVALID_STROKES", "Nét vẽ quá dài.")
        if len(pts) == 1:                                   # a tap: a dot, kept as a short stroke like `_dots` does
            pts = np.array([pts[0] - (0.15, 0.0), pts[0] + (0.15, 0.0)])
        out.append(pts)
    return out


def read_drawn(cells_in: list[dict], page_no: int, pen_width_mm: float = 0.5) -> dict:
    """A page the customer wrote on the web: for each box its strokes in mm from the box's top-left, as the printed sheet
    is laid out. Same result shape as `read_page`, so coverage, the Manager's review and the glyph set do not care where
    a page came from; nothing a camera blurs or loses is lost here, and the strokes keep the writer's order."""
    if not 1 <= page_no <= pages():
        raise AppError(422, "SHEET_PAGE_INVALID", f"Phiếu có {pages()} trang.")
    if not isinstance(cells_in, list):
        raise AppError(422, "INVALID_STROKES", "Nét vẽ không hợp lệ.")
    by_id = {}
    traced: set[str] = set()       # boxes carried over from a photographed page, not written on the screen (2026-12-05)
    for item in cells_in:
        if not isinstance(item, dict) or not isinstance(item.get("cell"), str):
            raise AppError(422, "INVALID_STROKES", "Nét vẽ không hợp lệ.")
        by_id[item["cell"]] = item.get("strokes") or []
        if item.get("traced"):
            traced.add(item["cell"])
    known = {c.id for c in layout() if c.page == page_no}
    unknown = sorted(set(by_id) - known)
    if unknown:
        raise AppError(422, "CELL_NOT_FOUND", f"Ô {unknown[0]} không thuộc trang {page_no}.")
    width = round(float(pen_width_mm), 3)
    cells = []
    for cell in (c for c in layout() if c.page == page_no):
        strokes_mm = _drawn_strokes(by_id.get(cell.id, []))
        out = {"cell": cell.id, "char": cell.char, "status": "OK", "strokes": [], "pen_width_mm": None}
        if not strokes_mm:
            out["status"] = "EMPTY"
            cells.append(out)
            continue
        strokes = [(s - np.array([0.0, BASELINE])) / XH_MM for s in strokes_mm]
        out["strokes"] = [_round(s) for s in strokes]
        out["pen_width_mm"] = width
        # drawn: the strokes are in the writer's own order; a box carried over from a photo keeps the tracer's order
        out["ordered"] = cell.id not in traced
        if any((s < -1e-6).any() or (s > BOX + 1e-6).any() for s in strokes_mm):
            out["status"] = "OVERFLOW"
        elif cell.char in CARRIERS:
            marks = _carrier_marks(strokes, marks_of(cell.char))
            if marks is None:
                out["status"] = "MARKS_UNCLEAR"
            else:
                out["marks"] = marks
        cells.append(out)
    return {"page": page_no, "sheet_version": SHEET_VERSION, "source": DRAWN_FORMAT, "cells": cells}


def drawn_cell_png(drawn: dict, cell_id: str) -> bytes:
    """The box as the customer drew it (for the Manager's review, where a photographed sheet shows the photo): the
    printed border and ticks, then the strokes at the pen width given."""
    cell = next((c for c in layout() if c.id == cell_id), None)
    cells = {c["cell"]: c for c in (drawn.get("cells") or [])}
    if cell is None or cell_id not in cells:
        raise AppError(404, "CELL_NOT_FOUND", "Không có ô này trên phiếu.")
    pad = 2.0
    size = _px(BOX + 2 * pad)
    img = np.full((size, size), 250, np.uint8)
    o = _px(pad)
    cv2.rectangle(img, (o, o), (o + _px(BOX), o + _px(BOX)), 150, 2)
    for yy in (BASELINE, BASELINE - XH_MM):
        for x0, x1 in ((pad - 1.5, pad), (pad + BOX, pad + BOX + 1.5)):
            cv2.line(img, (_px(x0), _px(pad + yy)), (_px(x1), _px(pad + yy)), 0, 2)
    width = max(2, _px(float(drawn.get("pen_width_mm") or 0.5)))
    for s in _drawn_strokes(cells[cell_id].get("strokes") or []):
        pts = np.round((s + pad) * PX_PER_MM).astype(np.int32)
        cv2.polylines(img, [pts], False, 20, width, cv2.LINE_AA)
    return cv2.imencode(".png", img)[1].tobytes()
