"""Pydantic schemas for machine calendar events and dynamic active-plan rescheduling."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class MachineCalendarEventCreateRequest(BaseModel):
    """Create a breakdown, maintenance, planned_stop, or blocked machine event."""

    machine_id: uuid.UUID
    event_type: Literal["maintenance", "planned_stop", "breakdown", "blocked"]
    starts_at: datetime
    ends_at: datetime
    reason: str | None = Field(default=None, max_length=500)


class MachineCalendarEventResponse(BaseModel):
    """Persisted site machine unavailability/breakdown calendar event."""

    id: uuid.UUID
    site_id: uuid.UUID
    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    event_type: str
    starts_at: datetime
    ends_at: datetime
    reason: str | None


class DynamicRescheduleRequest(BaseModel):
    """Trigger dynamic CP-SAT rescheduling of the site's active plan into a new draft."""

    event_time_utc: datetime
    max_time_seconds: float = Field(default=6.0, ge=0.5, le=60.0)
    deviation_weight: int = Field(default=10, ge=0, le=1000)
    draft_plan_name: str | None = Field(default=None, max_length=150)


class RescheduleKpiSnapshotResponse(BaseModel):
    """Schedule KPI summary before or after dynamic rescheduling."""

    makespan_minutes: int
    total_setup_minutes: int
    total_lateness_minutes: int
    weighted_lateness_minutes: int
    late_orders: int


class RescheduleOperationChangeResponse(BaseModel):
    """Per-operation diff comparing the active base plan against the rescheduled draft."""

    order_no: str
    sequence_no: int
    operation_code: str
    status: str
    old_machine_code: str
    new_machine_code: str
    old_start_utc: datetime
    new_start_utc: datetime
    old_end_utc: datetime
    new_end_utc: datetime
    start_shift_minutes: int
    end_shift_minutes: int


class DynamicRescheduleResponse(BaseModel):
    """Outcome of dynamic active-plan rescheduling persisted as a separate draft plan."""

    run_id: uuid.UUID
    base_plan_id: uuid.UUID
    base_plan_name: str
    base_plan_version: int
    draft_plan_id: uuid.UUID | None
    draft_plan_name: str | None
    draft_plan_version: int | None
    solver_status: str
    solve_time_seconds: float
    event_time_utc: datetime
    completed_count: int
    in_progress_locked_count: int
    in_progress_paused_count: int
    reassigned_count: int
    shifted_count: int
    unchanged_unstarted_count: int
    weighted_lateness_delta: int | None
    total_lateness_delta: int | None
    makespan_delta: int | None
    setup_delta: int | None
    before_kpi: RescheduleKpiSnapshotResponse
    after_kpi: RescheduleKpiSnapshotResponse | None
    changes: list[RescheduleOperationChangeResponse]
