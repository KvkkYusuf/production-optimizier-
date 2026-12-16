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
from carpet_planner.optimization.db_reschedule_service import (
    ALLOWED_CALENDAR_EVENT_TYPES,
    DbRescheduleOutcome,
    MachineCalendarEventView,
    RescheduleValidationError,
    authorize_calendar_event_write,
    create_machine_calendar_event,
    list_machine_calendar_events,
    reschedule_active_plan,
)
from carpet_planner.optimization.rescheduler import (
    OperationChange,
    RescheduleConfig,
    RescheduleResult,
    reschedule_after_downtime,
)

__all__ = [
    "ALLOWED_CALENDAR_EVENT_TYPES",
    "CalendarSpikeResult",
    "CpSatConfig",
    "CpSatSolveResult",
    "DbRescheduleOutcome",
    "MachineCalendarEventView",
    "OperationChange",
    "RescheduleConfig",
    "RescheduleResult",
    "RescheduleValidationError",
    "ScheduledInterval",
    "authorize_calendar_event_write",
    "create_machine_calendar_event",
    "list_machine_calendar_events",
    "reschedule_active_plan",
    "reschedule_after_downtime",
    "solve_cpsat",
    "solve_single_machine_pausing",
]
