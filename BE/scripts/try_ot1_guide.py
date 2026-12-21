"""Try the AI-steered OT-1 recovery (`app/services/stroke_ai/ai_guide.py`) on photos, with the real AI provider.

    python scripts/try_ot1_guide.py photo1.jpg photo2.png ...        (from BE/, GEMINI_API_KEY in .env)
    python scripts/try_ot1_guide.py --out out/ photo.jpg             (also writes the two results as PNG)

Each photo is SENT TO THE AI PROVIDER (Gemini): use the team's own sample photos, never a customer's photo without the
consent the product asks for. One call per photo, the same instruction as the product (`photo_check.OT1_PROMPT`).
Prints what the AI said, the score of every setting tried, the one kept, and the strokes without / with the guide.
Nothing is written to the database.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.services.ai import htr, photo_check  # noqa: E402
from app.services.stroke_ai import ai_guide, engine  # noqa: E402


def _png(gen: engine.Generated, path: pathlib.Path) -> None:
    import cv2
    import numpy as np
    from app.services.stroke_ai.trajectory import sheet_mm
    page = gen.pages[0]
    w, h = sheet_mm(page.paper_size)
    k = 8                                                   # pixels per mm
    img = np.full((int(h * k), int(w * k), 3), 255, np.uint8)
    for s in page.strokes:
        pts = np.round(np.asarray(s.points) * k).astype(np.int32)
        cv2.polylines(img, [pts], False, (40, 30, 20), 2, cv2.LINE_AA)
    cv2.imwrite(str(path), img)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("photos", nargs="+")
    ap.add_argument("--paper", default="A5")
    ap.add_argument("--out")
    args = ap.parse_args()
    readers = htr.configured_readers()
    if not readers:
        print("No AI provider configured (GEMINI_API_KEY / HTR_PROVIDER_ORDER in .env).")
        return 2
    out = pathlib.Path(args.out) if args.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    for name in args.photos:
        data = pathlib.Path(name).read_bytes()
        t0 = time.monotonic()
        res = photo_check.check(htr.page_jpeg(data), readers, photo_check.OT1_PROMPT)
        print(f"\n== {name}\nAI: {res.status} in {time.monotonic() - t0:.1f}s, issues {res.issues}, analysis {res.analysis}, "
              f"tokens {res.input_tokens}/{res.output_tokens}")
        if res.status != "CHECKED":
            print("   attempts:", json.dumps(res.attempts, ensure_ascii=False))
            continue
        print("   read:", " / ".join((res.transcript or "").splitlines())[:300])
        guide = ai_guide.Guide(res.transcript or "", res.analysis or {})
        for label, g in (("plain", None), ("guided", guide)):
            t0 = time.monotonic()
            gen = engine.generate_ot1([engine.ImageSource(data, guide=g)], paper_size=args.paper, v_max_mm_s=40.0,
                                      pen_category=None, chars=0, recovery_engine="v2")
            page = gen.engine["pages"][0]
            print(f"{label:7s} {len(gen.pages[0].strokes):5d} strokes, {len(gen.regions):4d} regions, "
                  f"{time.monotonic() - t0:.1f}s, paper {page['paper']}, warnings {gen.warnings}")
            if g is not None:
                ai = page["ai"]
                for n, t in enumerate(ai["tried"]):
                    print(f"   {'*' if n == ai['chosen'] else ' '} {t['options']} coverage {t['coverage']} misfit {t['misfit']} "
                          f"stray {t['stray']}")
                print(f"   words read {ai['words_expected']}, missing {ai['words_missing']}: {' '.join(ai['missing'])}")
            if out:
                _png(gen, out / f"{pathlib.Path(name).stem}.{label}.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
