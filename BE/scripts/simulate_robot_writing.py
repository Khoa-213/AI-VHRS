"""How faithful and how fast is the robot's writing of a sketch? A model, not a measurement of the robot.

Sketch (OT-3 page, the real engine) -> motion plan (BE motion/plan.py, the real one) -> MoveL segments (agent linear_motion.
segments, the real one). Fidelity: largest / mean distance of every point of the robot path (the segment chords) from the
sketch's own strokes. Time: every MoveL starts and ends standing still (trapezoid with the station's linear acceleration),
plus the arrival settle time and the checks the agent makes before each MoveL (an assumed per-segment overhead).
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "BE"))
sys.path.insert(0, str(ROOT / "robot_agent"))

from app.services.motion.frame import build_frame  # noqa: E402
from app.services.motion.plan import MotionConfig, plan_page  # noqa: E402
from app.services.stroke_ai import text_to_stroke as tts  # noqa: E402
from vhrs_agent.linear_motion import segments  # noqa: E402

TEXT = ("Gửi con gái yêu của mẹ,\nHôm nay trời Hà Nội đã sang thu, lá vàng rơi đầy trên con đường quen thuộc. "
        "Mẹ nhớ những buổi chiều hai mẹ con cùng đi dạo, con cười và kể cho mẹ nghe đủ chuyện ở trường. "
        "Mong con luôn mạnh khoẻ, học giỏi và vui vẻ. Thương con thật nhiều.")


def point_to_polyline(p, poly):
    a, b = poly[:-1], poly[1:]
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-12), 0, 1)
    proj = a + ab * t[:, None]
    return float(np.min(np.linalg.norm(proj - p, axis=1)))


def trapezoid(length, v, a):
    """Time of a straight move from standstill to standstill: accelerate at a, cruise at v, decelerate at a."""
    if length <= 0:
        return 0.0
    if length <= v * v / a:                                   # never reaches v
        return 2 * math.sqrt(length / a)
    return length / v + v / a


def run(cfg_station, pages, cfg_motion):
    frame = build_frame([{"x": 0, "y": 210, "z": 10}, {"x": 148, "y": 210, "z": 10},
                         {"x": 0, "y": 0, "z": 10}, {"x": 148, "y": 0, "z": 10}])
    motion = MotionConfig.from_dict(cfg_motion)
    out = {"segments": 0, "write_segments": 0, "time_s": 0.0, "write_time_s": 0.0, "max_dev_mm": 0.0, "mean_dev": [],
           "strokes": 0, "write_mm": 0.0}
    for page in pages:
        plan = plan_page(page, frame, motion)
        si = 0
        strokes = [np.asarray(s.points, float) for s in page.strokes if len(s.points) >= 2]
        prev_travel = None
        for mv in plan.moves:
            segs = list(segments(mv.points, mv.speeds, cfg_station["cap"], cfg_station["max_seg"],
                                 cfg_station["tol"] if mv.kind == "write" else 0.0))
            t = sum(trapezoid(float(np.linalg.norm(b - a)), s, cfg_station["accel"]) + cfg_station["settle"]
                    + cfg_station["overhead"] for a, b, s in segs)
            if cfg_station.get("blend") and len(segs) >= 2:
                # as the agent does it (execute_blended): every move of 2+ MoveLs, travel included; a single MoveL stays
                # stop-and-go. One start and one stop at the STATION's acceleration, the chord speeds as sent (corners not
                # slowed: optimistic), the checks once, plus one inverse-kinematics call per chord before the arm moves (ik_s,
                # not measured on the robot)
                length = sum(float(np.linalg.norm(b - a)) for a, b, _ in segs)
                v = length / sum(float(np.linalg.norm(b - a)) / s for a, b, s in segs)
                t = (trapezoid(length, v, cfg_station["accel"]) + cfg_station["settle"] + cfg_station["overhead"]
                     + cfg_station.get("ik_s", 0.03) * len(segs))
            hop = cfg_station.get("hop_mm")
            if hop and mv.kind in ("plunge", "retract", "travel"):
                if mv.kind == "travel":
                    prev_travel = float(np.linalg.norm(mv.points[-1][:2] - mv.points[0][:2]))
                near = prev_travel is not None and prev_travel <= cfg_station.get("hop_within_mm", 15)
                if mv.kind in ("plunge", "retract") and near:
                    clearance = cfg_motion["pen_up_clearance_mm"]
                    t = trapezoid(hop + (float(np.linalg.norm(mv.points[-1] - mv.points[0])) - clearance), cfg_motion["approach_speed_mm_s"],
                                  cfg_station["accel"]) + cfg_station["settle"] + cfg_station["overhead"]
            out["segments"] += len(segs)
            out["time_s"] += t
            if mv.kind == "write":
                out["write_segments"] += len(segs)
                out["write_time_s"] += t
                # fidelity: points along every chord, in paper mm (the frame is the identity in xy here)
                stroke = strokes[mv.stroke_index] if mv.stroke_index < len(strokes) else None
                if stroke is not None:
                    for a, b, _ in segs:
                        for f in np.linspace(0, 1, 6):
                            p = (a + (b - a) * f)[:2]
                            q = np.array([p[0], 210 - p[1]])          # robot y up, paper y down
                            d = point_to_polyline(q, stroke)
                            out["max_dev_mm"] = max(out["max_dev_mm"], d)
                            out["mean_dev"].append(d)
                    out["write_mm"] += sum(float(np.linalg.norm(b - a)) for a, b, _ in segs)
                si += 1
        out["strokes"] += plan.n_strokes
    out["mean_dev_mm"] = round(float(np.mean(out.pop("mean_dev"))), 4)
    out["max_dev_mm"] = round(out["max_dev_mm"], 4)
    out["time_s"] = round(out["time_s"], 1)
    out["write_time_s"] = round(out["write_time_s"], 1)
    out["write_mm"] = round(out["write_mm"], 1)
    out["s_per_stroke"] = round(out["time_s"] / max(out["strokes"], 1), 2)
    return out


# The station of agent.json (2026-11-30) and an assumed motion block; the per-MoveL check time is not measured yet
# (0.15-0.25 s makes the model agree with the real runs on Supabase).
MOTION = {"a_lat_mm_s2": 500, "a_tan_mm_s2": 300, "travel_speed_mm_s": 40, "approach_speed_mm_s": 10, "pen_up_clearance_mm": 10,
          "spring_k_n_per_mm": 0.5, "max_spring_travel_mm": 5, "f_target_n": 0.2, "v_max_mm_s": 30}
BASE = {"cap": 40, "max_seg": 12, "settle": 0.03, "accel": 100, "tol": 0.05, "overhead": 0.15}
STATIONS = {"now": BASE, "blend": {**BASE, "blend": True}, "blend_slow_ik": {**BASE, "blend": True, "ik_s": 0.08}, "tol_0.1": {**BASE, "tol": 0.1}, "strict": {**BASE, "tol": 0.0}}


if __name__ == "__main__":
    # python scripts/simulate_robot_writing.py [motion-json] [stations-json]
    pages = tts.compose_text(TEXT, font_name="futural", paper_size="A5", font_size_mm=6.0, seed=1)
    motion = json.loads(sys.argv[1]) if len(sys.argv) > 1 else MOTION
    stations = json.loads(sys.argv[2]) if len(sys.argv) > 2 else STATIONS
    for label, station in stations.items():
        print(label, json.dumps(run(station, pages, motion), ensure_ascii=False))
