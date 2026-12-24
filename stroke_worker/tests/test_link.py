import json

import httpx
import pytest

from test_sketch import document, hand_guide
from vhrs_strokes.cards import NoCards
from vhrs_strokes.config import Config
from vhrs_strokes.link import KeyRefused, Link
from vhrs_strokes.weights import REVISION

CFG = Config("https://be.test", "secret-key", "gpu-1", poll_s=3)
JOB = {"id": 7, "lease_token": "L1", "source_sha256": "ab" * 32}


class Backend:
    """Answers from a script: per path a list of (status, body) or an exception; the last one is repeated."""
    def __init__(self, **script):
        self.script, self.calls = script, []

    def __call__(self, request):
        path = request.url.path.removeprefix("/api/v1/stroke-worker/")
        self.calls.append((path, json.loads(request.content), request.headers["authorization"]))
        answers = self.script.get(path.split("/")[-1], [(200, {"ok": True})])
        a = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(a, Exception):
            raise a
        return httpx.Response(a[0], json=a[1])

    def bodies(self, end):
        return [b for p, b, _ in self.calls if p.endswith(end)]


def link(backend, derender=hand_guide):
    waits = []
    made = Link(CFG, derender, transport=httpx.MockTransport(backend), sleep=waits.append)
    made.waits = waits
    return made


def test_no_job_waits_for_the_next_round():
    be = Backend(claim=[(200, {"job": None})])
    assert link(be).step() == 3
    path, body, auth = be.calls[0]
    assert path == "claim" and auth == "Bearer secret-key" and body["worker"] == "gpu-1" and body["model_revision"] == REVISION


def test_a_job_is_done_and_answered():
    be = Backend(claim=[(200, {"job": {**JOB, "document": document()}})])
    assert link(be).step() == 0
    assert be.calls[-1][0] == "jobs/7/result"
    body = be.bodies("result")[0]
    assert body["lease_token"] == "L1" and body["source_sha256"] == JOB["source_sha256"]
    assert body["result"]["stats"]["applied"] == 2 and "points" not in json.dumps(body)


def test_a_failing_model_is_reported_and_the_worker_goes_on():
    def broken(_):
        raise RuntimeError("out of memory")
    be = Backend(claim=[(200, {"job": {**JOB, "document": document()}}), (200, {"job": None})])
    made = link(be, broken)
    assert made.step() == 0 and made.step() == 3
    assert be.bodies("fail")[0]["error"] == "RuntimeError: out of memory" and not be.bodies("result")


def test_without_a_card_the_program_ends_and_the_job_is_not_failed():
    def gone(_):
        raise NoCards("every graphics card has stopped")
    be = Backend(claim=[(200, {"job": {**JOB, "document": document()}})])
    with pytest.raises(NoCards):
        link(be, gone).step()
    assert not be.bodies("fail") and not be.bodies("result")


def test_the_answer_is_sent_again_after_a_short_outage():
    be = Backend(claim=[(200, {"job": {**JOB, "document": document()}})],
                 result=[httpx.ConnectError("down"), (503, {}), (200, {"ok": True})])
    made = link(be)
    assert made.step() == 0 and len(be.bodies("result")) == 3 and made.waits == [1, 2]


def test_an_answer_nobody_wants_is_dropped():
    be = Backend(claim=[(200, {"job": {**JOB, "document": document()}})], result=[(409, {"code": "LEASE_LOST"})])
    assert link(be).step() == 0 and len(be.bodies("result")) == 1


def test_a_lost_network_is_waited_out_longer_and_longer():
    be = Backend(claim=[httpx.ConnectError("down")])
    made = link(be)
    assert [made.step() for _ in range(5)] == [6, 12, 24, 48, 60]
    be.script["claim"] = [(200, {"job": None})]
    assert made.step() == 3 and made.failures == 0


def test_a_backend_without_these_calls_yet_is_waited_out():
    assert link(Backend(claim=[(404, {})])).step() == 6


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_stops_the_worker(status):
    with pytest.raises(KeyRefused):
        link(Backend(claim=[(status, {})])).step()


def test_the_heartbeat_names_the_job_in_hand():
    seen = []

    def guide(pictures):
        made.beat()
        return hand_guide(pictures)
    be = Backend(claim=[(200, {"job": {**JOB, "document": document()}})])
    made = link(be, guide)
    made.beat()
    made.step()
    made.beat()
    seen = [b.get("job_id") for b in be.bodies("heartbeat")]
    assert seen == [None, 7, None]                               # one call of the model for the two words
