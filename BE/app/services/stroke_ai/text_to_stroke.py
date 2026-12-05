"""Text -> pen strokes for Template writing orders (OT-3, FR-35, pipeline S0-S5).

Real single-line (Hershey, public domain) glyphs are laid out on the paper. The Hershey fonts only
cover ASCII, so Vietnamese letters are composed the way the SRS describes (S1): NFD split into base
letter + modifier (breve, circumflex, horn) + tone mark, each mark drawn as its own pen stroke
anchored to the base glyph; the tone mark sits beside / above the circumflex or breve, the dot
below goes under the baseline, and d-bar is a crossbar on the stem.

The mark shapes below are hand-designed and have NOT been validated by the workshop on real paper.
Template.font_uri has the form "hershey:<font name>".
"""
import math
import random
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from HersheyFonts import HersheyFonts

from app.core.errors import AppError
from app.domain.text_layout import Margins, PaperGrid, TextLayoutError, check_area, fit_small_sheet
from app.services.stroke_ai.trajectory import MAX_PAGES, sheet_mm, Page, Stroke

Poly = list[tuple[float, float]]

FONT_PREFIX = "hershey:"
SUPPORTED_FONTS = {"futural", "futuram", "rowmans", "rowmand", "scripts", "scriptc", "cursive", "timesr"}
CAP_UNITS = 21.0          # Hershey cap height (cap line -12 .. base line 9)
HEADROOM_UNITS = 12.0     # space above the cap line for stacked marks (circumflex + tone)
LINE_PITCH_FACTOR = 1.9   # line pitch = factor x font size (font size = cap height in mm)
DEFAULT_FONT_SIZE_MM = 8.0
MARGIN_MM = 15.0

