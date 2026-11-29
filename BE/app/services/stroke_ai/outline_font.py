"""Outline (TrueType / OpenType) fonts -> single pen strokes, for OT-3 template orders.

A computer font describes the OUTLINE of each letter, a pen writes a LINE. This module draws every glyph at a large size,
thins it to its centre line with the same skeleton pipeline used for photographed handwriting (recovery.py) and returns the
centre lines as pen strokes. What that means for the result:

  * the shape follows the font's design, but each letter becomes a thin line: every stroke of the typeface is traced
    once, so a bold font and a light font give the same line;
  * the stroke ORDER and DIRECTION are reconstructed (left-to-right / top-to-bottom, tone marks last), they are NOT the
    way a person writes the letter, and the engine says so in its report;
  * letters that are only drawn as one blob (very heavy fonts) or with decorative flourishes do not thin well: use light,
    monoline handwriting fonts. Every font has to be inspected on a preview before it is offered to customers.

Only fonts with a licence that allows this (SIL OFL, Apache, public domain...) may be added; the licence file is stored
next to the font file and the registry in `app/assets/fonts/REGISTRY.md` records it.
"""
from __future__ import annotations

import hashlib
import io
import json
import time
import unicodedata
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont

from app.core.errors import AppError
from app.services.stroke_ai import recovery as rc
from app.services.stroke_ai.text_to_stroke import CAP_UNITS, CharGlyph, Poly

OUTLINE_PREFIX = "outline:"
RENDER_PX = 240              # glyph raster size: large enough that the centre line is a fraction of a pixel accurate
BASE_UNITS = 9.0             # Hershey convention used by the layout code: baseline sits at +9, cap line at -12
VI_LOWER = "aăâbcdđeêghiklmnoôơpqrstuưvxy"
VI_TONES = ["", "́", "̀", "̉", "̃", "̣"]
_VOWELS = set("aăâeêioôơuưy")


def vietnamese_charset() -> str:
    """Every letter the SRS asks for (S0): lower and upper case with all tone marks, plus digits and basic punctuation."""
    out = set()
    for ch in VI_LOWER:
        for tone in (VI_TONES if ch in _VOWELS else [""]):
            out.add(unicodedata.normalize("NFC", ch + tone))
    out |= {c.upper() for c in set(out)}
    return "".join(sorted(out)) + "0123456789.,;:!?-'\"()"


def _cmap(data: bytes) -> dict[int, str]:
    try:
        return TTFont(io.BytesIO(data)).getBestCmap() or {}
    except Exception as exc:                                   # fontTools raises several unrelated types for bad files
        raise AppError(422, "FONT_UNREADABLE", "Không đọc được file font.") from exc


def missing_glyphs(data: bytes) -> list[str]:
    """Vietnamese characters the font file has no glyph for (empty list = full coverage)."""
    return [c for c in vietnamese_charset() if ord(c) not in _cmap(data)]


