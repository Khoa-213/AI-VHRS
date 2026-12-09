"""OT-1 stroke tracing bench (2026-12-09): how the restoration splits and thins handwriting into pen strokes.

The F1 benchmark (`benchmark_ot1v2.py`) measures ink coverage only: a letter cut into ten pieces scores as well as one
traced in one stroke. This bench looks at the strokes themselves.

Inputs (benchmarks/data/ot1_strokes/, never committed):
  synthetic/  Vietnamese words in Hershey cursive (`compose_text`) drawn with a round pen of known width on paper-like
              ground, blurred, noised and saved as JPEG; the pen paths are the ground truth (`<id>.json`)
  real/       photos without ground truth (images only)

Measures (synthetic, in pixels of the image):
  n          strokes found / strokes written
  false_ends stroke ends of the result that are farther than 1.5 pen widths from any end of a written stroke
             (a stroke broken in the middle, a spur, a loop cut open)
  short      strokes shorter than 2 pen widths that are not near a written dot / tone mark
  len_ratio  length of the result / length written (> 1: doubled strokes or spurs, < 1: missing pieces)
  turn       absolute turning per 100 px, resampled every pen width (jagged lines turn more than the written path)
  F1         centre lines within max(1.5, pen / 2) px of the written paths, both ways

    python scripts/bench_ot1_strokes.py build
    python scripts/bench_ot1_strokes.py run --tag before
    python scripts/bench_ot1_strokes.py compare before after
"""
from __future__ import annotations

import argparse
import colorsys
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

BE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BE))

from app.services.stroke_ai import recovery as v1  # noqa: E402
from app.services.stroke_ai import recovery_v2  # noqa: E402
from app.services.stroke_ai.text_to_stroke import compose_text  # noqa: E402

DATA = BE / "benchmarks" / "data" / "ot1_strokes"
SYN = DATA / "synthetic"
REAL = DATA / "real"
OUT = DATA / "out"

TEXTS = [
    "Mẹ gửi cho con tám trăm ngàn",
    "Hà Nội mùa thu lá vàng rơi",
    "Chúc mừng sinh nhật bà ngoại",
    "Thương nhớ quê nhà, học tốt nhé",
    "Những ngày đẹp trời ở Đà Lạt",
    "Ông bà ơi, cháu yêu ông bà nhiều",
]
# (font, letter height mm, pen width mm, pixels per mm)
STYLES = [("cursive", 9.0, 0.5, 10.0), ("scripts", 8.0, 0.6, 10.0), ("cursive", 7.0, 0.3, 9.0),
          ("cursive", 10.0, 1.0, 10.0), ("scripts", 9.0, 0.8, 8.0), ("cursive", 6.0, 0.4, 12.0)]