_PUNCT = {"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "‐": "-", " ": " "}
_TONES = {"́": "acute", "̀": "grave", "̉": "hook", "̃": "tilde", "̣": "dot"}
_MODIFIERS = {"̂": "circumflex", "̆": "breve", "̛": "horn"}


@dataclass
class CharGlyph:
    """One character's pen strokes. `marks` are parts of the letter drawn apart from its body (t bar, i dot, circumflex,
    breve): written right after the letter. `tones` are the Vietnamese tone marks: written after the whole word (S4)."""
    base: list[Poly]
    marks: list[Poly]
    advance: float
    tones: list[Poly] = field(default_factory=list)
    # A writer's own letter (OT-2, `style_source`): which character, and its x-height in layout units, for `join_letters`.
    ch: str = ""
    xh: float = 0.0
    ordered: bool = False          # strokes in the writer's order and direction (drawn on the screen), not the tracer's


def font_name_from_uri(font_uri: str) -> str:
    if not font_uri.startswith(FONT_PREFIX) or font_uri[len(FONT_PREFIX):] not in SUPPORTED_FONTS:
        raise AppError(422, "UNSUPPORTED_TEMPLATE",
                       "Mẫu chữ này chưa hỗ trợ sinh phác thảo tự động (chỉ hỗ trợ font một nét).")
    return font_uri[len(FONT_PREFIX):]


@lru_cache(maxsize=16)
def _glyphs(font_name: str):
    f = HersheyFonts()
    f.load_default_font(font_name)
    return f.all_glyphs


def _normalise(text: str) -> str:
    """S0: NFC and typographic punctuation to ASCII (characters the font cannot draw are reported later)."""
    out = []
    for i, ch in enumerate(unicodedata.normalize("NFC", text)):
        ch = _PUNCT.get(ch, ch)
        if ch == "…":
            out.append("...")
        elif ch.isspace() or ch == "\n":
            out.append("\n" if ch == "\n" else " ")
        else:
            out.append(ch)
    return "".join(out)


def _bbox(polys: list[Poly]) -> tuple[float, float, float, float]:
    xs = [p[0] for s in polys for p in s]
    ys = [p[1] for s in polys for p in s]
    return min(xs), min(ys), max(xs), max(ys)


def _mark_polys(kind: str, cx: float, top: float, bottom: float, xmax: float, lift: float, off: float) -> list[Poly]:
    """Pen strokes of one diacritic, in Hershey units (y down). `top`/`bottom` are the base glyph's extremes."""
    if kind == "dot":
        y = bottom + 3.5
        return [[(cx - 0.4, y), (cx + 0.4, y + 0.3)]]
    if kind == "horn":
        return [[(xmax - 0.2, top + 3.0), (xmax + 1.8, top + 2.2), (xmax + 2.6, top + 0.4), (xmax + 2.4, top - 1.0)]]
    y0 = top - 3.5 - lift
    x = cx + off
    if kind == "acute":
        return [[(x - 1.6, y0 + 2.2), (x + 1.6, y0 - 2.2)]]
    if kind == "grave":
        return [[(x - 1.6, y0 - 2.2), (x + 1.6, y0 + 2.2)]]
    if kind == "hook":
        return [[(x - 1.8, y0 - 1.0), (x - 0.6, y0 - 2.6), (x + 1.0, y0 - 2.2), (x + 1.2, y0 - 0.6),
                 (x + 0.2, y0 + 0.6), (x + 0.2, y0 + 1.8)]]
    if kind == "tilde":
        return [[(x - 3.2, y0 + 0.6), (x - 2.0, y0 - 0.8), (x - 0.8, y0 - 1.2), (x + 0.4, y0 - 0.2),
                 (x + 1.6, y0 + 0.8), (x + 2.8, y0 + 0.8), (x + 3.2, y0 - 0.6)]]
    if kind == "circumflex":
        y0 = top - 3.0
        return [[(cx - 3.0, y0 + 1.6), (cx, y0 - 1.6), (cx + 3.0, y0 + 1.6)]]
    if kind == "breve":
        y0 = top - 3.0
        return [[(cx - 3.0, y0 - 1.2), (cx - 1.5, y0 + 0.8), (cx, y0 + 1.4), (cx + 1.5, y0 + 0.8), (cx + 3.0, y0 - 1.2)]]
    raise ValueError(kind)


def _compose_char(glyphs, ch: str) -> CharGlyph | None:
    """Return the pen strokes of one character, or None if the font cannot draw it."""
    bar = False
    if ch in "đĐ":
        base_ch, marks = ("d" if ch == "đ" else "D"), []
        bar = True
    else:
        parts = unicodedata.normalize("NFD", ch)
        base_ch, marks = parts[0], list(parts[1:])
    glyph = glyphs.get(base_ch)
    if glyph is None or any(m not in _TONES and m not in _MODIFIERS for m in marks):
        return None
    lo = glyph.left_offset
    base = [[(x - lo, y) for x, y in s] for s in glyph.strokes]
    if base_ch in "ij" and marks:                         # the tittle is replaced by the marks
        base = [s for s in base if max(p[1] for p in s) > -6.0]
    extra: list[Poly] = []
    if base:
        x0, top, x1, bottom = _bbox(base)
        cx = (x0 + x1) / 2
        if bar:
            if base_ch == "d":
                extra.append([(x1 - 5.5, top + 6.0), (x1 + 1.8, top + 6.0)])
            else:
                ym = (top + bottom) / 2
                extra.append([(x0 - 2.5, ym), (x0 + 5.0, ym)])
        modifier = next((_MODIFIERS[m] for m in marks if m in _MODIFIERS), None)
        tone = next((_TONES[m] for m in marks if m in _TONES), None)
        for m in marks:
            if m in _MODIFIERS:
                extra.extend(_mark_polys(_MODIFIERS[m], cx, top, bottom, x1, 0.0, 0.0))
        if tone:
            stacked = modifier in ("circumflex", "breve")
            lift = (4.5 if tone == "tilde" else 4.0) if stacked else 0.0
            off = 2.6 if modifier == "circumflex" and tone in ("acute", "grave", "hook") else 0.0
            tones = _mark_polys(tone, cx, top, bottom, x1, lift, off)
        else:
            tones = []
    else:
        tones = []
    return CharGlyph(base=base + ([extra.pop(0)] if bar else []), marks=extra, advance=float(glyph.char_width), tones=tones)


class HersheySource:
    """Public-domain single-line Hershey glyphs (the original source)."""

    def __init__(self, font_name: str):
        self.glyphs = _glyphs(font_name)
        self.space_units = float(self.glyphs[" "].char_width) * 0.7

    def char(self, ch: str) -> CharGlyph | None:
        return _compose_char(self.glyphs, ch)



# Connected writing from a writer's own letters (owner 2026-12-05: "viết liền"): for letters written on the screen.
JOIN_IN = 0.35                             # a lead-in begins this close above the baseline (x-heights) ...
JOIN_OUT = 0.5                             # ... a lead-out ends this close above it
JOIN_BELOW = 0.2                           # either may dip this far under it
JOIN_EDGE = 0.3                            # ... and this close to the letter's own side (x-heights)
JOIN_GAP = (-0.25, 1.0)                    # the pen crosses at most this far to the next letter (x-heights)
JOIN_SPAN = 0.3                            # over how much of a tail its heading is read (x-heights)


def _heading(stroke: list, from_end: bool, span: float) -> tuple[float, float]:
    """(dx, dy) of the pen over the first (or, `from_end`, the last) `span` of a stroke: a lead-in rises to the right away
    from the baseline, a lead-out runs to the right; a printed stem ends coming straight down."""
    pts = stroke[::-1] if from_end else stroke
    x0, y0 = pts[0]
    far = pts[-1]
    run = 0.0
    for a, b in zip(pts, pts[1:]):
        run += math.hypot(b[0] - a[0], b[1] - a[1])
        if run >= span:
            far = b
            break
    dx, dy = far[0] - x0, far[1] - y0
    return (-dx, -dy) if from_end else (dx, dy)


def join_letters(letters: list[dict], baseline: float) -> tuple[list[tuple[str, list]], int]:
    """The strokes of one word, with the pen kept on the paper between two letters a cursive hand connects: a letter that
    ends near the baseline at its right side and a next letter that begins near the baseline at its left side (the
    lead-out and lead-in that hand writes) become one stroke, bridged by a short line. Printed letters begin at the top,
    so nothing of theirs is joined. The marks (t bar, i dot, hat) of joined letters wait for the end of the word, as a
    writer dots the i's last; a letter joined to nothing keeps its marks right after it (S4).

    `letters`: [{"ch", "xh", "ordered", "base": [poly], "marks": [poly]}] placed in one coordinate system (y down),
    `baseline` its baseline y, `xh` each letter's x-height there. Only letters written on the screen (`ordered`: the
    strokes begin and end where the writer's pen did) are joined: the strokes traced from a photographed sheet are the
    tracer's, in no order and no direction, and reading their tails back was measured unreliable (2 of 32 pairs of a
    cursive hand found, 1 false pair of a printed one; `docs/benchmarks/O2_real_sheets_2026-12-05.md`, section 4).
    Returns ([("base" | "mark", poly)], joins)."""
    ordered: list[tuple[str, list]] = []
    deferred: list[list] = []
    joins = 0
    prev: dict | None = None
    for let in letters:
        base = [list(p) for p in let["base"]]
        u = float(let["xh"]) or 1.0
        # the dot of an "i" written as its own sample is a short stroke after the body: it waits like a mark
        long = [k for k, st in enumerate(base) if _length(st) >= 0.3 * u]
        base, bits = (base[:long[-1] + 1], base[long[-1] + 1:]) if long else (base, [])
        joined = False
        if (prev is not None and base and prev["base"] and let.get("ordered") and prev["ordered"]
                and let["ch"].islower() and prev["ch"].islower()):
            last, first = prev["base"][-1], base[0]
            e, b = last[-1], first[0]
            right = max(x for st in prev["base"] for x, _ in st)
            left = min(x for st in base for x, _ in st)
            # where the pen is, and where it is going: a tail runs sideways; a stem ends (or, read backwards, starts) upright
            odx, ody = _heading(last, True, JOIN_SPAN * u)
            idx, idy = _heading(first, False, JOIN_SPAN * u)
            out_ok = (baseline - JOIN_OUT * u <= e[1] <= baseline + JOIN_BELOW * u and e[0] >= right - JOIN_EDGE * u
                      and odx > 0.6 * abs(ody))
            in_ok = (baseline - JOIN_IN * u <= b[1] <= baseline + JOIN_BELOW * u and b[0] <= left + JOIN_EDGE * u
                     and idx > 0.45 * abs(idy))                              # a lead-in climbs: up to about 65 degrees
            if out_ok and in_ok and JOIN_GAP[0] * u <= b[0] - e[0] <= JOIN_GAP[1] * u:
                last.extend([(e[0] + (b[0] - e[0]) * t, e[1] + (b[1] - e[1]) * t) for t in (1 / 3, 2 / 3)] + first)
                base = base[1:]
                joined = True
                joins += 1
        if prev is not None:
            if joined:
                deferred.extend(prev["after"])
            else:
                ordered += prev["after"]
        ordered += [("base", st) for st in base]
        prev = {"ch": let["ch"], "ordered": bool(let.get("ordered")), "base": (prev["base"] + base) if joined and prev else base,
                "after": [("base", st) for st in bits] + [("mark", m) for m in let["marks"]]}
    if prev is not None:
        ordered += prev["after"]
    ordered += deferred
    return ordered, joins


def _length(stroke: list) -> float:
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(stroke, stroke[1:]))


