"""Optimization adapters built on OR-Tools CP-SAT."""

from carpet_planner.optimization.calendar_spike_solver import (
    CalendarSpikeResult,
    ScheduledInterval,
    solve_single_machine_pausing,
)
from carpet_planner.optimization.cpsat_scheduler import (
    CpSatConfig,
    CpSatSolveResult,
    solve_cpsat,
)
from carpet_planner.optimization.rescheduler import (
    OperationChange,
    RescheduleConfig,
    RescheduleResult,
    reschedule_after_downtime,
)

__all__ = [
    "CalendarSpikeResult",
    "CpSatConfig",
    "CpSatSolveResult",
    "OperationChange",
    "RescheduleConfig",
    "RescheduleResult",
    "ScheduledInterval",
    "reschedule_after_downtime",
    "solve_cpsat",
    "solve_single_machine_pausing",
]
