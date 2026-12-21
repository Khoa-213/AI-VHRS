"""Hall sensor over ESP32 (protocol 2): frames, calibration profile, the serial reader, the watching thread, the runner.

No hardware. The "device" is hall_sim.FakeEsp32 or lines fed by hand; the robot is a software robot. Every number is a
TEST FIXTURE. Passing proves the software rules; it says nothing about a real force, a real stop time or a real gripper.
"""
import csv
import threading
import time

import numpy as np
import pytest

from vhrs_agent import hall_sim
from vhrs_agent.force_watch import CalibrationSession, ForceRecorder, ForceStats, ForceWatch, HallStation
from vhrs_agent.gripper import (FLAG_INVALID, FLAG_SATURATED, FLAG_TOUCH, FLAG_UNCAL, CalibrationError, CalibrationProfile, FrameError,
                                ForceLimits, SafetyMonitor, Sample, SerialGripper, build_profile, classify, encode, parse_hello,
                                parse_raw)
from vhrs_agent.port import StopRequested
from vhrs_agent.sim import SimRobot

from test_runner import LIMITS, START, run, runner

DEV = "esp32-A1B2C3"
PROFILE = CalibrationProfile(DEV, ((0.50, 0.0), (0.60, 1000.0), (0.70, 2500.0), (0.80, 4500.0)), 0.002)


def raw(seq, signal, t_ms=None, flags=0):
    return hall_sim.frame(seq, seq * 10 if t_ms is None else t_ms, signal, flags)


def reader(profile=PROFILE, expected=None, clock=None, **kw):
    g = SerialGripper("COM-test", profile=profile, expected_device=expected, clock=clock or time.monotonic, start=False, **kw)
    g.state = "CONNECTING"                                     # as if the port had just been opened
    return g


# ---------------------------------------------------------------- frames
def test_raw_and_hello_frames_parse_and_reject_garbage():
    r = parse_raw(encode("R,7,1234,13200,26400,0"))
    assert (r.seq, r.t_ms, r.a0, r.a1, r.flags) == (7, 1234, 13200, 26400, 0) and r.signal == 0.5
    h = parse_hello(encode(f"H,2,{DEV},1.0.0,100,99"))
    assert (h.proto, h.device_id, h.firmware, h.rate_hz, h.boot_id) == (2, DEV, "1.0.0", 100, 99)
    for bad in ("$R,1,2,3*00", encode("R,1,2,x,4,0"), encode("H,2,,1.0.0,100,1"), "R,1,2,3,4,0"):
        with pytest.raises(FrameError):
            parse_raw(bad) if "R," in bad else parse_hello(bad)


def test_an_unreadable_adc_sample_or_a_bad_supply_has_no_signal():
    assert parse_raw(encode("R,1,10,0,0,1")).signal is None                  # ADC read failed
    assert parse_raw(encode("R,1,10,13200,20000,4")).signal is None          # supply out of range: the ratio is not trusted
    assert parse_raw(encode("R,1,10,13200,0,0")).signal is None


# ---------------------------------------------------------------- calibration profile
def test_profile_interpolates_and_never_extrapolates():
    assert PROFILE.convert(0.55) == (pytest.approx(500.0), 0)
    assert PROFILE.convert(0.499) == (0.0, 0)                                # inside the rest noise: no force
    assert PROFILE.convert(0.49) == (None, FLAG_INVALID)                     # far past the rest point: magnet or sensor moved
    assert PROFILE.convert(0.81) == (None, FLAG_SATURATED)                   # past the largest calibrated force
    falling = CalibrationProfile(DEV, ((0.50, 0.0), (0.40, 1000.0), (0.30, 2500.0)), 0.002)   # magnet the other way round
    assert falling.convert(0.45) == (pytest.approx(500.0), 0) and falling.convert(0.501) == (0.0, 0)
    assert falling.convert(0.29) == (None, FLAG_SATURATED) and falling.convert(0.52) == (None, FLAG_INVALID)


@pytest.mark.parametrize("points", [((0.5, 0.0),), ((0.5, 0.0), (0.5, 100.0)), ((0.5, 0.0), (0.6, 900.0), (0.7, 800.0)),
                                    ((0.5, 100.0), (0.6, 900.0))])
def test_a_profile_that_is_not_monotonic_or_has_no_rest_point_is_refused(points):
    with pytest.raises(CalibrationError):
        CalibrationProfile(DEV, points, 0.002)


def test_profile_version_changes_with_the_table_and_survives_a_round_trip(tmp_path):
    other = CalibrationProfile(DEV, ((0.50, 0.0), (0.60, 1100.0)), 0.002)
    assert PROFILE.version != other.version and len(PROFILE.version) == 12
    again = CalibrationProfile.from_dict(PROFILE.as_dict())
    assert again.version == PROFILE.version and again.points == PROFILE.points
    assert CalibrationProfile.load(tmp_path / "none.json") is None
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    with pytest.raises(CalibrationError):
        CalibrationProfile.load(tmp_path / "bad.json")


def _levels(noise=0.0, check_error=0.0):
    sig = {500.0: 0.55, 1000.0: 0.60, 2000.0: 0.6667}
    out = []
    for f, s in sig.items():
        out.append({"force_mn": f, "signals": [s - noise, s, s + noise], "direction": "load"})
        out.append({"force_mn": f, "signals": [s, s + noise], "direction": "unload"})
    out.append({"force_mn": 750.0, "signals": [0.575 + check_error], "check": True})
    return out


