"""Owner 2026-12-08: the PROGRESS event of each stroke is sent from a thread, so the arm does not wait for the backend between strokes."""
import threading
import time

from vhrs_agent.runner import JobRunner


class SlowBridge:
    def __init__(self, delay_s):
        self.delay_s, self.seen, self.lock = delay_s, [], threading.Lock()

    def event(self, job_id, kind, **fields):
        time.sleep(self.delay_s)
        with self.lock:
            self.seen.append((kind, fields.get("stroke_index")))


def _runner(bridge):
    r = JobRunner.__new__(JobRunner)                       # only the event plumbing is under test
    import queue
    r.bridge, r.log, r._bg, r._bg_thread = bridge, None, queue.Queue(), None
    r.snap = type("S", (), {"job_id": 7})()
    return r


def test_progress_does_not_block_and_keeps_its_order():
    bridge = SlowBridge(0.05)
    r = _runner(bridge)
    t0 = time.perf_counter()
    for i in range(5):
        r._event("PROGRESS", stroke_index=i)
    assert time.perf_counter() - t0 < 0.04                 # five slow sends, none waited for
    r._drain_events()
    assert bridge.seen == [("PROGRESS", i) for i in range(5)]


def test_a_stop_event_is_sent_after_the_progress_before_it():
    bridge = SlowBridge(0.03)
    r = _runner(bridge)
    r._event("PROGRESS", stroke_index=0)
    r._event("PROGRESS", stroke_index=1)
    r._event("ESTOP", stroke_index=1)                      # synchronous: on return it has been sent
    assert bridge.seen == [("PROGRESS", 0), ("PROGRESS", 1), ("ESTOP", 1)]


def test_a_failing_backend_never_reaches_the_run():
    class Broken:
        def event(self, *a, **k):
            raise OSError("no network")
    r = _runner(Broken())
    r._event("PROGRESS", stroke_index=0)
    r._drain_events(timeout_s=2.0)
    assert r._bg.unfinished_tasks == 0
