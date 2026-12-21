"""OT-1 recovery v2, coloured paper (2026-12-09, owner approved): a letter on KRAFT / vintage paper.

Kraft paper is mottled: its darker patches are as dark as a thin pen line, so the lightness binarisation of `_sheet_ink`
joined mottling, printed ruling and letters into one piece (418,000 px on the owner's photo: a purple-ink letter on kraft
lying on a blue cutting mat) and 2,556 strokes came out. What tells them apart is COLOUR: the mottling, the brown ruling and
the brown print keep the paper's own hue, the pen moves the colour away from it. Used only when the paper itself is clearly
coloured (white / grey paper: nothing changes).

  * `find`: the shift of every pixel's colour (Lab a, b) from the paper AROUND it (median over `LOCAL_SHARE` of the sheet,
    the area outside the sheet filled with the nearest paper's colour, so a mat's or a table's colour never becomes the
    reference), projected on the pen's direction (measured on the most coloured sheet ink). Pen-coloured pixels are found
    with hysteresis (strong = Otsu, weak = `LOW` of it, a weak piece kept when it holds a strong pixel): thin strokes carry
    little colour (JPEG keeps colour at half resolution) and are kept through the thick ones they join.
  * `gate`: the lightness ink kept only within `GATE_PX` of pen-coloured pixels (shape from lightness, where from colour).
  * `restore`: pixels the ruling stage took that are clearly the pen's colour come back (a letter standing on a ruled line
    was split into dots).
  * `paper_hued`: a dark band of the paper's own hue is mottling, not the table seen through a tear (`_gaps`).
  * `check_strokes`: after tracing, a stroke that is mostly not pen-coloured is dropped, and the parts at its two ends that
    are not are cut off (a stub of ruling stuck to a letter).
Limits: a pen in the paper's hue (brown / sepia ink on kraft) cannot be told by colour; `find` then returns None and recovery
works as before. Tuned on one real photo (owner's letter, docs/benchmarks/OT1_KRAFT_2026-12-09.md)."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

TONE = True               # switch off to measure without it
PAPER_CHROMA = 15.0       # the paper's Lab (a, b) at least this far from grey: coloured paper. Owner's kraft 17.1; white 0-6;
                          # the owner's old YELLOWED letter 12.0 must stay out (its ruling is blue like the pen: with colour
                          # deciding, the ruling became strokes and the faint title was lost, 2026-12-09)
EDGE_SHARE = 0.02         # colour is read this far (share of the short side) inside the sheet outline: light reflected by a
                          # coloured mat / table tints the paper along its edge
LOCAL_SHARE = 1 / 25      # the paper around a pixel: median over this share of the short side (at least 31 px)
PEN_TOP = 0.99            # the pen's direction: median colour shift of the sheet ink above this quantile of shift length
                          # (0.9 failed on kraft: the lightness ink there is 44 % of the sheet, mostly mottling)
PEN_MIN = 6.0             # ... at least this long (Lab units), or the pen is not coloured against the paper (sepia on kraft)
HI_MIN = 3.5              # Otsu threshold of the shift below this: no clear pen colour to go by (kraft 4.9, yellowed letter 2.9)
LOW = 0.5                 # hysteresis: weak pen colour = this share of the strong threshold
GATE_PX = 3               # lightness ink kept this close to pen-coloured pixels (owner's letter: 1 px lost the "e" of "biết",
                          # 2 px lost it again once the shift was projected on the pen's direction; the ruling stubs a wider
                          # gate lets in are taken by `restore` + `check_strokes`)
RESTORE = 1.0             # ruling pixels at least this share of the strong threshold are the pen (letter on a ruled line)
STROKE_SHARE = 0.35       # a traced stroke is kept when at least this share of its length is pen-coloured
STROKE_TRIM = True        # ... and its ends that are not are cut off
PAPER_HUE_DE = 8.0        # a dark band whose colour is this close (Lab a, b) to the paper around it has the paper's hue


@dataclass
class Tone:
    shift: np.ndarray        # float32: colour shift from the local paper towards the pen's colour (Lab units, >= 0)
    seeds: np.ndarray        # uint8 0/255: pen-coloured pixels (hysteresis)
    hi: float                # strong threshold (Otsu)
    lo: float                # weak threshold
    paper_ab: tuple[float, float]
    pen_dir: tuple[float, float]
    hue_off: np.ndarray      # float32: distance (Lab a, b) of each pixel from the local paper, any direction

    def summary(self) -> dict:
        return {"paper_ab": [round(v, 1) for v in self.paper_ab], "pen_dir": [round(v, 2) for v in self.pen_dir],
                "hi": round(self.hi, 2)}


def _local(chan: np.ndarray, inner: np.ndarray, k: int) -> np.ndarray:
    """Median of `chan` over k x k, the pixels outside `inner` first filled with the nearest inner value (inpainting on a
    quarter-size copy: smooth, cheap)."""
    c8 = np.clip(chan, 0, 255).astype(np.uint8)
    small = cv2.resize(c8, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    hole = cv2.resize((~inner).astype(np.uint8) * 255, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST)
    fill = cv2.resize(cv2.inpaint(small, hole, 5, cv2.INPAINT_TELEA), (c8.shape[1], c8.shape[0]),
                      interpolation=cv2.INTER_LINEAR)
    c8 = np.where(inner, c8, fill)
    return cv2.medianBlur(c8, k).astype(np.float32)


def find(bgr: np.ndarray, mask: np.ndarray, ink: np.ndarray) -> Tone | None:
    """The pen's colour against a coloured sheet, or None (white / grey paper, a pen in the paper's hue, no clear colour).
    `mask`: the sheet (0/255), `ink`: the lightness ink of the sheet (where the pen's colour is measured)."""
    if not TONE or not mask.any() or not ink.any():
        return None
    h, w = mask.shape
    e = max(9, int(EDGE_SHARE * min(h, w))) | 1
    inner = cv2.erode(mask, np.ones((e, e), np.uint8)) > 0
    if inner.sum() < 0.05 * h * w:
        return None
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    paper = np.median(lab[inner & (ink == 0)], axis=0)
    if float(np.hypot(paper[1] - 128.0, paper[2] - 128.0)) < PAPER_CHROMA:
        return None
    k = max(31, int(LOCAL_SHARE * min(h, w)) | 1)
    da = lab[..., 1] - _local(lab[..., 1], inner, k)
    db = lab[..., 2] - _local(lab[..., 2], inner, k)
    length = np.hypot(da, db)
    sel = (ink > 0) & inner
    if sel.sum() < 50:
        return None
    top = sel & (length >= np.quantile(length[sel], PEN_TOP))
    pen = np.array([np.median(da[top]), np.median(db[top])], np.float32)
    if float(np.median(length[top])) < PEN_MIN or float(np.linalg.norm(pen)) < 1e-3:
        return None
    pen /= np.linalg.norm(pen)
    shift = cv2.GaussianBlur(np.clip(da * pen[0] + db * pen[1], 0, None), (3, 3), 0)
    shift[~inner] = 0
    hi8, _ = cv2.threshold(np.clip(shift * 8, 0, 255).astype(np.uint8), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    hi = float(hi8) / 8
    if hi < HI_MIN:
        return None
    lo = LOW * hi
    n, lb = cv2.connectedComponents((shift >= lo).astype(np.uint8), connectivity=8)
    keep = np.zeros(n, bool)
    keep[np.unique(lb[shift >= hi])] = True
    keep[0] = False
    hue_off = length.copy()
    hue_off[~inner] = 0
    return Tone(shift, (keep[lb] * 255).astype(np.uint8), hi, lo, (float(paper[1]), float(paper[2])),
                (float(pen[0]), float(pen[1])), hue_off)


DARK_SHARE = 0.45         # `dark_ink`: ink is at least this far from the paper's darkness towards the pen's own
DARK_PEN_Q = 80           # the pen's darkness: this percentile of the darkness on strongly pen-coloured pixels (colour is
                          # kept at half resolution in a JPEG, so those pixels are the line and a rim of paper around it)
DARK_GATE_PX = 6          # ... within this many pixels of pen-coloured pixels (a faint hairline carries little colour)


def dark_ink(flat: np.ndarray, tone: Tone) -> np.ndarray | None:
    """uint8 0/255: the pen's ink told by its own DARKNESS near pen-coloured pixels (2026-12-19, owner's kraft letter: the
    lightness binarisation takes the mottling of kraft paper for ink, so inside the colour gate every letter was a speckled
    blob, traced as broken pieces and dots, and the faint hairlines, which carry little colour, were cut). `flat`: the
    flattened grey image (255 = paper). Mottling is far lighter than the pen line; printed ruling may be as dark and is
    left to the ruling stage. None when the pen is not clearly darker than the paper."""
    dark = 255.0 - flat.astype(np.float32)
    strong = tone.shift >= tone.hi
    off = tone.seeds == 0
    if strong.sum() < 50 or not off.any():
        return None
    pen, paper = float(np.percentile(dark[strong], DARK_PEN_Q)), float(np.median(dark[off]))
    if pen - paper < 25:
        return None
    r = DARK_GATE_PX
    near = cv2.dilate(tone.seeds, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0
    return (((dark >= paper + DARK_SHARE * (pen - paper)) & near) * 255).astype(np.uint8)


def gate(tone: Tone) -> np.ndarray:
    """uint8 0/255: where lightness ink may be (within `GATE_PX` of pen-coloured pixels)."""
    r = GATE_PX
    return cv2.dilate(tone.seeds, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))


def rotate(tone: Tone, m: np.ndarray, size: tuple[int, int]) -> Tone:
    """The same tone after the deskew rotation `m` (2x3) of the image (`size` = (w, h))."""
    warp = lambda a, f: cv2.warpAffine(a, m, size, flags=f, borderValue=0)   # noqa: E731
    return Tone(warp(tone.shift, cv2.INTER_LINEAR), warp(tone.seeds, cv2.INTER_NEAREST), tone.hi, tone.lo,
                tone.paper_ab, tone.pen_dir, warp(tone.hue_off, cv2.INTER_LINEAR))


def restore(removed: np.ndarray, tone: Tone, weak: bool = False) -> np.ndarray:
    """uint8 0/255: the pixels of `removed` (ruling) that are clearly the pen's colour. `weak` (ink from `dark_ink`): also
    their weakly pen-coloured neighbours on the line (a join between two letters written ALONG a ruled line is a hairline
    and carries little colour; without it the letters of a word standing on the line fall apart)."""
    strong = (removed > 0) & (tone.shift >= RESTORE * tone.hi)
    if weak and strong.any():
        n, lb = cv2.connectedComponents(((removed > 0) & (tone.shift >= tone.lo)).astype(np.uint8), connectivity=8)
        keep = np.zeros(n, bool)
        keep[np.unique(lb[strong])] = True
        keep[0] = False
        strong = keep[lb]
    return (strong * 255).astype(np.uint8)


def paper_hued(band: np.ndarray, ink: np.ndarray, hue_off: np.ndarray) -> bool:
    """A dark band (bool mask; `ink` and `hue_off` = `Tone.hue_off` cut to the same box) whose own colour, ink left out, is
    the paper's hue: mottling of the paper, not the table seen through a tear gap."""
    m = band & (cv2.dilate(ink, np.ones((5, 5), np.uint8)) == 0)
    return int(m.sum()) > 20 and float(np.median(hue_off[m])) < PAPER_HUE_DE


def _resample(p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    cum = np.r_[0.0, np.cumsum(seg)]
    t = np.arange(0.0, cum[-1] + 1e-9, 1.0)
    return np.c_[np.interp(t, cum, p[:, 0]), np.interp(t, cum, p[:, 1])], t, cum


def check_strokes(strokes: list[np.ndarray], comp_of: list[int], tone: Tone,
                  lenient: bool = False) -> tuple[list[np.ndarray], list[int], int, int]:
    """Traced strokes (pixels) -> (strokes kept, their components, n dropped, n trimmed). The colour is read at the best
    pixel within one pixel of the path (a thin pen line). `lenient` (ink from `dark_ink`): the colour is read as far as
    the ink was allowed from pen-coloured pixels, a stroke goes only when none of it is pen-coloured, and no end is cut
    (a faint hairline is the pen too)."""
    k = 2 * DARK_GATE_PX + 1 if lenient else 3
    best = cv2.dilate(tone.shift, np.ones((k, k), np.uint8))
    h, w = best.shape
    out_s, out_c, dropped, trimmed = [], [], 0, 0
    for p, c in zip(strokes, comp_of):
        p = np.asarray(p, np.float64)
        if len(p) < 2:
            out_s.append(p)
            out_c.append(c)
            continue
        q, t, cum = _resample(p)
        xi = np.clip(np.round(q[:, 0]).astype(int), 0, w - 1)
        yi = np.clip(np.round(q[:, 1]).astype(int), 0, h - 1)
        good = best[yi, xi] >= tone.lo
        if not good.any() or (not lenient and good.mean() < STROKE_SHARE):
            dropped += 1
            continue
        if lenient:
            out_s.append(p)
            out_c.append(c)
            continue
        i0, i1 = int(np.argmax(good)), len(good) - 1 - int(np.argmax(good[::-1]))
        if STROKE_TRIM and (i0 > 0 or i1 < len(good) - 1):
            a, b = float(t[i0]), float(t[i1])
            if b - a < 1.0:
                dropped += 1
                continue
            at = lambda s: (float(np.interp(s, cum, p[:, 0])), float(np.interp(s, cum, p[:, 1])))   # noqa: E731
            p = np.array([at(a), *[tuple(v) for v, s in zip(p, cum) if a < s < b], at(b)])
            trimmed += 1
        out_s.append(p)
        out_c.append(c)
    return out_s, out_c, dropped, trimmed
