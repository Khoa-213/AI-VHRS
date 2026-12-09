"""NFR-04 / OBJ-02: writing quality WITH and WITHOUT the jerk limit (U7, `j_max_mm_s3` in the station's motion block).

Three sub-commands, all READ-ONLY (they never move a robot and never write to the database):

  plan    The commanded speed profile of one page, off vs on: RMS / max tangential jerk (mm/s^3) of the pen-down moves and the
          planned writing time. Works offline on the job's approved sketch, or on a built-in sample page with --sample.
  photos  Deviation (mm) of each photographed sheet from the approved sketch (Service G: chamfer, coverage, extra ink), for the
          5 sheets written without and the 5 with the jerk limit. Photos in two folders: <dir>/off/*.jpg and <dir>/on/*.jpg.
  logs    Real writing time of each run from the Robot Agent run logs (run_end.writing_s), per condition.

    cd BE
    .venv/Scripts/python scripts/nfr04_quality.py plan   --job 6391 --j-max 50000 --v-max 30 --a-lat 300 --a-tan 300
    .venv/Scripts/python scripts/nfr04_quality.py plan   --sample --j-max 50000 --v-max 30 --a-lat 300 --a-tan 300
    .venv/Scripts/python scripts/nfr04_quality.py photos --job 6391 --dir D:/nfr04_photos
    .venv/Scripts/python scripts/nfr04_quality.py logs   --off run-A.jsonl run-B.jsonl ... --on run-F.jsonl ...

Every sub-command appends its table to docs/nfr_results/NFR04_<date>.md (and prints it).
Honest limits: the RMS jerk is the COMMANDED jerk of the plan (the agent logs the TCP at ~10 Hz, too coarse to differentiate
three times); the mm deviation assumes a flat sheet and an uncalibrated camera (Service G's own advisory).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics as st
import sys
from pathlib import Path

import numpy as np

BE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BE))
OUT = BE / "docs" / "nfr_results"

from app.services.motion import plan as mp  # noqa: E402
from app.services.stroke_ai import trajectory as tj  # noqa: E402

SAMPLE_TEXT = "Nét Việt kính chúc quý khách một năm mới an khang thịnh vượng, vạn sự như ý."


def _md(lines: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"NFR04_{dt.date.today():%Y%m%d}.md"
    with f.open("a", encoding="utf-8") as h:
        h.write("\n".join(lines) + "\n\n")
    print("\n".join(lines))
    print(f"-> {f}")


def _job_pages(job_id: int) -> tuple[list[tj.Page], float]:
    """The approved sketch of a job, read from storage exactly as Service G reads it; also the pen's stroke width."""
    from app.db.session import get_engine
    from app.integrations.storage import get_storage
    from sqlalchemy import text
    with get_engine().connect() as c:
        row = c.execute(text("""select j.package_uri, p.stroke_width_mm from production_jobs j join orders o on o.id = j.order_id
                                left join pen_types p on p.id = o.pen_type_id where j.id = :id"""), {"id": job_id}).first()
    if row is None or not row[0]:
        sys.exit(f"Job {job_id} không có gói phác thảo đã duyệt (package_uri).")
    raw = get_storage().read(row[0])
    if raw is None:
        sys.exit(f"Không đọc được {row[0]} từ kho lưu trữ.")
    return tj.parse(json.loads(raw)), float(row[1] or 0.5)


def _sample_pages() -> list[tj.Page]:
    from app.services.stroke_ai import engine
    g = engine.generate_ot3(SAMPLE_TEXT, None, font_uri="hershey:scripts", font_size_mm=8, alignment="LEFT", paper_size="A5",
                            seed=1, v_max_mm_s=30, pen_category="GEL", chars=len(SAMPLE_TEXT))
    return g.pages


def cmd_plan(a: argparse.Namespace) -> None:
    pages = _sample_pages() if a.sample else _job_pages(a.job)[0]
    page = pages[a.page - 1]
    res = {}
    for label, j in (("Không giới hạn jerk", None), (f"j_max = {a.j_max:g} mm/s³", a.j_max)):
        jerks, t = [], 0.0
        for s in page.strokes:
            if len(s.points) < 2:
                continue
            xy = mp.resample_stroke(s.points, mp.DEFAULT_DS_MM)
            if len(xy) < 2:
                continue
            v = mp.speed_profile(xy, v_max=a.v_max, a_lat=a.a_lat, a_tan=a.a_tan, j_max=j)
            if len(xy) >= 3:
                jerks.append(mp.jerk_of(xy, v))
            t += mp.duration_s(xy, v)
        jj = np.abs(np.concatenate(jerks)) if jerks else np.zeros(1)
        res[label] = (float(np.sqrt(np.mean(jj ** 2))), float(jj.max()), t)
    (_, (r0, m0, t0)), (_, (r1, m1, t1)) = res.items()
    src = "trang mẫu dựng sẵn (--sample)" if a.sample else f"job {a.job}, trang {a.page}"
    _md([f"## NFR-04 – Jerk của quỹ đạo lệnh ({src}, {dt.datetime.now():%Y-%m-%d %H:%M})", "",
         f"v_max {a.v_max:g} mm/s, a_lat {a.a_lat:g}, a_tan {a.a_tan:g} mm/s² (lấy đúng số trong khối motion của trạm).", "",
         "| Điều kiện | RMS jerk (mm/s³) | Jerk lớn nhất (mm/s³) | Thời gian viết theo kế hoạch (s) |", "|---|---|---|---|",
         *[f"| {k} | {r:,.0f} | {m:,.0f} | {t:.1f} |" for k, (r, m, t) in res.items()],
         "", f"Giảm RMS jerk: {100 * (1 - r1 / r0):.1f} %; chi phí thời gian viết: +{100 * (t1 / t0 - 1):.1f} %.",
         "Đây là jerk LỆNH của kế hoạch (cùng hàm `jerk_of` của BE), không phải jerk đo trên robot."])


