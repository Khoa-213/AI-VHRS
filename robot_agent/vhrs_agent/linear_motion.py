"""Controller-planned line segments, with one outstanding command at a time.

The wire layout follows the pinned FAIRINO SDK's MoveL implementation.
velAccParamMode=1 makes ovl physical mm/s and oacc physical mm/s²:
https://manual.fairino.support/latest/SDKManual/CPPRobotMovement.html#cartesian-space-linear-motion
No servo scheduling, path blending, automatic retries, or percentage-speed fallback.
"""
from __future__ import annotations

import math
import time

import numpy as np

from vhrs_agent.port import CommunicationLost, RobotError, StopRequested

SETTLE_JITTER_MM = 0.1      # reading noise allowed while "standing still": with the pen pressed on the paper the pose flickers by more than 0.02 mm
SEGMENT_TIMEOUT_BASE_S = 5.0
MAX_MERGE_TOL_MM = 0.1      # the most a merged MoveL may leave the planned path; a written line is ~0.5 mm wide
# Blended writing (owner 2026-11-30, "viết liền nét"): the MoveLs of one stroke are queued with a blend radius, so the controller runs
# them as one continuous motion instead of stopping at every point. OFF unless the station sets `linear_blend_mm` (> 0), after a REAL
# pen-up rehearsal with an operator at the E-Stop (changing it changes the execution signature, so the rehearsal is required again).
MAX_BLEND_MM = 0.5          # the most a corner may be rounded; a written line is ~0.5 mm wide
BLEND_LOOKAHEAD = 6         # MoveLs queued ahead of the arm: few, so a stop or a fault leaves little queued (StopMotion clears it)
BLEND_OFF_PATH_MM = 1.0     # the arm further than this from the planned chords during a blended stroke = stop
SETTLE_S_RANGE = (0.02, 0.1)
POLL_S = 0.005             # pause between two looks at the arm while a MoveL runs (owner 2026-12-08, faster writing: was 0.02, paid once or twice per MoveL)
# Air acceleration (owner 2026-12-08, less time between strokes): the moves between two strokes are a few mm long, so they never
# reach the travel speed and their time is set by the acceleration alone (2 * sqrt(length / acceleration)). `linear_air_accel_mm_s2`
# is used ONLY for moves that go away from or over the paper (the retract, the pen-up travel with the fast part of the plunge joined
# to it); the writing and the last, slow part of the plunge onto the paper keep `linear_accel_mm_s2`. OFF unless the station sets it.
AIR_KINDS = frozenset({"travel", "retract"})
MAX_AIR_ACCEL_MM_S2 = 500.0  # our own ceiling for a first step above 100, not a FAIRINO figure; raising it is the owner's decision


def accel_for(robot):
    """The MoveL acceleration of the move the runner has just named (`move_kind`); the writing acceleration when in doubt."""
    air = getattr(robot.cfg, "linear_air_accel_mm_s2", None)
    if air is not None and getattr(robot, "move_kind", "") in AIR_KINDS:
        return float(air)
    return float(robot.cfg.linear_accel_mm_s2)


PRE_MOVE_DEADLINE_S = 2.0   # between segments the robot stands still: a slow answer from the controller is not a reason to abandon the pen mid-page