# ------------------------------------------------------------------------------------------------- build
def _render(text: str, font: str, size_mm: float, pen_mm: float, ppm: float, seed: int) -> tuple[np.ndarray, list]:
    page = compose_text(text, font_name=font, paper_size="A6", font_size_mm=size_mm, seed=seed, margin_mm=8)[0]
    w, h = int(round(105 * ppm)), int(round(148 * ppm))
    pen = max(1, int(round(pen_mm * ppm)))
    strokes = [np.asarray(s.points, float) * ppm for s in page.strokes if len(s.points) >= 2]
    ys = np.concatenate([s[:, 1] for s in strokes])
    crop_h = int(min(h, ys.max() + 15 * ppm))
    mask = np.zeros((crop_h, w), np.uint8)
    for s in strokes:
        pts = np.round(s * 4).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(mask, [pts], False, 255, pen, cv2.LINE_AA, shift=2)
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:crop_h, 0:w].astype(np.float32)
    light = 1.0 - 0.10 * (xx / w) - 0.06 * (yy / crop_h)                  # uneven light
    paper = np.stack([228 * light, 236 * light, 242 * light], axis=-1)  # BGR, warm paper
    paper += rng.normal(0, 4, paper.shape)
    ink = np.array([90, 45, 30], np.float32)                            # blue-black ballpoint
    a = cv2.GaussianBlur(mask.astype(np.float32) / 255, (0, 0), 0.7)[..., None] * rng.uniform(0.85, 1.0)
    img = paper * (1 - a) + ink * a
    img = np.clip(img + rng.normal(0, 5, img.shape), 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return buf, [s.tolist() for s in strokes]


def build() -> None:
    SYN.mkdir(parents=True, exist_ok=True)
    for i, (text, (font, size, pen, ppm)) in enumerate(zip(TEXTS, STYLES)):
        buf, strokes = _render(text, font, size, pen, ppm, 2026 + i)
        sid = f"syn{i + 1}_{font}_{pen:.1f}mm"
        (SYN / f"{sid}.jpg").write_bytes(buf.tobytes())
        (SYN / f"{sid}.json").write_text(json.dumps({"text": text, "pen_px": pen * ppm, "strokes": strokes}))
        print("built", sid)


# ------------------------------------------------------------------------------------------------- run
class _Capture:
    """Wraps `recovery_v2._trace` to keep what the tracer saw and returned (pixels of the tracer's image)."""

    def __init__(self) -> None:
        self.orig = recovery_v2._trace
        self.last: dict = {}

    def __call__(self, ink):
        debug: dict = {}
        try:
            out = self.orig(ink, debug=debug)
        except TypeError:
            out = self.orig(ink)
        if "skeleton" not in debug:
            debug["skeleton"] = v1._drop_corner_pixels(v1.zhang_suen(ink))
        self.last = {"ink": ink.copy(), "strokes": [np.asarray(p, float) for p in out[0]], "width": out[2], **debug}
        return out


def _colour(i: int) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb((i * 0.618034) % 1.0, 0.85, 0.80)
    return int(b * 255), int(g * 255), int(r * 255)


def _draw_strokes(shape, strokes, scale: float, numbers: bool) -> np.ndarray:
    h, w = int(shape[0] * scale), int(shape[1] * scale)
    out = np.full((h, w, 3), 255, np.uint8)
    for i, p in enumerate(strokes):
        q = np.round(np.asarray(p) * scale * 4).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(out, [q], False, _colour(i), 2, cv2.LINE_AA, shift=2)
    for i, p in enumerate(strokes):
        x, y = (np.asarray(p[0]) * scale).astype(int)
        cv2.circle(out, (int(x), int(y)), 4, _colour(i), -1, cv2.LINE_AA)
        cv2.circle(out, (int(x), int(y)), 4, (0, 0, 0), 1, cv2.LINE_AA)
        if numbers:
            cv2.putText(out, str(i + 1), (int(x) + 4, int(y) - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.33, (0, 0, 0), 1,
                        cv2.LINE_AA)
    return out


def _skeleton_panel(cap: dict, scale: float) -> np.ndarray:
    ink = cap["ink"] > 0
    sk = cap["skeleton"]
    base = np.where(ink, 200, 255).astype(np.uint8)
    img = cv2.cvtColor(base, cv2.COLOR_GRAY2BGR)
    img[sk > 0] = (0, 0, 220)
    for key, col in (("junctions", (220, 120, 0)), ("ends", (0, 160, 0))):
        for x, y in cap.get(key, []):
            cv2.circle(img, (int(x), int(y)), 2, col, -1)
    return cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_NEAREST)


def _resample(p: np.ndarray, step: float) -> np.ndarray:
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    if d[-1] < step:
        return p[[0, -1]] if len(p) > 1 else p
    t = np.arange(0, d[-1], step)
    return np.stack([np.interp(t, d, p[:, 0]), np.interp(t, d, p[:, 1])], 1)


def _length(p: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0


def _turn(strokes: list[np.ndarray], step: float) -> float:
    total, length = 0.0, 0.0
    for p in strokes:
        q = _resample(p, step)
        if len(q) < 3:
            continue
        v = np.diff(q, axis=0)
        a = np.arctan2(v[:, 1], v[:, 0])
        da = np.abs((np.diff(a) + np.pi) % (2 * np.pi) - np.pi)
        total += float(da.sum())
        length += _length(q)
    return 100 * total / max(length, 1e-9)


def _line_mask(strokes, shape) -> np.ndarray:
    m = np.zeros(shape, np.uint8)
    for p in strokes:
        cv2.polylines(m, [np.round(np.asarray(p) * 4).astype(np.int32).reshape(-1, 1, 2)], False, 255, 1, cv2.LINE_8, 2)
    return m


def measure(pred: list[np.ndarray], gt: list[np.ndarray], pen: float, shape) -> dict:
    tau = max(1.5, pen / 2)
    gm, pm = _line_mask(gt, shape), _line_mask(pred, shape)
    gd = cv2.distanceTransform((gm == 0).astype(np.uint8), cv2.DIST_L2, 5)
    pd = cv2.distanceTransform((pm == 0).astype(np.uint8), cv2.DIST_L2, 5)
    prec = float((gd[pm > 0] <= tau).mean()) if pm.any() else 0.0
    rec = float((pd[gm > 0] <= tau).mean()) if gm.any() else 0.0
    f1 = 2 * prec * rec / max(prec + rec, 1e-9)
    gt_ends = np.array([p[0] for p in gt] + [p[-1] for p in gt])
    gt_short = [p for p in gt if _length(p) < 2 * pen]
    r = 1.5 * pen + 2
    false_ends = 0
    for p in pred:
        if _length(p) < 1e-6:
            continue
        for e in (p[0], p[-1]):
            if np.min(np.linalg.norm(gt_ends - e, axis=1)) > r:
                false_ends += 1
    short = 0
    for p in pred:
        if _length(p) < 2 * pen:
            c = p.mean(axis=0)
            if not gt_short or min(np.linalg.norm(g.mean(axis=0) - c) for g in gt_short) > r:
                short += 1
    return {"n": len(pred), "n_gt": len(gt), "false_ends": false_ends, "short": short,
            "len_ratio": round(sum(map(_length, pred)) / max(sum(map(_length, gt)), 1e-9), 3),
            "turn": round(_turn(pred, max(pen, 2.0)), 2), "turn_gt": round(_turn(gt, max(pen, 2.0)), 2),
            "P": round(100 * prec, 2), "R": round(100 * rec, 2), "F1": round(100 * f1, 2)}


def run(tag: str, tracer: str = "v2") -> None:
    recovery_v2.TRACER = tracer
    out = OUT / tag
    out.mkdir(parents=True, exist_ok=True)
    cap = _Capture()
    recovery_v2._trace = cap
    rows = {}
    files = sorted(SYN.glob("*.jpg")) + sorted(REAL.glob("*.png")) + sorted(REAL.glob("*.jpg"))
    for f in files:
        sid = f.stem
        data = f.read_bytes()
        photo = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        page, stats, geo = recovery_v2.recover_page(data, paper_size="A6" if sid.startswith("syn") else "A5")
        strokes = [recovery_v2.to_photo_px(np.asarray(s.points, float), geo) for s in page.strokes]
        row = {"strokes": len(strokes), "width_px": round(cap.last["width"], 2),
               "short_lt_2pen": sum(_length(p) < 2 * stats.stroke_width_mm / geo["mm_per_px"] / geo["scale"]
                                    for p in strokes),
               "mean_len_px": round(float(np.mean([_length(p) for p in strokes])), 1)}
        gt_file = f.with_suffix(".json")
        if gt_file.exists():
            gt = json.loads(gt_file.read_text())
            row.update(measure(strokes, [np.asarray(p, float) for p in gt["strokes"]], gt["pen_px"], photo.shape[:2]))
        rows[sid] = row
        sc = min(1.0, 1600 / max(photo.shape[:2]))
        cv2.imwrite(str(out / f"{sid}_strokes.png"), _draw_strokes(photo.shape[:2], strokes, sc * 1.0, True))
        ink_sc = min(1.0, 1600 / max(cap.last["ink"].shape))
        cv2.imwrite(str(out / f"{sid}_skeleton.png"), _skeleton_panel(cap.last, ink_sc))
        print(sid, row, flush=True)
    (out / "metrics.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))


# ------------------------------------------------------------------------------------------------- compare
def compare(a: str, b: str) -> None:
    ra = json.loads((OUT / a / "metrics.json").read_text())
    rb = json.loads((OUT / b / "metrics.json").read_text())
    keys = ["strokes", "false_ends", "short", "len_ratio", "turn", "F1"]
    print(f"{'image':28}" + "".join(f"{k:>22}" for k in keys))
    for sid in ra:
        line = f"{sid:28}"
        for k in keys:
            va, vb = ra[sid].get(k, "-"), rb.get(sid, {}).get(k, "-")
            line += f"{str(va) + ' -> ' + str(vb):>22}"
        print(line)
    cmp = OUT / f"compare_{a}_{b}"
    cmp.mkdir(exist_ok=True)
    for sid in ra:
        files = list(SYN.glob(sid + ".jpg")) + list(REAL.glob(sid + ".*"))
        photo = cv2.imread(str(files[0]))
        pa = cv2.imread(str(OUT / a / f"{sid}_strokes.png"))
        pb = cv2.imread(str(OUT / b / f"{sid}_strokes.png"))
        hh = pa.shape[0]
        photo = cv2.resize(photo, (pa.shape[1], hh))
        sep = np.full((hh, 6, 3), 120, np.uint8)
        grid = np.hstack([photo, sep, pa, sep, pb])
        for x, label in ((10, "photo"), (pa.shape[1] + 16, a), (2 * pa.shape[1] + 22, b)):
            cv2.putText(grid, label, (x, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 200), 2, cv2.LINE_AA)
        cv2.imwrite(str(cmp / f"{sid}.jpg"), grid, [cv2.IMWRITE_JPEG_QUALITY, 88])
    print("images in", cmp)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    r = sub.add_parser("run")
    r.add_argument("--tag", required=True)
    r.add_argument("--tracer", choices=("v1", "v2"), default="v2")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    args = ap.parse_args()
    {"build": lambda: build(), "run": lambda: run(args.tag, args.tracer), "compare": lambda: compare(args.a, args.b)}[args.cmd]()
