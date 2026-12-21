"""Live force relayed by the Robot Agent over WebSocket: ingest, conversion with the active calibration, watchers.

Real database for the keys, accounts and the calibration. The agent and the watchers are played by the test. Every number
is a TEST FIXTURE, not a measurement.
"""
import secrets

import pytest
from sqlalchemy import text
from starlette.websockets import WebSocketDisconnect

from app.db.session import get_engine
from app.domain.force_convert import ForceTable, force_state
from app.services import force_live
from tests.test_api_gripper_calibration import PROFILE, mine, save  # noqa: F401
from tests.test_api_orders import API
from tests.test_api_scheduling import mgr, robot, tech  # noqa: F401
from tests.test_api_workshop import _user

LIMITS = {"f_min_n": 0.6, "f_target_n": 1.0, "f_max_n": 1.6, "f_hard_n": 4.0}
HELLO = {"type": "hello", "device_id": "esp32-A1B2C3", "firmware": "1.0.0", "calibration_version": PROFILE["version"],
         "simulated": False, "rate_hz": 100}


@pytest.fixture(autouse=True)
def clean_hub():
    force_live.hub.reset()
    yield
    force_live.hub.reset()


def agent_key(robot_id: int, tech_id: int) -> str:
    """A SESSION key of this robot's technician, written straight into the table (as tests/conftest.py `agent_h` does)."""
    from app.services.robot_link import AGENT_KEY_PREFIX, hash_key
    key = AGENT_KEY_PREFIX + secrets.token_urlsafe(24)
    with get_engine().begin() as c:
        c.execute(text("""insert into robot_agents (robot_id, key_hash, key_prefix, created_by, kind, account_id, instance_id, expires_at)
                          values (:r, :h, :p, :t, 'SESSION', :t, :i, now() + interval '1 hour')"""),
                  {"r": robot_id, "h": hash_key(key), "p": key[:12], "t": tech_id, "i": "pytest-" + secrets.token_hex(4)})
    return key


def token(headers) -> str:
    return headers["Authorization"].split(" ", 1)[1]


def ingest(client, robot_id, key):
    ws = client.websocket_connect(f"{API}/technician/robots/{robot_id}/force/ingest")
    ws.__enter__()
    ws.send_json({"type": "auth", "token": key})
    return ws


def samples(*items, limits=LIMITS):
    return {"type": "samples", "items": [list(i) for i in items], "limits": limits}


# ---------------------------------------------------------------- the conversion itself
def test_table_interpolates_and_refuses_outside_the_measured_range():
    t = ForceTable(PROFILE)
    assert t.force_n(0.575) == (pytest.approx(0.75), None) and t.force_n(0.5) == (0.0, None)
    assert t.force_n(0.4998) == (0.0, None)                                  # inside the rest noise
    assert t.force_n(0.49) == (None, "SENSOR_INVALID") and t.force_n(0.70) == (None, "SENSOR_SATURATED")
    falling = ForceTable({**PROFILE, "points": [[0.5, 0.0], [0.4, 1000.0], [0.3, 2500.0]]})
    assert falling.force_n(0.45) == (pytest.approx(0.5), None) and falling.force_n(0.29) == (None, "SENSOR_SATURATED")
    assert force_state(1.0, LIMITS, "write") == "NORMAL" and force_state(0.05, LIMITS, "write") == "LOW_FORCE"
    assert force_state(0.05, LIMITS, "travel") == "NO_CONTACT" and force_state(2.0, LIMITS, "write") == "HIGH_FORCE"
    assert force_state(4.5, LIMITS, "write") == "CRITICAL_FORCE" and force_state(1.0, None, None) == "MEASURED"


# ---------------------------------------------------------------- ingest -> convert -> watch
def test_agent_signal_becomes_newtons_for_the_manager_with_the_active_calibration(client, mgr, tech, mine):
    assert save(client, tech, mine, PROFILE).status_code == 201
    assert client.get(f"{API}/manager/robots/{mine}/force", headers=mgr).json()["state"] == "OFFLINE"
    src = ingest(client, mine, agent_key(mine, tech[1]))
    try:
        src.send_json(HELLO)
        assert src.receive_json() == {"type": "ready", "calibration": "VALID"}
        with client.websocket_connect(f"{API}/manager/robots/{mine}/force/stream") as watch:
            watch.send_json({"type": "auth", "token": token(mgr)})
            snap = watch.receive_json()
            assert snap["type"] == "snapshot" and snap["connected"] and snap["calibration"] == "VALID" and snap["series"] == []
            src.send_json(samples([100.0, 1, 0.60, 1, "write"], [100.05, 2, 0.70, 1, "write"], [100.1, 3, None, 16, "write"]))
            told = watch.receive_json()                                      # the pen's limits arrived with the job: said at once
            assert told["type"] == "status" and told["status"]["limits"] == LIMITS
            frame = watch.receive_json()
            assert frame["type"] == "samples"
            a, b, c = frame["items"]
            assert a[3] == 1.0 and a[4] == "NORMAL" and a[5] == "write"
            assert b[3] is None and b[4] == "SENSOR_SATURATED"               # past the calibrated range: no number
            assert c[2] is None and c[3] is None and c[4] == "SENSOR_INVALID"
        now = client.get(f"{API}/manager/robots/{mine}/force?series=true", headers=mgr).json()
        assert now["connected"] and now["fresh"] and len(now["series"]) == 3 and now["limits"] == LIMITS
        assert now["device_id"] == "esp32-A1B2C3" and now["max_force_n"] == 2.0
        mine_view = client.get(f"{API}/technician/robots/{mine}/force", headers=tech[0]).json()
        assert mine_view["latest"]["state"] == "SENSOR_INVALID" and "series" not in mine_view
    finally:
        src.__exit__(None, None, None)
    assert client.get(f"{API}/manager/robots/{mine}/force", headers=mgr).json()["state"] == "OFFLINE"


