"""Build `gripper_calibration.json` from readings copied by hand out of the Serial Monitor (no agent running).

    .simenv/python.exe scripts/build_gripper_calibration.py hall_readings.txt            # check only, prints the result
    .simenv/python.exe scripts/build_gripper_calibration.py hall_readings.txt --write    # also writes ../gripper_calibration.json

The readings file is plain text. A line that names a step is followed by the `$R,...` lines copied while that step was held:

    device esp32-A1B2C3
    reference Can dien tu ABC, do chia 0.01 g
    gripper G1
    rest
    $R,120,1200,13251,26410,0*5A
    ... (at least 10 lines, pen lifted)
    load 51.0g
    $R,...            (a few lines while the scale shows 51.0 g, pressing down)
    unload 51.0g
    $R,...            (the same force reached while releasing)
    check 130g
    $R,...            (a force NOT used above: only to measure the error)

A force is grams on a scale (`51.0g`, turned into newtons with 9.80665 m/s2) or newtons (`0.5N`).
The same rules as the calibration screen decide (vhrs_agent.gripper.build_profile): rest point, at least 3 forces, each held
at least twice, an independent check point within 0.05 N, force monotonic in the signal. Nothing is written when they fail.
A line with a bad checksum, an ADC error or a supply out of range is refused, not skipped silently.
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

from vhrs_agent.gripper import CalibrationError, FrameError, build_profile, parse_raw   # noqa: E402

G = 9.80665
STEP = re.compile(r"^(load|unload|check)\s+([0-9]+(?:[.,][0-9]+)?)\s*(g|n)$", re.I)


def read(path: Path) -> tuple[dict[str, str], list[float], list[dict]]:
    meta: dict[str, str] = {}
    rest: list[float] = []
    levels: list[dict] = []
    cur: list[float] | None = None
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("$"):
            if not line.startswith("$R"):
                continue                                           # $H / $E lines copied along are fine
            if cur is None:
                raise SystemExit(f"dòng {n}: khung $R nằm trước 'rest' / 'load' / 'unload' / 'check'")
            try:
                frame = parse_raw(line)
            except FrameError as exc:
                raise SystemExit(f"dòng {n}: khung hỏng ({exc}); chép lại dòng này") from exc
            if frame.signal is None:
                raise SystemExit(f"dòng {n}: mẫu có cờ lỗi (flags={frame.flags}); đo lại bước này")
            cur.append(frame.signal)
            continue
        word = line.split(None, 1)
        key = word[0].lower()
        if key in ("device", "reference", "gripper") and len(word) == 2:
            meta[key] = word[1].strip()
        elif key == "rest":
            cur = rest
        elif (m := STEP.match(line)):
            value = float(m.group(2).replace(",", "."))
            mn = value * G if m.group(3).lower() == "g" else value * 1000.0
            cur = []
            levels.append({"force_mn": mn, "signals": cur, "direction": "unload" if m.group(1).lower() == "unload" else "load",
                           "check": m.group(1).lower() == "check"})
        else:
            raise SystemExit(f"dòng {n}: không hiểu '{line}'")
    return meta, rest, levels


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("readings")
    ap.add_argument("--write", action="store_true", help="ghi gripper_calibration.json cạnh agent.json khi đạt")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "gripper_calibration.json"))
    ap.add_argument("--by", default="", help="tên người đo")
    a = ap.parse_args()
    meta, rest, levels = read(Path(a.readings))
    for need in ("device", "reference"):
        if not meta.get(need):
            raise SystemExit(f"thiếu dòng '{need} ...' trong file số liệu")
    print(f"thiết bị {meta['device']} · điểm nghỉ {len(rest)} mẫu · {len(levels)} lần giữ lực")
    for lv in levels:
        s = lv["signals"]
        kind = "kiểm tra" if lv["check"] else lv["direction"]
        print(f"  {lv['force_mn'] / 1000:6.3f} N  {kind:8s} {len(s):3d} mẫu  tín hiệu {sum(s) / len(s):.5f}  dao động {max(s) - min(s):.5f}" if s
              else f"  {lv['force_mn'] / 1000:6.3f} N  {kind:8s} KHÔNG có mẫu")
    try:
        profile, quality = build_profile(meta["device"], rest, levels, {
            "sensor_model": "KY-035 (49E) + ADS1115", "gripper_id": meta.get("gripper"), "reference": meta["reference"],
            "calibrated_by": a.by or None, "calibrated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source": "serial monitor readings, scripts/build_gripper_calibration.py"})
    except CalibrationError as exc:
        raise SystemExit(f"KHÔNG ĐẠT ({exc.code}): {exc.message}") from exc
    print("ĐẠT:", json.dumps(quality, ensure_ascii=False))
    print("bảng (tín hiệu -> mN):", [(round(s, 5), round(f, 1)) for s, f in profile.points])
    print("phiên bản:", profile.version)
    if a.write:
        out = Path(a.out)
        if out.exists():
            old = json.loads(out.read_text(encoding="utf-8-sig"))
            out.rename(out.with_name(f"{out.stem}.{old.get('version', 'old')}.json"))
        out.write_text(json.dumps(profile.as_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        print("đã ghi", out)
    else:
        print("chưa ghi file (thêm --write để ghi)")


if __name__ == "__main__":
    main()
