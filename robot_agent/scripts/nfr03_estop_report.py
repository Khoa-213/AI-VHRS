"""NFR-03 (DS-03b): E-Stop pressed while the robot is writing. Builds the §5 table from the Robot Agent run logs plus the
operator's sheet of observations. READ-ONLY: it reads runs/job*/run-*.jsonl and a CSV, never talks to the robot.

From each run log (the run in which the E-Stop was pressed):
  * t_fault     the agent saw the controller's E-Stop / fault (kind "fault" or "alert" CONTROLLER_SAFETY_FAULT, or "stopped")
  * t_last_cmd  the last motion command sent before it
  * moved_mm    "stop_verified": how far the TCP moved in the check window after the stop (<= tolerance = it stands still)
  * run_end     final state (STOPPED / FAULT) and the stroke it stopped on
From the operator's CSV (one row per trial, same order as the logs):
  trial,log,video_stop_s,pen_lifted,note
  1,runs/job6391/run-....jsonl,0.42,no,"stroke 12"
  video_stop_s = time from the frame where the E-Stop button goes down to the first frame where the pen no longer moves
  (phone slow motion, 120/240 fps). The log cannot know when the button was pressed, only when the agent saw it.

    cd robot_agent
    .simenv\\python.exe -X utf8 scripts\\nfr03_estop_report.py --trials nfr03_trials.csv
Writes ../BE/docs/nfr_results/NFR03_<date>.md and prints it.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "BE" / "docs" / "nfr_results"
LIMIT_S = 1.0
FAULT_CODES = {"CONTROLLER_SAFETY_FAULT", "ESTOP"}


def scan(path: Path) -> dict:
    recs = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    last_cmd, t_fault, code, moved, end = None, None, None, None, {}
    for r in recs:
        k = r.get("kind")
        if k == "command" and t_fault is None:
            last_cmd = r["ts"]
        if t_fault is None and ((k in ("fault", "alert") and r.get("code") in FAULT_CODES) or k == "stopped"):
            t_fault, code = r["ts"], r.get("code") or r.get("reason")
        if k == "stop_verified" and moved is None:
            moved = (r.get("moved_mm"), r.get("tolerance_mm"))
        if k == "run_end":
            end = r
    return {"t_fault": t_fault, "code": code, "agent_s": (t_fault - last_cmd) if (t_fault and last_cmd) else None,
            "moved": moved, "state": end.get("state"), "stroke": end.get("interrupted_stroke"), "mode": None}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", required=True, help="CSV: trial,log,video_stop_s,pen_lifted,note")
    a = ap.parse_args()
    rows = list(csv.DictReader(Path(a.trials).open(encoding="utf-8-sig")))
    table, stopped_all, times = [], True, []
    for t in rows:
        log = Path(t["log"]) if Path(t["log"]).is_absolute() else ROOT / t["log"]
        s = scan(log) if log.exists() else {}
        stopped = s.get("state") in ("STOPPED", "FAULT") and (s.get("moved") is None or s["moved"][0] <= s["moved"][1])
        vs = float(t["video_stop_s"]) if t.get("video_stop_s") else None
        stopped_all &= bool(stopped)
        if vs is not None:
            times.append(vs)
        moved = f"{s['moved'][0]} / {s['moved'][1]}" if s.get("moved") else "–"
        table.append(f"| {t['trial']} | {log.name if log.exists() else 'KHÔNG THẤY LOG'} | {s.get('code') or '–'} | "
                     f"{s.get('state') or '–'} | {s.get('stroke') if s.get('stroke') is not None else '–'} | {moved} | "
                     f"{'có' if stopped else 'KHÔNG'} | {t.get('pen_lifted', '–')} | {vs if vs is not None else '–'} | "
                     f"{'ĐẠT' if (stopped and vs is not None and vs <= LIMIT_S) else 'KHÔNG ĐẠT'} | {t.get('note', '')} |")
    n = len(rows)
    ok = stopped_all and len(times) == n and n > 0 and max(times) <= LIMIT_S
    md = [f"# NFR-03 – Dừng khẩn cấp E-Stop (DS-03b), {dt.datetime.now():%Y-%m-%d %H:%M}", "",
          f"- Số lần thử: **{n}**. Ngưỡng: 100 % số lần dừng, thời gian dừng ≤ {LIMIT_S:g} s.",
          "- Nguồn: log Robot Agent (`runs/job*/run-*.jsonl`) cho việc dừng / mã lỗi / độ trôi sau dừng; thời gian dừng đo trên "
          "video quay chậm (log không biết lúc nút được bấm).", "",
          "| Lần | Log | Mã agent thấy | Trạng thái cuối | Nét đang viết | Trôi sau dừng mm / dung sai | Dừng | Bút nhấc | "
          "Thời gian dừng video (s) | Kết quả | Ghi chú |", "|---|---|---|---|---|---|---|---|---|---|---|", *table, "",
          f"- Dừng: {sum(1 for x in table if '| có |' in x)}/{n} lần "
          f"({100 * sum(1 for x in table if '| có |' in x) / n:.0f} %)." if n else "- Chưa có lần thử nào.",
          f"- Thời gian dừng: lớn nhất {max(times):.2f} s, trung bình {sum(times) / len(times):.2f} s." if times else
          "- Chưa nhập thời gian dừng từ video.",
          f"- **Kết luận NFR-03: {'ĐẠT' if ok else 'KHÔNG ĐẠT / CHƯA ĐỦ SỐ LIỆU'}.**"]
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"NFR03_{dt.datetime.now():%Y%m%d_%H%M}.md"
    f.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    print(f"-> {f}")


if __name__ == "__main__":
    main()