@dataclass
class _Word:
    chars: list[CharGlyph]

    def width(self) -> float:
        return sum(c.advance for c in self.chars)


def _tokenise(text: str, compose) -> list[list[_Word | None]]:
    """Paragraphs -> words. Raises 422 listing the characters the font cannot draw."""
    paragraphs, bad = [], []
    pos = 0
    for line in text.split("\n"):
        words: list[_Word | None] = []
        for token in line.split(" "):
            if not token:
                continue
            chars = []
            for ch in token:
                g = compose(ch)
                if g is None:
                    bad.append({"index": pos, "char": ch})
                else:
                    chars.append(g)
                pos += 1
            pos += 1
            words.append(_Word(chars))
        paragraphs.append(words)
        pos += 1
    if bad:
        raise AppError(422, "UNSUPPORTED_CHARS", "Nội dung có ký tự mà mẫu chữ không vẽ được.", bad[:50])
    return paragraphs


def _break_long(word: _Word, max_width: float) -> list[_Word]:
    parts, cur, w = [], [], 0.0
    for c in word.chars:
        if cur and w + c.advance > max_width:
            parts.append(_Word(cur))
            cur, w = [], 0.0
        cur.append(c)
        w += c.advance
    if cur:
        parts.append(_Word(cur))
    return parts