def test_build_profile_needs_real_measurements_not_a_button():
    rest = [0.5 + 0.0002 * (i % 3 - 1) for i in range(20)]
    profile, q = build_profile(DEV, rest, _levels(), {"reference": "test fixture"})
    assert q["levels"] == 3 and q["check_points"] == 1 and q["max_error_mn"] < 1.0 and q["hysteresis_mn"] == 0.0
    assert profile.meta["quality"] == q and profile.rest_noise == pytest.approx(0.0004)
    with pytest.raises(CalibrationError, match="10 mẫu"):
        build_profile(DEV, rest[:5], _levels())
    with pytest.raises(CalibrationError, match="3 mức"):
        build_profile(DEV, rest, _levels()[:4] + _levels()[-1:])
    with pytest.raises(CalibrationError, match="2 lần"):
        build_profile(DEV, rest, [lv for i, lv in enumerate(_levels()) if i != 1])
    with pytest.raises(CalibrationError, match="kiểm tra độc lập"):
        build_profile(DEV, rest, _levels()[:-1])
    with pytest.raises(CalibrationError) as bad:
        build_profile(DEV, rest, _levels(check_error=0.02))                  # the check point is 0.2 N off the table
    assert bad.value.code == "CALIBRATION_FAILED"


# ---------------------------------------------------------------- the serial reader
def test_reader_waits_for_identity_then_converts_with_the_profile():
    g = reader()
    g.feed(raw(1, 0.55))
    assert g.latest() is None                                                # nobody said who this is yet
    g.feed(hall_sim.hello(DEV))
    g.feed(raw(2, 0.55))
    s = g.latest()
    assert s.force_n == 0.5 and s.force_known and s.signal == pytest.approx(0.55, abs=1e-4)
    assert g.status()["calibration"] == "VALID" and g.status()["device_id"] == DEV


def test_reader_never_calls_a_raw_signal_newtons_without_a_matching_profile():
    g = reader(profile=None)
    g.feed(hall_sim.hello(DEV))
    g.feed(raw(1, 0.55))
    s = g.latest()
    assert s.flags & FLAG_UNCAL and not s.force_known and g.status()["force_n"] is None and g.status()["signal"] is not None
    assert g.status()["calibration"] == "CALIBRATION_REQUIRED"
    other = reader(profile=PROFILE)
    other.feed(hall_sim.hello("esp32-OTHER1"))                               # the profile was measured on another device
    other.feed(raw(1, 0.55))
    assert other.latest().flags & FLAG_UNCAL and other.status()["calibration"] == "CALIBRATION_INVALID"


def test_reader_refuses_the_wrong_device_and_an_old_protocol():
    g = reader(expected="esp32-ROBOTA")
    g.feed(hall_sim.hello("esp32-ROBOTB"))
    g.feed(raw(1, 0.55))
    assert g.state == "WRONG_DEVICE" and g.latest() is None and "esp32-ROBOTA" in g.error
    old = reader()
    old.feed(hall_sim.hello(DEV, proto=1))
    old.feed(raw(1, 0.55))
    assert old.state == "UNSUPPORTED" and old.latest() is None


def test_reader_drops_duplicates_and_out_of_order_and_counts_missing_and_corrupt():
    g = reader()
    g.feed(hall_sim.hello(DEV))
    for line in (raw(1, 0.55), raw(1, 0.60), raw(2, 0.56), raw(6, 0.57), raw(4, 0.70), "$R,7,70,1,2,0*00\n", "noise\n"):
        g.feed(line)
    assert g.latest().seq == 6 and g.latest().force_n == pytest.approx(0.7)
    assert g.stats["duplicates"] == 2 and g.stats["dropped"] == 3 and g.stats["bad_lines"] == 2 and g.stats["frames"] == 3


def test_a_restarted_esp32_is_recognised_and_its_old_sample_is_not_kept():
    g = reader()
    g.feed(hall_sim.hello(DEV, boot_id=1))
    g.feed(raw(900, 0.60))
    g.feed(hall_sim.hello(DEV, boot_id=2))
    assert g.latest() is None and g.stats["restarts"] == 1
    g.feed(raw(0, 0.55))                                                     # sequence starts again: accepted, not "older"
    assert g.latest().seq == 0 and g.stats["duplicates"] == 0


def test_a_backlog_read_in_one_go_is_not_taken_for_fresh_data():
    now = [100.0]
    g = reader(clock=lambda: now[0])
    g.feed(hall_sim.hello(DEV))
    g.feed(raw(1, 0.55, t_ms=1000))                                          # arrives on time
    now[0] = 100.5                                                           # the reader was stuck for half a second...
    g.feed(raw(2, 0.55, t_ms=1010))                                          # ...then reads a frame measured 10 ms after the first
    assert now[0] - g.latest().rx_time == pytest.approx(0.49)                # known to be old, so the 100 ms rule fires
    assert SafetyMonitor(LIMITS, lambda: now[0]).evaluate(g.latest(), writing=False).code == "SENSOR_LOST"


def test_reader_reconnects_after_the_cable_is_pulled_and_never_replays():
    opened = []

    def opener(_port, _baud):
        opened.append(hall_sim.FakeEsp32("rest" if opened else "disconnect", sleep=lambda s: None))
        return opened[-1]

    g = SerialGripper("COM-test", profile=None, opener=opener, start=False)
    g.step()
    assert g.state == "CONNECTING"
    opened[0].t0 -= 10                                                       # 10 s later the device is gone
    for _ in range(4):                                                       # the hellos, then the read that fails
        if g.state != "DISCONNECTED":
            g.step()
    assert g.state == "DISCONNECTED" and g.latest() is None and g.stats["reconnects"] == 1
    g.step()                                                                 # a new port
    for _ in range(3):
        g.step()
    assert g.state == "CONNECTED" and len(opened) == 2 and g.latest() is not None


