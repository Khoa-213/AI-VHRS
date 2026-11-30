"""Real robot work the backend never heard of, sent later from the workstation's logs (owner 2026-11-30). Files and fakes only:
no robot, no network."""
import json
import os
import time

import pytest

from vhrs_agent.backfill import Backfill, read_run


def _run_log(run_dir, job_id, run_id, *, mode="REAL", dry=False, end=None, age_s=3600.0, total=10):
    path = run_dir / f"job{job_id}" / f"run-{run_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time() - age_s
    rows = [{"seq": 1, "ts": t0, "kind": "robot_info"},
            {"seq": 2, "ts": t0 + 1, "kind": "run_start", "job_id": job_id, "mode": mode, "dry_run": dry, "digest": "d" * 64,
             "start_stroke": 0, "total": total},
            {"seq": 3, "ts": t0 + 30, "kind": "command", "move": "write", "stroke": 0}]
    if end is not None:
        rows.append({"seq": 4, "ts": t0 + 60, "kind": "run_end", **end})
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    os.utime(path, (t0 + 60, t0 + 60))
    return path


class FakeBridge:
    def __init__(self, fail=None):
        self.calls, self.fail, self.known = [], fail or {}, set()

    def _answer(self, key):
        err = self.fail.get(key)
        if err is not None:
            raise err
        created = key not in self.known
        self.known.add(key)
        return {"created": created}

    def backfill_run(self, job_id, **body):
        self.calls.append(("run", job_id, body))
        return self._answer(body["run_id"])

    def backfill_pen_move(self, job_id, **body):
        self.calls.append(("move", job_id, body))
        return self._answer(body["move_id"])


class Err(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def test_a_real_run_log_becomes_the_backfill_record(tmp_path):
    p = _run_log(tmp_path, 7, "20261130-101500-j7-abc123", end={"state": "STOPPED", "reason": "operator STOP", "completed_strokes": 4,
                                                                 "total_strokes": 10, "duration_s": 58.2, "fault": None,
                                                                 "force_summary": {"in_band_pct": 98.0}})
    item = read_run(p)
    body = item["body"]
    assert item["job_id"] == 7 and item["key"] == "run:20261130-101500-j7-abc123"
    assert (body["result"], body["completed_strokes"], body["total_strokes"], body["dry_run"]) == ("STOPPED", 4, 10, False)
    assert body["summary"] == {"reason": "operator STOP", "duration_s": 58.2, "in_band_pct": 98.0, "source": "workstation_log"}
    assert body["started_at"] < body["ended_at"]


def test_a_run_without_its_end_is_unknown_and_simulator_runs_are_not_sent(tmp_path):
    assert read_run(_run_log(tmp_path, 7, "r-noend-0001"))["body"]["result"] == "UNKNOWN"
    assert read_run(_run_log(tmp_path, 7, "r-sim-0001", mode="SIM", end={"state": "DONE", "completed_strokes": 10})) is None
    dry = read_run(_run_log(tmp_path, 7, "r-dry-0001", dry=True, end={"state": "DRY_RUN_DONE", "completed_strokes": 10}))
    assert dry["body"]["dry_run"] is True and dry["body"]["result"] == "DRY_RUN_DONE"


def test_each_record_is_sent_once_and_a_lost_link_is_retried(tmp_path):
    _run_log(tmp_path, 7, "r-done-0001", end={"state": "DONE", "completed_strokes": 10, "total_strokes": 10})
    _run_log(tmp_path, 8, "r-gone-0001", end={"state": "DONE", "completed_strokes": 10, "total_strokes": 10})
    _run_log(tmp_path, 9, "r-link-0001", end={"state": "FAULT", "completed_strokes": 2, "total_strokes": 10})
    _run_log(tmp_path, 9, "r-live-0001", age_s=30)                       # still being written: the live report covers it
    os.utime(tmp_path / "job9" / "run-r-live-0001.jsonl")
    bf = Backfill(tmp_path)
    bridge = FakeBridge({"r-gone-0001": Err("JOB_ROBOT_CHANGED"), "r-link-0001": Err("BACKEND_UNREACHABLE")})
    assert bf.flush(bridge) == {"sent": 1, "known": 0, "given_up": 1, "failed": 1}
    assert bf.flush(bridge) == {"sent": 0, "known": 0, "given_up": 0, "failed": 0}       # not again within EVERY_S
    bridge.fail.pop("r-link-0001")
    assert bf.flush(bridge, force=True) == {"sent": 1, "known": 0, "given_up": 0, "failed": 0}   # only the one the link lost
    assert [c[2]["run_id"] for c in bridge.calls].count("r-done-0001") == 1
    sent = json.loads((tmp_path / "backfill_sent.json").read_text())
    assert sent["run:r-gone-0001"]["outcome"] == "given_up:JOB_ROBOT_CHANGED" and sent["run:r-done-0001"]["outcome"] == "sent"


def test_a_run_the_backend_already_had_is_remembered_as_known(tmp_path):
    _run_log(tmp_path, 7, "r-known-0001", end={"state": "DONE", "completed_strokes": 10, "total_strokes": 10})
    bridge = FakeBridge()
    bridge.known.add("r-known-0001")
    assert Backfill(tmp_path).flush(bridge, force=True)["known"] == 1
    assert Backfill(tmp_path).flush(bridge, force=True) == {"sent": 0, "known": 0, "given_up": 0, "failed": 0}


def test_pen_moves_from_the_workstation_console_are_logged_and_sent(tmp_path):
    """The local align-start route never goes through the backend: every move is written to motions.jsonl, refused ones too."""
    from test_server_api import auth, enable, real_service

    svc, here, _ = real_service(tmp_path)
    token = here.post("/api/jobs/12/load", headers=auth()).json()["authorization_token"]
    enable(tmp_path)
    refused = here.post("/api/jobs/12/align-start", headers=auth(), json={"mode": "real", "authorization": "AUTHORIZE-12-wrong"})
    assert refused.status_code == 409
    moved = here.post("/api/jobs/12/align-start", headers=auth(), json={"mode": "real", "authorization": token})
    assert moved.status_code == 200, moved.text
    here.post("/api/jobs/12/align-start", headers=auth(), json={"mode": "sim"})
    rows = [json.loads(line) for line in (svc.cfg.run_dir / "motions.jsonl").read_text().splitlines()]
    assert [(r["mode"], r["ok"], r.get("error_code")) for r in rows] == [("REAL", False, "AUTHORIZATION_REQUIRED"),
                                                                       ("REAL", True, None), ("SIM", True, None)]
    bridge = FakeBridge()
    assert svc.backfill.flush(bridge, force=True)["sent"] == 2                         # the two REAL ones, not the simulator
    moves = [c for c in bridge.calls if c[0] == "move"]
    assert {c[1] for c in moves} == {12} and sorted(c[2]["ok"] for c in moves) == [False, True]
    assert all(c[2]["started_at"] <= c[2]["ended_at"] for c in moves)


@pytest.mark.parametrize("state, completed, expected", [("DONE", 3, "STOPPED"), ("DONE", 10, "DONE"), ("WEIRD", 1, "UNKNOWN")])
def test_a_result_the_backend_would_refuse_is_made_honest_first(tmp_path, state, completed, expected):
    """DONE is the written copy: a log that says DONE with strokes missing is sent as STOPPED, never as DONE."""
    p = _run_log(tmp_path, 7, f"r-{state.lower()}-{completed:04d}", end={"state": state, "completed_strokes": completed,
                                                                            "total_strokes": 10})
    assert read_run(p)["body"]["result"] == expected
