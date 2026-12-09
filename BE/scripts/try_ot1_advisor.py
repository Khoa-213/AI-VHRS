"""Try the OT-1 advisor (stroke_ai/vlm_advisor.py) on one photo, without the database or the API.

    python scripts/try_ot1_advisor.py PHOTO --url http://192.168.1.50:11434/api/chat [--model qwen2.5vl:3b]
                                            [--paper A5] [--out DIR] [--timeout 120]

1. asks the model about the photo and prints its answer (and how long it took);
2. recovers the photo without advice and with it, prints strokes and branches of both;
3. saves `<photo>_advisor.jpg` (photo | without advice | with advice) in --out (default: beside the photo).

Without --url only step 2 "without advice" runs. The photo is sent to --url and nowhere else.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://x:x@127.0.0.1:1/x")     # settings need one; nothing connects
os.environ.setdefault("JWT_SECRET", "try-ot1-advisor-not-a-secret-000000000000")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.services.stroke_ai import recovery_v2, trajectory, vlm_advisor  # noqa: E402


def _picture(page) -> np.ndarray:
    png = trajectory.render_preview(page, px_per_mm=6.0, starts=False)
    return cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photo", type=Path)
    ap.add_argument("--url", help="Ollama chat address of the machine that runs the model, e.g. http://192.168.1.50:11434/api/chat")
    ap.add_argument("--model")
    ap.add_argument("--paper", default="A5")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for the model (the first call loads it)")
    a = ap.parse_args()

    data = a.photo.read_bytes()
    photo = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if photo is None:
        print("cannot read the photo")
        return 2

    advice = None
    if a.url:
        settings = get_settings()
        settings.ot1_advisor_url = a.url
        settings.ot1_advisor_timeout_seconds = a.timeout
        if a.model:
            settings.ot1_advisor_model = a.model
        print(f"asking {settings.ot1_advisor_model} at {a.url} ...", flush=True)
        t = time.perf_counter()
        advice = vlm_advisor.advise(photo)
        took = time.perf_counter() - t
        if advice is None:
            print(f"NO ADVICE after {took:.1f} s: the model did not answer with the JSON asked for "
                  "(not reachable, timeout, wrong model name?). Recovery goes on without it.")
        else:
            print(f"answer in {took:.1f} s:")
            print(f"  paper_style     = {advice.paper_style}")
            print(f"  blur_level      = {advice.blur_level}")
            print(f"  has_ruled_lines = {advice.has_ruled_lines}")
            print(f"  is_readable     = {advice.readable}")
            print(f"  transcript      = {advice.transcript!r}")
            print(f"  accents the transcript needs = {vlm_advisor.expected_marks(advice.transcript)}")

    panels, labels = [], []
    for name, adv in (("without advice", None), ("with advice", advice)):
        if name == "with advice" and adv is None:
            continue
        t = time.perf_counter()
        page, stats, geo = recovery_v2.recover_page(data, paper_size=a.paper, advice=adv)
        print(f"{name}: {stats.n_strokes} strokes, similarity {stats.similarity}, marks {geo['marks']}, "
              f"branches {geo['branches']}, warnings {stats.warnings}, {time.perf_counter() - t:.1f} s")
        panels.append(_picture(page))
        labels.append(f"{name}: {stats.n_strokes} strokes")

    h = panels[0].shape[0]
    left = cv2.resize(photo, (int(photo.shape[1] * h / photo.shape[0]), h))
    sep = np.full((h, 10, 3), 120, np.uint8)
    row, x = [left], [10]
    for p in panels:
        x.append(sum(r.shape[1] for r in row) + 20)
        row += [sep, p]
    grid = np.hstack(row)
    for xx, label in zip(x, ["photo"] + labels):
        cv2.putText(grid, label, (xx, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 200), 3, cv2.LINE_AA)
    out = (a.out or a.photo.parent) / f"{a.photo.stem}_advisor.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), grid, [cv2.IMWRITE_JPEG_QUALITY, 88])
    print("saved", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