def cmd_photos(a: argparse.Namespace) -> None:
    from app.services import quality_eval as qe
    pages, width = _job_pages(a.job)
    page = pages[a.page - 1]
    rows, table = {}, []
    for cond in ("off", "on"):
        files = sorted(p for p in (Path(a.dir) / cond).glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
        rows[cond] = []
        for f in files:
            try:
                m = qe.evaluate(f.read_bytes(), page, stroke_width_mm=width).metrics
                rows[cond].append(m)
                table.append(f"| {cond} | {f.name} | {m['chamfer_mm']:.3f} | {m['coverage_pct']:.1f} | {m['extra_ink_pct']:.1f} |")
            except Exception as exc:                                 # noqa: BLE001 - a photo that cannot be measured is reported
                table.append(f"| {cond} | {f.name} | – | – | – (không đo được: {getattr(exc, 'code', type(exc).__name__)}) |")

    def stat(cond: str, k: str) -> str:
        v = [m[k] for m in rows[cond]]
        return f"{st.mean(v):.3f} ± {st.stdev(v):.3f}" if len(v) > 1 else (f"{v[0]:.3f}" if v else "–")
    _md([f"## NFR-04 – Độ lệch nét trên ảnh (job {a.job}, {dt.datetime.now():%Y-%m-%d %H:%M})", "",
         "| Điều kiện | Ảnh | Độ lệch chamfer (mm) | Phủ nét (%) | Mực thừa (%) |", "|---|---|---|---|---|", *table, "",
         "| Điều kiện | n | Độ lệch trung bình ± SD (mm) | Phủ nét (%) |", "|---|---|---|---|",
         *[f"| {'Không giới hạn jerk' if c == 'off' else 'Có giới hạn jerk'} | {len(rows[c])} | {stat(c, 'chamfer_mm')} | "
           f"{stat(c, 'coverage_pct')} |" for c in ("off", "on")], "",
         "Độ lệch = chamfer trung bình hai chiều giữa tâm nét đo được và tâm nét phác thảo (Service G, `quality_eval`). "
         "Số mm giả định tờ giấy phẳng, camera chưa hiệu chuẩn bằng thước."])


def _run_end(path: str) -> dict:
    for line in Path(path).read_text(encoding="utf-8").splitlines()[::-1]:
        r = json.loads(line)
        if r.get("kind") == "run_end":
            return r
    return {}


def cmd_logs(a: argparse.Namespace) -> None:
    lines, per = [], {}
    for cond, files in (("off", a.off or []), ("on", a.on or [])):
        per[cond] = []
        for f in files:
            r = _run_end(f)
            ok = r.get("state") == "DONE"
            if ok:
                per[cond].append(float(r["writing_s"]))
            lines.append(f"| {cond} | {Path(f).name} | {r.get('state', '?')} | {r.get('writing_s', '–')} | {r.get('duration_s', '–')} |")
    mean = {c: (st.mean(v) if v else float("nan")) for c, v in per.items()}
    _md([f"## NFR-04 – Thời gian viết thật từ log Robot Agent ({dt.datetime.now():%Y-%m-%d %H:%M})", "",
         "| Điều kiện | Log | Trạng thái | Bút trên giấy writing_s (s) | Cả lượt duration_s (s) |", "|---|---|---|---|---|", *lines, "",
         f"Trung bình writing_s: không giới hạn {mean['off']:.1f} s, có giới hạn {mean['on']:.1f} s → chi phí "
         f"+{100 * (mean['on'] / mean['off'] - 1):.1f} % (chỉ tính lượt DONE)."])


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--job", type=int)
    p.add_argument("--sample", action="store_true")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--j-max", type=float, required=True)
    p.add_argument("--v-max", type=float, required=True)
    p.add_argument("--a-lat", type=float, required=True)
    p.add_argument("--a-tan", type=float, required=True)
    q = sub.add_parser("photos")
    q.add_argument("--job", type=int, required=True)
    q.add_argument("--page", type=int, default=1)
    q.add_argument("--dir", required=True)
    g = sub.add_parser("logs")
    g.add_argument("--off", nargs="+")
    g.add_argument("--on", nargs="+")
    a = ap.parse_args()
    if a.cmd == "plan" and not (a.sample or a.job):
        ap.error("plan cần --job <id> hoặc --sample")
    {"plan": cmd_plan, "photos": cmd_photos, "logs": cmd_logs}[a.cmd](a)


if __name__ == "__main__":
    main()
