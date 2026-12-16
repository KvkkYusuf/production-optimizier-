"""Tests for shift calendar pausing logic and CP-SAT single-machine spike."""

import pytest

from carpet_planner.calendars import ShiftCalendar
from carpet_planner.optimization import solve_single_machine_pausing


def test_end_table_pauses_across_non_working_slots() -> None:
    cal = ShiftCalendar.from_daily_hours(days=5, shift_hours=range(8, 16))
    assert cal.horizon == 120
    assert cal.total_working_slots == 40

    table_4h = cal.build_end_table(4)
    assert table_4h[8] == 12
    assert table_4h[0] == cal.horizon + 1

    table_12h = cal.build_end_table(12)
    # Day 1 08:00-16:00 (8h) + Day 2 08:00-12:00 (4h) -> slot 24 + 12 = 36
    assert table_12h[8] == 36
    assert table_12h[0] == cal.horizon + 1


def test_calendar_and_solver_validation_errors() -> None:
    with pytest.raises(ValueError, match="working_slots"):
        ShiftCalendar(working_slots=())

    with pytest.raises(ValueError, match="days"):
        ShiftCalendar.from_daily_hours(days=0, shift_hours=range(8, 16))

    with pytest.raises(ValueError, match="shift_hours"):
        ShiftCalendar.from_daily_hours(days=1, shift_hours=())

    with pytest.raises(ValueError, match="0..23"):
        ShiftCalendar.from_daily_hours(days=1, shift_hours=[24])

    with pytest.raises(ValueError, match="0..23"):
        ShiftCalendar.from_daily_hours(days=1, shift_hours=[-1])

    cal = ShiftCalendar.from_daily_hours(days=1, shift_hours=range(8, 16))

    with pytest.raises(ValueError, match="work_units"):
        cal.build_end_table(0)

    with pytest.raises(ValueError, match="job_work_units"):
        solve_single_machine_pausing(cal, ())

    with pytest.raises(ValueError, match="positive"):
        solve_single_machine_pausing(cal, (4, 0))

    with pytest.raises(ValueError, match="max_time_seconds"):
        solve_single_machine_pausing(cal, (4,), max_time_seconds=0)


def test_solver_matches_calendar_spike_makespan() -> None:
    cal = ShiftCalendar.from_daily_hours(days=5, shift_hours=range(8, 16))
    result = solve_single_machine_pausing(cal, (12, 6))

    assert result.status == "OPTIMAL"
    assert result.makespan == 58
    assert len(result.intervals) == 2

    ordered = sorted(result.intervals, key=lambda item: item.start)
    for interval in ordered:
        assert cal.working_slots[interval.start]
        assert interval.end > interval.start
    assert ordered[0].end <= ordered[1].start


def test_solver_single_shift_fit() -> None:
    cal = ShiftCalendar.from_daily_hours(days=1, shift_hours=range(8, 16))
    result = solve_single_machine_pausing(cal, (3, 4))

    assert result.status == "OPTIMAL"
    assert result.makespan == 15


def test_solver_reports_infeasible_when_capacity_exceeded() -> None:
    cal = ShiftCalendar.from_daily_hours(days=1, shift_hours=range(8, 16))
    result = solve_single_machine_pausing(cal, (10,))

    assert result.status == "INFEASIBLE"
    assert result.makespan is None
    assert result.intervals == ()
