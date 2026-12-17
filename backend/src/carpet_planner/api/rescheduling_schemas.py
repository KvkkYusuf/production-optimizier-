"""Pydantic schemas for machine calendar events and dynamic active-plan rescheduling."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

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


class RescheduleEventCreateRequest(BaseModel):
    """Create a persistent operational disruption/trigger event."""

    event_type: Literal[
        "breakdown",
        "maintenance",
        "planned_stop",
        "blocked",
        "urgent_order",
        "material_delay",
        "shift_change",
        "speed_deviation",
    ]
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    occurred_at: datetime
    ends_at: datetime | None = None
    machine_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    summary: str = Field(min_length=1, max_length=300)
    details: dict[str, Any] = Field(default_factory=dict)


class RescheduleEventResponse(BaseModel):
    """Persisted operational reschedule event with machine/order labels."""

    id: uuid.UUID
    company_id: uuid.UUID
    site_id: uuid.UUID
    machine_id: uuid.UUID | None
    machine_code: str | None
    order_id: uuid.UUID | None
    order_no: str | None
    base_plan_id: uuid.UUID | None
    draft_plan_id: uuid.UUID | None
    event_type: str
    severity: str
    status: str
    occurred_at: datetime
    ends_at: datetime | None
    summary: str
    details: dict[str, Any]
    created_by: uuid.UUID | None
    created_at: datetime


class RescheduleTriggerItemResponse(BaseModel):
    """Single detected trigger or open operational event recommending rescheduling."""

    trigger_type: str
    severity: str
    title: str
    detail: str
    recommended_event_time_utc: datetime
    entity_id: uuid.UUID | None
    machine_code: str | None
    order_no: str | None


class RescheduleTriggerReportResponse(BaseModel):
    """Site-level dynamic rescheduling trigger evaluation summary."""

    site_id: uuid.UUID
    active_plan_id: uuid.UUID | None
    as_of_utc: datetime
    reschedule_recommended: bool
    highest_severity: str | None
    triggers: list[RescheduleTriggerItemResponse]


class RescheduleCostImpactResponse(BaseModel):
    """Delay, disruption, and optional user-rate-based cost impact across a reschedule."""

    late_orders_delta: int
    total_lateness_delta_minutes: int
    weighted_lateness_delta_minutes: int
    setup_delta_minutes: int
    makespan_delta_minutes: int
    reassigned_operations_count: int
    shifted_operations_count: int
    added_operations_count: int
    currency: str
    lateness_cost_delta: float | None
    setup_cost_delta: float | None
    reassignment_cost: float | None
    total_estimated_cost_delta: float | None
    cost_basis_note: str


class DynamicRescheduleRequest(BaseModel):
    """Trigger dynamic CP-SAT rescheduling of the site's active plan into a new draft."""

    event_time_utc: datetime
    max_time_seconds: float = Field(default=6.0, ge=0.5, le=60.0)
    deviation_weight: int = Field(default=10, ge=0, le=1000)
    draft_plan_name: str | None = Field(default=None, max_length=150)
    include_urgent_orders: bool = False
    urgent_order_ids: list[uuid.UUID] | None = None
    trigger_event_ids: list[uuid.UUID] | None = None
    lateness_penalty_per_hour: float | None = Field(default=None, ge=0.0)
    setup_cost_per_hour: float | None = Field(default=None, ge=0.0)
    reassignment_cost_per_op: float | None = Field(default=None, ge=0.0)
    currency: str = Field(default="TRY", min_length=3, max_length=8)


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
    remaining_minutes: int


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
    added_count: int
    weighted_lateness_delta: int | None
    total_lateness_delta: int | None
    makespan_delta: int | None
    setup_delta: int | None
    before_kpi: RescheduleKpiSnapshotResponse
    after_kpi: RescheduleKpiSnapshotResponse | None
    cost_impact: RescheduleCostImpactResponse | None
    resolved_event_ids: list[uuid.UUID]
    changes: list[RescheduleOperationChangeResponse]


class RescheduleHistoryItemResponse(BaseModel):
    """Historical dynamic rescheduling decision paired with draft approval metadata."""

    run_id: uuid.UUID
    created_at: datetime
    requested_by: uuid.UUID | None
    requested_by_name: str | None
    solver_status: str
    solve_time_seconds: float | None
    event_time_utc: datetime | None
    base_plan_id: uuid.UUID | None
    draft_plan_id: uuid.UUID | None
    draft_plan_name: str | None
    draft_plan_version: int | None
    draft_plan_status: str | None
    draft_approved_by_name: str | None
    draft_approved_at: datetime | None
    include_urgent_orders: bool
    trigger_event_ids: list[str]
    deviation_weight: int | None
    makespan_delta: int | None
    total_lateness_delta: int | None
    setup_delta: int | None
    cost_impact_summary: dict[str, Any] | None