class OutlineSource:
    """Glyph source with the same interface the layout code uses for Hershey fonts."""

    def __init__(self, data: bytes, px: int = RENDER_PX):
        self.px, self.digest = px, hashlib.sha256(data).hexdigest()
        try:
            self.font = ImageFont.truetype(io.BytesIO(data), px)
        except OSError as exc:
            raise AppError(422, "FONT_UNREADABLE", "Không đọc được file font.") from exc
        self._cmap = _cmap(data)
        self.baseline = int(px * 1.3)
        cap = -self.font.getbbox("H", anchor="ls")[1]
        xh = -self.font.getbbox("x", anchor="ls")[1]
        if cap <= 0 or xh <= 0:
            raise AppError(422, "FONT_UNREADABLE", "Font không có chữ H/x để đo cỡ chữ.")
        self.k = CAP_UNITS / cap                      # raster pixel -> layout unit
        self.xh_px = xh
        self.space_units = self.font.getlength(" ") * self.k * 0.7
        self._cache: dict[str, CharGlyph | None] = {}      # glyphs as thinned (what the stored cache holds)
        self._final: dict[str, CharGlyph | None] = {}      # the same in writing order (pen_order), served to the layout

    # ---- precomputed glyph cache (built once when the font is added, so a request never thins a glyph)
    CACHE_VERSION = 1

    def export_cache(self) -> dict:
        glyphs = {}
        for ch, g in self._cache.items():
            if g is not None:
                glyphs[ch] = {"base": g.base, "marks": g.marks, "advance": g.advance}
        return {"version": self.CACHE_VERSION, "font_sha256": self.digest, "px": self.px, "glyphs": glyphs}

    def load_cache(self, blob: dict) -> int:
        """Accepts a cache only when it was built from exactly this font file, size and algorithm version."""
        if (blob.get("version"), blob.get("font_sha256"), blob.get("px")) != (self.CACHE_VERSION, self.digest, self.px):
            return 0
        for ch, g in blob.get("glyphs", {}).items():
            self._cache[ch] = CharGlyph(base=[[tuple(p) for p in s] for s in g["base"]],
                                        marks=[[tuple(p) for p in s] for s in g["marks"]], advance=float(g["advance"]))
        return len(blob.get("glyphs", {}))

    def precompute(self, chars: str) -> list[str]:
        """Thin every character now. Returns the characters that came out empty (no glyph / no ink)."""
        return [c for c in chars if self.char(c) is None]

    # layout-code interface
    def _raw(self, ch: str) -> CharGlyph | None:
        if ch not in self._cache:
            self._cache[ch] = self._build(ch)
        return self._cache[ch]

    def char(self, ch: str) -> CharGlyph | None:
        if ch not in self._final:
            g = self._raw(ch)
            self._final[ch] = None if g is None else self._in_writing_order(ch, g)
        return self._final[ch]

    def _in_writing_order(self, ch: str, g: CharGlyph) -> CharGlyph:
        """2026-11-29 (owner: wrong stroke order inside letters and between letters). The thinned glyph is a set of loose
        pieces sorted by their left end: one letter came out in several pieces in no writing order, with skeleton stubs.
        Here the body is put in pen order (`pen_order`) and the pieces above / under the letter are split into the letter's
        own parts (t bar, i dot, circumflex, breve: written right after the letter) and its tone mark (after the word, S4):
        a piece is a letter part when the same letter WITHOUT its tone has a piece there."""
        letter, tones = list(g.marks), []
        nfd = unicodedata.normalize("NFD", ch)
        if any(c in TONE_CHARS for c in nfd):
            plain = unicodedata.normalize("NFC", "".join(c for c in nfd if c not in TONE_CHARS))
            pg = self._raw(plain) if plain != ch else None
            anchors = [_centre(m) for m in (pg.marks if pg is not None else [])]
            letter, tones = [], []
            for m in g.marks:
                cx, cy = _centre(m)
                near = any(abs(cx - ax) < MARK_MATCH_UNITS and abs(cy - ay) < MARK_MATCH_UNITS for ax, ay in anchors)
                (letter if near else tones).append(m)
        return CharGlyph(base=pen_order(g.base), marks=pen_order(letter), advance=g.advance, tones=pen_order(tones))

    def _build(self, ch: str) -> CharGlyph | None:
        if ch.isspace():
            return None
        if len(ch) != 1 or ord(ch) not in self._cmap:           # a missing glyph would be drawn as a box: refuse instead
            return None
        pad = self.px // 2
        adv = float(self.font.getlength(ch))
        img = Image.new("L", (int(adv) + 2 * pad, self.px * 2), 0)
        ImageDraw.Draw(img).text((pad, self.baseline), ch, font=self.font, fill=255, anchor="ls")
        ink = (np.array(img) > 127).astype(np.uint8) * 255
        if not ink.any():
            return None
        sk = rc._drop_corner_pixels(rc.zhang_suen(ink))
        width = max(float((ink > 0).sum()) / max(int(sk.sum()), 1), 1.0)
        edges, ends, closed = rc._graph(sk)
        removed = rc._prune_spurs(edges, ends, max_len=max(4.0, 1.2 * width))
        raw = rc._assemble(edges, rc._pair_edges(edges, ends, removed), removed) + closed
        base: list[Poly] = []
        marks: list[Poly] = []
        for p in raw:
            if len(p) < 2:
                continue
            p = rc._orient(rc._simplify(rc._smooth(p), 0.7))
            top, bottom = float(p[:, 1].min()) - self.baseline, float(p[:, 1].max()) - self.baseline
            poly = [((float(x) - pad) * self.k, BASE_UNITS + (float(y) - self.baseline) * self.k) for x, y in p]
            above = bottom < -0.80 * self.xh_px                       # entirely above the x-height: a tone mark / dot
            below = top > 0.10 * self.xh_px                           # entirely under the baseline: dot below
            (marks if above or below else base).append(poly)
        return CharGlyph(base=sorted(base, key=lambda s: s[0][0]), marks=sorted(marks, key=lambda s: s[0][0]),
                         advance=adv * self.k)


TONE_CHARS = set("̣́̀̉̃")   # sắc, huyền, hỏi, ngã, nặng
MARK_MATCH_UNITS = 2.0     # a piece of the toned letter this close to a piece of the plain letter is the same letter part
STUB_UNITS = 1.5           # a body piece shorter than this (about 0.6 mm at 8 mm letters) is a thinning stub, not a stroke
JOIN_UNITS = 0.8           # pieces whose ends are closer than this (about 0.3 mm, SRS S4) are drawn as one stroke
MERGE_UNITS = 1.6          # two ends this close with nothing else there are one line cut in two (the t-bar where the stem crossed it)


def _centre(poly: Poly) -> tuple[float, float]:
    return sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)


def _length(poly: Poly) -> float:
    return sum(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(poly, poly[1:]))


def _dist(a, b) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _closed(poly: Poly) -> bool:
    return len(poly) > 3 and _dist(poly[0], poly[-1]) < JOIN_UNITS


