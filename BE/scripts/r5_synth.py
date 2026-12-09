"""OT-1 R5 (trial): training tiles for the ink network. A photo-like RGB tile, the clean ink mask, a pixel weight map.

    .venv/bin/python scripts/r5_synth.py OUT_DIR N_PAGES [SEED]

Five groups in equal shares, so no kind of photo dominates a batch:
  clean    white or notebook paper, fine to thick pens
  blurry   the same, shrunk, JPEG 25..65, blurred, enlarged again (a letter sent through a chat app)
  kraft    mottled aged or kraft paper, ruling of about the ink's darkness, a little tilted
  colour   coloured paper, creases with sharp ridges, crumple facets, shadows
  mixed    paper on a desk, stains, margin, printed heading, faded ink, specks

The handwriting is `compose_text` (the robot's single-line fonts) bent a little; the ink mask it was drawn from is the
answer. Weights: narrow gaps between two strokes x5, small marks (accents, dots) x4, ruling / creases / print x3.
Trial data only: the letter shapes are not real handwriting, which is the known weakness of this set.
"""
from __future__ import annotations

import math
import os
import sys
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np

BE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BE))
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://x:x@127.0.0.1:1/x")
os.environ.setdefault("JWT_SECRET", "x" * 40)

from app.services.stroke_ai.text_to_stroke import compose_text  # noqa: E402

GROUPS = ("clean", "blurry", "kraft", "colour", "mixed")
TILE = 320
TILES_PER_PAGE = 5
TEXTS = [
    "Hoàng Bảo Ân, thư yêu dấu của em, gửi gì không biết nữa.",
    "Mỗi người đều có một hướng đi riêng, trường xưa vẫn ở đó chờ.",
    "Chiến thắng không phải là tất cả, chính nghĩa mới là điều quan trọng.",
    "Gửi mẹ kính yêu, con vẫn khỏe, mẹ đừng lo lắng nhiều nhé.",
    "Những ngày tháng mười, mưa rơi ướt đẫm con đường nhỏ về làng.",
    "Xin chào, đây là bức thư đầu tiên em viết cho anh, ngày 25/12/2012.",
    "Nguyễn Thị Hương, Trần Quốc Tuấn, Đặng Hoàng Dũng, Phạm Ngọc Ánh.",
    "Cảm ơn bạn đã luôn ở bên tôi trong những lúc khó khăn nhất.",
    "Quyển vở cũ kỹ, dòng mực tím, kỷ niệm tuổi học trò chẳng thể quên.",
    "minimum mmm nnn uuu emen chinh chiến nghiêng khuya",
    "Số điện thoại 0912 345 678, địa chỉ 12/5 đường Lê Lợi, phường 3.",
    "Thương gửi về em nỗi nhớ, ở nơi ấy trời có lạnh lắm không?",
]
INKS = [(150, 40, 30), (120, 30, 60), (50, 40, 40), (170, 60, 40), (90, 45, 30), (40, 30, 30), (60, 30, 110), (70, 80, 40)]
PAPERS_COLOUR = [(50, 50, 200), (60, 70, 215), (120, 215, 240), (225, 215, 160), (190, 170, 235), (170, 215, 175), (215, 190, 150)]


def _noise(h: int, w: int, rng, sigma: float, amp: float) -> np.ndarray:
    """Smooth noise: drawn small and enlarged, so wide blotches are cheap."""
    k = max(1.0, sigma)
    small = rng.normal(0, 1, (max(2, int(h / k) + 2), max(2, int(w / k) + 2))).astype(np.float32)
    out = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    return out * amp


