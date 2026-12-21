"""Fit the writing-time constants of `trajectory.compute_metrics` to the REAL robot runs stored in `robot_runs`.

READ-ONLY: one read-only transaction on the database and reads of the sketches' trajectory files. It never moves a robot
and never writes anything.

    cd BE
    .venv/Scripts/python scripts/calibrate_writing_time.py --since-run 1385

A run counts when it is REAL, finished DONE, not a dry run, and its summary has the agent's own split of the time
(`writing_s` pen on paper, `pen_up_s` lift + travel + lower, `wait_s`). `--since-run` keeps the runs of the current motion
settings only (the settings changed several times; older runs are slower and would bias the fit).

What is fitted:
  writing speed   = sum(stroke mm) / sum(writing_s)                       -> WRITE_SPEED_MM_S
  pen-up time     = a * lifts + travel_mm / v  (least squares over runs)  -> PEN_CYCLE_SEC = a, TRAVEL_SPEED_MM_S = v
If the two-term fit is not usable (v <= 0: travel does not explain the time), the script says so and reports the pooled
seconds per lift with the travel term dropped.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

BE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BE))

from sqlalchemy import text  # noqa: E402

from app.db import session as db_session  # noqa: E402
from app.integrations.storage import get_storage  # noqa: E402
from app.services.stroke_ai import trajectory as tj  # noqa: E402

SQL = """
select r.id, r.started_at::date as day, r.total_strokes as strokes, sk.trajectory_uri as uri,
       p.code as pen, p.v_max_mm_s as v_max, o.order_type as order_type,
       (r.summary->>'duration_s')::float as duration_s, (r.summary->>'writing_s')::float as writing_s,
       (r.summary->>'pen_up_s')::float as pen_up_s, (r.summary->>'wait_s')::float as wait_s
from robot_runs r
join production_jobs j on j.id = r.job_id
join sketches sk on sk.id = j.sketch_id
join orders o on o.id = j.order_id
left join pen_types p on p.id = o.pen_type_id
where r.mode = 'REAL' and r.result = 'DONE' and not r.dry_run and r.summary ? 'writing_s' and r.id >= :since
order by r.started_at
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--since-run", type=int, default=0, help="keep robot_runs.id >= this value")
    args = ap.parse_args()

    engine = getattr(db_session, "engine", None) or db_session.get_engine()
    with engine.connect() as conn:
        conn.execute(text("set transaction read only"))
        rows = [dict(r) for r in conn.execute(text(SQL), {"since": args.since_run}).mappings()]
    store, cache, kept = get_storage(), {}, []
    for r in rows:
        if r["uri"] not in cache:
            raw = store.read(r["uri"])
            cache[r["uri"]] = tj.compute_metrics(tj.parse(json.loads(raw)), float(r["v_max"] or 30)) if raw else None
        m = cache[r["uri"]]
        if m is None or m.pen_lift_count != r["strokes"] or not r["writing_s"]:
            continue                                    # file gone, or the run wrote another stroke count than the sketch
        kept.append({**r, "mm": m.total_stroke_mm, "travel": m.travel_mm, "model_s": m.estimated_writing_sec})
    if len(kept) < 3:
        print(f"Only {len(kept)} usable runs: not enough to fit.")
        return 1

    n = np.array([k["strokes"] for k in kept], float)
    mm = np.array([k["mm"] for k in kept])
    travel = np.array([k["travel"] for k in kept])
    w = np.array([k["writing_s"] for k in kept])
    up = np.array([k["pen_up_s"] for k in kept])
    dur = np.array([k["duration_s"] for k in kept])

    print("| run | ngày | bút | v_max | nét | mm nét | mm di chuyển | tổng s | viết s | nhấc s | chờ s | mm/s viết | s nhấc / nét | "
          "mô hình hiện tại s | thật / mô hình |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k in kept:
        print(f"| {k['id']} | {k['day']} | {k['pen']} | {k['v_max']} | {k['strokes']} | {k['mm']:.0f} | {k['travel']:.0f} | "
              f"{k['duration_s']:.0f} | {k['writing_s']:.0f} | {k['pen_up_s']:.0f} | {k['wait_s']:.1f} | "
              f"{k['mm'] / k['writing_s']:.2f} | {k['pen_up_s'] / k['strokes']:.2f} | {k['model_s']} | "
              f"{k['duration_s'] / k['model_s']:.2f} |")

    speed = mm.sum() / w.sum()
    per_run = mm / w
    print(f"\nRuns: {len(kept)}; pens: {sorted({str(k['pen']) for k in kept})}")
    print(f"Writing speed (pooled): {speed:.2f} mm/s; per run {per_run.min():.2f} .. {per_run.max():.2f}")
    pooled_lift = up.sum() / n.sum()
    print(f"Pen-up seconds per lift (pooled, travel included): {pooled_lift:.2f}")
    (a, b), *_ = np.linalg.lstsq(np.c_[n, travel], up, rcond=None)
    if b > 0 and a > 0:
        print(f"Two-term fit: PEN_CYCLE_SEC = {a:.2f} s, TRAVEL_SPEED_MM_S = {1 / b:.0f} mm/s")
        pred = mm / speed + n * a + travel * b
    else:
        print(f"Two-term fit not usable (a = {a:.3f} s/lift, b = {b:.5f} s/mm): use the pooled seconds per lift, no travel term.")
        pred = mm / speed + n * pooled_lift
    err = pred / dur
    print(f"Fitted model / real duration: {err.min():.2f} .. {err.max():.2f} (mean {err.mean():.2f}); "
          f"time outside writing and pen-up: {((dur - w - up) / dur).mean() * 100:.1f} % of the run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
