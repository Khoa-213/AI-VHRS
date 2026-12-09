"""ROBOT_NOT_READY says which case it is and what to do (2026-12-08): no answer, an E-Stop, or a controller error that may
need the control box switched off and on."""
from types import SimpleNamespace

from vhrs_agent.port import not_ready


def test_controller_error_says_power_cycle_and_codes():
    msg, details = not_ready(SimpleNamespace(last_health={"controller_errors": [5, 2], "estop": 0}))
    assert "mã chính 5, mã phụ 2" in msg and "tắt nguồn tủ" in msg and "E-Stop đang nhấn" not in msg
    assert details == {"controller_errors": [5, 2], "estop": 0}


def test_estop_only():
    msg, _ = not_ready(SimpleNamespace(last_health={"controller_errors": [0, 0], "estop": 1}))
    assert "E-Stop đang nhấn" in msg and "mã chính" not in msg


def test_unreachable_and_unknown():
    msg, details = not_ready(SimpleNamespace(last_health={"unreachable": True}))
    assert "không phản hồi" in msg and details == {"unreachable": True}
    msg, details = not_ready(object())                                  # SIM / MOCK robots keep no health
    assert msg == "Robot không phản hồi hoặc đang báo lỗi / dừng khẩn." and details is None