def _strokes(rng) -> tuple[list[np.ndarray], float, float]:
    ppm = rng.uniform(4.5, 13.0)
    text = " ".join(rng.choice(TEXTS, size=int(rng.integers(2, 5)), replace=False))
    page = compose_text(text, font_name=str(rng.choice(["cursive", "scripts"])), paper_size="A6",
                        font_size_mm=float(rng.uniform(5.0, 10.0)), seed=int(rng.integers(1 << 30)), margin_mm=8,
                        variation=float(rng.uniform(0.01, 0.04)))[0]
    shear, sy = rng.uniform(-0.25, 0.2), rng.uniform(0.85, 1.2)
    ang = math.radians(rng.uniform(-3, 3))
    c, s = math.cos(ang), math.sin(ang)
    out = []
    for st in page.strokes:
        p = np.asarray(st.points, float)
        if len(p) < 2:
            continue
        p = p * ppm
        y = p[:, 1] * sy
        x = p[:, 0] + shear * (y.max() - y)                                # slant
        p = np.stack([x * c - y * s, x * s + y * c], axis=1)
        p += np.cumsum(rng.normal(0, 0.12, p.shape), axis=0) * 0.5         # a shaky hand
        out.append(p)
    return out, ppm, max(1.2, rng.uniform(0.18, 0.65) * ppm)        # round two: down to hairlines


def _line(img, p0, p1, colour, thick):
    cv2.line(img, (int(p0[0] * 4), int(p0[1] * 4)), (int(p1[0] * 4), int(p1[1] * 4)), colour, thick, cv2.LINE_AA, shift=2)


def _ruling(h, w, rng, spacing, tilt_deg, thick, dashed=False, grid=False) -> np.ndarray:
    """Alpha (0..1) of printed ruling: uneven along each line, slightly tilted."""
    a = np.zeros((h, w), np.uint8)
    t = math.tan(math.radians(tilt_deg))
    y = rng.uniform(0.2, 1.0) * spacing
    while y < h + abs(t) * w:
        y0 = y - t * w / 2
        if dashed:
            x, d = 0.0, rng.uniform(4, 10)
            while x < w:
                _line(a, (x, y0 + t * x), (x + d, y0 + t * (x + d)), 255, thick)
                x += 2 * d
        else:
            _line(a, (0, y0), (w, y0 + t * w), 255, thick)
        y += spacing
    if grid:
        x = rng.uniform(0.2, 1.0) * spacing
        while x < w:
            _line(a, (x, 0), (x - t * h, h), 255, thick)
            x += spacing
    a = cv2.GaussianBlur(a.astype(np.float32) / 255.0, (0, 0), rng.uniform(0.4, 0.9))
    return a * np.clip(1.0 + _noise(h, w, rng, 60, 0.35), 0.3, 1.4)


