"""Block datum calibration with the 3-socket CNC block (MUKCA-3S-01) and the lollipop pin (MUKCA-TOOL-05).

READ ONLY: this script never sends motion, enable, I/O or configuration commands. The operator jogs the arm by hand
(pendant / web page / drag) and presses Enter; the script reads the poses the controller reports.

    .simenv\\python.exe -X utf8 scripts\\calibrate_block.py record --ip 192.168.58.2
    .simenv\\python.exe -X utf8 scripts\\calibrate_block.py solve runs\\block\\block_<time>.json --d01 80.01 --d02 79.99 --d12 113.14
    .simenv\\python.exe -X utf8 scripts\\calibrate_block.py corners runs\\block\\block_<time>.solved.json --calibration calibration.json
    .simenv\\python.exe -X utf8 scripts\\calibrate_block.py transfer runs\\block\\corners_block.json runs\\block\\<new>.solved.json \\
        --template calibration.json --out calibration.block.json
    .simenv\\python.exe -X utf8 scripts\\calibrate_block.py demo        # synthetic data, no robot

record    pivot poses (sphere in one socket, 4-6 tilts), then the sphere in S0, S1, S2 (repeat --repeats times),
          then optionally the pen tip on the top face. Saved after EVERY reading to runs/block/block_<time>.json.
solve     pivot TCP (all six Euler orders ranked), block frame from the caliper distances, checks. Writes *.solved.json.
corners-record  the pen tip on P0..P3 of the clamped sheet, ONCE per sheet size (read only) -> corners_block_<sheet>.json.
corners   the same from P0..P3 already in a calibration.json (base frame) -> block frame.
transfer  corners_block.json + a NEW block measurement -> a calibration file for the job's Calibrate step (file mode).
Guide: BE/docs/BLOCK_CALIBRATION_RUNBOOK.md
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import math
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from vhrs_agent import datum  # noqa: E402

RUNS = ROOT / "runs" / "block"
READS = ("GetActualToolFlangePose", "GetActualTCPPose", "GetActualJointPosDegree")


# ------------------------------------------------------------------ record (read only)
def _state_ready(rpc: Any) -> bool:
    """The pinned SDK holds the state STRUCTURE TYPE until the first realtime packet (port 20004) is decoded; the pose
    getters then fail with "'_ctypes.CField' object is not subscriptable" (seen on the real FR3, 2026-12-04)."""
    pkg = getattr(rpc, "robot_state_pkg", None)
    return pkg is not None and not isinstance(pkg, type)


def _wait_state(rpc: Any, timeout: float) -> None:
    """Waits (reads nothing, sends nothing) for the first decoded realtime packet after connecting."""
    end = time.monotonic() + timeout
    while not _state_ready(rpc):
        if time.monotonic() > end:
            raise RuntimeError(f"Chưa nhận gói trạng thái robot sau {timeout:g} s (cổng 20004). Kiểm tra dây mạng / tường lửa, "
                               "đóng các chương trình khác đang nối robot (agent, DesktopApp) rồi chạy lại.")
        time.sleep(0.05)


def _read(rpc: Any, timeout: float) -> dict[str, Any]:
    from inspect_robot import bounded_call
    if not _state_ready(rpc):
        _wait_state(rpc, timeout)
    out: dict[str, Any] = {"t": datetime.now().isoformat(timespec="seconds")}
    tool = bounded_call(rpc.GetActualTCPNum, timeout)
    out["tool_num"] = tool[1] if isinstance(tool, (list, tuple)) and len(tool) > 1 else tool
    for name in READS:
        r = bounded_call(getattr(rpc, name), timeout)
        if not isinstance(r, (list, tuple)) or len(r) < 2 or r[0] != 0:
            raise RuntimeError(f"{name} lỗi SDK: {r!r}")
        vals = [float(v) for v in r[1]]
        if len(vals) != 6 or not all(math.isfinite(v) for v in vals):
            raise RuntimeError(f"{name} trả giá trị không hợp lệ: {r!r}")
        out[{"GetActualToolFlangePose": "flange", "GetActualTCPPose": "tcp", "GetActualJointPosDegree": "joints"}[name]] = vals
    return out


def _save(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _ask(prompt: str) -> str:
    try:
        return input(prompt).strip().lower()
    except EOFError:
        return "q"


def _tilt_deg(reading: dict[str, Any]) -> float:
    r = datum.euler_to_matrix(*reading["flange"][3:])
    return math.degrees(math.acos(max(-1.0, min(1.0, -float(r[2, 2])))))


def _pivot_feedback(readings: list[dict[str, Any]]) -> datum.PivotResult | None:
    """From the 4th pose on: the pivot fit so far (Euler order zyx, confirmed on the real FR3 2026-12-01), and the pose that
    fits worst, so a pose where the ball left the socket is seen and undone ('u') at once, not after the whole session."""
    if len(readings) < 4:
        return None
    fit = datum.solve_pivot([r["flange"] for r in readings])
    lim = datum.DatumLimits().pivot_rms_mm
    worst = int(np.argmax(fit.residuals_mm))
    state = "ổn" if fit.rms_mm <= lim else "CHƯA KHỚP"
    print(f"  pivot đến giờ: RMS {fit.rms_mm:.3f} mm ({state}, cần <= {lim}), TCP dài {fit.tcp_length_mm:.2f} mm;"
          f" tư thế lệch nhất #{worst + 1}: {fit.residuals_mm[worst]:.2f} mm")
    if fit.rms_mm > lim:
        print("  -> kiểm bi còn nằm sát lòng côn không, chốt có lắc trong ngón kẹp không. Tư thế vừa ghi sai thì gõ u.")
    return fit


def record(args: argparse.Namespace) -> int:
    from inspect_robot import bounded_call
    from vhrs_agent.fairino_robot import load_sdk
    path = Path(args.out) if args.out else RUNS / f"block_{datetime.now():%Y%m%d_%H%M%S}.json"
    data: dict[str, Any] = {"schema": "vhrs-block/1", "ip": str(args.ip), "sockets_only": bool(args.sockets_only),
                            "started": datetime.now().isoformat(timespec="seconds"),
                            "pivot_socket": args.pivot_socket, "pivot": [], "sockets": {s: [] for s in datum.SOCKETS},
                            "pen_top": [], "note": args.note or ""}
    print("ĐỌC-THÔI: script không gửi lệnh chuyển động/enable/IO/cấu hình. Bạn tự jog robot.", flush=True)
    sdk = load_sdk()
    rpc = bounded_call(lambda: sdk.RPC(str(args.ip)), args.timeout)
    try:
        first = _read(rpc, args.timeout)
        data["tool_num_at_start"] = first["tool_num"]
        print(f"Tool đang chọn: {first['tool_num']}. TCP hiện tại: {first['tcp'][:3]}")
        _save(path, data)

        if args.sockets_only:
            print("\nBỏ qua pivot (--sockets-only): TCP giữ như lần đo trước.")
        else:
            print(f"\n[1/3] PIVOT: đặt bi vào hốc {args.pivot_socket}, ép nhẹ (~2 N). Mỗi tư thế nghiêng khác nhau 10-40 độ,"
                  " bi KHÔNG rời hốc, KHÔNG mở gripper. Enter = ghi, 'u' = xoá lần ghi cuối, 'n' = sang bước sau.")
        while not args.sockets_only:
            k = _ask(f"  pivot #{len(data['pivot']) + 1} > ")
            if k == "q":
                return 1
            if k == "u" and data["pivot"]:
                data["pivot"].pop(); _save(path, data); continue
            if k == "n":
                if len(data["pivot"]) < 4:
                    print("  cần ít nhất 4 tư thế"); continue
                fit = _pivot_feedback(data["pivot"])
                if fit is not None and fit.rms_mm > datum.DatumLimits().pivot_rms_mm and _ask(
                        "  pivot CHƯA khớp. Vẫn sang bước sau? (gõ y để đồng ý, Enter để ở lại) > ") != "y":
                    continue
                break
            data["pivot"].append(_read(rpc, args.timeout)); _save(path, data)
            r = data["pivot"][-1]
            print(f"  ghi #{len(data['pivot'])}: flange {np.round(r['flange'][:3], 2).tolist()}, nghiêng {_tilt_deg(r):.1f}°")
            _pivot_feedback(data["pivot"])

        print(f"\n[2/3] HỐC: đặt bi vào S0, S1, S2 theo đúng thứ tự, bút gần thẳng đứng. Mỗi hốc ghi {args.repeats} lần"
              " (nhấc bi lên rồi đặt lại giữa các lần). Enter = ghi, 'u' = xoá lần cuối.")
        for rep in range(args.repeats):
            for s in datum.SOCKETS:
                while True:
                    k = _ask(f"  lần {rep + 1}, hốc {s} > ")
                    if k == "q":
                        return 1
                    if k == "u":
                        for ss in reversed(datum.SOCKETS):
                            if data["sockets"][ss]:
                                data["sockets"][ss].pop(); break
                        _save(path, data); print("  đã xoá lần ghi cuối (ghi lại hốc này)"); continue
                    data["sockets"][s].append(_read(rpc, args.timeout)); _save(path, data)
                    print(f"  TCP {np.round(data['sockets'][s][-1]['tcp'][:3], 3).tolist()}")
                    break

        print("\n[3/3] BÚT (tuỳ chọn): thay chốt bằng bút ở cùng vị trí gắn, hạ đầu bút vừa chạm mặt trên khối"
              " (lò xo CHƯA nén). Enter = ghi, 'n' = bỏ qua / kết thúc.")
        while True:
            k = _ask(f"  bút #{len(data['pen_top']) + 1} > ")
            if k in ("n", "q"):
                break
            data["pen_top"].append(_read(rpc, args.timeout)); _save(path, data)
            print(f"  TCP {np.round(data['pen_top'][-1]['tcp'][:3], 3).tolist()}")
    finally:
        try:
            bounded_call(rpc.CloseRPC, args.timeout)
        except Exception as exc:  # noqa: BLE001
            print(f"CloseRPC lỗi: {exc}")
    data["finished"] = datetime.now().isoformat(timespec="seconds")
    _save(path, data)
    print(f"\nĐã lưu: {path}\nTiếp: calibrate_block.py solve {path} --d01 .. --d02 .. --d12 ..")
    return 0


# ------------------------------------------------------------------ solve
def _flange_point(reading: dict[str, Any], tcp: list[float], conv: str) -> np.ndarray:
    f = reading["flange"]
    return datum.euler_to_matrix(*f[3:], conv=conv) @ np.asarray(tcp) + np.asarray(f[:3])


def solve(data: dict[str, Any], d01: float, d02: float, d12: float, limits: datum.DatumLimits,
          expected_tcp: float | None, sockets_from: str = "auto", pivot_from: dict[str, Any] | None = None) -> dict[str, Any]:
    """sockets_from: where the socket sphere centres come from.
    tcp     the controller's TCP pose (the active tool slot IS the sphere centre);
    flange  the flange pose + the pivot TCP (the sphere is mounted anywhere; the writing slot stays the pen's);
    auto    tcp when the active slot stood still during the pivot, flange otherwise.
    pivot_from: the pivot of an earlier solved file ({"tcp_mm", "convention"}) for a --sockets-only record in flange mode."""
    checks: list[datum.Check] = list(datum.check_caliper(d01, d02, d12, limits))
    report: dict[str, Any] = {"schema": "vhrs-block-solved/1", "source_started": data.get("started"),
                              "limits": asdict(limits)}
    flange_poses = [r["flange"] for r in data.get("pivot", [])]
    tcp_mm, conv, slot_still = None, None, None
    report["pivot"] = None                           # --sockets-only: the TCP stays the one measured before
    if flange_poses:
        ranked = datum.rank_conventions(flange_poses)
        best = ranked[0]
        tcp_mm, conv = best.tcp_mm, best.convention
        report["pivot"] = {"best": best.to_dict(), "convention_text": datum.convention_text(best.convention),
                           "ranking": [{"convention": r.convention, "rms_mm": r.rms_mm, "tcp_length_mm": r.tcp_length_mm}
                                       for r in ranked]}
        checks += datum.check_pivot(ranked, limits, expected_tcp, len(flange_poses))
        # The controller's active TCP during the pivot: still = that slot is the sphere centre.
        tcp_pts = np.array([r["tcp"][:3] for r in data["pivot"]], dtype=float)
        spread = float(np.max(np.linalg.norm(tcp_pts - tcp_pts.mean(axis=0), axis=1)))
        report["pivot"]["controller_tcp_spread_mm"] = spread
        slot_still = spread <= 2 * limits.pivot_rms_mm
    elif pivot_from:
        tcp_mm, conv = list(pivot_from["tcp_mm"]), pivot_from["convention"]
        report["pivot_from"] = {"tcp_mm": tcp_mm, "convention": conv}

    if sockets_from == "auto":
        sockets_from = "flange" if slot_still is False or (slot_still is None and tcp_mm is not None) else "tcp"
    if sockets_from == "flange" and tcp_mm is None:
        raise datum.DatumError("PIVOT_REQUIRED", "Tính hốc từ mặt bích cần TCP pivot: ghi pivot, hoặc --pivot-from <file .solved.json trước>.")
    report["sockets_from"] = sockets_from
    if sockets_from == "flange":
        # The sphere is mounted at any height: its TCP is not the pen's, so tcp_offset_mm says nothing; kept as information.
        info = [c for c in checks if c.name == "tcp_vs_expected_mm"]
        checks = [c for c in checks if c.name != "tcp_vs_expected_mm"]
        if info:
            report["pivot"]["tcp_vs_expected_info"] = vars(info[0])
    if slot_still is not None and sockets_from == "tcp":
        checks.append(datum.Check("controller_tcp_pivot_spread_mm", slot_still, round(report["pivot"]["controller_tcp_spread_mm"], 4),
                                  f"<= {2 * limits.pivot_rms_mm}",
                                  "TCP đang chọn trên controller phải đứng yên khi pivot; lớn = tool slot chưa phải tâm bi "
                                  "(dùng --sockets-from flange nếu bi gắn tuỳ ý)"))

    sockets = data.get("sockets", {})
    if not all(sockets.get(s) for s in datum.SOCKETS):
        raise datum.DatumError("SOCKETS_MISSING", "Thiếu số đo của S0, S1 hoặc S2.")
    centres, spreads, other = [], {}, []
    for s in datum.SOCKETS:
        tcp_pts = np.array([r["tcp"][:3] for r in sockets[s]], dtype=float)
        fl_pts = (np.array([_flange_point(r, tcp_mm, conv) for r in sockets[s]]) if tcp_mm is not None else None)
        pts = fl_pts if sockets_from == "flange" else tcp_pts
        centres.append(pts.mean(axis=0).tolist())
        spreads[s] = float(np.max(np.linalg.norm(pts - pts.mean(axis=0), axis=1))) if len(pts) > 1 else 0.0
        if fl_pts is not None:
            other.append((fl_pts.mean(axis=0) - tcp_pts.mean(axis=0)).tolist())
    report["sockets"] = {"centres_base_mm": dict(zip(datum.SOCKETS, centres)), "repeat_spread_mm": spreads}
    if other:
        report["sockets"]["sphere_minus_controller_tcp_mm"] = dict(zip(datum.SOCKETS, other))
    worst = max(spreads.values())
    if any(len(sockets[s]) > 1 for s in datum.SOCKETS):
        checks.append(datum.Check("socket_repeat_mm", worst <= limits.block_fit_rms_mm, round(worst, 4),
                                  f"<= {limits.block_fit_rms_mm}", "độ lặp lại khi đặt lại bi vào cùng hốc"))
    bf = datum.fit_block(centres, d01, d02, d12)
    report["block_frame"] = bf.to_dict()
    checks += datum.check_block(bf, limits)

    if data.get("pen_top"):
        pen = np.mean([r["tcp"][:3] for r in data["pen_top"]], axis=0).tolist()
        c = datum.pen_top_check(bf, pen, limits)
        report["pen_top"] = {"tip_base_mm": pen, "dz_mm": c.value}
        checks.append(c)
    report["checks"] = [vars(c) for c in checks]
    report["ok"] = all(c.ok for c in checks)
    return report


def _print_report(rep: dict[str, Any]) -> None:
    if rep["pivot"]:
        p = rep["pivot"]["best"]
        print(f"\nPIVOT  thứ tự Euler tốt nhất: {rep['pivot']['convention_text']}")
        for r in rep["pivot"]["ranking"]:
            print(f"   {r['convention']}: RMS {r['rms_mm']:.4f} mm, TCP dài {r['tcp_length_mm']:.3f} mm")
        print(f"   TCP (hệ mặt bích) {np.round(p['tcp_mm'], 3).tolist()}  dài {p['tcp_length_mm']:.3f} mm")
    else:
        print("\nPIVOT  bỏ qua (--sockets-only: TCP như lần đo trước)")
    bf = rep["block_frame"]
    print(f"KHỐI   gốc (base) {np.round(bf['translation_mm'], 3).tolist()}  rpy {np.round(bf['rpy_deg'], 3).tolist()}"
          f"  RMS {bf['rms_mm']:.4f} mm")
    for k, v in bf["distance_errors_mm"].items():
        print(f"   {k}: robot {bf['measured_distances_mm'][k]:.3f}  thước cặp {bf['caliper_distances_mm'][k]:.3f}  lệch {v:+.4f}")
    print("KIỂM TRA")
    for c in rep["checks"]:
        print(f"   [{'ĐẠT' if c['ok'] else 'KHÔNG'}] {c['name']}: {c['value']} ({c['limit']}) {c['note']}")
    print(f"=> {'ĐẠT' if rep['ok'] else 'KHÔNG ĐẠT: xem các dòng KHÔNG ở trên'}")


def _limits(args: argparse.Namespace) -> datum.DatumLimits:
    over = {k: getattr(args, k) for k in datum.DatumLimits.__dataclass_fields__ if getattr(args, k, None) is not None}
    return datum.DatumLimits(**over)


def _agent_tcp() -> float | None:
    """fairino.tcp_offset_mm of agent.json (the pen TCP length the agent checks), if set; only that key is read."""
    try:
        cfg = json.loads((ROOT / "agent.json").read_text(encoding="utf-8"))
        v = (cfg.get("fairino") or {}).get("tcp_offset_mm")
        return float(v) if v is not None else None
    except (OSError, ValueError):
        return None


def cmd_solve(args: argparse.Namespace) -> int:
    path = Path(args.file)
    data = json.loads(path.read_text(encoding="utf-8"))
    pivot_from = None
    if args.pivot_from:
        prev = json.loads(Path(args.pivot_from).read_text(encoding="utf-8"))
        if not prev.get("ok") or not prev.get("pivot"):
            raise SystemExit(f"{args.pivot_from}: không có pivot ĐẠT để dùng lại.")
        pivot_from = {"tcp_mm": prev["pivot"]["best"]["tcp_mm"], "convention": prev["pivot"]["best"]["convention"]}
    rep = solve(data, args.d01, args.d02, args.d12, _limits(args), None if args.no_tcp_compare else (args.expected_tcp or _agent_tcp()),
                args.sockets_from, pivot_from)
    out = path.with_name(path.stem + ".solved.json")
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _print_report(rep)
    print(f"Đã lưu: {out}")
    return 0 if rep["ok"] else 2


# ------------------------------------------------------------------ corners / transfer
def _load_block(path: str) -> datum.BlockFrame:
    rep = json.loads(Path(path).read_text(encoding="utf-8"))
    if not rep.get("ok"):
        raise SystemExit(f"{path}: lần đo khối KHÔNG ĐẠT, không dùng để quy đổi góc giấy.")
    return datum.block_from_dict(rep["block_frame"])


def cmd_corners(args: argparse.Namespace) -> int:
    bf = _load_block(args.solved)
    cal = json.loads(Path(args.calibration).read_text(encoding="utf-8"))
    pts = cal["probe_points"]
    if len(pts) < 4:
        raise SystemExit("Cần ít nhất 4 góc P0..P3 trong probe_points.")
    out = {"schema": "vhrs-corners-block/1", "block_solved": str(args.solved), "sheet": args.sheet,
           "points_block": datum.corners_to_block(bf, pts)}
    dst = Path(args.out) if args.out else RUNS / f"corners_block_{args.sheet or 'sheet'}.json"
    _save(dst, out)
    print(f"Góc giấy theo hệ khối: {np.round(out['points_block'], 3).tolist()}\nĐã lưu: {dst}")
    return 0


CORNER_NAMES = ("P0 góc trên-trái", "P1 góc trên-phải", "P2 góc dưới-trái", "P3 góc dưới-phải")


def cmd_corners_record(args: argparse.Namespace) -> int:
    """Read only: the pen tip set lightly on P0..P3 of the clamped sheet; saved in the block frame of `solved`."""
    from inspect_robot import bounded_call
    from vhrs_agent.fairino_robot import load_sdk
    bf = _load_block(args.solved)
    print("ĐỌC-THÔI: bạn tự jog. Đặt đầu bút chạm nhẹ từng góc (lò xo chưa nén). Enter = ghi, 'q' = huỷ.", flush=True)
    sdk = load_sdk()
    rpc = bounded_call(lambda: sdk.RPC(str(args.ip)), args.timeout)
    pts: list[list[float]] = []
    try:
        for name in CORNER_NAMES:
            if _ask(f"  {name} > ") == "q":
                return 1
            pts.append(_read(rpc, args.timeout)["tcp"][:3])
            print(f"  TCP {np.round(pts[-1], 3).tolist()}")
    finally:
        try:
            bounded_call(rpc.CloseRPC, args.timeout)
        except Exception as exc:  # noqa: BLE001
            print(f"CloseRPC lỗi: {exc}")
    base = [{"x": p[0], "y": p[1], "z": p[2]} for p in pts]
    out = {"schema": "vhrs-corners-block/1", "block_solved": str(args.solved), "sheet": args.sheet,
           "points_base_at_measure": base, "points_block": datum.corners_to_block(bf, base)}
    w, h = math.dist(pts[0], pts[1]), math.dist(pts[0], pts[2])
    print(f"P0-P1 = {w:.2f} mm, P0-P2 = {h:.2f} mm (phải khớp khổ {args.sheet} trong 10 mm, nếu không REAL từ chối)")
    dst = Path(args.out) if args.out else RUNS / f"corners_block_{args.sheet}.json"
    _save(dst, out)
    print(f"Đã lưu: {dst}")
    return 0


def cmd_transfer(args: argparse.Namespace) -> int:
    corners = json.loads(Path(args.corners).read_text(encoding="utf-8"))
    bf = _load_block(args.solved)
    body = json.loads(Path(args.template).read_text(encoding="utf-8"))
    body["probe_points"] = datum.corners_to_base(bf, corners["points_block"])
    body["_block_note"] = f"probe_points tính từ {args.corners} và lần đo khối {args.solved}"
    _save(Path(args.out), body)
    print(f"Góc giấy (base): {body['probe_points']}\nĐã lưu: {args.out} -> nạp ở bước Hiệu chuẩn của job (chế độ file).")
    return 0


# ------------------------------------------------------------------ demo (synthetic, no robot)
def synthetic(seed: int = 7, noise: float = 0.02, conv: str = "zyx", tcp=(0.4, -0.3, 260.63),
              block_t=(420.0, -180.0, 95.0), block_rpy=(0.3, -0.2, 12.0), slot_tcp=None
              ) -> tuple[dict[str, Any], tuple[float, float, float]]:
    """Synthetic record. `tcp` = the sphere centre; `slot_tcp` = the controller's active tool slot when it is NOT the sphere
    (sphere mounted at any height: the readings' `tcp` then follow that slot)."""
    rng = np.random.default_rng(seed)
    d01, d02, d12 = 80.004, 79.997, 113.140
    model = datum.block_model(d01, d02, d12)
    rb = datum.euler_to_matrix(*block_rpy, conv="zyx")
    centres = model @ rb.T + np.asarray(block_t)

    def reading(centre: np.ndarray, tilt: tuple[float, float, float]) -> dict[str, Any]:
        rx, ry, rz = 180.0 + tilt[0], tilt[1], tilt[2]
        r = datum.euler_to_matrix(rx, ry, rz, conv=conv)
        tip = centre + rng.normal(0, noise, 3)
        flange = tip - r @ np.asarray(tcp)
        shown = tip if slot_tcp is None else flange + r @ np.asarray(slot_tcp)
        return {"flange": [*flange.tolist(), rx, ry, rz], "tcp": [*shown.tolist(), rx, ry, rz], "joints": [0] * 6, "tool_num": 1}

    tilts = [(0, 0, 0), (25, 0, 30), (-25, 5, -40), (5, 30, 90), (-10, -30, 160), (20, 20, -120)]
    data = {"schema": "vhrs-block/1", "pivot": [reading(centres[0], t) for t in tilts],
            "sockets": {s: [reading(centres[i], (0, 0, 0)) for _ in range(2)] for i, s in enumerate(datum.SOCKETS)},
            "pen_top": [reading(model[0] @ rb.T + np.asarray(block_t) + rb @ np.array([0, -15.0, datum.TOP_Z - datum.SPHERE_Z]),
                                (0, 0, 0))]}
    return data, (d01, d02, d12)


def cmd_demo(args: argparse.Namespace) -> int:
    data, (d01, d02, d12) = synthetic()
    rep = solve(data, d01, d02, d12, datum.DatumLimits(), datum.MEASURED_TCP_MM)
    print("DỮ LIỆU GIẢ (không có robot): TCP thật (0.4, -0.3, 260.63), thứ tự zyx, nhiễu 0,02 mm")
    _print_report(rep)
    return 0 if rep["ok"] else 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record", help="ghi pose (chỉ đọc)")
    r.add_argument("--ip", type=ipaddress.IPv4Address, default="192.168.58.2")
    r.add_argument("--timeout", type=float, default=5.0)
    r.add_argument("--pivot-socket", choices=datum.SOCKETS, default="S0")
    r.add_argument("--repeats", type=int, default=2, help="số lần đặt bi vào mỗi hốc")
    r.add_argument("--out")
    r.add_argument("--note")
    r.add_argument("--sockets-only", action="store_true", help="dời bàn / đổi bút: chỉ đo 3 hốc (+ bút), không pivot")
    s = sub.add_parser("solve", help="tính TCP, hệ khối, kiểm tra")
    s.add_argument("file")
    for k in ("d01", "d02", "d12"):
        s.add_argument(f"--{k}", type=float, required=True, help="khoảng cách tâm hốc đo bằng thước cặp (mm)")
    s.add_argument("--expected-tcp", type=float, default=None, help="mặc định: fairino.tcp_offset_mm trong agent.json")
    s.add_argument("--no-tcp-compare", action="store_true", help="bỏ so chiều dài TCP pivot")
    s.add_argument("--sockets-from", choices=("auto", "tcp", "flange"), default="auto",
                   help="tâm hốc lấy từ TCP controller, hay từ mặt bích + TCP pivot (bi gắn tuỳ ý)")
    s.add_argument("--pivot-from", help="file .solved.json có pivot ĐẠT, cho lần đo --sockets-only ở chế độ flange")
    for k, v in datum.DatumLimits.__dataclass_fields__.items():
        s.add_argument(f"--{k.replace('_', '-')}", dest=k, type=type(v.default), default=None, help=argparse.SUPPRESS)
    c = sub.add_parser("corners", help="góc giấy (base) -> hệ khối")
    c.add_argument("solved"); c.add_argument("--calibration", required=True); c.add_argument("--sheet"); c.add_argument("--out")
    cr = sub.add_parser("corners-record", help="chạm 4 góc giấy bằng bút (chỉ đọc) -> lưu theo hệ khối")
    cr.add_argument("solved"); cr.add_argument("--sheet", required=True, help="A4 / A5 / A6 / WxH")
    cr.add_argument("--ip", type=ipaddress.IPv4Address, default="192.168.58.2")
    cr.add_argument("--timeout", type=float, default=5.0); cr.add_argument("--out")
    t = sub.add_parser("transfer", help="góc theo hệ khối + lần đo khối mới -> file hiệu chuẩn job")
    t.add_argument("corners"); t.add_argument("solved"); t.add_argument("--template", required=True); t.add_argument("--out", required=True)
    sub.add_parser("demo", help="chạy trên dữ liệu giả")
    args = ap.parse_args(argv)
    try:
        return {"record": record, "solve": cmd_solve, "corners": cmd_corners, "corners-record": cmd_corners_record, "transfer": cmd_transfer, "demo": cmd_demo}[args.cmd](args)
    except datum.DatumError as e:
        print(f"{e.code}: {e.message}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