# ---------------------------------------------------------------- monitor: states and the warning level
def S(force_mn, flags=FLAG_TOUCH, seq=1, rx=0.0):
    return Sample(seq, 0, 0, force_mn, flags, rx)


def test_classify_depends_on_the_motion_phase_and_never_invents_a_force():
    kw = dict(now=0.0)
    assert classify(S(50, 0), LIMITS, phase="travel", **kw) == "NO_CONTACT"
    assert classify(S(50, 0), LIMITS, phase="write", **kw) == "LOW_FORCE"
    assert classify(S(1000), LIMITS, phase="write", **kw) == "NORMAL"
    assert classify(S(2000), LIMITS, phase="write", **kw) == "HIGH_FORCE"
    assert classify(S(4100), LIMITS, phase="write", **kw) == "CRITICAL_FORCE"
    assert classify(S(0, FLAG_UNCAL), LIMITS, phase="write", **kw) == "CALIBRATION_REQUIRED"
    assert classify(S(0, FLAG_INVALID), LIMITS, phase="write", **kw) == "SENSOR_INVALID"
    assert classify(S(0, FLAG_SATURATED), LIMITS, phase="write", **kw) == "SENSOR_SATURATED"
    assert classify(S(1000, rx=-1.0), LIMITS, phase="write", **kw) == "SENSOR_STALE"
    assert classify(None, LIMITS, phase="write", **kw) == "UNKNOWN"
    assert classify(None, LIMITS, phase="write", connected=False, **kw) == "SENSOR_LOST"


def test_force_above_the_writing_band_warns_once_and_the_hard_limit_is_never_delayed():
    now = [0.0]
    m = SafetyMonitor(LIMITS, lambda: now[0])
    assert m.evaluate(S(2000, rx=0.0), writing=True) is None                 # above F_max: waits, it may be a bump
    now[0] = 0.07
    f = m.evaluate(S(2000, seq=2, rx=0.07), writing=True)
    assert f.code == "FORCE_HIGH" and f.warn and not f.stop
    now[0] = 0.09
    assert m.evaluate(S(2000, seq=3, rx=0.09), writing=True) is None         # told once for this stroke
    hard = SafetyMonitor(LIMITS, lambda: 0.0).evaluate(S(4100, rx=0.0), writing=True)   # the very first sample over F_hard
    assert hard.code == "OVER_FORCE" and hard.stop
    assert m.counts["force_high"] == 1
    assert SafetyMonitor(LIMITS, lambda: 0.0).evaluate(S(0, FLAG_INVALID, rx=0.0), writing=False).code == "SENSOR_LOST"


# ---------------------------------------------------------------- statistics and recording
def test_stats_report_nothing_rather_than_zeros_without_valid_samples():
    st = ForceStats()
    st.add(None, 0.0)
    st.add(S(0, FLAG_UNCAL, seq=1), 0.01)
    assert st.summary(LIMITS) is None and st.unknown == 2
    for i, mn in enumerate((1000, 1000, 2000, 1000)):
        st.add(S(mn, seq=10 + i), 1.0 + 0.01 * i)
    st.add(S(1000, seq=13), 1.03)                                            # the same sample seen twice
    out = st.summary(LIMITS)
    assert out["samples"] == 4 and out["f_max"] == 2.0 and out["f_min"] == 1.0 and out["f_median"] == 1.0
    assert out["in_band_pct"] == 75.0 and out["invalid_samples"] == 2 and out["coverage_pct"] == pytest.approx(66.67)
    assert out["out_of_band_s"] == pytest.approx(0.01)


def test_recorder_writes_csv_and_stops_at_its_size_limit(tmp_path):
    rec = ForceRecorder(tmp_path / "f.csv", max_bytes=400)
    for i in range(50):
        rec.write({"seq": i, "signal": 0.5, "force_n": None, "phase": "write"})
    info = rec.close()
    rows = list(csv.DictReader((tmp_path / "f.csv").open(encoding="utf-8")))
    assert info["truncated"] and 0 < info["rows"] < 50 and len(rows) == info["rows"]
    assert rows[0]["force_n"] == "" and rows[0]["phase"] == "write"          # unknown force is empty, not 0


# ---------------------------------------------------------------- the watching thread
class Stream:
    """A streaming gripper double: the test decides what the newest sample is."""

    def __init__(self, force_mn=0, flags=0, clock=time.monotonic):
        self.force_mn, self.flags, self.seq, self.silent, self.clock = force_mn, flags, 0, False, clock

    def latest(self):
        if self.silent:
            return None
        self.seq += 1
        return Sample(self.seq, self.seq * 10, 0, self.force_mn, self.flags, self.clock(), 0.5)

    def status(self):
        return {"source": "TEST_DOUBLE", "device_id": DEV, "firmware": "t", "calibration": "VALID", "calibration_version": "abc"}


def test_watch_reports_a_stop_fault_once_and_keeps_watching_force_during_a_pause():
    now = [0.0]
    g, seen = Stream(force_mn=0, clock=lambda: now[0]), []
    w = ForceWatch(g, SafetyMonitor(LIMITS, lambda: now[0]), lambda f, s, at: seen.append(f.code), clock=lambda: now[0])
    w.set_phase("write", writing=True)
    for t in (0.0, 0.05, 0.07):
        now[0] = t
        w.tick()
    assert seen == ["STROKE_LOST"]                                            # after more than 60 ms, and once
    now[0] = 0.2
    w.tick()
    assert seen == ["STROKE_LOST"]                                            # not once per sample while the arm is paused
    g.force_mn = 4500                                                        # the paused arm is still pressing: now too hard
    w.tick()
    w.tick()
    assert seen == ["STROKE_LOST", "OVER_FORCE"] and w.tripped


