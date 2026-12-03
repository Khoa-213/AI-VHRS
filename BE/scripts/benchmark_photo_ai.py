"""Measure the AI check of customer photos (owner 2026-12-03, `services/photo_ai.py`) on real photos, before the Admin turns
`photo_ai_check_enabled` on. NOT RUN YET: it needs a provider key (GEMINI_* / ANTHROPIC_* in BE/.env), and it sends every
photo below to that provider (Gemini may keep them), so use photos you may send out, never customers' photos.

For each photo: the photo as it is and smoothly enlarged 3 times (GOOD: must not be refused), and five damaged copies
(Gauss blur 11 px, dark x0.25, over-exposed, faded, blank sheet) that are BAD. Each copy gets the system's check
(`analyze_image.issues`) and the AI's (`photo_check.CUSTOMER_PROMPT`), and the refusal rule in force (`photo_gate.agreed`:
both find the same one of the five criteria). Reported: refusals of good copies, catches of bad ones per damage, what each
side alone would have done, answers the AI did not give in the asked form, tokens. Nothing is written to any database.

    .venv/bin/python scripts/benchmark_photo_ai.py --photos "../Ảnh chữ viết tay" [--limit 10] [--out result.json]
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import photo_gate  # noqa: E402
from app.services.ai import htr, photo_check  # noqa: E402
from app.services.handwriting_image import analyze_image  # noqa: E402

# what each damaged copy should be refused for (the system's code of the five criteria)
EXPECTED = {"blur11": "BLURRY", "dark": "TOO_DARK", "bright": "TOO_BRIGHT", "faded": "LOW_CONTRAST", "blank": "NO_WRITING"}


def variants(img: np.ndarray) -> dict[str, np.ndarray]:
    f = img.astype(np.float32)
    paper = float(np.median(f))
    return {
        "original": img,
        "enlarged3": cv2.resize(img, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC),
        "blur11": cv2.GaussianBlur(img, (11, 11), 0),
        "dark": np.clip(f * 0.25, 0, 255).astype(np.uint8),
        "bright": np.clip(f * 1.8 + 60, 0, 255).astype(np.uint8),
        "faded": np.clip(paper + (f - paper) * 0.2, 0, 255).astype(np.uint8),
        "blank": np.full_like(img, int(paper)),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--photos", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out")
    args = ap.parse_args()
    readers = htr.configured_readers()
    if not readers:
        print("No AI provider configured (GEMINI_API_KEY / GEMINI_MODEL or ANTHROPIC_* in BE/.env): nothing measured.")
        return 1
    files = sorted(p for p in Path(args.photos).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if args.limit:
        files = files[:args.limit]
    rows = []
    for path in files:
        img = cv2.imread(str(path))
        if img is None:
            continue
        for name, v in variants(img).items():
            data = cv2.imencode(".jpg", v, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()
            sys_issues = list(analyze_image(data).issues)
            res = photo_check.check(htr.page_jpeg(data), readers, photo_check.CUSTOMER_PROMPT)
            agreed = photo_gate.agreed(sys_issues, res.issues) if res.status == "CHECKED" else []
            rows.append({"photo": path.name, "variant": name, "system": sys_issues, "ai_status": res.status,
                         "ai": res.issues, "refused": agreed, "provider": res.provider,
                         "tokens": (res.input_tokens or 0) + (res.output_tokens or 0)})
            print(f"{path.name[:24]:24s} {name:10s} system={sys_issues} ai={res.status}:{res.issues} refused={agreed}")
    good = [r for r in rows if r["variant"] in ("original", "enlarged3")]
    print("\n== Good copies (must not be refused)")
    for name in ("original", "enlarged3"):
        part = [r for r in good if r["variant"] == name]
        print(f"{name:10s} refused {sum(1 for r in part if r['refused'])}/{len(part)}; system alone would "
              f"{sum(1 for r in part if r['system'])}; AI alone would {sum(1 for r in part if r['ai'])}")
    print("== Damaged copies (should be refused for the named criterion)")
    for name, code in EXPECTED.items():
        part = [r for r in rows if r["variant"] == name]
        print(f"{name:10s} refused for {code}: {sum(1 for r in part if code in r['refused'])}/{len(part)}; "
              f"refused at all {sum(1 for r in part if r['refused'])}; system found {code} "
              f"{sum(1 for r in part if code in r['system'])}; AI found {photo_gate.AGREE[code]} "
              f"{sum(1 for r in part if photo_gate.AGREE[code] in r['ai'])}")
    statuses = collections.Counter(r["ai_status"] for r in rows)
    print("== AI answers", dict(statuses), "tokens", sum(r["tokens"] for r in rows))
    if args.out:
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
