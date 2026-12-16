"""Working-interval machine calendar with shift merging, timezone conversion, and downtime."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from carpet_planner.planning.models import DowntimeEvent, ShiftWindow


@dataclass(frozen=True)
class WorkingInterval:
    """Half-open working minute interval ``[start_minute, end_minute)`` from plan start."""

    start_minute: int
    end_minute: int

    def __post_init__(self) -> None:
        if self.start_minute < 0 or self.end_minute <= self.start_minute:
            raise ValueError(
                f"Invalid WorkingInterval [{self.start_minute}, {self.end_minute})."
            )


def _merge_intervals(raw_intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not raw_intervals:
        return []
    ordered = sorted(raw_intervals)
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _subtract_intervals(
    base: list[tuple[int, int]], blocked: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    if not base or not blocked:
        return base
    current = list(base)
    for block_start, block_end in _merge_intervals(blocked):
        next_intervals: list[tuple[int, int]] = []
        for iv_start, iv_end in current:
            if block_end <= iv_start or block_start >= iv_end:
                next_intervals.append((iv_start, iv_end))
                continue
            if block_start > iv_start:
                next_intervals.append((iv_start, block_start))
            if block_end < iv_end:
                next_intervals.append((block_end, iv_end))
        current = next_intervals
    return current


class MachineCalendar:
    """Discrete-minute working calendar for a single machine over a planning horizon."""

    def __init__(
        self,
        machine_code: str,
        horizon_minutes: int,
        intervals: Sequence[WorkingInterval],
    ) -> None:
        if horizon_minutes <= 0:
            raise ValueError("horizon_minutes must be positive")
        ordered = tuple(sorted(intervals, key=lambda iv: (iv.start_minute, iv.end_minute)))
        for idx, iv in enumerate(ordered):
            if iv.end_minute > horizon_minutes:
                raise ValueError(
                    f"Interval {iv} exceeds horizon_minutes ({horizon_minutes})."
                )
            if idx > 0 and iv.start_minute <= ordered[idx - 1].end_minute:
                raise ValueError("Working intervals must be strictly disjoint and non-touching.")

        self.machine_code = machine_code
        self.horizon_minutes = horizon_minutes
        self.intervals = ordered
        self._ends = tuple(iv.end_minute for iv in ordered)

    @classmethod
    def from_shifts(
        cls,
        machine_code: str,
        shifts: Sequence[ShiftWindow],
        plan_start_utc: datetime,
        site_timezone: str = "Europe/Istanbul",
        horizon_days: int = 60,
        downtimes: Sequence[DowntimeEvent] = (),
    ) -> MachineCalendar:
        """Build a merged working calendar in UTC-offset minutes from local shift windows."""
        if plan_start_utc.tzinfo is None or plan_start_utc.utcoffset() is None:
            raise ValueError("plan_start_utc must be timezone-aware")
        if horizon_days <= 0:
            raise ValueError("horizon_days must be positive")

        machine_shifts = [s for s in shifts if s.machine_code == machine_code]
        if not machine_shifts:
            raise ValueError(f"No shift windows defined for machine '{machine_code}'.")

        plan_start = plan_start_utc.astimezone(UTC)
        horizon_minutes = horizon_days * 1440
        tz = ZoneInfo(site_timezone)

        shifts_by_weekday: dict[int, list[ShiftWindow]] = {}
        for shift in machine_shifts:
            shifts_by_weekday.setdefault(shift.weekday, []).append(shift)

        start_local_date = plan_start.astimezone(tz).date()
        raw_intervals: list[tuple[int, int]] = []
        for day_offset in range(-1, horizon_days + 2):
            local_date = start_local_date + timedelta(days=day_offset)
            day_shifts = shifts_by_weekday.get(local_date.isoweekday(), ())
            if not day_shifts:
                continue
            local_day_start = datetime(local_date.year, local_date.month, local_date.day, tzinfo=tz)
            for shift in day_shifts:
                s_utc = (local_day_start + timedelta(minutes=shift.start_minute)).astimezone(UTC)
                e_utc = (local_day_start + timedelta(minutes=shift.end_minute)).astimezone(UTC)
                s_min = max(0, int((s_utc - plan_start).total_seconds() // 60))
                e_min = min(horizon_minutes, int((e_utc - plan_start).total_seconds() // 60))
                if e_min > s_min:
                    raw_intervals.append((s_min, e_min))

        merged = _merge_intervals(raw_intervals)

        blocked_intervals: list[tuple[int, int]] = []
        for dt in downtimes:
            if dt.machine_code != machine_code:
                continue
            dt_s = max(0, int((dt.starts_at_utc.astimezone(UTC) - plan_start).total_seconds() // 60))
            dt_e = min(
                horizon_minutes,
                int((dt.ends_at_utc.astimezone(UTC) - plan_start).total_seconds() // 60),
            )
            if dt_e > dt_s:
                blocked_intervals.append((dt_s, dt_e))

        final_raw = _subtract_intervals(merged, blocked_intervals)
        working = [WorkingInterval(start_minute=s, end_minute=e) for s, e in final_raw]
        return cls(machine_code=machine_code, horizon_minutes=horizon_minutes, intervals=working)

    def next_working_minute(self, minute: int) -> int:
        """Return the earliest working minute >= ``minute``."""
        if minute < 0:
            raise ValueError("minute must be non-negative")
        idx = bisect_right(self._ends, minute)
        if idx >= len(self.intervals):
            raise ValueError(
                f"No working capacity left at or after minute {minute} on '{self.machine_code}'."
            )
        interval = self.intervals[idx]
        return max(minute, interval.start_minute)

    def advance_working_minutes(self, start_minute: int, work_minutes: int) -> int:
        """Advance ``work_minutes`` of working time starting at or after ``start_minute``."""
        if start_minute < 0:
            raise ValueError("start_minute must be non-negative")
        if work_minutes < 0:
            raise ValueError("work_minutes must be non-negative")
        if work_minutes == 0:
            return start_minute

        t = self.next_working_minute(start_minute)
        idx = bisect_right(self._ends, t)
        remaining = work_minutes
        for iv in self.intervals[idx:]:
            avail_start = max(t, iv.start_minute)
            avail = iv.end_minute - avail_start
            if remaining <= avail:
                return avail_start + remaining
            remaining -= avail

        raise ValueError(
            f"Insufficient working capacity in horizon ({self.horizon_minutes} min) "
            f"for {work_minutes} min starting at {start_minute} on '{self.machine_code}'."
        )

    def working_minutes_between(self, start_minute: int, end_minute: int) -> int:
        """Return total working minutes contained in ``[start_minute, end_minute)``."""
        if start_minute < 0 or end_minute < start_minute:
            raise ValueError("Expected 0 <= start_minute <= end_minute")
        if start_minute == end_minute:
            return 0
        idx = bisect_right(self._ends, start_minute)
        total = 0
        for iv in self.intervals[idx:]:
            if iv.start_minute >= end_minute:
                break
            total += min(end_minute, iv.end_minute) - max(start_minute, iv.start_minute)
        return total

    def is_working_minute(self, minute: int) -> bool:
        """True if ``minute`` falls inside an active working interval."""
        if minute < 0:
            return False
        idx = bisect_right(self._ends, minute)
        if idx >= len(self.intervals):
            return False
        iv = self.intervals[idx]
        return iv.start_minute <= minute < iv.end_minute