def _creases(h, w, rng, n, strength) -> tuple[np.ndarray, np.ndarray]:
    """(shade added to the paper, ridge alpha): fold lines with a dark ridge, a light edge and a shaded side."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    shade = np.zeros((h, w), np.float32)
    ridge = np.zeros((h, w), np.float32)
    for _ in range(n):
        a = np.array([rng.uniform(0, w), rng.uniform(0, h)], np.float32)
        th = rng.uniform(0, math.pi)
        d = np.array([math.cos(th), math.sin(th)], np.float32)
        dist = (xx - a[0]) * d[1] - (yy - a[1]) * d[0]
        along = (xx - a[0]) * d[0] + (yy - a[1]) * d[1]
        seg = (np.abs(along) < rng.uniform(0.15, 0.8) * max(h, w)).astype(np.float32)
        wd = rng.uniform(0.7, 1.8)
        r = np.exp(-(dist / wd) ** 2) * seg
        ridge = np.maximum(ridge, r * rng.uniform(0.4, 1.0))
        shade += seg * (-strength * rng.uniform(0.2, 0.6) * np.exp(-np.maximum(dist, 0) / rng.uniform(8, 40)) * (dist > 0)
                        + strength * 0.5 * np.exp(-((dist + 2.5 * wd) / wd) ** 2))
    return shade, ridge


def _facets(h, w, rng, n) -> np.ndarray:
    """Crumpled paper: flat facets of different brightness (nearest of n random points)."""
    sh, sw = max(8, h // 8), max(8, w // 8)
    pts = np.stack([rng.uniform(0, sw, n), rng.uniform(0, sh, n)], axis=1).astype(np.float32)
    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    d = (xx[..., None] - pts[:, 0]) ** 2 + (yy[..., None] - pts[:, 1]) ** 2
    val = rng.normal(0, 1, n).astype(np.float32)[np.argmin(d, axis=2)]
    return cv2.resize(val, (w, h), interpolation=cv2.INTER_LINEAR)


def _wood(h, w, rng) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ang = rng.uniform(-0.3, 0.3)
    u = xx * math.sin(ang) + yy * math.cos(ang)
    grain = np.sin(u / rng.uniform(6, 14) + 3 * np.sin(xx / rng.uniform(80, 200))) * 18
    base = np.array(rng.choice([[40, 70, 115], [30, 40, 70], [150, 150, 150], [190, 170, 60], [60, 60, 60]]), np.float32)
    img = base + (grain + _noise(h, w, rng, 3, 8))[..., None]
    img[np.mod(u, rng.uniform(90, 160)) < 3.0] = base * 0.35
    return img


def _jpeg(img: np.ndarray, q: int) -> np.ndarray:
    return cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(q)])[1], cv2.IMREAD_COLOR)


def page(seed: int, group: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One photo-like page: (BGR uint8, ink 0/255, weight uint8)."""
    rng = np.random.default_rng(seed)
    strokes, ppm, pen = _strokes(rng)
    pts = np.concatenate(strokes)
    pad = int(rng.uniform(25, 70))
    x0, y0 = pts.min(axis=0) - pad
    w = int(min(1400, pts[:, 0].max() - x0 + pad))
    h = int(min(1100, pts[:, 1].max() - y0 + pad))
    mask = np.zeros((h, w), np.uint8)
    for p in strokes:
        q = np.round((p - (x0, y0)) * 4).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(mask, [q], False, 255, max(1, int(round(pen * rng.uniform(0.8, 1.2)))), cv2.LINE_AA, shift=2)
    gt = (mask > 110).astype(np.uint8) * 255
    distract = np.zeros((h, w), np.float32)                                # ruling, ridges, print, specks (not ink)

    # ---- paper
    if group == "kraft":
        base = np.array(rng.choice([[120, 165, 200], [140, 185, 215], [150, 200, 225], [110, 150, 185], [165, 205, 225]]), np.float32)
        tex = _noise(h, w, rng, rng.uniform(25, 70), rng.uniform(6, 16)) + _noise(h, w, rng, 6, rng.uniform(3, 9)) \
            + _noise(h, w, rng, 1.5, rng.uniform(2, 6))
        paper = base + tex[..., None] * np.array([1.0, 0.9, 0.8], np.float32)
        fl = np.zeros((h, w), np.uint8)                                     # flecks and fibres of the paper: not ink
        for _ in range(int(rng.integers(40, 400))):
            x, y = rng.uniform(0, w), rng.uniform(0, h)
            if rng.random() < 0.7:
                cv2.circle(fl, (int(x), int(y)), int(rng.integers(0, 2)), 255, -1, cv2.LINE_AA)
            else:
                a = rng.uniform(0, math.pi)
                ln = rng.uniform(2, 9)
                _line(fl, (x, y), (x + ln * math.cos(a), y + ln * math.sin(a)), 255, 1)
        fl = (fl & ~cv2.dilate(gt, np.ones((3, 3), np.uint8))).astype(np.float32) / 255 * rng.uniform(0.15, 0.6)
        fl = cv2.GaussianBlur(fl, (0, 0), rng.uniform(0.4, 0.9))
        paper = paper * (1 - fl[..., None]) + (base * rng.uniform(0.35, 0.7)) * fl[..., None]
        distract = np.maximum(distract, fl * 2)
    elif group == "colour":
        base = np.array(rng.choice(PAPERS_COLOUR), np.float32) + rng.uniform(-15, 15, 3)
        paper = base + (_noise(h, w, rng, 2, 3))[..., None]
    else:
        base = np.array([238, 242, 245], np.float32) - rng.uniform(0, 25)
        if rng.random() < 0.3:
            base = base * 0.7 + np.array([150, 205, 230], np.float32) * 0.3   # yellowed
        paper = base + _noise(h, w, rng, 1.5, rng.uniform(1, 5))[..., None]
    paper = paper.astype(np.float32)
    ink = np.array(INKS[int(rng.integers(len(INKS)))], np.float32) + rng.uniform(-12, 12, 3)

    # ---- ruling
    spacing = rng.uniform(6.0, 10.0) * ppm
    p_rule = {"clean": 0.5, "blurry": 0.5, "kraft": 0.9, "colour": 0.2, "mixed": 0.6}[group]
    if rng.random() < p_rule:
        rule = _ruling(h, w, rng, spacing, rng.uniform(-3, 3) if group in ("kraft", "mixed") else rng.uniform(-0.8, 0.8),
                       int(rng.integers(1, 3)), dashed=rng.random() < 0.12, grid=rng.random() < 0.15)
        if group == "kraft" or rng.random() < 0.3:                          # ruling about as dark as the pen
            col = ink * rng.uniform(0.5, 1.0) + base * rng.uniform(0.0, 0.3) if rng.random() < 0.5 else base * rng.uniform(0.3, 0.6)
            rule *= rng.uniform(0.5, 1.0)
        else:
            col = np.array(rng.choice([[215, 170, 140], [200, 180, 190], [175, 175, 175], [230, 190, 120]]), np.float32)
            rule *= rng.uniform(0.5, 1.0)
        paper = paper * (1 - rule[..., None]) + col * rule[..., None]
        distract = np.maximum(distract, rule)
    if group in ("clean", "mixed") and rng.random() < 0.4:                 # red margin
        m = np.zeros((h, w), np.uint8)
        x = int(w * rng.uniform(0.05, 0.9))
        _line(m, (x, 0), (x + rng.uniform(-6, 6), h), 255, int(rng.integers(1, 3)))
        m = cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 0.6) * rng.uniform(0.5, 0.9)
        paper = paper * (1 - m[..., None]) + np.array([70, 70, 210], np.float32) * m[..., None]
        distract = np.maximum(distract, m)
    if group in ("kraft", "mixed") and rng.random() < 0.6:                 # printed heading: print, not handwriting
        pr = np.zeros((h, w), np.uint8)
        for _ in range(int(rng.integers(1, 3))):
            cv2.putText(pr, str(rng.choice(["GRATEFUL FOR THE BEAUTIFUL YEARS", "NOTE", "Date: .... / .... / ....", "MEMO  No.",
                                            "Thank you", "LOVE LETTER", "Page 12"])),
                        (int(rng.uniform(0, w * 0.6)), int(rng.uniform(20, h - 5))),
                        int(rng.choice([cv2.FONT_HERSHEY_COMPLEX, cv2.FONT_HERSHEY_TRIPLEX, cv2.FONT_HERSHEY_DUPLEX])),
                        rng.uniform(0.35, 0.8), 255, 1, cv2.LINE_AA)
        pr = (pr & ~cv2.dilate(gt, np.ones((5, 5), np.uint8))).astype(np.float32) / 255 * rng.uniform(0.5, 0.9)
        paper = paper * (1 - pr[..., None]) + (base * rng.uniform(0.25, 0.5)) * pr[..., None]
        distract = np.maximum(distract, pr)

    # ---- ink on the paper: partly an absolute colour, partly the paper seen through the ink
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), rng.uniform(0.4, 0.9))
    press = np.clip(rng.uniform(0.55, 1.0) + _noise(h, w, rng, rng.uniform(15, 60), 0.12), 0.4, 1.0)
    if rng.random() < 0.2:                                                  # pencil: grey, light, grainy
        g = rng.uniform(70, 125)
        ink = np.array([g, g, g], np.float32) + rng.uniform(-6, 6, 3)
        press *= rng.uniform(0.45, 0.8) * np.clip(1.0 + _noise(h, w, rng, 1.2, 0.35), 0.35, 1.3)
    if group == "mixed" and rng.random() < 0.5 or rng.random() < 0.12:     # faded ink, partly
        press *= np.clip(0.75 + _noise(h, w, rng, 120, 0.3), 0.35, 1.0)
    alpha *= press
    through = paper * (ink / 255.0) * rng.uniform(0.5, 0.9)
    mix = rng.uniform(0.3, 0.8)
    img = paper * (1 - alpha[..., None]) + (ink * mix + through * (1 - mix)) * alpha[..., None]

    # ---- what happened to the sheet
    if group == "colour" or (group == "mixed" and rng.random() < 0.5) or rng.random() < 0.1:
        shade, ridge = _creases(h, w, rng, int(rng.integers(2, 22)), rng.uniform(15, 45))
        if rng.random() < 0.6:
            shade += _facets(h, w, rng, int(rng.integers(12, 60))) * rng.uniform(4, 14)
        img += shade[..., None]
        img *= (1 - ridge * rng.uniform(0.25, 0.7))[..., None]
        distract = np.maximum(distract, ridge)
    if group == "mixed" or rng.random() < 0.15:                             # stains and specks
        for _ in range(int(rng.integers(1, 4))):
            cx, cy, r = rng.uniform(0, w), rng.uniform(0, h), rng.uniform(0.04, 0.15) * min(h, w)
            yy, xx = np.ogrid[0:h, 0:w]
            blob = np.exp(-(((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * r * r))).astype(np.float32)
            img -= (blob * rng.uniform(15, 45))[..., None] * np.array([1.0, 0.6, 0.25], np.float32)
        sp = np.zeros((h, w), np.uint8)
        for _ in range(int(rng.integers(0, 40))):
            cv2.circle(sp, (int(rng.uniform(0, w)), int(rng.uniform(0, h))), int(rng.integers(0, 3)), 255, -1, cv2.LINE_AA)
        sp = (sp & ~cv2.dilate(gt, np.ones((3, 3), np.uint8))).astype(np.float32) / 255 * rng.uniform(0.3, 0.8)
        img = img * (1 - sp[..., None]) + (base * 0.35) * sp[..., None]
        distract = np.maximum(distract, sp)
    if rng.random() < 0.7:                                                  # uneven light, a soft shadow
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        th = rng.uniform(0, 2 * math.pi)
        light = 1.0 + rng.uniform(0.0, 0.2) * ((xx / w - 0.5) * math.cos(th) + (yy / h - 0.5) * math.sin(th))
        if rng.random() < 0.3:
            light *= 1 - rng.uniform(0.1, 0.35) * (1 / (1 + np.exp(-((xx - rng.uniform(0, w)) * math.cos(th) + (yy - rng.uniform(0, h)) * math.sin(th)) / rng.uniform(3, 40))))
        img *= light[..., None]
    if group == "mixed" and rng.random() < 0.7:                             # the desk around the sheet
        desk = _wood(h, w, rng)
        quad = np.zeros((h, w), np.uint8)
        m = rng.uniform(0.0, 0.18, 8)
        cv2.fillPoly(quad, [np.array([[m[0] * w, m[1] * h], [(1 - m[2]) * w, m[3] * h], [(1 - m[4]) * w, (1 - m[5]) * h],
                                      [m[6] * w, (1 - m[7]) * h]], np.int32)], 255)
        k = cv2.GaussianBlur(quad.astype(np.float32) / 255, (0, 0), 1.0)[..., None]
        img = img * k + desk * (1 - k)
        gt = gt & quad
        distract = np.maximum(distract, (cv2.morphologyEx(quad, cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8)) > 0).astype(np.float32))

    # ---- the camera
    img = np.clip(img + rng.normal(0, rng.uniform(1, 5), img.shape), 0, 255).astype(np.uint8)
    if group == "blurry":
        k = rng.uniform(0.35, 0.65)
        small = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        if rng.random() < 0.5:
            small = cv2.GaussianBlur(small, (0, 0), rng.uniform(0.4, 1.1))
        if rng.random() < 0.3:                                              # motion blur
            n = int(rng.integers(3, 6))
            ker = np.zeros((n, n), np.float32)
            ker[n // 2, :] = 1.0 / n
            ker = cv2.warpAffine(ker, cv2.getRotationMatrix2D((n / 2 - 0.5, n / 2 - 0.5), rng.uniform(0, 180), 1.0), (n, n))
            small = cv2.filter2D(small, -1, ker / max(ker.sum(), 1e-6))
        small = _jpeg(small, rng.integers(25, 66))
        img = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    else:
        if rng.random() < 0.5:
            img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.3, 1.0))
        img = _jpeg(img, rng.integers(50, 96))

    # ---- weights
    wmap = np.ones((h, w), np.float32)
    r = max(1, int(round(min(3.0, pen * 0.6))))
    closed = cv2.morphologyEx(gt, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    wmap[(closed > 0) & (gt == 0)] += 4.0                                    # narrow gaps between two strokes
    n, lab, stats, _ = cv2.connectedComponentsWithStats(gt, connectivity=8)
    small_ids = np.nonzero((np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) <= 6.0 * pen + 4))[0]
    small_ids = small_ids[small_ids > 0]
    if len(small_ids):
        sm = np.isin(lab, small_ids).astype(np.uint8)
        wmap[cv2.dilate(sm, np.ones((3, 3), np.uint8)) > 0] += 3.0           # accents and dots
    wmap[(distract > 0.25) & (gt == 0)] += 2.0                               # ruling, ridges, print, specks
    return img, gt, np.clip(wmap, 0, 255).astype(np.uint8)