def _start_left(poly: Poly) -> Poly:
    """A loose piece is written from its left end; a mostly vertical one from its top (y grows downwards)."""
    a, b = poly[0], poly[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    flip = (dy < 0) if abs(dx) < 0.3 * abs(dy) else (dx < 0)
    return poly[::-1] if flip else poly


def _loop_from(poly: Poly, pen) -> Poly:
    """A closed loop (o, a, d...) is entered at its point nearest the pen and drawn anticlockwise on the paper, the way a
    hand writes an o."""
    ring = poly[:-1] if _dist(poly[0], poly[-1]) < 1e-9 else list(poly)
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))
    if area > 0:                                  # y grows downwards: a positive area is clockwise on the paper
        ring = ring[::-1]
    i = min(range(len(ring)), key=lambda k: _dist(ring[k], pen))
    ring = ring[i:] + ring[:i]
    return ring + [ring[0]]


def _merge_pairs(polys: list[Poly]) -> list[Poly]:
    """Two open pieces that meet end to end where no third piece meets are one line the thinning cut in two (a t-bar
    split where the stem crossed it): join them into one stroke."""
    polys = [list(p) for p in polys]
    changed = True
    while changed:
        changed = False
        ends = [(i, e) for i, p in enumerate(polys) if not _closed(p) for e in (0, -1)]
        for a in range(len(ends)):
            i, ei = ends[a]
            near = [(j, ej) for j, ej in ends if j != i and _dist(polys[i][ei], polys[j][ej]) < MERGE_UNITS]
            others = [k for k, p in enumerate(polys) if k != i and all(k != j for j, _ in near)
                      and min(_dist(q, polys[i][ei]) for q in p) < MERGE_UNITS]
            if len(near) != 1 or others:
                continue
            j, ej = near[0]
            pi = polys[i] if ei == -1 else polys[i][::-1]
            pj = polys[j] if ej == 0 else polys[j][::-1]
            joined = pi + pj[1:]
            polys = [p for k, p in enumerate(polys) if k not in (i, j)] + [joined]
            changed = True
            break
    return polys


def pen_order(polys: list[Poly]) -> list[Poly]:
    """Pieces of one glyph in the order a pen would draw them: start with the piece that reaches furthest left, then always
    the piece whose end is nearest the pen, entered from that end; pieces that touch become one stroke; thinning stubs are
    dropped (unless nothing else is left). Deterministic, idempotent."""
    polys = [list(p) for p in polys if len(p) >= 2]
    if not polys:
        return []
    kept = [p for p in polys if _length(p) >= STUB_UNITS] or polys
    kept = _merge_pairs(kept)
    first = min(range(len(kept)), key=lambda k: (min(q[0] for q in kept[k]), min(q[1] for q in kept[k])))
    todo = kept[:first] + kept[first + 1:]
    p0 = kept[first]
    if _closed(p0):
        top_left = min(p0, key=lambda q: (q[0], q[1]))
        cur = _loop_from(p0, top_left)
    else:
        cur = _start_left(p0)
    out: list[Poly] = []
    while True:
        pen = cur[-1]
        if not todo:
            out.append(cur)
            return out
        best, best_d, best_rev = 0, float("inf"), False
        for k, p in enumerate(todo):
            if _closed(p):
                d = min(_dist(q, pen) for q in p)
                if d < best_d:
                    best, best_d, best_rev = k, d, False
                continue
            for rev, end in ((False, p[0]), (True, p[-1])):
                d = _dist(end, pen)
                if d < best_d:
                    best, best_d, best_rev = k, d, rev
        p = todo.pop(best)
        nxt = _loop_from(p, pen) if _closed(p) else (p[::-1] if best_rev else p)
        if best_d < JOIN_UNITS:
            cur = cur + nxt[1:]
        else:
            out.append(cur)
            cur = nxt


_SOURCES: dict[str, OutlineSource] = {}
_BY_PATH: dict[str, tuple[float, OutlineSource]] = {}
PATH_TTL_S = 300.0
CACHE_SUFFIX = ".glyphs.json"


def source_from_bytes(data: bytes) -> OutlineSource:
    key = hashlib.sha256(data).hexdigest()
    if key not in _SOURCES:
        if len(_SOURCES) > 8:
            _SOURCES.clear()
        _SOURCES[key] = OutlineSource(data)
    return _SOURCES[key]


def load_source(path: str, loader: Callable[[str], bytes | None], *, now: Callable[[], float] = time.monotonic) -> OutlineSource:
    """Font file + its precomputed glyph cache from storage. Kept in memory for a few minutes per path."""
    hit = _BY_PATH.get(path)
    if hit is not None and now() - hit[0] < PATH_TTL_S:
        return hit[1]
    data = loader(path)
    if data is None:
        raise AppError(409, "FONT_FILE_MISSING", "Không đọc được file font của mẫu chữ từ kho lưu trữ.")
    src = source_from_bytes(data)
    blob = loader(path + CACHE_SUFFIX)
    if blob:
        try:
            src.load_cache(json.loads(blob))
        except (ValueError, KeyError, TypeError):
            pass                                           # a damaged cache only costs time: glyphs are rebuilt on demand
    _BY_PATH[path] = (now(), src)
    return src
