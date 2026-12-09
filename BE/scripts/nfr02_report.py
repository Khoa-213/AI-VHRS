"""NFR-02 / OBJ-01: stroke-extraction accuracy of the OT-1 pipeline vs the baseline (Zhang-Suen skeleton + polyline = engine v1),
from the result files of scripts/benchmark_ot1v2.py. Light: it only reads JSON.

    cd BE
    # (optional) measure again on the current code; heavy, minutes:
    .venv/Scripts/python scripts/benchmark_ot1v2.py measure --engine v1 --tag NFR02
    .venv/Scripts/python scripts/benchmark_ot1v2.py measure --engine v2 --tag NFR02
    # a held-out set from OTHER writers (folder of clean pages not used while tuning), then measure with --set holdout:
    .venv/Scripts/python scripts/benchmark_ot1v2.py build-extra --src D:/holdout_pages --set holdout
    # the table:
    .venv/Scripts/python scripts/nfr02_report.py --baseline results_v1_R0.json --pipeline results_v2_R5d.json

Two measures are reported:
  * Stroke F1 (centre-line, tolerance w/2): the v2 similarity of the benchmark (precision x coverage of the GT skeleton).
  * Pixel IoU ink / redrawn strokes: the `similarity` the product shows today (what NFR-02's ">= 80 %" was first written on).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics as st
import sys
from pathlib import Path

BE = Path(__file__).resolve().parents[1]
RES = BE / "benchmarks" / "data" / "ot1v2"
OUT = BE / "docs" / "nfr_results"
LIMIT = 80.0


def load(name: str) -> list[dict]:
    p = Path(name) if Path(name).is_absolute() else RES / name
    return json.loads(p.read_text(encoding="utf-8"))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", default="results_v1_R0.json")
    ap.add_argument("--pipeline", default="results_v2_R5d.json")
    ap.add_argument("--set-note", default="synthetic (22 trang chữ viết tay thật x 10 kiểu nhiễu = 220 ảnh)")
    a = ap.parse_args()
    b, p = load(a.baseline), load(a.pipeline)
    fams = sorted({r["family"] for r in p})

    def m(rows: list[dict], k: str, fam: str | None = None) -> float:
        v = [float(r.get(k) or 0) for r in rows if fam is None or r["family"] == fam]
        return st.mean(v) if v else float("nan")
    sources = len({r["source"] for r in p})
    f1b, f1p, ioub, ioup = m(b, "f1"), m(p, "f1"), m(b, "similarity_v1"), m(p, "similarity_v1")
    ok = f1p >= LIMIT and f1p > f1b
    md = [f"# NFR-02 – Độ chính xác tách nét OT-1 ({dt.datetime.now():%Y-%m-%d %H:%M})", "",
          f"- Tập kiểm thử: {a.set_note}; {len(p)} ảnh, {sources} trang nguồn.",
          f"- Baseline: `{a.baseline}` (engine v1 = Zhang–Suen skeleton + polyline). Pipeline: `{a.pipeline}` (engine v2).",
          "- Script: `BE/scripts/benchmark_ot1v2.py` (đo) + `BE/scripts/nfr02_report.py` (bảng này).", "",
          "| Chỉ số (trung bình) | Baseline v1 | Pipeline v2 | Ngưỡng | Kết quả |", "|---|---|---|---|---|",
          f"| Stroke F1 tâm nét (%) | {f1b:.2f} | {f1p:.2f} | ≥ {LIMIT:g} và > baseline | {'ĐẠT' if ok else 'KHÔNG ĐẠT'} |",
          f"| Pixel IoU mực / nét (%) | {ioub:.2f} | {ioup:.2f} | ≥ {LIMIT:g} và > baseline | "
          f"{'ĐẠT' if ioup >= LIMIT and ioup > ioub else 'KHÔNG ĐẠT'} |",
          f"| Precision (%) | {m(b, 'precision'):.2f} | {m(p, 'precision'):.2f} | | |",
          f"| Recall / độ phủ (%) | {m(b, 'recall'):.2f} | {m(p, 'recall'):.2f} | | |", "",
          "| Kiểu nhiễu | n | F1 v1 | F1 v2 | IoU v1 | IoU v2 |", "|---|---|---|---|---|---|",
          *[f"| {f} | {sum(1 for r in p if r['family'] == f)} | {m(b, 'f1', f):.2f} | {m(p, 'f1', f):.2f} | "
            f"{m(b, 'similarity_v1', f):.2f} | {m(p, 'similarity_v1', f):.2f} |" for f in fams]]
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"NFR02_{dt.datetime.now():%Y%m%d_%H%M}.md"
    f.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    print(f"-> {f}")


if __name__ == "__main__":
    main()
