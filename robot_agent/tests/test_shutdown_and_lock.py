"""S3 / S4 (2026-12-03): an agent stopped while the backend hangs keeps the run's real result and leaves nothing that blocks the
next agent: the outbox has the result before it is sent, the backend is not waited for on the way out, and a lock left by a
process that is certainly gone is taken over."""
import json
import os
import subprocess
import sys

import httpx
import pytest

from vhrs_agent import bridge as bridge_mod
from vhrs_agent import proc
from vhrs_agent.bridge import BackendBridge, BridgeError
from vhrs_agent.ops import CloseOutbox, OpsReporter
from vhrs_agent.runner import ControllerLock, RunRefused


def test_the_result_is_kept_before_it_is_sent(tmp_path):
    outbox = CloseOutbox(tmp_path / "pending_closes.json")
    outbox.opened("r1")
    seen = {}

    class DiesWhileSending:
        def close_run(self, run_id, **fields):
            seen["file"] = json.loads((tmp_path / "pending_closes.json").read_text(encoding="utf-8"))
            raise BridgeError(504, "BACKEND_TIMEOUT", "backend hangs")

    OpsReporter(DiesWhileSending(), robot_id=46, outbox=outbox).close_run(
        "r1", result="STOPPED", completed=36, total=45, summary={"reason": "app stopped the agent"})
    assert seen["file"][0]["fields"]["completed_strokes"] == 36             # already on disk while the call hung
    assert outbox.recover() == 0                                            # a restart has nothing to guess
    assert outbox.pending()[0]["fields"]["result"] == "STOPPED"


def test_a_sent_result_leaves_the_outbox(tmp_path):
    outbox = CloseOutbox(tmp_path / "pending_closes.json")
    outbox.opened("r1")

    class Ok:
        def close_run(self, run_id, **fields):
            return None

    OpsReporter(Ok(), robot_id=46, outbox=outbox).close_run("r1", result="DONE", completed=45, total=45, summary=None)
    assert outbox.pending() == [] and outbox.recover() == 0


def test_shutting_down_never_waits_for_the_backend():
    calls = []
    br = BackendBridge("http://backend.test", "tok", transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={})))
    bridge_mod.SHUTTING_DOWN.set()
    with pytest.raises(BridgeError) as e:
        br._req("POST", "/alerts", json={})
    assert e.value.code == "AGENT_SHUTTING_DOWN" and calls == []


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_a_lock_left_by_a_dead_process_is_taken_over(tmp_path):
    path = tmp_path / "agent.lock"
    pid = _dead_pid()
    path.write_text(f"pid={pid}\n", encoding="ascii")                     # the old format (pid only), as on 3/12
    with ControllerLock(path) as lock:
        assert lock.cleared == {"pid": pid, "started": None}
        assert f"pid={os.getpid()}" in path.read_text(encoding="ascii")
    assert not path.exists()


def test_a_lock_of_a_live_process_is_never_taken(tmp_path):
    path = tmp_path / "agent.lock"
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        path.write_text(f"pid={child.pid}\nstarted={proc.start_mark(child.pid)}\n", encoding="ascii")
        with pytest.raises(RunRefused) as e:
            ControllerLock(path).__enter__()
        assert e.value.code == "CONTROLLER_BUSY" and path.exists()
        path.write_text(f"pid={child.pid}\n", encoding="ascii")            # alive, moment unknown: still a person's call
        with pytest.raises(RunRefused):
            ControllerLock(path).__enter__()
    finally:
        child.kill()
        child.wait()


def test_a_reused_process_id_does_not_keep_a_lock(tmp_path):
    path = tmp_path / "agent.lock"
    mark = proc.start_mark(os.getpid())
    path.write_text(f"pid={os.getpid() + 0}\nstarted={mark + 1}\n", encoding="ascii")
    # the id is alive (this test) but was created at another moment: whoever wrote the file is gone
    assert proc.owner_state(os.getpid(), mark + 1) == proc.GONE
    assert proc.owner_state(os.getpid(), mark) == proc.ALIVE


def test_an_unreadable_lock_still_needs_a_person(tmp_path):
    path = tmp_path / "agent.lock"
    path.write_text("garbage", encoding="ascii")
    with pytest.raises(RunRefused):
        ControllerLock(path).__enter__()
