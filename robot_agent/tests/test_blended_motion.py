"""Blended writing ("viết liền nét", owner 2026-11-30): one stroke as one continuous controller motion. Fake controller only:
no hardware, no network. The fake queues MoveLs like the controller's motion queue and moves through them continuously;
StopMotion clears the queue where the arm is. What a real FR3 does with the queue (corner rounding, stop latency, a queue that
runs dry) still needs the robot; see WORKSTATION_TROUBLESHOOTING.md 3.0."""
import numpy as np
import pytest

from test_fairino_adapter import FakeClock
from test_linear_motion import LinearRPC
from vhrs_agent.fairino_robot import FairinoConfig, FairinoRobot
from vhrs_agent.linear_motion import BLEND_LOOKAHEAD, BLEND_OFF_PATH_MM, MAX_BLEND_MM, segments
from vhrs_agent.port import Control, RobotError, StopRequested


class QueueRPC(LinearRPC):
    """Moves along every queued MoveL target, one after the other, at the commanded speed, without stopping in between."""

    def __init__(self, clock, log):
        super().__init__(clock)
        self.log = log
        self.queue, self.travelled, self.last_t, self.drift = [], 0.0, 0.0, 0.0
        self.branch_at = None                         # IK call index whose answer jumps a wrist branch
        self.ik_calls, self.on_ik = 0, None
        self.latency = 0.0                            # the controller starts this long after the first MoveL of a burst
        self.noise, self.rng = 0.0, np.random.default_rng(7)
        self.origin = None

    def GetInverseKinRef(self, mode, pose, joints):
        self.ik_calls += 1
        if self.on_ik:
            self.on_ik(self.ik_calls)
        out = list(joints)
        if self.branch_at is not None and self.ik_calls - 1 == self.branch_at:
            out[3] += 90.0
        return 0, out

    def ends(self):
        """Distance along the queue at which each queued move ends."""
        start, out, acc = np.array(self.origin), [], 0.0
        for goal, _ in self.queue:
            acc += float(np.linalg.norm(goal - start))
            out.append(acc)
            start = goal
        return np.array(out)

    def GetActualTCPPose(self):
        if self.fresh:
            self.robot_state_pkg = object()
        if self.queue and not self.stalled:
            now = self.clock.now
            moving_from = max(self.last_t, self.started_at + self.latency)
            if now > moving_from:
                self.travelled = min(self.travelled + (now - moving_from) * self.queue[0][1], self.ends()[-1])
            self.last_t = now
            start = np.array(self.origin)
            pos, remaining, done = start, self.travelled, True
            for goal, _ in self.queue:
                seg = np.linalg.norm(goal - start)
                if remaining < seg - 1e-12:
                    pos = start + (goal - start) * (remaining / seg)
                    done = False
                    break
                remaining -= seg
                start = pos = goal
            jitter = self.rng.normal(0, self.noise, 3) if self.noise else 0.0
            self.tcp_pose[:3] = (pos + np.array([0.0, self.drift, 0.0]) + jitter).tolist()
            # a stale "done" before the controller has started is what a real controller may report
            self.done = 1 if now < self.started_at + self.latency else int(done)
        return super(LinearRPC, self).GetActualTCPPose()

    def StopMotion(self):
        self.log.append("StopMotion")
        if self.queue:                               # the arm stays where it is; everything queued is dropped
            self.origin, self.queue, self.travelled = list(self.tcp_pose[:3]), [], 0.0
        self.done = 1
        return 0


class QueueWire:
    def __init__(self, rpc, log):
        self.rpc, self.log, self.calls, self.ahead = rpc, log, [], []

    def MoveL(self, values):
        r = self.rpc
        r.GetActualTCPPose()                         # bring the fake up to now before queueing
        if not r.queue:
            r.origin, r.travelled, r.last_t, r.started_at = list(r.tcp_pose[:3]), 0.0, r.clock.now, r.clock.now
        self.log.append("MoveL")
        self.calls.append(list(values))
        if r.queue:                                  # moves queued and not yet finished, before this one
            self.ahead.append(int(np.sum(r.ends() > r.travelled + 1e-9)))
        r.queue.append((np.array(values[6:9]), values[16]))
        r.done = 0
        return 0

    def __exit__(self, *args):
        pass