class BlockedRobot(SimRobot):
    """The SDK call hangs: it never reports a position (no on_tcp), it only ends when somebody asks it to stop."""

    def execute(self, points_mm, speeds_mm_s, ctl, on_tcp):
        self.entered.set()
        if not ctl.stop.wait(5.0):
            raise AssertionError("nobody stopped a blocked move")
        raise StopRequested(ctl.reason)


def _blocked_run(tmp_path, change):
    robot = BlockedRobot(START, speed_factor=None)
    robot.entered = threading.Event()
    g = Stream(force_mn=0)
    r, _ = runner(tmp_path, robot=robot, gripper=g)

    def later():
        robot.entered.wait(5.0)
        time.sleep(0.05)
        change(g)

    threading.Thread(target=later, daemon=True).start()
    t0 = time.monotonic()
    res = run(r)
    return res, robot, r, time.monotonic() - t0


def test_over_force_stops_the_arm_even_when_the_motion_call_is_blocked(tmp_path):
    res, robot, r, took = _blocked_run(tmp_path, lambda g: setattr(g, "force_mn", 4500))
    assert res.state == "FAULT" and res.fault == "OVER_FORCE" and robot.stopped >= 1 and took < 3.0
    assert res.completed_strokes == 0                                        # and nothing is resumed by itself
    assert r.snap.alerts[0]["code"] == "OVER_FORCE"


def test_a_sensor_that_goes_quiet_mid_run_stops_the_arm_fail_closed(tmp_path):
    res, robot, _, _ = _blocked_run(tmp_path, lambda g: setattr(g, "silent", True))
    assert res.state == "FAULT" and res.fault == "SENSOR_LOST" and robot.stopped >= 1


def test_an_uncalibrated_or_invalid_sensor_is_refused_before_anything_moves(tmp_path):
    for flags, code in ((FLAG_UNCAL, "GRIPPER_UNCALIBRATED"), (FLAG_INVALID, "GRIPPER_INVALID_READING"),
                        (FLAG_SATURATED, "GRIPPER_INVALID_READING")):
        r, robot = runner(tmp_path / str(flags), gripper=Stream(flags=flags))
        with pytest.raises(Exception) as exc:
            run(r)
        assert exc.value.code == code and robot.stopped == 0


def test_the_stop_goes_out_before_the_backend_is_told(tmp_path):
    order = []
    robot = BlockedRobot(START, speed_factor=None)
    robot.entered = threading.Event()
    real_stop = robot.stop
    robot.stop = lambda: (order.append("stop"), real_stop())[1]
    g = Stream(force_mn=0)
    r, _ = runner(tmp_path, robot=robot, gripper=g)
    real_alert = r.ops.alert

    def slow_alert(code, **kw):                                              # a backend that takes its time
        order.append(f"alert:{code}")
        time.sleep(0.2)
        return real_alert(code, **kw)

    r.ops.alert = slow_alert
    threading.Thread(target=lambda: (robot.entered.wait(5.0), setattr(g, "force_mn", 4500)), daemon=True).start()
    res = run(r)
    assert res.fault == "OVER_FORCE" and order.index("stop") < order.index("alert:OVER_FORCE")


def test_run_summary_names_the_sensor_calibration_and_limits(tmp_path):
    closed = {}
    g = Stream(force_mn=0)
    r, _ = runner(tmp_path, gripper=g)
    r.on_snapshot = lambda snap: setattr(g, "force_mn", 1000) if snap.state == "WRITING" else None   # zero at rest, 1 N once it writes
    r.ops.close_run = lambda run_id, **kw: closed.update(kw)
    r.ops.bridge = object()
    r.ops.open_run = lambda *a, **k: True
    r.ops.start_heartbeat = lambda *a, **k: None
    res = run(r)
    s = closed["summary"]
    assert res.state == "DONE" and s["force_data"] == "OK" and s["force_source"] == "TEST_DOUBLE"
    assert s["gripper"]["device_id"] == DEV and s["gripper"]["calibration_version"] == "abc"
    assert s["force_limits"]["f_hard_n"] == LIMITS.f_hard and s["samples"] > 0 and s["f_mean"] == 1.0


# ---------------------------------------------------------------- the station and the calibration session
def station(tmp_path, scenario="rest", **kw):
    return HallStation("COM-test", profile_path=tmp_path / "gripper_calibration.json",
                       opener=lambda p, b: hall_sim.FakeEsp32(scenario, device_id=DEV), **kw)