def compose_text(text: str, *, font_name: str | None = None, paper_size: str, font_size_mm: float = DEFAULT_FONT_SIZE_MM,
                 alignment: str = "LEFT", seed: int = 0, variation: float = 0.015,
                 margin_mm: float = MARGIN_MM, source=None, margins: Margins | None = None,
                 vertical_align: str = "TOP", grid: PaperGrid | None = None) -> list[Page]:
    """S0-S4: lay the text out on one or more pages of `paper_size` and return the pen strokes.

    `margins` (default: `margin_mm` on every side) bound the writing area; `alignment` places each line across it and
    `vertical_align` places the text of each page up and down it. `grid` is the printed sheet (domain.text_layout.PaperGrid):
    its decoration widens the margins and, on a ruled sheet, every baseline stands on a printed line."""
    text = _normalise(text)
    source = source or HersheySource(font_name)
    scale = font_size_mm / CAP_UNITS
    width_mm, height_mm = sheet_mm(paper_size)
    chosen = fit_small_sheet(margins or Margins.even(margin_mm), width_mm, height_mm)     # 0041: a small card keeps room
    m = writing_area(grid.margins(chosen) if grid else chosen, paper_size)
    avail_units = (width_mm - m.left - m.right) / scale
    line_mm = LINE_PITCH_FACTOR * font_size_mm                # what one line of this size needs
    ascent_mm = (CAP_UNITS + HEADROOM_UNITS) * scale          # from the top of a line down to its baseline
    pitch_mm, first_top = line_mm, m.top
    if grid is not None and grid.ruled:
        pitch_mm = grid.pitch(line_mm)
        first_top = grid.on_line(m.top + ascent_mm) - ascent_mm
    room = height_mm - m.bottom - first_top
    lines_per_page = 1 + int((room - line_mm + 1e-6) // pitch_mm) if room >= line_mm - 1e-6 else 0
    if avail_units < 30 or lines_per_page < 1:
        raise AppError(422, "FONT_TOO_LARGE", "Cỡ chữ quá lớn so với khổ giấy.")
    space = source.space_units

    # S3 layout: greedy word wrap into lines of (words, is_last_of_paragraph)
    lines: list[tuple[list[_Word], bool]] = []
    for words in _tokenise(text, source.char):
        expanded: list[_Word] = []
        for w in words:
            expanded.extend(_break_long(w, avail_units) if w.width() > avail_units else [w])
        cur: list[_Word] = []
        cur_w = 0.0
        for w in expanded:
            add = w.width() + (space if cur else 0.0)
            if cur and cur_w + add > avail_units:
                lines.append((cur, False))
                cur, cur_w = [], 0.0
                add = w.width()
            cur.append(w)
            cur_w += add
        lines.append((cur, True))   # an empty paragraph keeps its blank line

    n_pages = max(1, math.ceil(len(lines) / lines_per_page))
    if n_pages > MAX_PAGES:
        raise AppError(422, "TEXT_TOO_LONG", f"Nội dung cần {n_pages} trang, tối đa {MAX_PAGES} trang.")
    rng = random.Random(seed)
    pages = [Page(paper_size) for _ in range(n_pages)]
    for idx, (words, last) in enumerate(lines):
        page, row = pages[idx // lines_per_page], idx % lines_per_page
        if not words:
            continue
        natural = sum(w.width() for w in words) + space * (len(words) - 1)
        gap = space
        if alignment == "JUSTIFY" and not last and len(words) > 1:
            gap = space + (avail_units - natural) / (len(words) - 1)
            natural = avail_units
        start = {"LEFT": 0.0, "JUSTIFY": 0.0, "CENTER": (avail_units - natural) / 2,
                 "RIGHT": avail_units - natural}.get(alignment, 0.0)
        line_top = first_top + row * pitch_mm
        cursor = start
        for w in words:
            # S4 (2026-11-29): each letter is finished before the next one (body, then its t bar / i dot / circumflex /
            # breve); the word's TONE marks come after the word. Before, every mark waited for the end of the word.
            ordered: list[tuple[str, Poly]] = []
            tones: list[Poly] = []
            letters: list[dict] = []
            for c in w.chars:
                s = 1.0 + rng.uniform(-variation, variation)          # S2 natural variation (seeded)
                dy = rng.uniform(-variation, variation) * 6.0
                cx = c.advance / 2

                def place(poly, cx=cx, s=s, dy=dy, cursor=cursor):
                    return [(cursor + cx + (x - cx) * s, y * s + dy + 9.0 * (1 - s)) for x, y in poly]
                letters.append({"ch": c.ch, "xh": c.xh, "ordered": c.ordered, "base": [place(p) for p in c.base],
                                "marks": [place(p) for p in c.marks]})
                tones += [place(p) for p in c.tones]
                cursor += c.advance
            cursor += gap
            if getattr(source, "joins", False):               # a writer's own hand: connected where it connects
                ordered, n = join_letters(letters, 9.0)
                source.joined_pairs = getattr(source, "joined_pairs", 0) + n
            else:
                for let in letters:
                    ordered += [("base", p) for p in let["base"]] + [("mark", p) for p in let["marks"]]
            word_group = len(page.strokes)                # U7: the word's strokes stay together, in this order
            for kind, poly in ordered + [("mark", t) for t in tones]:
                pts = [(m.left + ux * scale, line_top + (uy + CAP_UNITS - 9.0 + HEADROOM_UNITS) * scale) for ux, uy in poly]
                page.strokes.append(Stroke(pts, kind, word_group))
    pages = [p for p in pages if p.strokes] or pages[:1]
    place_vertically(pages, vertical_align, m, height_mm, grid)
    return pages


def writing_area(margins: Margins, paper_size: str) -> Margins:
    """The margins, refused (422 MARGINS_TOO_LARGE) when they leave too little of the sheet to write on."""
    width_mm, height_mm = sheet_mm(paper_size)
    try:
        check_area(margins, width_mm, height_mm, paper_size)
    except TextLayoutError as exc:
        raise AppError(422, "MARGINS_TOO_LARGE", exc.message, exc.details) from exc
    return margins


def place_vertically(pages: list[Page], vertical_align: str, margins: Margins, height_mm: float,
                     grid: PaperGrid | None = None) -> None:
    """Move the text of each page up or down inside the margins. MIDDLE centres the ink between the top and bottom margins,
    BOTTOM puts the lowest ink on the bottom margin; TOP leaves the lines where the layout put them (from the top margin).
    The shift never takes ink off the sheet. On a ruled sheet (`grid`) the move is cut to whole ruled lines, so the text
    stays on the printed lines."""
    if vertical_align == "TOP":
        return
    for page in pages:
        ys = [y for s in page.strokes for _, y in s.points]
        if not ys:
            continue
        top, bottom = min(ys), max(ys)
        if vertical_align == "MIDDLE":
            shift = (margins.top + height_mm - margins.bottom) / 2 - (top + bottom) / 2
        else:
            shift = height_mm - margins.bottom - bottom
        shift = max(-top, min(shift, height_mm - bottom))
        if grid is not None:
            shift = grid.whole_lines(shift)
        for s in page.strokes:
            s.points = [(x, y + shift) for x, y in s.points]


def canvas_to_strokes(canvas: dict, paper_size: str) -> list[Stroke]:
    """Decorative drawing (Pointer Events) -> pen strokes, validated to lie on the paper (FR-08)."""
    width_mm, height_mm = sheet_mm(paper_size)
    out: list[Stroke] = []
    for stroke in (canvas or {}).get("strokes", []):
        pts: list[tuple[float, float]] = []
        for p in stroke.get("points", []):
            try:
                x, y = float(p["x"]), float(p["y"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (-0.5 <= x <= width_mm + 0.5 and -0.5 <= y <= height_mm + 0.5):
                raise AppError(422, "CANVAS_OUT_OF_PAPER", f"Hình vẽ vượt ra ngoài khổ giấy {paper_size}.")
            if not pts or math.dist(pts[-1], (x, y)) >= 0.1:
                pts.append((x, y))
        if len(pts) >= 2:
            out.append(Stroke(pts, "canvas"))
    return out
