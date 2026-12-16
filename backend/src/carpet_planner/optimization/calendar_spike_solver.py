"""Single-machine CP-SAT spike supporting jobs that pause across shift boundaries."""

from collections.abc import Sequence
from dataclasses import dataclass

from ortools.sat.python import cp_model

from carpet_planner.calendars.shift_calendar import ShiftCalendar


@dataclass(frozen=True)
class ScheduledInterval:
    """Scheduled start and completion slots for a single job."""

    job_index: int
    start: int
    end: int


@dataclass(frozen=True)
class CalendarSpikeResult:
    """Result returned by the single-machine pausing solver."""

    status: str
    makespan: int | None
    intervals: tuple[ScheduledInterval, ...]


def solve_single_machine_pausing(
    calendar: ShiftCalendar,
    job_work_units: Sequence[int],
    max_time_seconds: float = 10.0,
) -> CalendarSpikeResult:
    """Minimize makespan for jobs that pause during non-working calendar slots."""
    if not job_work_units:
        raise ValueError("job_work_units must not be empty")
    if any(w <= 0 for w in job_work_units):
        raise ValueError("each job work unit must be positive")
    if max_time_seconds <= 0:
        raise ValueError("max_time_seconds must be positive")

    horizon = calendar.horizon
    model = cp_model.CpModel()
    start_vars: list[cp_model.IntVar] = []
    end_vars: list[cp_model.IntVar] = []
    interval_vars: list[cp_model.IntervalVar] = []

    for index, work in enumerate(job_work_units):
        s = model.new_int_var(0, horizon - 1, f"s{index}")
        e = model.new_int_var(0, horizon, f"e{index}")
        d = model.new_int_var(work, horizon, f"d{index}")
        model.add_element(s, calendar.build_end_table(work), e)
        interval_vars.append(model.new_interval_var(s, d, e, f"i{index}"))
        start_vars.append(s)
        end_vars.append(e)

    model.add_no_overlap(interval_vars)
    span = model.new_int_var(0, horizon, "span")
    model.add_max_equality(span, end_vars)
    model.minimize(span)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_time_seconds
    status = solver.solve(model)
    status_name = str(solver.status_name(status))

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        scheduled = tuple(
            ScheduledInterval(
                job_index=index,
                start=int(solver.value(start_vars[index])),
                end=int(solver.value(end_vars[index])),
            )
            for index in range(len(job_work_units))
        )
        return CalendarSpikeResult(
            status=status_name,
            makespan=int(solver.value(span)),
            intervals=scheduled,
        )

    return CalendarSpikeResult(status=status_name, makespan=None, intervals=())