@pytest.fixture
def brig(monkeypatch):
    import time
    clock = FakeClock()
    monkeypatch.setattr(time, "perf_counter", clock.counter)
    monkeypatch.setattr(time, "sleep", clock.sleep)
    log = []
    rpc = QueueRPC(clock, log)
    cfg = FairinoConfig("192.168.58.2", 1, (180., 0., 0.), .008, speed_cap_mm_s=10, motion_method="movel",
                        linear_blend_mm=0.2)
    robot = FairinoRobot(cfg, sdk_factory=lambda ip: rpc, stop_sender=rpc.StopMotion)
    robot.connect()
    robot._best_effort_stop = rpc.StopMotion            # synchronous here, so the order of MoveL / StopMotion is exact
    robot.move_kind = "write"                           # what the runner says before each move
    wire = QueueWire(rpc, log)
    robot._linear_proxy = wire
    yield robot, rpc, wire, clock, log
    robot.disconnect()


def _curve(n=40):
    """A gentle curve from the fake arm's start (300, 0, 25): many short MoveLs that do not merge."""
    t = np.linspace(0, np.pi, n)
    return np.column_stack([300 + np.linspace(0, 16, n), 4 * np.sin(t), np.full(n, 25.0)])


def _n_moves(robot, pts):
    return len(list(segments(pts, np.full(len(pts), 10.0), 10, robot.cfg.linear_max_segment_mm, robot.cfg.linear_merge_tol_mm)))


def _run(robot, pts, ctl=None, on_tcp=None):
    robot.execute(pts, np.full(len(pts), 10.0), ctl or Control(), on_tcp or (lambda p, t: None))


def test_a_stroke_is_sent_as_queued_movels_with_a_blend_radius_and_only_the_last_one_stops(brig):
    robot, rpc, wire, _, _ = brig
    pts = _curve()
    _run(robot, pts)
    radii = [c[17] for c in wire.calls]
    assert len(wire.calls) > BLEND_LOOKAHEAD                               # several MoveLs, queued
    assert radii[-1] == 0.0 and all(0 < r <= 0.2 for r in radii[:-1])     # the last one stops; none rounds more than 0.2 mm
    assert np.allclose(rpc.tcp_pose[:3], pts[-1], atol=0.06)
    stats = robot.motion_stats
    assert stats["blended"] is True and stats["segments"] == len(wire.calls) and stats["off_path_max_mm"] < BLEND_OFF_PATH_MM
    assert stats["end_error_mm"] <= robot.cfg.linear_arrival_tol_mm


