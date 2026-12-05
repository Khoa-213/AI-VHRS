"""Block datum calibration (vhrs_agent/datum.py, scripts/calibrate_block.py) on synthetic poses. No robot."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

from vhrs_agent import datum

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import calibrate_block as cb  # noqa: E402


def _names(checks):
    return {c["name"]: c for c in checks}


def test_euler_roundtrip_and_orders_differ():
    m = datum.euler_to_matrix(170.0, 12.0, -35.0)
    assert np.allclose(m @ m.T, np.eye(3)) and math.isclose(np.linalg.det(m), 1.0)
    assert np.allclose(datum.matrix_to_euler(m), (170.0, 12.0, -35.0))
    mats = [datum.euler_to_matrix(170.0, 12.0, -35.0, c) for c in datum.CONVENTIONS]
    assert all(not np.allclose(a, b) for i, a in enumerate(mats) for b in mats[i + 1:])


@pytest.mark.parametrize("conv", datum.CONVENTIONS)
def test_pivot_finds_tcp_and_euler_order(conv):
    data, d = cb.synthetic(conv=conv, noise=0.02)
    ranked = datum.rank_conventions([r["flange"] for r in data["pivot"]])
    assert ranked[0].convention == conv
    assert np.allclose(ranked[0].tcp_mm, (0.4, -0.3, 260.63), atol=0.1)
    assert ranked[0].rms_mm < 0.05 and ranked[1].rms_mm > 10 * ranked[0].rms_mm


def test_block_frame_recovered_and_corners_round_trip():
    data, (d01, d02, d12) = cb.synthetic(noise=0.0)
    rep = cb.solve(data, d01, d02, d12, datum.DatumLimits(), datum.MEASURED_TCP_MM)
    assert rep["ok"], [c for c in rep["checks"] if not c["ok"]]
    bf = datum.block_from_dict(rep["block_frame"])
    assert np.allclose(bf.translation_mm, (420.0, -180.0, 95.0), atol=1e-6)
    assert np.allclose(bf.rpy_deg, (0.3, -0.2, 12.0), atol=1e-6)
    corners = [{"x": 500.0, "y": -100.0, "z": 96.0}, {"x": 710.0, "y": -100.0, "z": 96.2},
               {"x": 500.0, "y": 197.0, "z": 96.1}, {"x": 710.0, "y": 197.0, "z": 96.3}]
    back = datum.corners_to_base(bf, datum.corners_to_block(bf, corners))
    assert all(math.isclose(a[k], b[k], abs_tol=1e-3) for a, b in zip(corners, back) for k in "xyz")


def test_table_moved_only_block_measured_again():
    """Corners stored in the block frame follow the block: moving the whole table needs no new paper probe."""
    data1, d = cb.synthetic(noise=0.0)
    data2, _ = cb.synthetic(noise=0.0, block_t=(380.0, -150.0, 95.4), block_rpy=(0.1, 0.2, -7.0))
    bf1 = datum.block_from_dict(cb.solve(data1, *d, datum.DatumLimits(), None)["block_frame"])
    bf2 = datum.block_from_dict(cb.solve(data2, *d, datum.DatumLimits(), None)["block_frame"])
    corners_block = [[140.0, 40.0, 18.1], [350.0, 40.0, 18.1], [140.0, 337.0, 18.1], [350.0, 337.0, 18.1]]
    truth2 = bf2.to_base(corners_block)
    moved = datum.corners_to_block(bf1, datum.corners_to_base(bf1, corners_block))
    assert np.allclose(np.array([[p["x"], p["y"], p["z"]] for p in datum.corners_to_base(bf2, moved)]), truth2, atol=2e-3)


def test_wrong_socket_order_and_bad_caliper_refused():
    data, (d01, d02, d12) = cb.synthetic(noise=0.0)
    s = data["sockets"]
    s["S1"], s["S2"] = s["S2"], s["S1"]                  # S2 measured where S1 should be
    rep = cb.solve(data, d01, d02, d12, datum.DatumLimits(), None)
    assert not rep["ok"]
    c = _names(rep["checks"])
    assert not c["block_fit_rms_mm"]["ok"] or not c["block_normal_up"]["ok"]
    with pytest.raises(datum.DatumError):
        datum.block_model(80.0, 80.0, 170.0)               # not a triangle
    assert not _names([vars(x) for x in datum.check_caliper(80.0, 80.0, 131.37)])["caliper_S1-S2"]["ok"]


def test_pivot_without_tilt_is_flagged():
    data, d = cb.synthetic(noise=0.02)
    for r in data["pivot"]:                               # turn about the pin axis only
        r["flange"][3], r["flange"][4] = 180.0, 0.0
    ranked = datum.rank_conventions([r["flange"] for r in data["pivot"]])
    c = {x.name: x for x in datum.check_pivot(ranked)}
    assert not c["pivot_tilt_spread_deg"].ok


def test_pen_top_detects_compressed_spring():
    data, d = cb.synthetic(noise=0.0)
    data["pen_top"][0]["tcp"][2] -= 0.8                   # pen tip 0.8 mm too low (spring pressed)
    rep = cb.solve(data, *d, datum.DatumLimits(), None)
    c = _names(rep["checks"])["pen_top_dz_mm"]
    assert not c["ok"] and c["value"] == pytest.approx(-0.8, abs=0.01)


def test_cli_solve_corners_transfer(tmp_path):
    data, (d01, d02, d12) = cb.synthetic(noise=0.0)
    raw = tmp_path / "block_1.json"
    raw.write_text(json.dumps(data), encoding="utf-8")
    assert cb.main(["solve", str(raw), "--d01", str(d01), "--d02", str(d02), "--d12", str(d12), "--expected-tcp", "260.63"]) == 0
    solved = tmp_path / "block_1.solved.json"
    cal = tmp_path / "calibration.json"
    corners = [{"x": 500.0, "y": -100.0, "z": 96.0}, {"x": 710.0, "y": -100.0, "z": 96.0},
               {"x": 500.0, "y": 197.0, "z": 96.0}, {"x": 710.0, "y": 197.0, "z": 96.0}]
    cal.write_text(json.dumps({"checklist": {}, "probe_points": corners, "frame_transform": {"schema": "vhrs-motion/1"}}),
                   encoding="utf-8")
    cfile = tmp_path / "corners.json"
    assert cb.main(["corners", str(solved), "--calibration", str(cal), "--sheet", "A4", "--out", str(cfile)]) == 0
    out = tmp_path / "calibration.block.json"
    assert cb.main(["transfer", str(cfile), str(solved), "--template", str(cal), "--out", str(out)]) == 0
    body = json.loads(out.read_text(encoding="utf-8"))
    assert body["frame_transform"] == {"schema": "vhrs-motion/1"}
    assert all(math.isclose(a[k], b[k], abs_tol=1e-3) for a, b in zip(corners, body["probe_points"]) for k in "xyz")


class _ReadOnlyRPC:
    """Fake SDK: answers the read calls; any other attribute (motion, enable, I/O, config) fails the test."""
    ALLOWED = {"GetActualTCPNum", "GetActualToolFlangePose", "GetActualTCPPose", "GetActualJointPosDegree", "CloseRPC"}

    def __init__(self, packets_late: int = 0):
        self.n = 0
        # the real SDK holds the structure TYPE until the first realtime packet arrives
        self.late = packets_late
        self.__dict__["robot_state_pkg"] = type("Uninitialised", (), {}) if packets_late else object()

    def __getattribute__(self, name):
        if name == "robot_state_pkg":
            d = object.__getattribute__(self, "__dict__")
            if d["late"] > 0:
                d["late"] -= 1
                if d["late"] == 0:
                    d["robot_state_pkg"] = object()
            return d["robot_state_pkg"]
        return object.__getattribute__(self, name)

    def __getattr__(self, name):
        if name not in self.ALLOWED:
            raise AssertionError(f"record called {name}: not read only")
        def call():
            self.n += 1
            if name == "GetActualTCPNum":
                return (0, 1)
            if name == "CloseRPC":
                return 0
            return (0, [400.0 + self.n * 0.01, -100.0, 120.0, 180.0, 0.0, float(self.n % 90)])
        return call


def test_record_is_read_only(tmp_path, monkeypatch):
    import vhrs_agent.fairino_robot as fr
    rpc = _ReadOnlyRPC()
    monkeypatch.setattr(fr, "load_sdk", lambda: type("SDK", (), {"RPC": staticmethod(lambda ip: rpc)}))
    answers = iter([""] * 4 + ["n"] + [""] * 3 + ["n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    out = tmp_path / "rec.json"
    assert cb.main(["record", "--repeats", "1", "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data["pivot"]) == 4 and all(len(data["sockets"][s]) == 1 for s in datum.SOCKETS)
    assert data["tool_num_at_start"] == 1 and "finished" in data


def test_sockets_only_after_table_moved(tmp_path, monkeypatch):
    data, d = cb.synthetic(noise=0.0, block_t=(380.0, -150.0, 95.4))
    data["pivot"] = []
    rep = cb.solve(data, *d, datum.DatumLimits(), datum.MEASURED_TCP_MM)
    assert rep["ok"] and rep["pivot"] is None
    assert np.allclose(rep["block_frame"]["translation_mm"], (380.0, -150.0, 95.4), atol=1e-6)
    import vhrs_agent.fairino_robot as fr
    rpc = _ReadOnlyRPC()
    monkeypatch.setattr(fr, "load_sdk", lambda: type("SDK", (), {"RPC": staticmethod(lambda ip: rpc)}))
    answers = iter([""] * 3 + ["n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    out = tmp_path / "rec.json"
    assert cb.main(["record", "--sockets-only", "--repeats", "1", "--out", str(out)]) == 0
    rec = json.loads(out.read_text(encoding="utf-8"))
    assert rec["pivot"] == [] and rec["sockets_only"] is True


def test_corners_record_read_only(tmp_path, monkeypatch):
    data, d = cb.synthetic(noise=0.0)
    raw = tmp_path / "b.json"
    raw.write_text(json.dumps(data), encoding="utf-8")
    assert cb.main(["solve", str(raw), "--d01", str(d[0]), "--d02", str(d[1]), "--d12", str(d[2]), "--expected-tcp", "260.63"]) == 0
    import vhrs_agent.fairino_robot as fr
    rpc = _ReadOnlyRPC()
    monkeypatch.setattr(fr, "load_sdk", lambda: type("SDK", (), {"RPC": staticmethod(lambda ip: rpc)}))
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    out = tmp_path / "c.json"
    assert cb.main(["corners-record", str(tmp_path / "b.solved.json"), "--sheet", "A4", "--out", str(out)]) == 0
    c = json.loads(out.read_text(encoding="utf-8"))
    assert len(c["points_block"]) == 4 and c["sheet"] == "A4"


def test_sphere_mounted_anywhere_uses_flange_and_pivot_tcp(tmp_path):
    """The sphere sits 35 mm above the pen tip; the controller slot stays the pen's (260.63). The block frame must still be
    exact: socket centres come from flange + pivot TCP, not from the slot."""
    data, d = cb.synthetic(noise=0.0, tcp=(0.4, -0.3, 225.63), slot_tcp=(0.0, 0.0, 260.63))
    data["pen_top"] = []
    rep = cb.solve(data, *d, datum.DatumLimits(), None)
    assert rep["sockets_from"] == "flange" and rep["ok"], [c for c in rep["checks"] if not c["ok"]]
    assert np.allclose(rep["block_frame"]["translation_mm"], (420.0, -180.0, 95.0), atol=1e-6)
    forced = cb.solve(data, *d, datum.DatumLimits(), None, sockets_from="tcp")
    assert not forced["ok"]                               # the slot is not the sphere: refused, not silently wrong
    # later: table moved, sockets only, pivot reused from the first solved file
    raw = tmp_path / "b1.json"
    raw.write_text(json.dumps(data), encoding="utf-8")
    assert cb.main(["solve", str(raw), "--d01", str(d[0]), "--d02", str(d[1]), "--d12", str(d[2]), "--expected-tcp", "260.63"]) == 0
    moved, _ = cb.synthetic(noise=0.0, tcp=(0.4, -0.3, 225.63), slot_tcp=(0.0, 0.0, 260.63), block_t=(380.0, -150.0, 95.4))
    moved["pivot"], moved["pen_top"] = [], []
    raw2 = tmp_path / "b2.json"
    raw2.write_text(json.dumps(moved), encoding="utf-8")
    assert cb.main(["solve", str(raw2), "--d01", str(d[0]), "--d02", str(d[1]), "--d12", str(d[2]),
                    "--expected-tcp", "260.63", "--pivot-from", str(tmp_path / "b1.solved.json")]) == 0
    rep2 = json.loads((tmp_path / "b2.solved.json").read_text(encoding="utf-8"))
    assert rep2["sockets_from"] == "flange"
    assert np.allclose(rep2["block_frame"]["translation_mm"], (380.0, -150.0, 95.4), atol=1e-6)


def test_record_waits_for_the_first_state_packet(tmp_path, monkeypatch):
    """Real FR3 2026-12-04: reading right after connecting failed with '_ctypes.CField' object is not subscriptable."""
    import vhrs_agent.fairino_robot as fr
    rpc = _ReadOnlyRPC(packets_late=3)
    monkeypatch.setattr(fr, "load_sdk", lambda: type("SDK", (), {"RPC": staticmethod(lambda ip: rpc)}))
    answers = iter([""] * 4 + ["n"] + [""] * 3 + ["n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    out = tmp_path / "rec.json"
    assert cb.main(["record", "--repeats", "1", "--out", str(out)]) == 0


def test_no_state_packet_gives_a_clear_error():
    rpc = _ReadOnlyRPC(packets_late=10 ** 9)
    with pytest.raises(RuntimeError, match="gói trạng thái"):
        cb._read(rpc, 0.2)
