"""Hall force sensor calibration profiles per robot (migration 0045) and the FORCE_HIGH warning.

Real database. The workstation is simulated by the test: the profile below is a TEST FIXTURE shaped like the one
robot_agent builds (`CalibrationProfile.as_dict()`), not a measurement of any gripper.
"""
import copy

import pytest

from tests.test_api_orders import API, _sql
from tests.test_api_scheduling import _give, mgr, robot, tech  # noqa: F401
from tests.test_api_workshop import _user  # noqa: F401

T, M = f"{API}/technician", f"{API}/manager"

PROFILE = {"schema": 1, "device_id": "esp32-A1B2C3", "version": "1a2b3c4d5e6f", "rest_noise": 0.0004,
           "points": [[0.5, 0.0], [0.55, 500.0], [0.6, 1000.0], [0.6667, 2000.0]], "method": "piecewise_linear",
           "firmware": "1.0.0", "sensor_model": "KY-035 (49E) + ADS1115", "gripper_id": "G1", "reference": "test fixture scale 0.01 g",
           "calibrated_by": "Ky Thuat", "calibrated_at": "2026-12-09T08:00:00Z",
           "quality": {"levels": 3, "check_points": 1, "mae_mn": 3.0, "max_error_mn": 3.0, "repeatability_mn": 5.0,
                       "hysteresis_mn": 8.0, "valid_force_mn": [0.0, 2000.0]}}


def other(**changes):
    p = copy.deepcopy(PROFILE)
    p.update(changes)
    return p


@pytest.fixture
def mine(client, robot, tech):
    _give(robot, tech[1]["id"] if isinstance(tech[1], dict) else tech[1])
    return robot


def save(client, tech, robot_id, profile):
    return client.post(f"{T}/robots/{robot_id}/gripper-calibrations", headers=tech[0], json={"profile": profile})


def test_a_robot_starts_without_a_force_calibration_and_keeps_one_active_profile(client, mgr, tech, mine):
    assert client.get(f"{M}/robots/{mine}/gripper-calibrations", headers=mgr).json() == []        # empty = not calibrated
    first = save(client, tech, mine, PROFILE)
    assert first.status_code == 201, first.text
    row = first.json()
    assert row["is_active"] and row["version"] == PROFILE["version"] and row["max_force_n"] == 2.0
    assert row["device_id"] == "esp32-A1B2C3" and row["quality"]["check_points"] == 1 and row["profile"]["points"][0] == [0.5, 0.0]

    again = save(client, tech, mine, PROFILE)                                                    # the agent retries after a lost reply
    assert again.status_code == 200 and again.json()["id"] == row["id"]

    second = save(client, tech, mine, other(version="ffff00001111", calibrated_at="2026-12-10T08:00:00Z"))
    assert second.status_code == 201
    rows = client.get(f"{T}/robots/{mine}/gripper-calibrations", headers=tech[0]).json()
    assert [(r["version"], r["is_active"]) for r in rows] == [("ffff00001111", True), (PROFILE["version"], False)]
    assert rows[1]["retired_at"] and rows[1]["retired_reason"]
    assert _sql("select count(*) from audit_logs where action='GRIPPER_CALIBRATION_SAVE' and entity_id in (:a, :b)",
                a=rows[0]["id"], b=rows[1]["id"]) == 2


@pytest.mark.parametrize("change", [
    {"simulated": True},                                                    # the pretend sensor never becomes a record
    {"points": [[0.5, 0.0], [0.6, 1000.0]]},                                # too few forces
    {"points": [[0.5, 100.0], [0.55, 500.0], [0.6, 1000.0], [0.7, 2000.0]]},   # no rest point
    {"points": [[0.5, 0.0], [0.55, 900.0], [0.6, 800.0], [0.7, 2000.0]]},   # not monotonic
    {"quality": None},                                                      # nothing was measured about its accuracy
    {"quality": {**PROFILE["quality"], "check_points": 0}},                 # no independent check point
    {"reference": " "},                                                     # no reference force device named
    {"calibrated_at": "yesterday"},
])
def test_a_profile_that_cannot_be_a_real_calibration_is_refused(client, tech, mine, change):
    r = save(client, tech, mine, other(**change))
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_GRIPPER_CALIBRATION", r.text
    assert _sql("select count(*) from gripper_calibrations where robot_id=:r", r=mine) == 0


def test_only_the_robots_technician_saves_and_only_a_manager_retires(client, mgr, tech, mine):
    stranger = _user(client, "TECHNICAL_STAFF")
    assert save(client, stranger, mine, PROFILE).status_code == 404         # not my robot
    assert client.post(f"{T}/robots/{mine}/gripper-calibrations", headers=mgr, json={"profile": PROFILE}).status_code == 403
    cid = save(client, tech, mine, PROFILE).json()["id"]
    assert client.post(f"{M}/gripper-calibrations/{cid}/retire", headers=tech[0], json={"reason": "x"}).status_code == 403
    assert client.post(f"{M}/gripper-calibrations/{cid}/retire", headers=mgr, json={"reason": " "}).json()["error"]["code"] == "REASON_REQUIRED"
    done = client.post(f"{M}/gripper-calibrations/{cid}/retire", headers=mgr, json={"reason": "Thay nam châm"})
    assert done.status_code == 200 and not done.json()["is_active"] and done.json()["retired_reason"] == "Thay nam châm"
    assert client.post(f"{M}/gripper-calibrations/{cid}/retire", headers=mgr, json={"reason": "again"}).status_code == 409
    assert client.get(f"{M}/robots/{mine}/gripper-calibrations", headers=mgr).json()[0]["is_active"] is False


def test_force_high_is_a_level_2_warning_that_does_not_advise_the_estop(client, tech, mine):
    r = client.post(f"{T}/alerts", headers=tech[0], json={"robot_id": mine, "code": "FORCE_HIGH", "details": {"reason": "test"}})
    assert r.status_code in (200, 201), r.text
    assert r.json()["level"] == 2 and r.json()["estop_advised"] is False
