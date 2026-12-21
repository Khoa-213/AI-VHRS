"""NFR-01 (Report 3, §5): run tests/test_nfr01_performance.py N times (default 5) with RUN_PERF=1 and keep the SLOWEST value
of every measurement, as the report asks ("1 người dùng, 5 lần, lấy lần chậm nhất").

Each pytest session already takes the best of 2-3 calls inside one run (so one hiccup does not fail the build); this script
repeats the whole session N times and reports, per measurement, every run's value and the slowest one.

Runs one pytest session at a time (never two at once: each session cleans the other's 'pytest_' rows).

    cd BE
    .venv/Scripts/python scripts/nfr01_run5.py                 # 5 runs, writes docs/nfr_results/NFR01_<date>.md + .json
    .venv/Scripts/python scripts/nfr01_run5.py --runs 5 --where "Laptop Windows -> Supabase Singapore"
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

BE = Path(__file__).resolve().parents[1]
OUT = BE / "docs" / "nfr_results"
LIMITS = {"estimate": 1.0, "sketch_ot3_a4": 5.0, "restore_ot1_a5": 15.0, "package": 10.0}
LABEL = {"estimate": "Ước tính giá (API)", "sketch_ot3_a4": "Sketch OT-3 một trang A4", "restore_ot1_a5": "Phục hồi OT-1 ảnh A5",
         "package": "Gói job (phần tính toán)"}
LINE = re.compile(r"NFR-01 (\w+): ([0-9.]+) s")
TEST_NAME = re.compile(r"tests/test_nfr01_performance\.py::(\w+) (PASSED|FAILED|SKIPPED|ERROR)")


def one_run(i: int) -> dict:
    env = {**os.environ, "RUN_PERF": "1", "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, "-m", "pytest", "tests/test_nfr01_performance.py", "-s", "-v", "-p", "no:cacheprovider"]
    print(f"--- run {i}: {' '.join(cmd)}", flush=True)
    p = subprocess.run(cmd, cwd=BE, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = p.stdout + p.stderr
    # The compute test and the API test print the same name (sketch_ot3_a4, restore_ot1_a5): keep them apart by order.
    vals: dict[str, list[float]] = {}
    for name, sec in LINE.findall(out):
        vals.setdefault(name, []).append(float(sec))
    status = dict((n, s) for n, s in TEST_NAME.findall(out))
    tail = out.strip().splitlines()[-1] if out.strip() else ""
    print(f"    {vals}  -> {tail}", flush=True)
    return {"run": i, "exit_code": p.returncode, "values": vals, "tests": status, "summary": tail}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--where", default="", help="máy / server đã dùng và đường mạng tới database, ghi vào §5")
    a = ap.parse_args()
    started = dt.datetime.now()
    runs = [one_run(i + 1) for i in range(a.runs)]

    # Order inside one session: compute sketch, compute restore, compute package, then API estimate, API sketch, API restore.
    def series(name: str, which: int) -> list[float]:
        return [r["values"][name][which] for r in runs if len(r["values"].get(name, [])) > which]
    rows = [("package", "Tính toán (không DB)", series("package", 0)),
            ("sketch_ot3_a4", "Tính toán (không DB)", series("sketch_ot3_a4", 0)),
            ("restore_ot1_a5", "Tính toán (không DB)", series("restore_ot1_a5", 0)),
            ("estimate", "API đầu-cuối (có DB)", series("estimate", 0)),
            ("sketch_ot3_a4", "API đầu-cuối (có DB)", series("sketch_ot3_a4", 1)),
            ("restore_ot1_a5", "API đầu-cuối (có DB)", series("restore_ot1_a5", 1))]
    db = "Supabase (DATABASE_URL trong BE/.env)" if "supabase" in (BE / ".env").read_text(encoding="utf-8", errors="ignore").lower() else "xem BE/.env"
    where = a.where or f"{platform.node()} ({platform.system()} {platform.release()}, Python {platform.python_version()}) -> {db}"

    md = [f"# NFR-01 – Thời gian phản hồi ({started:%Y-%m-%d %H:%M})", "",
          f"- Máy chạy / đường tới DB: {where}",
          "- Cách đo: `RUN_PERF=1 pytest tests/test_nfr01_performance.py -s`, 1 người dùng, lặp "
          f"{a.runs} lần; mỗi lần pytest tự lấy tốt nhất của 2-3 lần gọi; bảng ghi LẦN CHẬM NHẤT trong {a.runs} lần.",
          "- Nếu chạy từ laptop tới Supabase: số đo API có thêm độ trễ mạng Internet (Render cùng vùng sẽ không phải trả).", "",
          "| Phép đo | Lớp | " + " | ".join(f"Lần {i + 1}" for i in range(a.runs)) + " | Chậm nhất | Ngưỡng | Kết quả |",
          "|---|---|" + "---|" * a.runs + "---|---|---|"]
    verdict = []
    for name, layer, vals in rows:
        if not vals:
            md.append(f"| {LABEL[name]} | {layer} | " + " | ".join("–" for _ in range(a.runs)) + " | – | ≤ "
                      f"{LIMITS[name]:g} s | KHÔNG ĐO ĐƯỢC |")
            verdict.append(False)
            continue
        worst = max(vals)
        ok = worst <= LIMITS[name]
        verdict.append(ok)
        cells = [f"{v:.3f}" for v in vals] + ["–"] * (a.runs - len(vals))
        md.append(f"| {LABEL[name]} | {layer} | " + " | ".join(cells) + f" | **{worst:.3f} s** | ≤ {LIMITS[name]:g} s | "
                  f"{'ĐẠT' if ok else 'KHÔNG ĐẠT'} |")
    md += ["", "Gói job chỉ đo phần tính toán (băm + kiểm tra 10 trang A4): đo đầu-cuối cần một job đã xếp lịch cho robot.", "",
           "## Từng lần chạy", ""]
    for r in runs:
        md.append(f"- Lần {r['run']}: exit {r['exit_code']}, {r['summary']}")
    OUT.mkdir(parents=True, exist_ok=True)
    stem = OUT / f"NFR01_{started:%Y%m%d_%H%M}"
    stem.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    stem.with_suffix(".json").write_text(json.dumps({"where": where, "runs": runs}, indent=1, ensure_ascii=False), encoding="utf-8")
    print("\n".join(md))
    print(f"\n-> {stem.with_suffix('.md')}")
    sys.exit(0 if all(verdict) else 1)


if __name__ == "__main__":
    main()
