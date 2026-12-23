"""Pure rules of the enforced slot (domain/slot_rules.py)."""
from datetime import datetime, timedelta

import pytest

from app.domain import scheduling_rules as sr
from app.domain import slot_rules as sl

CAL = sr.WorkCalendar.from_setting(None)
RULES = sl.SlotRules()
T0 = datetime(2026, 12, 21, 9, 0, tzinfo=CAL.tz)              # a Monday


def _m(n):
    return T0 + timedelta(minutes=n)


@pytest.mark.parametrize("status,now,length,state", [
    ("SCHEDULED", -31, 120, "WAITING"), ("SCHEDULED", -30, 120, "OPEN"), ("SCHEDULED", 14, 120, "OPEN"),
    ("SCHEDULED", 15, 120, "LATE"), ("SCHEDULED", 119, 120, "LATE"), ("SCHEDULED", 120, 120, "MISSED"),
    ("SCHEDULED", 30, 25, "LATE"), ("SCHEDULED", 60, 25, "MISSED"),          # a short slot is given an hour
    ("PREPARING", 10, 25, "RUNNING"), ("PAUSED", 26, 25, "OVERRUN"), ("WRITTEN", 500, 25, "CLOSED"), ("CANCELLED", 0, 25, "CLOSED")])
def test_slot_state(status, now, length, state):
    assert sl.slot_state(RULES, _m(now), status=status, slot_start=T0, slot_end=_m(length)) == state


def test_a_recorded_miss_stays_missed():
    assert sl.slot_state(RULES, _m(0), status="SCHEDULED", slot_start=T0, slot_end=_m(60), missed=True) == "MISSED"


def _end(status, now, started=None):
    return sl.expected_end(CAL, _m(now), status=status, slot_end=_m(60), estimated_min=60, prep_min=15,
                           started_at=None if started is None else _m(started))


def test_a_job_in_progress_holds_the_robot_until_it_is_done():
    assert _end("SCHEDULED", 300) == _m(60)
    assert _end("PREPARING", 5) == _m(60)
    assert _end("PREPARING", 50) == _m(95)                    # 45 minutes of writing are still ahead
    assert _end("WRITING", 50, started=40) == _m(85)
    assert _end("WRITING", 200, started=15) == _m(205)        # past every estimate: still busy


def test_work_outside_opening_hours_runs_straight_on():
    night = T0.replace(hour=20)
    assert sl.after(CAL, night, 30) == night + timedelta(minutes=30)
    late = T0.replace(hour=16, minute=50)
    assert sl.after(CAL, late, 30) == T0.replace(day=22, hour=8, minute=20)