def _wait(cond, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_station_without_a_profile_shows_the_raw_signal_and_asks_for_calibration(tmp_path):
    st = station(tmp_path)
    try:
        assert _wait(lambda: st.gripper.latest() is not None)
        s = st.status(LIMITS)
        assert s["state"] == "CALIBRATION_REQUIRED" and s["force_n"] is None and s["signal"] == pytest.approx(0.5, abs=1e-3)
        assert s["connection"] == "CONNECTED" and not s["simulated"] and st.series()[-1][3] is None
    finally:
        st.close()


def test_a_simulated_port_is_labelled_and_cannot_be_calibrated(tmp_path):
    st = HallStation("sim:normal", profile_path=tmp_path / "p.json")
    try:
        assert _wait(lambda: st.gripper.latest() is not None)
        assert st.status()["simulated"] and st.status()["calibration"] == "VALID"
        with pytest.raises(CalibrationError) as exc:
            CalibrationSession(st, "tech")
        assert exc.value.code == "SIMULATED_SENSOR" and not (tmp_path / "p.json").exists()
    finally:
        st.close()


def test_calibration_session_saves_a_profile_only_from_measurements(tmp_path):
    level = [0.5]

    class Bench(hall_sim.FakeEsp32):                                         # a bench whose signal the test sets
        def readline(self):
            hall_sim.SCENARIOS["rest"] = lambda t: level[0]
            return super().readline()

    keep = hall_sim.SCENARIOS["rest"]
    st = HallStation("COM-test", profile_path=tmp_path / "gripper_calibration.json", opener=lambda p, b: Bench("rest", device_id=DEV))
    try:
        assert _wait(lambda: st.gripper.latest() is not None)
        sess = CalibrationSession(st, "Ky Thuat")
        with pytest.raises(CalibrationError):
            sess.capture_level(1.0, seconds=0.2)                             # the rest point comes first
        assert sess.capture_rest(seconds=0.3)["samples"] >= 10
        with pytest.raises(CalibrationError) as early:
            sess.build({"reference": "fixture"})
        assert early.value.code == "CALIBRATION_INCOMPLETE"
        for force_n, sig in ((0.5, 0.55), (1.0, 0.60), (2.0, 0.6667)):
            for direction in ("load", "unload"):
                level[0] = sig
                time.sleep(0.05)
                sess.capture_level(force_n, direction, seconds=0.2)
        level[0] = 0.575
        time.sleep(0.05)
        sess.capture_level(0.75, check=True, seconds=0.2)
        profile, quality = sess.build({"reference": "fixture"})
        st.save_profile(profile)
        assert quality["max_error_mn"] < 5 and profile.meta["calibrated_by"] == "Ky Thuat" and profile.device_id == DEV
        assert CalibrationProfile.load(tmp_path / "gripper_calibration.json").version == profile.version
        level[0] = 0.60
        assert _wait(lambda: (st.status(LIMITS)["force_n"] or 0) == pytest.approx(1.0, abs=0.01))
    finally:
        hall_sim.SCENARIOS["rest"] = keep
        st.close()


@pytest.mark.parametrize("scenario,expect", [("overforce", "OVER_FORCE"), ("spike", "OVER_FORCE"), ("saturated", "OVER_FORCE"),
                                             ("invalid", "SENSOR_LOST"), ("stale", "SENSOR_LOST"), ("disconnect", "SENSOR_LOST"),
                                             ("contact_loss", "STROKE_LOST")])
def test_simulated_device_scenarios_reach_the_right_fault(scenario, expect):
    """ESP32 simulator -> serial reader -> profile -> watcher, on the real clock. Also prints nothing as evidence of latency:
    the numbers of tests/bench are a software figure only."""
    dev = hall_sim.FakeEsp32(scenario, device_id=DEV)
    dev.t0 -= 2.9                                                            # start 0.1 s before the scenario's event at t = 3 s
    g = SerialGripper("COM-test", profile=CalibrationProfile.from_dict(hall_sim.demo_profile(DEV)), opener=lambda p, b: dev,
                      retry_s=5.0, touch_mn=180.0)
    seen = []
    w = ForceWatch(g, SafetyMonitor(LIMITS), lambda f, s, at: seen.append(f.code))
    try:
        assert _wait(lambda: g.latest() is not None)
        w.set_phase("write", writing=True)
        w.start()
        assert _wait(lambda: expect in seen, 2.0), seen
    finally:
        w.stop()
        g.close()


# ---------------------------------------------------------------- the agent's API
def test_api_shows_the_sensor_and_refuses_a_simulated_one_for_real(tmp_path):
    from test_server_api import auth, make
    from vhrs_agent.server import ApiError

    svc, c, _ = make(tmp_path)
    assert c.get("/api/gripper", headers=auth()).json() == {"configured": False, "unsensed_gripper": False, "state": "NO_SENSOR"}
    assert c.get("/api/gripper").status_code in (401, 403)                   # reading it still needs a login

    svc.cfg.gripper_port, svc.cfg.config_path = "sim:normal", tmp_path / "agent.json"
    try:
        assert _wait(lambda: c.get("/api/gripper", headers=auth()).json().get("signal") is not None)
        g = c.get("/api/gripper", headers=auth()).json()
        assert g["simulated"] and g["connection"] == "CONNECTED" and g["series"] and g["device_id"] == "esp32-SIM001"
        later = c.get(f"/api/gripper?after_seq={g['series'][-1][1]}", headers=auth()).json()["series"]
        assert all(row[1] > g["series"][-1][1] for row in later)
        r = c.post("/api/gripper/calibration/start", headers=auth())
        assert r.status_code == 409 and r.json()["error"]["code"] == "SIMULATED_SENSOR"
        assert c.post("/api/gripper/calibration/rest", headers=auth()).json()["error"]["code"] == "NO_CALIBRATION_SESSION"
        with pytest.raises(ApiError) as exc:
            svc.make_gripper("real", None, None)
        assert exc.value.code == "GRIPPER_SIMULATED"
    finally:
        svc.hall.close()


# ---------------------------------------------------------------- the copy sent to the backend (display only)
class FakeSocket:
    def __init__(self, refuse=False):
        self.sent, self.closed, self.refuse = [], False, refuse

    def send(self, text):
        if self.closed:
            raise OSError("socket closed")
        self.sent.append(__import__("json").loads(text))

    def recv(self, timeout=None):
        return '{"type": "error", "code": "AGENT_WRONG_ROBOT", "message": "x"}' if self.refuse else '{"type": "ready", "calibration": "VALID"}'

    def close(self):
        self.closed = True


def test_relay_sends_auth_hello_then_decimated_signal_and_never_replays(tmp_path):
    from vhrs_agent.force_relay import ForceRelay, ingest_url

    assert ingest_url("https://be.test/", 7) == "wss://be.test/api/v1/technician/robots/7/force/ingest"
    assert ingest_url("http://127.0.0.1:8000", 7).startswith("ws://127.0.0.1:8000/api/v1/")
    st = station(tmp_path, start=False)
    g, now, socks, key = st.gripper, [0.0], [], ["vhrs_ak_k"]
    relay = ForceRelay("wss://be.test/x", lambda: key[0], st, hz=20, connect=lambda url: socks.append(FakeSocket()) or socks[-1],
                       clock=lambda: now[0], start=False)
    st.relay = relay
    assert relay.step() == 1.0 and not socks                                 # the sensor has not said who it is: nothing is opened
    g.state = "CONNECTING"
    g.feed(hall_sim.hello(DEV))
    for i in range(10):                                                      # 100 Hz for 0.1 s
        now[0] = 0.01 * (i + 1)
        g.feed(raw(i + 1, 0.55))
    st.context.update(phase="write", limits=LIMITS)
    relay.step()
    s = socks[0].sent
    assert s[0] == {"type": "auth", "token": "vhrs_ak_k"} and s[1]["type"] == "hello" and s[1]["device_id"] == DEV
    assert s[1]["calibration_version"] is None and s[1]["simulated"] is False    # no profile here: the backend must not show newtons
    assert s[2:] == []                                                       # samples measured before the connection are not sent after it
    for i in range(10, 20):
        now[0] = 0.01 * (i + 1)
        g.feed(raw(i + 1, 0.55))
    relay.step()
    batch = socks[0].sent[-1]
    assert batch["type"] == "samples" and 1 <= len(batch["items"]) <= 2      # about 20 a second out of the 10 samples in 0.1 s
    assert batch["items"][0][2] == pytest.approx(0.55, abs=1e-4) and batch["items"][0][4] == "write"
    assert batch["limits"]["f_hard_n"] == LIMITS.f_hard and relay.status()["state"] == "CONNECTED"

    socks[0].closed = True                                                   # the link drops
    now[0] += 0.1
    g.feed(raw(30, 0.60))
    assert relay.step() == 5.0 and relay.state == "DOWN" and len(relay._box) == 0
    now[0] += 0.1
    g.feed(raw(31, 0.60))                                                    # measured while the link was down
    relay.step()
    assert len(socks) == 2 and [m["type"] for m in socks[1].sent] == ["auth", "hello"]

    key[0] = None                                                            # the backend link is switched off
    assert relay.step() == 1.0 and relay.state == "IDLE" and socks[1].closed


def test_a_refused_or_dead_relay_never_touches_the_sensor_path(tmp_path):
    from vhrs_agent.force_relay import ForceRelay

    st = station(tmp_path, start=False)

    def boom(url):
        raise OSError("no route to backend")

    st.relay = ForceRelay("wss://be.test/x", lambda: "vhrs_ak_k", st, connect=boom, start=False)
    st.gripper.state = "CONNECTING"
    st.gripper.feed(hall_sim.hello(DEV))
    st.gripper.feed(raw(1, 0.55))
    assert st.relay.step() == 5.0 and st.relay.state == "DOWN"
    st.gripper.feed(raw(2, 0.56))
    assert st.gripper.latest().seq == 2 and st.status()["relay"]["state"] == "DOWN"   # the reader goes on as if nothing happened
    st.relay = ForceRelay("wss://be.test/x", lambda: "vhrs_ak_k", st, connect=lambda url: FakeSocket(refuse=True), start=False)
    assert st.relay.step() == 5.0 and "AGENT_WRONG_ROBOT" in st.relay.error


# ---------------------------------------------------------------- threshold-only mode (no newtons, owner 2026-12-09)
from vhrs_agent.gripper import FLAG_HIGH, FLAG_OVERFORCE, FLAG_THRESHOLD, RAW_CLIP, StopThreshold, build_threshold  # noqa: E402

THR = StopThreshold(DEV, 0.5570, 0.0010, 0.5800, 0.5950, {"reference": "test scale"})


def test_threshold_judges_two_levels_and_refuses_a_signal_beyond_rest():
    assert THR.judge(0.5575) == FLAG_THRESHOLD                                        # in the rest band
    assert THR.judge(0.5700) == FLAG_THRESHOLD                                        # moved, not yet at the warning level
    assert THR.judge(0.5800) == FLAG_THRESHOLD | FLAG_HIGH | FLAG_TOUCH
    assert THR.judge(0.5950) & FLAG_OVERFORCE and THR.judge(0.70) & FLAG_OVERFORCE
    assert THR.judge(0.5555) == FLAG_THRESHOLD | FLAG_INVALID                         # further "released" than the pen lifted
    assert THR.judge(0.5600, RAW_CLIP) & FLAG_OVERFORCE                               # a clipped sensor counts as past the stop level
    down = StopThreshold(DEV, 0.60, 0.001, 0.58, 0.55)                                # a magnet mounted the other way round
    assert down.judge(0.57) & FLAG_HIGH and down.judge(0.54) & FLAG_OVERFORCE and down.judge(0.605) & FLAG_INVALID
    assert THR.at_rest(0.5579) and not THR.at_rest(0.5585)


@pytest.mark.parametrize("args", [(0.557, 0.001, 0.60, 0.58), (0.557, 0.001, 0.5585, 0.60), (0.557, 0.0, 0.58, 0.60),
                                  (0.557, 0.001, 0.55, 0.60), (0.557, float("nan"), 0.58, 0.60)])
def test_a_threshold_out_of_order_or_inside_the_rest_noise_is_refused(args):
    with pytest.raises(CalibrationError) as exc:
        StopThreshold(DEV, *args)
    assert exc.value.code == "THRESHOLD_INVALID"


def test_threshold_file_round_trips_and_a_wrong_file_is_never_half_used(tmp_path):
    path = tmp_path / "gripper_threshold.json"
    assert StopThreshold.load(path) is None
    import json
    path.write_text(json.dumps(THR.as_dict()), encoding="utf-8")
    back = StopThreshold.load(path)
    assert back.version == THR.version and back.meta["reference"] == "test scale"
    assert StopThreshold(DEV, 0.5570, 0.0010, 0.5800, 0.5960).version != THR.version
    path.write_text(json.dumps({**THR.as_dict(), "kind": "calibration"}), encoding="utf-8")     # a profile is not a threshold file
    with pytest.raises(CalibrationError):
        StopThreshold.load(path)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(CalibrationError):
        StopThreshold.load(path)


def test_build_threshold_needs_repeated_rest_reads_and_steady_holds():
    rng = np.random.default_rng(1)
    rest = lambda m: list(m + rng.uniform(-0.0002, 0.0002, 100))       # noqa: E731
    hold = lambda m, w=0.0002: list(m + rng.uniform(-w, w, 100))       # noqa: E731
    with pytest.raises(CalibrationError) as exc:
        build_threshold(DEV, [rest(0.557), rest(0.557)], hold(0.58), hold(0.595))
    assert exc.value.code == "THRESHOLD_INCOMPLETE"                    # two rest reads do not show how well the slider comes back
    with pytest.raises(CalibrationError) as exc:
        build_threshold(DEV, [rest(0.557)] * 3, hold(0.58)[:10], hold(0.595))
    assert exc.value.code == "THRESHOLD_INCOMPLETE"
    with pytest.raises(CalibrationError) as exc:
        build_threshold(DEV, [rest(0.557)] * 3, hold(0.58, 0.02), hold(0.595))
    assert exc.value.code == "THRESHOLD_FAILED"                        # the hand was moving
    with pytest.raises(CalibrationError) as exc:
        build_threshold(DEV, [rest(0.557), rest(0.565), rest(0.573)], hold(0.58), hold(0.595))
    assert exc.value.code == "THRESHOLD_INVALID"                       # a rest point that wanders that much swallows the warning level
    t = build_threshold(DEV, [rest(0.5570), rest(0.5574), rest(0.5567)], hold(0.58), hold(0.595), {"reference": "scale"})
    assert 0.0004 < t.rest_tol < 0.0008 and abs(t.rest - 0.5570) < 0.0003 and abs(t.stop - 0.595) < 0.0002
    assert t.meta["quality"]["rest_reads"] == 3 and t.meta["reference"] == "scale"


def test_reader_in_threshold_mode_flags_levels_and_never_gives_newtons():
    g = reader(profile=None, threshold=THR)
    g.feed(hall_sim.hello(DEV))
    assert g.mode() == "THRESHOLD" and g.calibration_state() == "CALIBRATION_REQUIRED"
    g.feed(raw(1, 0.5572))
    s = g.latest()
    assert s.flags == FLAG_THRESHOLD and not s.force_known and s.force_mn == 0 and g.status()["force_n"] is None
    g.feed(raw(2, 0.585))
    assert g.latest().flags & FLAG_HIGH and not g.latest().flags & FLAG_OVERFORCE and g.latest().touching
    g.feed(raw(3, 0.60))
    assert g.latest().flags & FLAG_OVERFORCE
    g.feed(raw(4, 0.5572, flags=1))                                    # the ADC could not be read
    assert g.latest().flags & FLAG_INVALID and not g.latest().flags & FLAG_THRESHOLD
    st = g.status()
    assert st["mode"] == "THRESHOLD" and st["threshold"]["version"] == THR.version and st["threshold"]["stop"] == 0.5950


def test_a_threshold_of_another_device_is_not_used_and_a_valid_profile_wins():
    g = reader(profile=None, threshold=StopThreshold("esp32-OTHER", 0.557, 0.001, 0.58, 0.595))
    g.feed(hall_sim.hello(DEV))
    g.feed(raw(1, 0.5572))
    assert g.mode() is None and g.latest().flags & FLAG_UNCAL
    g = reader(profile=PROFILE, threshold=THR)
    g.feed(hall_sim.hello(DEV))
    g.feed(raw(1, 0.60))
    assert g.mode() == "FORCE" and g.latest().force_known and not g.latest().flags & FLAG_THRESHOLD


def T(flags=0, seq=1, rx=0.0, signal=0.5572):
    return Sample(seq, seq * 10, 0, 0, FLAG_THRESHOLD | flags, rx, signal)


def test_monitor_in_threshold_mode_stops_at_the_stop_level_and_warns_once_at_the_warning_level():
    now = [0.0]
    m = SafetyMonitor(LIMITS, lambda: now[0])
    assert m.evaluate(T(), writing=True) is None                       # at rest while "writing": no lost-contact rule without newtons
    now[0] = 1.0
    assert m.evaluate(T(seq=2, rx=1.0), writing=True) is None
    f = m.evaluate(T(FLAG_HIGH | FLAG_TOUCH, seq=3, rx=1.0), writing=True)
    assert f.code == "FORCE_HIGH" and f.warn and not f.stop
    assert m.evaluate(T(FLAG_HIGH | FLAG_TOUCH, seq=4, rx=1.0), writing=True) is None     # once, not per sample
    assert m.evaluate(T(seq=5, rx=1.0), writing=True) is None
    assert m.evaluate(T(FLAG_HIGH, seq=6, rx=1.0), writing=False).code == "FORCE_HIGH"   # again after it came back; any phase
    f = m.evaluate(T(FLAG_OVERFORCE | FLAG_HIGH, seq=7, rx=1.0), writing=False)
    assert f.code == "OVER_FORCE" and f.stop
    assert m.evaluate(Sample(8, 80, 0, 0, FLAG_INVALID, 1.0, None), writing=True).code == "SENSOR_LOST"
    now[0] = 1.5
    assert m.evaluate(T(seq=9, rx=1.0), writing=True).code == "SENSOR_LOST"              # stale: fail closed as before
    assert classify(T(), LIMITS, phase="write", now=0.0) == "THRESHOLD_WATCH"
    assert classify(T(FLAG_HIGH), LIMITS, phase="write", now=0.0) == "HIGH_FORCE"
    assert classify(T(FLAG_OVERFORCE | FLAG_HIGH), LIMITS, phase="travel", now=0.0) == "CRITICAL_FORCE"


class ThresholdStream(Stream):
    """A streaming gripper double in threshold-only mode: the test sets the signal."""

    def __init__(self, signal=0.5572, clock=time.monotonic):
        super().__init__(clock=clock)
        self.signal, self.threshold = signal, THR

    def latest(self):
        if self.silent:
            return None
        self.seq += 1
        return Sample(self.seq, self.seq * 10, 0, 0, THR.judge(self.signal), self.clock(), self.signal)

    def status(self):
        return {"source": "TEST_DOUBLE", "device_id": DEV, "firmware": "t", "calibration": "CALIBRATION_REQUIRED", "mode": "THRESHOLD",
                "threshold": {"version": THR.version}}


def test_threshold_run_writes_at_rest_and_reports_that_force_was_not_measured(tmp_path):
    closed = {}
    r, robot = runner(tmp_path, gripper=ThresholdStream())
    r.ops.close_run = lambda run_id, **kw: closed.update(kw)
    r.ops.bridge = object()
    r.ops.open_run = lambda *a, **k: True
    r.ops.start_heartbeat = lambda *a, **k: None
    res = run(r)
    s = closed["summary"]
    assert res.state == "DONE" and robot.stopped == 0
    assert s["force_data"] == "THRESHOLD_ONLY" and s["gripper"]["mode"] == "THRESHOLD" and "f_mean" not in s
    assert s["threshold_counts"] == {"stop": 0, "warning": 0, "sensor_lost": 0}


def test_threshold_run_is_refused_when_the_pen_is_lifted_but_the_signal_is_not_at_rest(tmp_path):
    for signal, code in ((0.5700, "GRIPPER_ZERO_DRIFT"), (0.5850, "GRIPPER_ZERO_DRIFT"), (0.5500, "GRIPPER_INVALID_READING")):
        r, robot = runner(tmp_path / str(signal), gripper=ThresholdStream(signal))
        with pytest.raises(Exception) as exc:
            run(r)
        assert exc.value.code == code and robot.stopped == 0


def test_threshold_stop_level_stops_a_blocked_arm_and_a_quiet_sensor_fails_closed(tmp_path):
    def blocked(change):
        robot = BlockedRobot(START, speed_factor=None)
        robot.entered = threading.Event()
        g = ThresholdStream()
        r, _ = runner(tmp_path / change.__name__, robot=robot, gripper=g)
        threading.Thread(target=lambda: (robot.entered.wait(5.0), time.sleep(0.05), change(g)), daemon=True).start()
        return run(r), robot, r

    def pressed(g):
        g.signal = 0.60

    def quiet(g):
        g.silent = True

    def shifted(g):
        g.signal = 0.54

    res, robot, r = blocked(pressed)
    assert res.state == "FAULT" and res.fault == "OVER_FORCE" and robot.stopped >= 1 and res.completed_strokes == 0
    res, robot, _ = blocked(quiet)
    assert res.fault == "SENSOR_LOST" and robot.stopped >= 1
    res, robot, _ = blocked(shifted)                                    # the magnet or the sensor moved mid-run
    assert res.fault == "SENSOR_LOST" and robot.stopped >= 1


def test_station_loads_the_threshold_file_and_says_why_a_broken_one_is_not_used(tmp_path):
    import json
    (tmp_path / "gripper_threshold.json").write_text(json.dumps(
        StopThreshold(DEV, hall_sim.REST, 0.002, hall_sim.REST + 0.02, hall_sim.REST + 0.05).as_dict()), encoding="utf-8")
    st = station(tmp_path, threshold_path=tmp_path / "gripper_threshold.json")
    try:
        assert _wait(lambda: st.gripper.latest() is not None)
        s = st.status()
        assert s["mode"] == "THRESHOLD" and s["state"] == "THRESHOLD_WATCH" and s["force_n"] is None and s["threshold_error"] is None
    finally:
        st.close()
    (tmp_path / "gripper_threshold.json").write_text("{broken", encoding="utf-8")
    st = station(tmp_path, threshold_path=tmp_path / "gripper_threshold.json")
    try:
        assert _wait(lambda: st.gripper.latest() is not None)
        s = st.status()
        assert s["mode"] is None and s["state"] == "CALIBRATION_REQUIRED" and s["threshold_error"]
    finally:
        st.close()