def _hatch():
    """Back and forth over the same 3 mm, five times: a stroke that retraces itself."""
    xs = np.concatenate([np.linspace(0, 3, 8), np.linspace(3, 0, 8)[1:]] * 5)
    ys = np.repeat(np.arange(len(xs) // 15 + 1) * 0.0, 15)[:len(xs)] + np.linspace(0, 0.6, len(xs))
    return np.column_stack([300 + xs, ys, np.full(len(xs), 25.0)])


@pytest.mark.parametrize("make, noise", [(_curve, 0.0), (_hatch, 0.0), (_hatch, 0.02)])
def test_never_more_than_the_lookahead_is_queued_ahead_of_the_arm(brig, make, noise):
    robot, rpc, wire, _, _ = brig
    rpc.noise = noise
    pts = make() if make is _hatch else make(80)
    _run(robot, pts)
    assert wire.ahead and max(wire.ahead) < BLEND_LOOKAHEAD               # this MoveL plus those ahead: at most the lookahead


def test_every_target_is_checked_before_the_arm_moves(brig):
    robot, rpc, wire, _, _ = brig
    pts = _curve()
    n = _n_moves(robot, pts)
    assert n > BLEND_LOOKAHEAD + 2
    rpc.ik_calls, rpc.branch_at = 0, n - 2                                # a wrist flip near the end of the stroke
    with pytest.raises(RobotError, match="đổi nhánh"):
        _run(robot, pts)
    assert wire.calls == []                                                # refused before any MoveL went out


def test_a_stop_while_the_targets_are_checked_sends_nothing(brig):
    robot, rpc, wire, _, _ = brig
    ctl = Control()
    rpc.ik_calls = 0
    rpc.on_ik = lambda k: k == 3 and ctl.request_stop("operator")
    with pytest.raises(StopRequested):
        _run(robot, _curve(), ctl)
    assert wire.calls == []


@pytest.mark.parametrize("how", ["stop", "pause", "watchdog"])
def test_after_a_stop_or_pause_no_movel_is_ever_sent_again(brig, how):
    robot, rpc, wire, _, log = brig
    ctl = Control()
    seen = []

    def on_tcp(p, t):
        seen.append(p)
        if len(seen) == 5:
            if how == "stop":
                ctl.request_stop("operator")
            elif how == "pause":
                ctl.paused.set()
            else:                                    # the runner's tracking watchdog: stop flag, then StopMotion, inside on_tcp
                ctl.request_stop("tracking")
                robot.stop()
    with pytest.raises(StopRequested):
        _run(robot, _curve(80), ctl, on_tcp)
    assert "StopMotion" in log
    last_stop = len(log) - 1 - log[::-1].index("StopMotion")
    assert "MoveL" not in log[last_stop:]                                  # the queue a stop cleared is never refilled
    assert log.index("MoveL") < log.index("StopMotion")
    assert len(wire.calls) < _n_moves(robot, _curve(80))


def _loop(n=6, r=0.6):
    """A small closed loop (an 'o' or a dot): it ends where it starts."""
    t = np.linspace(0, 2 * np.pi, n + 1)
    return np.column_stack([300 + r * np.sin(t), r - r * np.cos(t), np.full(n + 1, 25.0)])


@pytest.mark.parametrize("latency", [0.0, 0.08, 0.3])
def test_a_closed_stroke_is_not_taken_as_done_before_the_arm_has_drawn_it(brig, latency):
    robot, rpc, wire, clock, _ = brig
    rpc.latency = latency
    pts = _loop()
    assert 2 <= _n_moves(robot, pts) <= BLEND_LOOKAHEAD                   # all of it goes out in the first burst
    path = float(np.sum(np.linalg.norm(np.diff(pts, axis=0), axis=1)))
    _run(robot, pts)
    assert rpc.travelled >= path - 0.05                                    # returned only after the loop was drawn
    assert clock.now >= latency + path / 10.0 * 0.9


def test_an_arm_that_leaves_the_planned_path_is_stopped(brig):
    robot, rpc, wire, _, log = brig
    rpc.drift = BLEND_OFF_PATH_MM + 0.5
    with pytest.raises(RobotError, match="BLEND_OFF_PATH|lệch"):
        _run(robot, _curve())
    assert log[-1] == "StopMotion"


def test_an_arm_that_never_arrives_times_out_with_the_controller_errors(brig):
    robot, rpc, wire, _, log = brig
    rpc.stalled = True
    with pytest.raises(RobotError) as err:
        _run(robot, _curve())
    assert err.value.code == "LINEAR_MOVE_TIMEOUT"
    assert "controller_errors" in err.value.details and "last_pose_mm" in err.value.details
    assert log[-1] == "StopMotion"


def test_a_refused_movel_in_the_middle_stops_the_arm(brig):
    robot, rpc, wire, _, log = brig
    original = wire.MoveL

    def refuse(values):
        if len(wire.calls) == BLEND_LOOKAHEAD:                            # the first MoveL sent while the arm is moving
            raise RuntimeError("controller refused")
        return original(values)
    wire.MoveL = refuse
    with pytest.raises(Exception):
        _run(robot, _curve(80))
    assert log[-1] == "StopMotion"


@pytest.mark.parametrize("kind, blended", [("write", True), ("travel", True), ("plunge", False), ("retract", False), ("", False)])
def test_only_writing_and_pen_up_travel_are_blended(brig, kind, blended):
    """A plunge or a retract (the pen meets / leaves the paper) always stops exactly; so does a move nobody named."""
    robot, rpc, wire, _, _ = brig
    robot.move_kind = kind
    _run(robot, _curve())
    assert any(c[17] > 0 for c in wire.calls) is blended


def test_blended_chords_keep_the_planners_slow_downs():
    """Stop-and-go: every MoveL ends at rest, so a chord runs at the planner's cruise speed. Blended: no stop in between, so a
    chord runs at the speed that takes the planner's own time over it (a corner planned at 5 mm/s stays slow)."""
    pts = np.array([[300.0 + x, 0.0, 25.0] for x in np.linspace(0, 10, 51)] + [[310.0, y, 25.0] for y in np.linspace(0.2, 10, 50)])
    v = np.full(len(pts), 30.0)
    v[45:56] = 5.0                                      # slow through the corner, as plan.speed_profile makes it
    cruise = list(segments(pts, v, 40, 12))
    planned = list(segments(pts, v, 40, 12, planned_speed=True))
    assert [s for *_, s in cruise] == [30.0, 30.0]
    total = lambda segs: sum(float(np.linalg.norm(b - a)) / s for a, b, s in segs)   # noqa: E731
    from app.services.motion.plan import duration_s
    assert total(planned) == pytest.approx(duration_s(pts, v), rel=1e-6)            # the planner's own time
    assert all(s < 30.0 for *_, s in planned)


def test_a_blend_radius_outside_0_to_the_limit_is_refused():
    from test_fairino_adapter import FakeRPC
    for bad in (-0.1, MAX_BLEND_MM + 0.1):
        cfg = FairinoConfig("192.168.58.2", 1, (180., 0., 0.), .008, speed_cap_mm_s=10, motion_method="movel",
                            linear_blend_mm=bad)
        robot = FairinoRobot(cfg, sdk_factory=lambda ip: FakeRPC(), stop_sender=lambda: None)
        with pytest.raises(RobotError, match="INVALID_CONFIG|MoveL"):
            robot.connect()


def test_turning_blending_on_changes_the_execution_signature():
    """A REAL run needs a fresh pen-up rehearsal after the station's motion settings change."""
    a = FairinoConfig("192.168.58.2", 1, (180., 0., 0.), .008, speed_cap_mm_s=10, motion_method="movel")
    b = FairinoConfig("192.168.58.2", 1, (180., 0., 0.), .008, speed_cap_mm_s=10, motion_method="movel", linear_blend_mm=0.2)
    sig = lambda c: FairinoRobot(c, sdk_factory=lambda ip: None, stop_sender=lambda: None).execution_signature()  # noqa: E731
    assert sig(a) != sig(b)


def _spur():
    """Along x, up a side line and back down the SAME line, then on along x (order 20771, stroke 194: a hand-written stroke
    that goes out and comes back over itself). Slightly zigzag so the chords do not merge."""
    z = 25.0
    base = [(300 + 0.4 * i, 0.12 * (i % 2)) for i in range(6)]
    x0 = base[-1][0]
    up = [(x0 + 0.12 * (k % 2), base[-1][1] + 0.4 * k) for k in range(1, 4)]
    down = [up[1], up[0], base[-1]]
    on = [(x0 + 0.4 * i, 0.12 * ((i + 1) % 2)) for i in range(1, 12)]
    return np.array([(x, y, z) for x, y in base + up + down + on])


def test_a_stroke_that_comes_back_over_itself_is_not_left_waiting(brig):
    """Job 6728 (order 20771, 2026-12-21): the agent did not look at the arm while it went up the side line and came back, found
    it on the first chord's line again, kept counting it as on that chord and sent nothing more; the controller had run every
    MoveL it had and stood waiting, pen on the paper, until LINEAR_MOVE_TIMEOUT."""
    robot, rpc, wire, clock, _ = brig
    pts = _spur()
    moves = list(segments(pts, np.full(len(pts), 10.0), 10, robot.cfg.linear_max_segment_mm, robot.cfg.linear_merge_tol_mm,
                          planned_speed=True))
    assert len(moves) == len(pts) - 1                                     # nothing merged: one MoveL per chord
    ends = np.cumsum([np.linalg.norm(b - a) for a, b, _ in moves])
    first_up = 5                                                          # the chord that starts the side line
    asked = rpc.GetRobotMotionDone
    blind = {"used": False}

    def slow_look():
        # one look that takes long: from early on the first chord of the side line to the middle of the chord that comes back over it
        if not blind["used"] and rpc.queue and ends[first_up - 1] + 0.05 < rpc.travelled < ends[first_up]:
            blind["used"] = True
            back = first_up + 5
            clock.now += ((ends[back - 1] + ends[back]) / 2 - rpc.travelled) / rpc.queue[0][1]
        return asked()

    rpc.GetRobotMotionDone = slow_look
    _run(robot, pts)                                                      # no LINEAR_MOVE_TIMEOUT
    assert blind["used"]
    assert len(wire.calls) == len(moves)                                  # every MoveL was sent
    assert np.allclose(rpc.tcp_pose[:3], pts[-1], atol=0.05)              # and the arm is at the end of the stroke
    assert max(wire.ahead, default=0) <= BLEND_LOOKAHEAD                  # never more queued than allowed
    assert robot.motion_stats["queue_drained_recoveries"] >= 1
