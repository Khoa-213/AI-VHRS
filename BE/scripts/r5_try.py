"""OT-1 R5 (trial): run the exported ink network with OpenCV and compare it with the rule pipeline (engine v2).

    .venv/bin/python scripts/r5_try.py MODEL.onnx bench            # F1 on the stroke bench, strokes on its real photos
    .venv/bin/python scripts/r5_try.py MODEL.onnx photo FILE [UP]  # photo | rules | network, written beside the bench output

Trial wiring only: the network reads the whole photo (no warp), its mask goes straight to `skeleton_trace.trace`,
and only the strokes on the sheet the rule pipeline found are kept. It answers one question: is the network's ink mask better than the rules' on real photos.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

BE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BE))
sys.path.insert(0, str(BE / "scripts"))
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://x:x@127.0.0.1:1/x")
os.environ.setdefault("JWT_SECRET", "x" * 40)

from app.services.stroke_ai import recovery_v2, skeleton_trace  # noqa: E402

TILE, OVERLAP = 512, 64


def ink_probability(net, bgr: np.ndarray) -> np.ndarray:
    """Tiles of TILE px overlapping by OVERLAP, at the photo's own resolution; the overlaps are averaged with a ramp."""
    h, w = bgr.shape[:2]
    ph, pw = max(TILE, h), max(TILE, w)
    img = cv2.copyMakeBorder(bgr, 0, ph - h, 0, pw - w, cv2.BORDER_REFLECT)
    step = TILE - OVERLAP
    ys = sorted({min(y, ph - TILE) for y in range(0, ph - OVERLAP, step)})
    xs = sorted({min(x, pw - TILE) for x in range(0, pw - OVERLAP, step)})
    ramp = np.minimum(np.arange(1, TILE + 1), np.arange(TILE, 0, -1)).astype(np.float32)
    win = np.minimum(np.minimum.outer(ramp, ramp), OVERLAP / 2)
    acc, wsum = np.zeros((ph, pw), np.float32), np.zeros((ph, pw), np.float32)
    for y in ys:
        for x in xs:
            net.setInput(cv2.dnn.blobFromImage(img[y:y + TILE, x:x + TILE], 1 / 255.0))
            acc[y:y + TILE, x:x + TILE] += net.forward()[0, 0] * win
            wsum[y:y + TILE, x:x + TILE] += win
    return (acc / wsum)[:h, :w]


def strokes_r5(net, bgr: np.ndarray, up: float = 1.0) -> tuple[list[np.ndarray], float, np.ndarray]:
    src = cv2.resize(bgr, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC) if up != 1.0 else bgr
    t = time.time()
    prob = ink_probability(net, src)
    secs = time.time() - t
    mask = (prob > 0.5).astype(np.uint8) * 255
    paths, _, _ = skeleton_trace.trace(mask)
    return [np.asarray(p, float) / up for p in paths], secs, mask


def strokes_rules(data: bytes, paper: str) -> tuple[list[np.ndarray], np.ndarray]:
    """The rule pipeline's strokes, and the sheet it found (a quad in photo pixels)."""
    page, _, geo = recovery_v2.recover_page(data, paper_size=paper)
    w, h = geo["size"]
    corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], float) * geo["mm_per_px"] + geo["offset_mm"]
    return [recovery_v2.to_photo_px(np.asarray(s.points, float), geo) for s in page.strokes], recovery_v2.to_photo_px(corners, geo)


def on_sheet(strokes: list[np.ndarray], quad: np.ndarray, inset: float = 6.0) -> list[np.ndarray]:
    """Strokes whose middle lies on the sheet: what the network would be given once it sits after the sheet finding."""
    q = quad.astype(np.float32).reshape(-1, 1, 2)
    return [p for p in strokes if cv2.pointPolygonTest(q, tuple(float(v) for v in p.mean(axis=0)), True) >= inset]


def draw(shape, strokes, thick: int = 2) -> np.ndarray:
    out = np.full((*shape[:2], 3), 255, np.uint8)
    for p in strokes:
        cv2.polylines(out, [np.round(p * 4).astype(np.int32).reshape(-1, 1, 2)], False, (120, 60, 30), thick, cv2.LINE_AA, shift=2)
    return out


def main() -> None:
    net = cv2.dnn.readNetFromONNX(sys.argv[1])
    if sys.argv[2] == "bench":
        import bench_ot1_strokes as B
        rows = {}
        for f in sorted(B.SYN.glob("*.jpg")) + sorted(B.REAL.glob("*.png")) + sorted(B.REAL.glob("*.jpg")):
            data = f.read_bytes()
            photo = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            rules, quad = strokes_rules(data, "A6" if f.stem.startswith("syn") else "A5")
            r5, secs, _ = strokes_r5(net, photo, float(os.environ.get("R5_UP", "1")))
            r5 = on_sheet(r5, quad)
            row = {"rules_n": len(rules), "r5_n": len(r5), "r5_s": round(secs, 2), "px": f"{photo.shape[1]}x{photo.shape[0]}"}
            gt_file = f.with_suffix(".json")
            if gt_file.exists():
                gt = json.loads(gt_file.read_text())
                g = [np.asarray(p, float) for p in gt["strokes"]]
                row["rules_F1"] = B.measure(rules, g, gt["pen_px"], photo.shape[:2])["F1"]
                row["r5_F1"] = B.measure(r5, g, gt["pen_px"], photo.shape[:2])["F1"]
            rows[f.stem] = row
            print(f.stem, row, flush=True)
            cv2.imwrite(str(B.OUT / f"r5_{f.stem}.jpg"), np.hstack([photo, draw(photo.shape, rules), draw(photo.shape, r5)]),
                        [cv2.IMWRITE_JPEG_QUALITY, 85])
        return
    f = Path(sys.argv[3])
    up = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0
    data = f.read_bytes()
    photo = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    rules, quad = strokes_rules(data, "A5")
    r5, secs, mask = strokes_r5(net, photo, up)
    r5 = on_sheet(r5, quad)
    print(f.stem, "rules", len(rules), "strokes | r5", len(r5), "strokes,", round(secs, 2), "s for the network,",
          f"{photo.shape[1]}x{photo.shape[0]} x{up}")
    out = BE / "benchmarks" / "data" / "ot1_strokes" / "out"
    thick = max(2, round(max(photo.shape[:2]) / 700))
    cv2.imwrite(str(out / f"r5_{f.stem}.jpg"), np.hstack([photo, draw(photo.shape, rules, thick), draw(photo.shape, r5, thick)]),
                [cv2.IMWRITE_JPEG_QUALITY, 88])
    cv2.imwrite(str(out / f"r5_{f.stem}_mask.png"), mask)


if __name__ == "__main__":
    main()