@pytest.mark.parametrize("hello,stored,expect", [
    ({}, False, "CALIBRATION_REQUIRED"),                                     # the robot has no calibration on record
    ({"calibration_version": "another00000"}, True, "CALIBRATION_MISMATCH"),   # the workstation converts with another table
    ({"simulated": True}, True, "SIMULATED"),                                # a pretend sensor never gets newtons
])
def test_without_a_matching_calibration_the_force_is_null_never_zero(client, mgr, tech, mine, hello, stored, expect):
    if stored:
        save(client, tech, mine, PROFILE)
    src = ingest(client, mine, agent_key(mine, tech[1]))
    try:
        src.send_json({**HELLO, **hello})
        assert src.receive_json()["calibration"] == expect
        src.send_json(samples([100.0, 1, 0.60, 0, "write"]))
        src.send_json({**HELLO, **hello})                                    # round trip: the samples before it are in
        src.receive_json()
    finally:
        src.__exit__(None, None, None)
    # the hello cleared the picture; send again and read through GET while connected
    src = ingest(client, mine, agent_key(mine, tech[1]))
    try:
        src.send_json({**HELLO, **hello})
        src.receive_json()
        src.send_json(samples([100.0, 1, 0.60, 0, "write"]))
        with client.websocket_connect(f"{API}/manager/robots/{mine}/force/stream") as watch:
            watch.send_json({"type": "auth", "token": token(mgr)})
            snap = watch.receive_json()
            while not snap.get("series"):
                snap = {**snap, "series": watch.receive_json().get("items")}
        row = snap["series"][0]
        assert row[2] == 0.60 and row[3] is None and row[4] == expect
    finally:
        src.__exit__(None, None, None)


# ---------------------------------------------------------------- who may connect
def _closed_with(client, path, first):
    with client.websocket_connect(path) as ws:
        ws.send_json(first)
        try:
            msg = ws.receive_json()
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            return msg.get("code"), exc.value.code
        except WebSocketDisconnect as exc:
            return None, exc.code


def test_only_the_robots_own_agent_key_may_send(client, mgr, tech, mine, robot):
    path = f"{API}/technician/robots/{mine}/force/ingest"
    assert _closed_with(client, path, {"type": "hello"}) == (None, 4401)                       # no auth message first
    assert _closed_with(client, path, {"type": "auth", "token": token(mgr)})[1] in (4401, 4403)   # a person's login is not an agent key
    assert _closed_with(client, path, {"type": "auth", "token": "vhrs_ak_" + "x" * 30}) == ("INVALID_AGENT_KEY", 4401)
    other = _user(client, "TECHNICAL_STAFF")
    from tests.test_api_scheduling import _give, _robot
    theirs = _robot()
    _give(theirs, other[1])
    assert _closed_with(client, path, {"type": "auth", "token": agent_key(theirs, other[1])}) == ("AGENT_WRONG_ROBOT", 4403)
    src = ingest(client, mine, agent_key(mine, tech[1]))
    try:
        src.send_json(samples([1.0, 1, 0.6, 0, "write"]))                    # samples before hello
        with pytest.raises(WebSocketDisconnect) as exc:
            src.receive_json()
        assert exc.value.code == 4400
    finally:
        src.__exit__(None, None, None)


def test_watching_needs_a_login_with_the_right_role_and_robot(client, mgr, tech, mine):
    mpath, tpath = f"{API}/manager/robots/{mine}/force/stream", f"{API}/technician/robots/{mine}/force/stream"
    assert _closed_with(client, mpath, {"type": "auth", "token": "nonsense"})[1] == 4401
    assert _closed_with(client, mpath, {"type": "auth", "token": token(tech[0])}) == ("FORBIDDEN", 4403)
    stranger = _user(client, "TECHNICAL_STAFF")
    assert _closed_with(client, tpath, {"type": "auth", "token": token(stranger[0])}) == ("ROBOT_NOT_FOUND", 4403)
    assert _closed_with(client, mpath, {"type": "auth", "token": agent_key(mine, tech[1])}) == ("AGENT_ROUTE_NOT_ALLOWED", 4403)
    with client.websocket_connect(tpath) as ws:
        ws.send_json({"type": "auth", "token": token(tech[0])})
        assert ws.receive_json()["type"] == "snapshot"
    assert client.get(f"{API}/technician/robots/{mine}/force", headers=stranger[0]).status_code == 404
    assert client.get(f"{API}/manager/robots/{mine}/force", headers=tech[0]).status_code == 403


def test_a_threshold_only_workstation_is_shown_by_level_and_never_in_newtons():
    """No database: the hub alone. The workstation has no newton profile and watches two levels of the raw signal."""
    hub = force_live.hub
    hub.source_opened(7, {"device_id": "esp32-A1B2C3", "mode": "THRESHOLD", "calibration_version": None}, ForceTable(PROFILE))
    hub.ingest(7, {"items": [[1.0, 1, 0.557, 32, "write"], [1.1, 2, 0.585, 32 | 64 | 1, "write"], [1.2, 3, 0.60, 32 | 64 | 2 | 1, "write"],
                             [1.3, 4, None, 16, "write"]], "limits": LIMITS})
    r = hub.robot(7)
    rows = list(r.ring)
    assert [x[4] for x in rows] == ["THRESHOLD_WATCH", "HIGH_FORCE", "CRITICAL_FORCE", "SENSOR_INVALID"]
    assert all(x[3] is None for x in rows)                       # a table on record is NOT used: the workstation converts nothing
    assert r.status()["calibration"] == "THRESHOLD_ONLY" and r.status()["latest"]["force_n"] is None
