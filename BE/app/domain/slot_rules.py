"""Pure rules that make a job's slot binding (owner 2026-12-23): when it may start, when it is late, missed or over time.

Before, the slot was checked only when the Manager booked it; the technician could start any job at any time, a job nobody
started stayed SCHEDULED for ever, and a robot still writing past its slot counted as free.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.scheduling_rules import WorkCalendar

MIN_REMAINING_MIN = 5          # a running job past its estimate still needs at least this long
LEAD_GRACE_MIN = 15            # a suggestion stays bookable this long after it was shown (it starts at now + lead)

IN_PROGRESS = ("PREPARING", "WRITING", "PAUSED")


@dataclass(frozen=True)
class SlotRules:
    early_min: int = 30        # preparing opens this long before the slot
    remind_min: int = 15       # not started this long after the slot began: remind the technician
    alert_min: int = 60        # ... and this long: tell the Manager

    def opens_at(self, slot_start: datetime) -> datetime:
        return slot_start - timedelta(minutes=self.early_min)

    def missed_at(self, slot_start: datetime, slot_end: datetime) -> datetime:
        """The slot is lost when it is over; a short one is given until the Manager's alert, or being a few minutes late for a
        25-minute job would already lose it."""
        return max(slot_end, slot_start + timedelta(minutes=self.alert_min))


def after(cal: WorkCalendar, now: datetime, minutes: float) -> datetime:
    """End of `minutes` of work begun now: in working time while the workshop is open, straight on when somebody works outside it."""
    if cal.next_open(now) == now.astimezone(cal.tz):
        return cal.add_working_minutes(now, minutes)
    return now + timedelta(minutes=minutes)


def expected_end(cal: WorkCalendar, now: datetime, *, status: str, slot_end: datetime, estimated_min: int, prep_min: int,
                 started_at: datetime | None) -> datetime:
    """When the robot and the technician are free again. A job in progress holds them until it is done, whatever its slot says."""
    if status not in IN_PROGRESS:
        return slot_end
    left = max(estimated_min - prep_min, MIN_REMAINING_MIN)
    if started_at is not None:
        left = max(left - (now - started_at).total_seconds() / 60, MIN_REMAINING_MIN)
    return max(slot_end, after(cal, now, left))


def slot_state(rules: SlotRules, now: datetime, *, status: str, slot_start: datetime, slot_end: datetime,
               missed: bool = False) -> str:
    """WAITING (too early) | OPEN (may start) | LATE | MISSED | RUNNING | OVERRUN | CLOSED."""
    if status == "SCHEDULED":
        if missed or now >= rules.missed_at(slot_start, slot_end):
            return "MISSED"
        if now < rules.opens_at(slot_start):
            return "WAITING"
        return "LATE" if now >= slot_start + timedelta(minutes=rules.remind_min) else "OPEN"
    if status in IN_PROGRESS:
        return "OVERRUN" if now > slot_end else "RUNNING"
    return "CLOSED"