def segments(points, speeds, cap, max_length, tol=0.0, planned_speed=False):
    """Merge forward points that lie within `tol` mm of one straight line; retain every bend larger than that.

    `tol` (owner 2026-11-29, faster writing): a stroke is planned as points ~0.6 mm apart and every MoveL stops, so a gentle curve
    cost one stop per 0.6 mm. With `tol` > 0 the points between two ends may sit up to `tol` mm off the chord (and must still move
    forward along it); the pen then follows the chord, never further than `tol` from the planned path. `tol` = 0 is the strict
    behaviour: only exactly collinear points merge.

    Split long lines to bound the distance covered by a single accepted command.
    Speed (owner 2026-11-27, faster writing): the planner's cruise speed on the merged straight interval, i.e. its highest planned
    speed there, capped. Every MoveL starts and ends standing still and the controller ramps it with `linear_accel_mm_s2`, so the
    slow end/corner speeds and the ramps the planner put next to them must not throttle the whole line (before: a 15 mm straight
    stroke ran entirely at the 5 mm/s end-of-stroke floor). A straight line has no curvature limit, so its cruise speed is the pen's
    own maximum or less.

    `planned_speed` (blended writing, Fable review 2026-11-30): the arm does NOT stop between blended MoveLs, so the ramps and the
    corner slow-downs the planner put in are the only ones it gets. Each MoveL then runs at the speed that takes the planner's own
    time over its points (length / planned time), capped, so a curve or a corner is as slow as the planner made it.
    """
    points, speeds = np.asarray(points, float), np.asarray(speeds, float)
    if (points.ndim != 2 or points.shape[1] != 3 or len(points) < 2
            or speeds.shape != (len(points),) or not np.isfinite(points).all()
            or not np.isfinite(speeds).all() or np.any(speeds <= 0)
            or not math.isfinite(cap) or cap <= 0 or not math.isfinite(max_length) or max_length <= 0
            or not math.isfinite(tol) or not 0 <= tol <= MAX_MERGE_TOL_MM):
        raise RobotError("INVALID_LINEAR_PLAN", "Điểm hoặc tốc độ MoveL không hợp lệ.")
    start = 0
    while start < len(points) - 1:
        end = start + 1
        vector = points[end] - points[start]
        length = float(np.linalg.norm(vector))
        if length < 1e-9:
            start += 1
            continue
        unit = vector / length
        dev = max(float(tol), 1e-8)
        while end + 1 < len(points):
            candidate = points[end + 1] - points[start]
            c_len = float(np.linalg.norm(candidate))
            if c_len < length - 1e-9:
                break
            c_unit = candidate / c_len
            # every point from start to the candidate end: forward along the new chord, and within `dev` of it
            inner = points[start + 1:end + 2] - points[start]
            along = inner @ c_unit
            if (np.any(np.diff(along) < -1e-9) or along[0] < -1e-9
                    or np.max(np.linalg.norm(inner - np.outer(along, c_unit), axis=1)) > dev):
                break
            end += 1
            length, unit = c_len, c_unit
        if planned_speed:
            sub, vv = points[start:end + 1], speeds[start:end + 1]
            planned_s = float(np.sum(2.0 * np.linalg.norm(np.diff(sub, axis=0), axis=1) / (vv[:-1] + vv[1:])))
            speed = min(length / planned_s if planned_s > 0 else float(np.max(vv)), cap)
        else:
            speed = min(float(np.max(speeds[start:end + 1])), cap)
        count = max(1, math.ceil(length / max_length))
        for i in range(count):
            a = points[start] + (points[end] - points[start]) * (i / count)
            b = points[start] + (points[end] - points[start]) * ((i + 1) / count)
            yield a, b, speed
        start = end


def payload(pose, joints, tool, speed, acceleration, blend_r=0.0):
    # 32 fields, identical to vendor/fairino/Robot.py MoveL's XML-RPC list. blendR: 0 = nonblocking, stop at the end;
    # > 0 = nonblocking, the controller blends into the next queued MoveL within this radius (mm).
    return [*map(float, joints), *map(float, pose), int(tool), 0,
            100.0, 100.0, float(speed), float(blend_r), 0,  # vel/acc %, ovl mm/s, blendR, blendMode 0
            *([0.0] * 4), 0, 0, *([0.0] * 6), float(acceleration), 1]


ADVANCE_MARGIN_MM = 0.05     # above the pose noise: a later chord must be this much nearer before the arm counts as on it


def _chord_distances(p, a, b):
    """Distance from p to each chord a[i]-b[i]."""
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-12), 0, 1)
    return np.linalg.norm(a + ab * t[:, None] - p, axis=1)


def _stop_after_sends(robot):
    """StopMotion that is sure to come AFTER the last MoveL sent: a stop already in flight may have reached the controller
    before that MoveL (and been dropped by the adapter as a duplicate), so wait for it, then send another."""
    lock = getattr(robot, "_stop_lock", None)
    if lock is not None and lock.acquire(timeout=float(getattr(robot.cfg, "call_deadline_s", 1.0)) + 0.5):
        lock.release()
    try:
        robot.stop()
    except Exception:                                       # noqa: BLE001
        pass


def _off_path_mm(p, a_pts, b_pts):
    """Distance from point p to the nearest of the chords a_pts[i] -> b_pts[i]."""
    ab = b_pts - a_pts
    t = np.clip(np.einsum("ij,ij->i", p - a_pts, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-12), 0.0, 1.0)
    return float(np.min(np.linalg.norm(a_pts + ab * t[:, None] - p, axis=1)))


