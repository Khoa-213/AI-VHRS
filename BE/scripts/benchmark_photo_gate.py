"""Photo gate benchmark (docs/benchmarks/OT1_PHOTO_GATE_2026-12-01.md).

Each page of an OT-1 benchmark set (default synthetic_hw: real handwriting with a ground truth, built by
scripts/benchmark_ot1v2.py build-extra) is damaged in 15 ways; every copy is restored by the v2 recovery and scored against
the truth (F1 as benchmark_ot1v2.similarity_v2), and checked by the gate (`handwriting_image.analyze_image().gate_issues`).
Smooth 2x / 3x / 4x enlargements and the folder of the owner's photos (`--photos`, no truth) count as undamaged.

  python scripts/benchmark_photo_gate.py [--set synthetic_hw] [--photos "../Ảnh chữ viết tay"] [--bad-below 80]
No database, no network.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import benchmark_ot1v2 as B  # noqa: E402
from app.services.handwriting_image import analyze_image  # noqa: E402
from app.services.stroke_ai import recovery_v2 as R2  # noqa: E402


def enc(img: np.ndarray, q: int = 92) -> bytes:
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


def damaged(img: np.ndarray):
    h, w = img.shape[:2]
    yield "orig", enc(img)
    for k in (5, 11, 21):
        yield f"blur{k}", enc(cv2.GaussianBlur(img, (k, k), 0))
    shake = np.zeros((15, 15), np.float32)
    shake[7, :] = 1 / 15
    yield "motion15", enc(cv2.filter2D(img, -1, shake))
    for f in (0.35, 0.2, 0.12):
        small = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        yield f"small{f}", enc(small)
        yield f"pix{f}", enc(cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST))
    chat = cv2.resize(img, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    chat = cv2.imdecode(np.frombuffer(enc(chat, 15), np.uint8), cv2.IMREAD_COLOR)
    yield "chat", enc(cv2.resize(chat, (w, h)), 80)
    yield "jpeg3", enc(img, 3)
    yield "dark", enc((img.astype(np.float32) * 0.25).astype(np.uint8))
    yield "faded", enc((img.astype(np.float32) * 0.25 + 190).clip(0, 255).astype(np.uint8))
    noise = np.random.default_rng(0).normal(0, 40, img.shape)
    yield "noise", enc((img.astype(np.float32) + noise).clip(0, 255).astype(np.uint8))


def enlarged(img: np.ndarray):
    for f in (2, 3, 4):
        yield f"big{f}", enc(cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC), 90)


def f1(data: bytes, gt0: np.ndarray) -> float:
    dec = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    gt = gt0 if dec.shape == gt0.shape else \
        (cv2.resize(gt0, (dec.shape[1], dec.shape[0]), interpolation=cv2.INTER_AREA) > 60).astype(np.uint8) * 255
    try:
        page, _, geo = R2.recover_page(data, paper_size="A4")
    except Exception:                                          # a refused photo counts as 0
        return 0.0
    return B.similarity_v2([R2.to_photo_px(np.asarray(s.points, np.float64), geo) for s in page.strokes], gt)["f1"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="synthetic_hw")
    ap.add_argument("--photos", default=None, help="folder of undamaged photos without a truth (the owner's)")
    ap.add_argument("--bad-below", type=float, default=80.0)
    a = ap.parse_args()
    d = B.OUT / a.set
    man = json.loads((d / "manifest.json").read_text())
    per = collections.defaultdict(lambda: [0, 0, 0, 0])        # bad, bad refused, ok, ok refused
    good = collections.Counter()
    for it in man["items"]:
        img = cv2.imread(str(d / f"{it['id']}.jpg"))
        gt = cv2.imread(str(d / f"{it['id']}_gt.png"), cv2.IMREAD_GRAYSCALE)
        for name, data in damaged(img):
            refused = bool(analyze_image(data).gate_issues)
            if name == "orig":
                good["set orig", refused] += 1
                continue
            row = per[name]
            if f1(data, gt) < a.bad_below:
                row[0] += 1
                row[1] += refused
            else:
                row[2] += 1
                row[3] += refused
        for name, data in enlarged(img):
            good[f"set {name}", bool(analyze_image(data).gate_issues)] += 1
        print(".", end="", flush=True)
    if a.photos:
        for p in sorted(Path(a.photos).iterdir()):
            img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            good["photos orig", bool(analyze_image(enc(img)).gate_issues)] += 1
            for name, data in enlarged(img):
                good[f"photos {name}", bool(analyze_image(data).gate_issues)] += 1
    print("\n\nundamaged            refused / n")
    for k in sorted({k for k, _ in good}):
        print(f"{k:20} {good[k, True]:4} / {good[k, True] + good[k, False]}")
    print(f"\ndamaged copies (bad = F1 < {a.bad_below:g})")
    print("copy        bad refused   ok refused")
    tot = [0, 0, 0, 0]
    for name, (nb, rb, no, ro) in per.items():
        print(f"{name:10} {rb:4} / {nb:<4} {ro:4} / {no}")
        tot = [x + y for x, y in zip(tot, (nb, rb, no, ro))]
    print(f"{'ALL':10} {tot[1]:4} / {tot[0]:<4} {tot[3]:4} / {tot[2]}")


if __name__ == "__main__":
    main()