def tiles(seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    g = seed % len(GROUPS)
    img, gt, wmap = page(seed, GROUPS[g])
    rng = np.random.default_rng(seed + 7)
    h, w = gt.shape
    if h < TILE or w < TILE:
        ph, pw = max(0, TILE - h), max(0, TILE - w)
        img = cv2.copyMakeBorder(img, 0, ph, 0, pw, cv2.BORDER_REFLECT)
        gt = cv2.copyMakeBorder(gt, 0, ph, 0, pw, cv2.BORDER_CONSTANT, value=0)
        wmap = cv2.copyMakeBorder(wmap, 0, ph, 0, pw, cv2.BORDER_CONSTANT, value=1)
        h, w = gt.shape
    ys, xs = np.nonzero(gt)
    A, B, C = [], [], []
    for i in range(TILES_PER_PAGE):
        if len(xs) and i < TILES_PER_PAGE - 1:                               # most tiles hold writing, one is anywhere
            j = int(rng.integers(len(xs)))
            x = int(np.clip(xs[j] - rng.integers(0, TILE), 0, w - TILE))
            y = int(np.clip(ys[j] - rng.integers(0, TILE), 0, h - TILE))
        else:
            x, y = int(rng.integers(0, w - TILE + 1)), int(rng.integers(0, h - TILE + 1))
        A.append(img[y:y + TILE, x:x + TILE]), B.append(gt[y:y + TILE, x:x + TILE]), C.append(wmap[y:y + TILE, x:x + TILE])
    return np.stack(A), np.stack(B), np.stack(C), g


def main() -> None:
    out, n = Path(sys.argv[1]), int(sys.argv[2])
    seed0 = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
    out.mkdir(parents=True, exist_ok=True)
    with Pool(max(1, (os.cpu_count() or 4) - 2)) as pool:
        res = pool.map(tiles, range(seed0, seed0 + n), chunksize=4)
    np.savez_compressed(out / f"tiles_{seed0}.npz", img=np.concatenate([r[0] for r in res]), gt=np.concatenate([r[1] for r in res]),
                        w=np.concatenate([r[2] for r in res]), group=np.repeat([r[3] for r in res], TILES_PER_PAGE))
    print("tiles", n * TILES_PER_PAGE, "in", out)


if __name__ == "__main__":
    main()
