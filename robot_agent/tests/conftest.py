import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))             # robot_agent/
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BE"))      # app.* (shared deterministic geometry)

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _agent_not_shutting_down():
    """S3: `bridge.SHUTTING_DOWN` is process-wide; a test of the shutdown path must not leave it set for the next test."""
    from vhrs_agent import bridge
    bridge.SHUTTING_DOWN.clear()
    yield
    bridge.SHUTTING_DOWN.clear()