class LinearExecutor:
    def __init__(self, robot):
        self.robot = robot

    def execute(self, points, speeds, ctl, on_tcp):
        robot = self.robot
        # Materialize/validate all segments before any motion.
        moves = list(segments(points, speeds, robot.cfg.speed_cap_mm_s, robot.cfg.linear_max_segment_mm,
                              float(getattr(robot.cfg, "linear_merge_tol_mm", 0.0))))
        # How smooth was it? Every segment ends with the robot standing still (one command at a time), so the wall time is longer than
        # length/speed. These numbers let a person judge "stop and go" without watching: logged by the runner as `motion_stats`.
        t_begin = time.perf_counter()
        move_s, gap_s, last_return, ideal_s, path_mm = [], [], None, 0.0, 0.0
        end_err: list = []
        try:
            for start, target, speed in moves:
                ctl.checkpoint()
                actual = robot._read_aligned_pose()
                accel = accel_for(robot)
                if np.linalg.norm(actual[:3] - start) > .5:
                    raise RobotError("START_POSITION_MISMATCH", "TCP lệch đầu đoạn MoveL quá 0.5 mm.")
                if not robot.heartbeat(deadline=PRE_MOVE_DEADLINE_S):
                    raise RobotError("CONTROLLER_SAFETY_FAULT", "Controller báo lỗi trước MoveL.")
                robot._ok(robot._call("GetSafetyCode", deadline=PRE_MOVE_DEADLINE_S), "GetSafetyCode")
                current_joints = robot.read_joints()
                if current_joints is None or np.asarray(current_joints).shape != (6,) or not np.isfinite(current_joints).all():
                    raise RobotError("INVALID_JOINT_FEEDBACK", "Không đọc được góc khớp trước MoveL.")
                joints = robot._ok(robot._call("GetInverseKinRef", 0, robot._pose(target), current_joints,
                                           deadline=PRE_MOVE_DEADLINE_S),
                                   "GetInverseKinRef")[1]
                joints = np.asarray(joints, float)
                if joints.shape != (6,) or not np.isfinite(joints).all():
                    raise RobotError("INVALID_IK", "Nghiệm khớp MoveL không hợp lệ.")
                # Each segment is short. Never accept a different wrist branch.
                if np.max(np.abs(joints - np.asarray(current_joints))) > 30:
                    raise RobotError("JOINT_BRANCH_CHANGE", "Nghiệm MoveL đổi nhánh khớp; không di chuyển.")
                limits = robot._joint_limits
                if limits is None or len(limits) != 12 or any(
                        q < limits[2 * j] + 5 or q > limits[2 * j + 1] - 5 for j, q in enumerate(joints)):
                    raise RobotError("JOINT_LIMIT", "Nghiệm MoveL gần giới hạn khớp; không di chuyển.")
                previous_packet = robot._rpc.robot_state_pkg
                sent = time.perf_counter()
                if last_return is not None:
                    gap_s.append(sent - last_return)                 # dead time between segments: checks, inverse kinematics, state reads
                robot._send_linear(payload(robot._pose(target), joints, robot.cfg.tool_id, speed, accel))
                end_pose = self.wait(start, target, speed, previous_packet, ctl, on_tcp)
                last_return = time.perf_counter()
                if end_pose is not None:
                    end_err.append(np.asarray(end_pose[:3], float) - target)          # real end of the segment minus the commanded end
                move_s.append(last_return - sent)
                seg = float(np.linalg.norm(target - start))
                path_mm += seg
                ideal_s += seg / speed
            total = time.perf_counter() - t_begin
            robot.motion_stats = {"segments": len(moves), "path_mm": round(path_mm, 2), "wall_s": round(total, 2),
                                  "ideal_s_at_commanded_speed": round(ideal_s, 2),
                                  "effective_mm_s": round(path_mm / total, 2) if total > 0 else None,
                                  "slowdown_factor": round(total / ideal_s, 2) if ideal_s > 0 else None,
                                  "gap_mean_s": round(float(np.mean(gap_s)), 3) if gap_s else None,
                                  "gap_max_s": round(float(np.max(gap_s)), 3) if gap_s else None,
                                  "segment_wall_mean_s": round(float(np.mean(move_s)), 3) if move_s else None,
                                  # where the controller really stopped, compared with where it was told to: 0 means the robot tracks its commands,
                                  # so a pen that rises over the page is physical (pen slipping, spring, paper), not the robot
                                  "end_error_z_mean_mm": round(float(np.mean([e[2] for e in end_err])), 3) if end_err else None,
                                  "end_error_z_max_mm": round(float(np.max(np.abs([e[2] for e in end_err]))), 3) if end_err else None,
                                  "end_error_xy_max_mm": round(float(np.max([np.linalg.norm(e[:2]) for e in end_err])), 3) if end_err else None}
        except (RobotError, StopRequested):
            robot.stop()
            raise
        except Exception:
            # RB-07: a bug in this loop (a TypeError, a bad index) used to leave the last segment running with nobody watching it.
            # Whatever went wrong, the arm is told to stop; the stop itself must not hide the original error.
            try:
                robot.stop()
            except Exception:                                   # noqa: BLE001
                pass
            raise

    def execute_blended(self, points, speeds, ctl, on_tcp):
        """One stroke as ONE continuous controller motion (blend radius `linear_blend_mm`).

        Every check the stop-and-go executor makes per MoveL is made for the whole stroke BEFORE any motion: start position,
        controller health and safety code, then the inverse kinematics of every target, chained from one to the next, refused on a
        wrist-branch change or near a joint limit. Then at most BLEND_LOOKAHEAD MoveLs are queued ahead of the arm, each with a
        blend radius (the last one stops: radius 0). While it runs, the same supervision as `wait`: fresh state packets, heartbeat,
        safety code, pause / stop (StopMotion clears the controller queue), the runner's tracking watchdog through `on_tcp`, a
        timeout, and the arm never further than BLEND_OFF_PATH_MM from the planned chords."""
        robot = self.robot
        blend = float(getattr(robot.cfg, "linear_blend_mm", 0.0))
        moves = list(segments(points, speeds, robot.cfg.speed_cap_mm_s, robot.cfg.linear_max_segment_mm,
                              float(getattr(robot.cfg, "linear_merge_tol_mm", 0.0)), planned_speed=True))
        if len(moves) < 2 or not 0 < blend <= MAX_BLEND_MM:
            return self.execute(points, speeds, ctl, on_tcp)              # nothing to blend: the usual stop-and-go path
        t_begin = time.perf_counter()
        sent = 0

        def halt_check():
            """Before anything goes to the controller: a pause becomes a stop, a stop raises (nothing more is sent)."""
            if ctl.paused.is_set():
                ctl.request_stop("Tạm dừng trong nét viết liền; cần kiểm tra vị trí trước khi chạy lại.")
            ctl.checkpoint()

        def send(i):
            nonlocal sent
            halt_check()                                    # never refill a queue a stop has just cleared
            _, b, v, joints, radius = plan[i]
            robot._send_linear(payload(robot._pose(b), joints, robot.cfg.tool_id, v, accel, radius))
            sent = i + 1

        try:
            halt_check()
            actual = robot._read_aligned_pose()
            if np.linalg.norm(actual[:3] - moves[0][0]) > .5:
                raise RobotError("START_POSITION_MISMATCH", "TCP lệch đầu nét quá 0.5 mm.")
            if not robot.heartbeat(deadline=PRE_MOVE_DEADLINE_S):
                raise RobotError("CONTROLLER_SAFETY_FAULT", "Controller báo lỗi trước nét viết liền.")
            robot._ok(robot._call("GetSafetyCode", deadline=PRE_MOVE_DEADLINE_S), "GetSafetyCode")
            previous = robot.read_joints()
            if previous is None or np.asarray(previous).shape != (6,) or not np.isfinite(previous).all():
                raise RobotError("INVALID_JOINT_FEEDBACK", "Không đọc được góc khớp trước nét viết liền.")
            limits = robot._joint_limits
            plan = []                                       # (start, target, speed, joints, blend radius) for every MoveL
            lengths = [float(np.linalg.norm(b - a)) for a, b, _ in moves]
            for i, (a, b, v) in enumerate(moves):
                halt_check()                                # a stop during the checks is honoured before any motion
                joints = robot._ok(robot._call("GetInverseKinRef", 0, robot._pose(b), list(previous),
                                               deadline=PRE_MOVE_DEADLINE_S), "GetInverseKinRef")[1]
                joints = np.asarray(joints, float)
                if joints.shape != (6,) or not np.isfinite(joints).all():
                    raise RobotError("INVALID_IK", "Nghiệm khớp MoveL không hợp lệ.", {"segment": i})
                if np.max(np.abs(joints - np.asarray(previous, float))) > 30:
                    raise RobotError("JOINT_BRANCH_CHANGE", "Nghiệm MoveL đổi nhánh khớp; không di chuyển.", {"segment": i})
                if limits is None or len(limits) != 12 or any(
                        q < limits[2 * j] + 5 or q > limits[2 * j + 1] - 5 for j, q in enumerate(joints)):
                    raise RobotError("JOINT_LIMIT", "Nghiệm MoveL gần giới hạn khớp; không di chuyển.", {"segment": i})
                last = i == len(moves) - 1
                # a radius never larger than half of either neighbouring segment, or the controller would skip a point
                radius = 0.0 if last else min(blend, lengths[i] / 2, lengths[i + 1] / 2)
                plan.append((a, b, v, joints, radius))
                previous = joints
            a_pts = np.array([m[0] for m in plan])
            b_pts = np.array([m[1] for m in plan])
            total_len = float(np.sum(lengths))
            accel = accel_for(robot)
            ideal = sum(L / m[2] for L, m in zip(lengths, plan))
            # never less time than the same stroke would get stop-and-go (each chord from rest to rest), plus the usual margin
            timeout = SEGMENT_TIMEOUT_BASE_S + 3 * sum(L / m[2] + m[2] / max(accel, 1e-6) for L, m in zip(lengths, plan))
            target = plan[-1][1]
            start_pt = a_pts[0]
            # how far the stroke ever gets from its start: a closed stroke (a dot, a small loop) ends where it starts, so being
            # "at the target" proves nothing until the arm has been seen away from the start
            reach = float(max(np.max(np.linalg.norm(b_pts - start_pt, axis=1)), 0.0))
            tol = float(getattr(robot.cfg, "linear_arrival_tol_mm", 0.05))
            stale_s = float(getattr(robot.cfg, "linear_stale_state_s", 0.2))
            settle_s = float(getattr(robot.cfg, "linear_settle_s", 0.1))
            packet, packet_at, fresh_seen = robot._rpc.robot_state_pkg, time.perf_counter(), False
            reached = 0                                     # the chord the arm is on; only ever moves forward
            pre_check_s = time.perf_counter() - t_begin       # start pose, health, the inverse kinematics of every chord
            while sent < min(BLEND_LOOKAHEAD, len(plan)):
                send(sent)
            started = time.perf_counter()
            starved = 0                                     # looks at the arm with nothing queued beyond the chord it is on
            anchor, stable_at, worst_off = None, None, 0.0
            moving_seen, farthest = False, 0.0
            drained_from, drained_at, drained = None, None, 0   # see "ran everything it was sent" below
            seen: dict = {}
            while True:
                halt_check()
                now = time.perf_counter()
                if now - started > timeout:
                    details = {"timeout_s": round(timeout, 2), "sent": sent, "segments": len(plan), "on_segment": reached,
                               "arrival_tolerance_mm": tol, "fresh_packet_seen": fresh_seen, **seen}
                    try:                                    # why the robot did not arrive: its own fault codes, read once
                        details["controller_errors"] = robot._call("GetRobotErrorCode", deadline=1.0)[1]
                    except Exception:                       # noqa: BLE001 - the report must not hide the original timeout
                        details["controller_errors"] = "unreadable"
                    raise RobotError("LINEAR_MOVE_TIMEOUT", "Nét viết liền chưa hoàn tất trong thời gian cho phép.", details)
                current = robot._rpc.robot_state_pkg
                if current is not packet:
                    packet, packet_at, fresh_seen = current, now, True
                elif now - packet_at > stale_s:
                    raise CommunicationLost("STALE_ROBOT_STATE", f"Không nhận phản hồi robot mới trong {stale_s * 1000:.0f} ms.")
                pose = robot._read_aligned_pose()
                if not robot.heartbeat():
                    raise RobotError("CONTROLLER_SAFETY_FAULT", "Controller báo lỗi trong nét viết liền.")
                robot._ok(robot._call("GetSafetyCode"), "GetSafetyCode")
                p = pose[:3]
                off = _off_path_mm(p, a_pts[:sent], b_pts[:sent])
                worst_off = max(worst_off, off)
                if off > BLEND_OFF_PATH_MM:
                    raise RobotError("BLEND_OFF_PATH", f"Đầu bút lệch {off:.2f} mm khỏi đường nét khi viết liền.",
                                     {"off_path_mm": round(off, 3), "limit_mm": BLEND_OFF_PATH_MM})
                farthest = max(farthest, float(np.linalg.norm(p - start_pt)))
                # where along the stroke the arm is. Forward only, and a later chord wins only when it is clearly nearer than
                # the current one: a stroke that crosses or retraces itself cannot make the count jump ahead (it only lags,
                # which queues fewer moves, never more)
                d = _chord_distances(p, a_pts[reached:sent], b_pts[reached:sent])
                j = int(np.argmin(d))
                if j > 0 and d[j] < d[0] - ADVANCE_MARGIN_MM:
                    reached += j
                if reached == sent - 1 and sent < len(plan):
                    starved += 1
                fa, fb = a_pts[reached], b_pts[reached]
                ab = fb - fa
                f = float(np.clip((p - fa) @ ab / max(float(ab @ ab), 1e-12), 0, 1))
                on_tcp(fa + ab * f, now)
                halt_check()                                # the runner's watchdog may have stopped the arm just now
                while sent < len(plan) and sent - reached < BLEND_LOOKAHEAD:
                    send(sent)
                done = robot._ok(robot._call("GetRobotMotionDone"), "GetRobotMotionDone")[1]
                if done == 0:
                    moving_seen = True
                now = time.perf_counter()
                # The controller ran everything it was sent, and more is left to send. `reached` only moves on when the arm
                # is SEEN clearly nearer a later chord, and a stroke that comes back over its own line can be missed: the
                # arm is found on the first chord's line again, still counted as on it, nothing more is sent, and both sides
                # wait until the timeout with the pen on the paper (job 6728, order 20771 stroke 194, 2026-12-21). The
                # controller's own word settles it: idle, after the arm was seen moving, and standing still within the
                # arrival tolerance of the end of the last MoveL sent. No limit is loosened: the lookahead still holds from
                # there, and the timeout, the off-path limit and every other check are as before.
                if (done == 1 and moving_seen and reached < sent - 1 and sent < len(plan)
                        and float(np.linalg.norm(p - b_pts[sent - 1])) <= tol):
                    if drained_from is None or np.linalg.norm(p - drained_from) > SETTLE_JITTER_MM:
                        drained_from, drained_at = p.copy(), now
                    elif now - drained_at >= settle_s:
                        reached, drained = sent - 1, drained + 1
                        drained_from, drained_at = None, None
                else:
                    drained_from, drained_at = None, None
                dist = float(np.linalg.norm(p - target))
                seen = {"last_pose_mm": [round(float(v), 3) for v in p], "distance_to_target_mm": round(dist, 4),
                        "last_motion_done_flag": done, "elapsed_s": round(now - started, 3)}
                # arrived: everything sent, the controller idle at the end, and the arm SEEN doing the stroke (moving, or as
                # far from the start as half the stroke's own reach)
                left_start = moving_seen or farthest >= 0.5 * reach
                if sent == len(plan) and fresh_seen and left_start and done == 1 and dist <= tol:
                    if anchor is None or np.linalg.norm(p - anchor) > SETTLE_JITTER_MM:
                        anchor, stable_at = p.copy(), now
                    elif now - stable_at >= settle_s:
                        break
                else:
                    anchor, stable_at = None, None
                time.sleep(POLL_S)
            total = time.perf_counter() - t_begin
            robot.motion_stats = {"segments": len(plan), "blended": True, "blend_mm": blend, "path_mm": round(total_len, 2),
                                  "wall_s": round(total, 2), "ideal_s_at_commanded_speed": round(ideal, 2),
                                  "effective_mm_s": round(total_len / total, 2) if total > 0 else None,
                                  "slowdown_factor": round(total / ideal, 2) if ideal > 0 else None,
                                  "off_path_max_mm": round(worst_off, 3),
                                  # the same names as stop-and-go where they mean the same thing: the checks before the arm
                                  # moves (here once per stroke), and where it really stopped compared with where it was told to
                                  "gap_mean_s": round(pre_check_s, 3), "gap_max_s": round(pre_check_s, 3),
                                  "queue_starved_looks": starved, "queue_drained_recoveries": drained,
                                  "end_error_z_mean_mm": round(float(p[2] - target[2]), 3),
                                  "end_error_z_max_mm": round(abs(float(p[2] - target[2])), 3),
                                  "end_error_xy_max_mm": round(float(np.linalg.norm(p[:2] - target[:2])), 3),
                                  "end_error_mm": round(float(np.linalg.norm(p - target)), 4)}
        except BaseException:
            if sent:
                _stop_after_sends(robot)
            else:
                try:
                    robot.stop()
                except Exception:                           # noqa: BLE001
                    pass
            raise

    def wait(self, start, target, speed, previous_packet, ctl, on_tcp):
        robot = self.robot
        vector = target - start
        length = float(np.linalg.norm(vector))
        started = time.perf_counter()
        timeout = SEGMENT_TIMEOUT_BASE_S + 3 * length / speed
        packet_at, packet = started, previous_packet
        stable_at, anchor = None, None
        fresh_seen = False
        tol = float(getattr(robot.cfg, "linear_arrival_tol_mm", 0.05))
        stale_s = float(getattr(robot.cfg, "linear_stale_state_s", 0.2))
        settle_s = float(getattr(robot.cfg, "linear_settle_s", 0.1))       # still for this long at the end = arrived
        seen: dict = {}                                         # what the last look at the robot said, for the timeout report
        while True:
            # Blocking on a pause flag would leave a controller-planned move
            # running without supervision. Stop it; never resume automatically.
            if ctl.paused.is_set():
                ctl.request_stop("Tạm dừng trong MoveL; cần kiểm tra vị trí trước khi chạy lại.")
            ctl.checkpoint()
            now = time.perf_counter()
            if now - started > timeout:
                details = {"target_mm": target.tolist(), "timeout_s": timeout, "segment_length_mm": length, "speed_mm_s": speed,
                           "arrival_tolerance_mm": tol, "fresh_packet_seen": fresh_seen, **seen}
                try:                                            # why the robot did not arrive: its own fault codes, read once
                    details["controller_errors"] = robot._call("GetRobotErrorCode", deadline=1.0)[1]
                except Exception:                               # noqa: BLE001 - the report must not hide the original timeout
                    details["controller_errors"] = "unreadable"
                raise RobotError("LINEAR_MOVE_TIMEOUT", "MoveL chưa hoàn tất trong thời gian cho phép.", details)
            # SDK replaces this structure on each decoded realtime packet.
            current_packet = robot._rpc.robot_state_pkg
            if current_packet is not packet:
                packet, packet_at, fresh_seen = current_packet, now, True
            elif now - packet_at > stale_s:
                raise CommunicationLost("STALE_ROBOT_STATE", f"Không nhận phản hồi robot mới trong {stale_s * 1000:.0f} ms.")
            pose = robot._read_aligned_pose()
            if not robot.heartbeat():
                raise RobotError("CONTROLLER_SAFETY_FAULT", "Controller báo lỗi trong MoveL.")
            robot._ok(robot._call("GetSafetyCode"), "GetSafetyCode")
            # Preserve the runner's cross-track watchdog and force monitoring.
            # Progress along the line is controller-timed, bounded by timeout.
            fraction = float(np.clip((pose[:3] - start) @ vector / (length * length), 0, 1))
            on_tcp(start + fraction * vector, time.perf_counter())
            if ctl.paused.is_set():
                ctl.request_stop("Tạm dừng trong MoveL; cần kiểm tra vị trí trước khi chạy lại.")
            ctl.checkpoint()
            done = robot._ok(robot._call("GetRobotMotionDone"), "GetRobotMotionDone")[1]
            now = time.perf_counter()
            dist = float(np.linalg.norm(pose[:3] - target))
            seen = {"last_pose_mm": [round(float(v), 3) for v in pose[:3]], "distance_to_target_mm": round(dist, 4),
                    "last_motion_done_flag": done, "elapsed_s": round(now - started, 3)}
            if fresh_seen and done == 1 and dist <= tol:
                if anchor is None or np.linalg.norm(pose[:3] - anchor) > SETTLE_JITTER_MM:
                    anchor, stable_at = pose[:3].copy(), now
                elif now - stable_at >= settle_s:
                    return pose
            else:
                anchor, stable_at = None, None
            time.sleep(POLL_S)


