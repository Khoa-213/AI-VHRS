"""Build `gripper_threshold.json` (threshold-only supervision, no newtons) from readings of the Hall module.

    ../BE/.venv/Scripts/python.exe scripts/build_gripper_threshold.py hall_threshold_readings.txt            # check only
    ../BE/.venv/Scripts/python.exe scripts/build_gripper_threshold.py hall_threshold_readings.txt --write    # also writes the file

Use this while the gripper's spring is preloaded and a signal -> newton table cannot be measured (the signal does not move in
the writing band). The agent then watches two levels of the raw signal: a warning when the slider starts to move, and a
software stop further in. See GRIPPER_HALL_INSTALL.md, "Chế độ chỉ ngưỡng dừng".

The readings file is plain text. A line that names a step is followed by the `$R,...` lines read while that step was held:

    device esp32-A1B2C3
    reference Can dien tu ABC, do chia 1 g
    gripper G1
    rest
    $R,...            (pen lifted, at least 50 lines)
    rest              (again, after a full press and release)
    $R,...
    rest              (and a third time)
    $R,...
    warn 238g         (slider just starting to move; the scale showed 238 g)
    $R,...
    stop 260g         (the level at which the robot must stop; the scale showed 260 g)
    $R,...

At least three `rest` blocks with a press and release in between: the rest band has to include how well the slider comes
back, not only the electrical noise. The grams are kept as evidence of what the levels correspond to on the day they were
measured; they are NOT used to compute anything and the agent never shows them as a force.
A line with a bad checksum, an ADC error, a supply out of range or a clipped sensor is refused, not skipped silently.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BE"))

from vhrs_agent.gripper import RAW_CLIP, CalibrationError, FrameError, build_threshold, parse_raw   # noqa: E402

LEVEL = re.compile(r"^(warn|stop)\s+([0-9]+(?:[.,][0-9]+)?)\s*g$", re.I)


def read(path: Path) -> tuple[dict[str, str], list[list[float]], dict[str, list[float]], dict[str, float]]:
    meta: dict[str, str] = {}
    rests: list[list[float]] = []
    levels: dict[str, list[float]] = {}
    grams: dict[str, float] = {}
    cur: list[float] | None = None
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("$"):
            if not line.startswith("$R"):
                continue                                           # $H / $E / $D lines copied along are fine
            if cur is None:
                raise SystemExit(f"dòng {n}: khung $R nằm trước 'rest' / 'warn' / 'stop'")
            try:
                frame = parse_raw(line)
            except FrameError as exc:
                raise SystemExit(f"dòng {n}: khung hỏng ({exc}); đọc lại bước này") from exc
            if frame.signal is None:
                raise SystemExit(f"dòng {n}: mẫu có cờ lỗi (flags={frame.flags}); đo lại bước này")
            if frame.flags & RAW_CLIP:
                raise SystemExit(f"dòng {n}: cảm biến đã kịch trần ở bước này (cờ 2). Ngưỡng phải nằm dưới trần của cảm biến: "
                                 "chọn mức lún nông hơn hoặc lùi nam châm ra.")
            cur.append(frame.signal)
            continue
        word = line.split(None, 1)
        key = word[0].lower()
        if key in ("device", "reference", "gripper") and len(word) == 2:
            meta[key] = word[1].strip()
        elif key == "rest" and len(word) == 1:
            cur = []
            rests.append(cur)
        elif (m := LEVEL.match(line)):
            name = m.group(1).lower()
            if name in levels:
                raise SystemExit(f"dòng {n}: '{name}' xuất hiện hai lần; mỗi ngưỡng đo một lần giữ")
            cur = levels[name] = []
            grams[name] = float(m.group(2).replace(",", "."))
        else:
            raise SystemExit(f"dòng {n}: không hiểu '{line}'")
    return meta, rests, levels, grams


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("readings")
    ap.add_argument("--write", action="store_true", help="ghi gripper_threshold.json cạnh agent.json khi đạt")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "gripper_threshold.json"))
    ap.add_argument("--by", default="", help="tên người đo")
    a = ap.parse_args()
    meta, rests, levels, grams = read(Path(a.readings))
    for need in ("device", "reference"):
        if not meta.get(need):
            raise SystemExit(f"thiếu dòng '{need} ...' trong file số liệu")
    for need in ("warn", "stop"):
        if need not in levels:
            raise SystemExit(f"thiếu bước '{need} <số gam>g' trong file số liệu")
    print(f"thiết bị {meta['device']} · {len(rests)} lần đọc điểm nghỉ")
    for i, r in enumerate(rests, 1):
        print(f"  nghỉ {i}: {len(r):4d} mẫu  tín hiệu {sum(r) / len(r):.5f}  dao động {max(r) - min(r):.5f}" if r else f"  nghỉ {i}: KHÔNG có mẫu")
    for name in ("warn", "stop"):
        s = levels[name]
        print(f"  {name:4s} {grams[name]:6.1f} g  {len(s):4d} mẫu  tín hiệu {sum(s) / len(s):.5f}  dao động {max(s) - min(s):.5f}" if s
              else f"  {name}: KHÔNG có mẫu")
    try:
        thr = build_threshold(meta["device"], rests, levels["warn"], levels["stop"], {
            "sensor_model": "KY-035 (49E) + ADS1115", "gripper_id": meta.get("gripper"),
            "reference": {"device": meta["reference"], "warn_g": grams["warn"], "stop_g": grams["stop"],
                          "note": "số cân lúc đo, chỉ là bằng chứng; agent không đổi tín hiệu ra lực"},
            "measured_by": a.by or None, "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source": "scripts/build_gripper_threshold.py"})
    except CalibrationError as exc:
        raise SystemExit(f"KHÔNG ĐẠT ({exc.code}): {exc.message}") from exc
    sep = thr.travel(thr.warn) / thr.rest_tol
    print(f"ĐẠT: nghỉ {thr.rest:.5f} ± {thr.rest_tol:.5f} · cảnh báo {thr.warn:.5f} · dừng {thr.stop:.5f} · "
          f"cảnh báo cách điểm nghỉ {sep:.1f} lần độ dao động")
    print("phiên bản:", thr.version)
    if a.write:
        out = Path(a.out)
        if out.exists():                                           # keep the one it replaces: a measurement is evidence
            old = json.loads(out.read_text(encoding="utf-8-sig"))
            out.rename(out.with_name(f"{out.stem}.{old.get('version', 'old')}.json"))
        out.write_text(json.dumps(thr.as_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        print("đã ghi", out)
    else:
        print("chưa ghi file (thêm --write để ghi)")


if __name__ == "__main__":
    main()