ALIGN_MAX_DISTANCE_MM = 1000.0    # effectively no distance limit: from wherever the pen is (above the paper) to the start; the operator watches with the E-Stop
ALIGN_MAX_DISTANCE_IN_BOX_MM = 1000.0
ALIGN_MAX_ANGLE_DEG = 90.0
ALIGN_MAX_JOINT_DELTA_DEG = 100.0  # a long move legitimately turns joints by tens of degrees; only a wrist/elbow flip is refused
ALIGN_ARRIVE_MM = 0.3
ALIGN_ARRIVE_DEG = 0.1            # same tolerance the writing moves demand at their start (START_ANGLE_TOL_DEG)


def align_to_start(robot, target, ctl, box=None, speed_mm_s=None):
    """One controller-planned straight MoveL from where the arm is to `target` WITH the fixed writing orientation.

    For the operator who has put the arm near the start by hand: it removes the few-degree orientation error that makes the writing
    moves refuse to begin. It never starts from or goes through a pose closer to the paper than the pen-up height (the caller checks the
    target and the current height), moves at the configured speed cap, and refuses large jumps. One command, no retry, stop on any
    doubt; pausing is treated as a stop."""
    cfg = robot.cfg
    if cfg.motion_method != "movel" or cfg.speed_cap_mm_s is None:
        raise RobotError("INVALID_CONFIG", "Đưa về điểm bắt đầu cần motion_method=movel và speed_cap_mm_s.")
    target = np.asarray(target, float)
    raw = np.asarray(robot._ok(robot._call("GetActualTCPPose"), "GetActualTCPPose")[1], float)
    if raw.shape != (6,) or not np.isfinite(raw).all():
        raise RobotError("INVALID_START_POSE", "Không đọc được tư thế TCP hợp lệ.")
    want = np.asarray(cfg.orientation_deg, float)

    def angle_error(pose):
        return float(np.max(np.abs((pose[3:] - want + 180.0) % 360.0 - 180.0)))

    distance, angle = float(np.linalg.norm(raw[:3] - target)), angle_error(raw)
    inside = False
    if box is not None:
        lo, hi = np.asarray(box[0], float), np.asarray(box[1], float)
        inside = bool(np.all(raw[:3] >= lo - 0.5) and np.all(raw[:3] <= hi + 0.5) and np.all(target >= lo - 0.5) and np.all(target <= hi + 0.5))
    limit = ALIGN_MAX_DISTANCE_IN_BOX_MM if inside else ALIGN_MAX_DISTANCE_MM
    if distance > limit or angle > ALIGN_MAX_ANGLE_DEG:
        raise RobotError("ALIGN_TOO_FAR", f"Đầu bút cách điểm bắt đầu {distance:.0f} mm và lệch góc {angle:.1f} độ: gần hơn bằng tay "
                         f"(tối đa {limit:g} mm{'' if inside else ' khi đang ở ngoài hộp an toàn'}, {ALIGN_MAX_ANGLE_DEG:g} độ) rồi thử lại.",
                         {"distance_mm": distance, "angle_deg": angle, "inside_safe_box": inside})
    if distance <= ALIGN_ARRIVE_MM and angle <= ALIGN_ARRIVE_DEG:
        return {"moved": False, "distance_mm": distance, "angle_deg": angle}
    if not robot.heartbeat(deadline=PRE_MOVE_DEADLINE_S):
        raise RobotError("CONTROLLER_SAFETY_FAULT", "Controller báo lỗi trước khi căn điểm bắt đầu.")
    robot._ok(robot._call("GetSafetyCode", deadline=PRE_MOVE_DEADLINE_S), "GetSafetyCode")
    joints_now = robot.read_joints()
    if joints_now is None or np.asarray(joints_now).shape != (6,) or not np.isfinite(joints_now).all():
        raise RobotError("INVALID_JOINT_FEEDBACK", "Không đọc được góc khớp trước khi căn điểm bắt đầu.")
    joints = np.asarray(robot._ok(robot._call("GetInverseKinRef", 0, robot._pose(target), joints_now, deadline=PRE_MOVE_DEADLINE_S),
                                  "GetInverseKinRef")[1], float)
    if joints.shape != (6,) or not np.isfinite(joints).all():
        raise RobotError("INVALID_IK", "Nghiệm khớp không hợp lệ.")
    delta = np.abs(joints - np.asarray(joints_now))
    if np.max(delta) > ALIGN_MAX_JOINT_DELTA_DEG:
        raise RobotError("JOINT_BRANCH_CHANGE", f"Nghiệm khớp đổi {float(np.max(delta)):.0f} độ ở khớp {int(np.argmax(delta)) + 1}: có thể là lật nhánh "
                         "khớp; không di chuyển. Đưa bút gần điểm bắt đầu hơn bằng tay.",
                         {"joints_now_deg": [round(float(v), 1) for v in joints_now], "joints_target_deg": [round(float(v), 1) for v in joints],
                          "max_delta_deg": float(np.max(delta))})
    limits = robot._joint_limits
    if limits is None or len(limits) != 12 or any(q < limits[2 * j] + 5 or q > limits[2 * j + 1] - 5 for j, q in enumerate(joints)):
        raise RobotError("JOINT_LIMIT", "Nghiệm gần giới hạn khớp; không di chuyển.")
    speed = float(cfg.speed_cap_mm_s)
    if speed_mm_s is not None:                                # slower only (the pen-mount descent to the paper), never above the cap
        if not (np.isfinite(speed_mm_s) and speed_mm_s > 0):
            raise RobotError("INVALID_CONFIG", "Tốc độ căn điểm phải là số dương.")
        speed = min(speed, float(speed_mm_s))
    previous_packet = robot._rpc.robot_state_pkg
    robot._send_linear(payload(robot._pose(target), joints, cfg.tool_id, speed, cfg.linear_accel_mm_s2))
    started = time.perf_counter()
    timeout = 10 + 3 * distance / speed + 2 * angle
    stale_s = float(getattr(cfg, "linear_stale_state_s", 0.2))
    packet, packet_at, fresh_seen, stable_at, anchor = previous_packet, started, False, None, None
    try:
        while True:
            if ctl.paused.is_set():
                ctl.request_stop("Tạm dừng khi căn điểm bắt đầu; kiểm tra vị trí trước khi làm tiếp.")
            ctl.checkpoint()
            now = time.perf_counter()
            if now - started > timeout:
                raise RobotError("ALIGN_TIMEOUT", "Chưa tới điểm bắt đầu trong thời gian cho phép.", {"timeout_s": timeout})
            current = robot._rpc.robot_state_pkg
            if current is not packet:
                packet, packet_at, fresh_seen = current, now, True
            elif now - packet_at > stale_s:
                raise CommunicationLost("STALE_ROBOT_STATE", f"Không nhận phản hồi robot mới trong {stale_s * 1000:.0f} ms.")
            pose = np.asarray(robot._ok(robot._call("GetActualTCPPose"), "GetActualTCPPose")[1], float)
            if not robot.heartbeat():
                raise RobotError("CONTROLLER_SAFETY_FAULT", "Controller báo lỗi khi căn điểm bắt đầu.")
            robot._ok(robot._call("GetSafetyCode"), "GetSafetyCode")
            done = robot._ok(robot._call("GetRobotMotionDone"), "GetRobotMotionDone")[1]
            now = time.perf_counter()
            if fresh_seen and done == 1 and np.linalg.norm(pose[:3] - target) <= ALIGN_ARRIVE_MM and angle_error(pose) <= ALIGN_ARRIVE_DEG:
                if anchor is None or np.linalg.norm(pose[:3] - anchor) > SETTLE_JITTER_MM:
                    anchor, stable_at = pose[:3].copy(), now
                elif now - stable_at >= .2:
                    return {"moved": True, "distance_mm": distance, "angle_deg": angle, "final_pose": [round(float(v), 3) for v in pose]}
            else:
                anchor, stable_at = None, None
            time.sleep(.02)
    except (RobotError, StopRequested):
        robot.stop()
        raise
