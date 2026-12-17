"""Pydantic schemas for operator worklist, production actuals, and Plan-vs-Actual KPI API."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class StartAssignmentRequest(BaseModel):
    """Optional timestamp override when starting an active-plan assignment."""

    started_at: datetime | None = None


class PauseAssignmentRequest(BaseModel):
    """Pause/stop an active-plan assignment and record partial output or downtime."""

    paused_at: datetime | None = None
    good_quantity: Decimal = Field(default=Decimal(0), ge=0)
    scrap_quantity: Decimal = Field(default=Decimal(0), ge=0)
    downtime_minutes: int = Field(default=0, ge=0)
    downtime_reason: str | None = Field(default=None, max_length=150)
    energy_kwh: Decimal | None = Field(default=None, ge=0)


class RecordActualRequest(BaseModel):
    """Shop-floor production output, downtime, and optional energy reading."""

    started_at: datetime | None = None
    ended_at: datetime
    good_quantity: Decimal = Field(ge=0)
    scrap_quantity: Decimal = Field(default=Decimal(0), ge=0)
    downtime_minutes: int = Field(default=0, ge=0)
    downtime_reason: str | None = Field(default=None, max_length=150)
    energy_kwh: Decimal | None = Field(default=None, ge=0)
    mark_completed: bool = True


class WorklistItemResponse(BaseModel):
    """Single active-plan operation visible on the operator worklist."""

    assignment_id: uuid.UUID
    plan_id: uuid.UUID
    order_id: uuid.UUID
    order_no: str
    order_line_id: uuid.UUID
    product_code: str
    operation_code: str
    operation_name: str
    sequence_no: int
    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    assigned_quantity: str
    starts_at: datetime
    ends_at: datetime
    setup_minutes: int
    status: str
    requested_due_at: datetime
    actual_started_at: datetime | None
    actual_ended_at: datetime | None
    good_quantity: str
    scrap_quantity: str
    downtime_minutes: int
    energy_kwh: str | None


class OperatorWorklistResponse(BaseModel):
    """Active-plan operator worklist for a site."""

    site_id: uuid.UUID
    active_plan_id: uuid.UUID | None
    active_plan_name: str | None
    active_plan_version: int | None
    items: list[WorklistItemResponse]


class ExecutionActualResponse(BaseModel):
    """Confirmation payload returned after starting or recording an actual operation."""

    actual_id: uuid.UUID
    assignment_id: uuid.UUID
    plan_id: uuid.UUID
    assignment_status: str
    order_line_id: uuid.UUID
    order_line_completed_quantity: str
    started_at: datetime | None
    ended_at: datetime | None
    good_quantity: str
    scrap_quantity: str
    downtime_minutes: int
    downtime_reason: str | None
    energy_kwh: str | None


class MeasuredKpiResponse(BaseModel):
    """Measured KPI value with numerator/denominator basis or explicit unavailability reason."""

    value: float | None
    numerator: float | None
    denominator: float | None
    unit: str
    basis: str
    unavailable_reason: str | None


class OperationVarianceResponse(BaseModel):
    """Plan vs. actual comparison row for one planned operation."""

    assignment_id: uuid.UUID
    order_no: str
    product_code: str
    operation_code: str
    sequence_no: int
    machine_code: str
    assignment_status: str
    planned_start_utc: datetime
    planned_end_utc: datetime
    actual_start_utc: datetime | None
    actual_end_utc: datetime | None
    start_delay_minutes: int | None
    end_delay_minutes: int | None
    planned_duration_minutes: int
    actual_duration_minutes: int | None
    planned_quantity: float
    good_quantity: float
    scrap_quantity: float
    downtime_minutes: int
    energy_kwh: float | None
    adherent: bool | None
    has_actual: bool


class ExecutionDataQualityResponse(BaseModel):
    """Data completeness diagnostics for Plan-vs-Actual KPI reporting."""

    planned_operations_count: int
    operations_with_actuals_count: int
    completed_operations_count: int
    missing_actuals_count: int
    energy_measured_count: int
    total_downtime_minutes: int
    warnings: list[str]


class PlanVsActualReportResponse(BaseModel):
    """Plan vs. actual KPI and variance report for a site plan."""

    plan_id: uuid.UUID
    plan_name: str
    period_start_utc: datetime | None
    period_end_utc: datetime | None
    adherence_tolerance_minutes: int
    schedule_adherence: MeasuredKpiResponse
    on_time_delivery: MeasuredKpiResponse
    scrap_rate: MeasuredKpiResponse
    machine_utilization: MeasuredKpiResponse
    energy_per_good_unit: MeasuredKpiResponse
    planned_makespan_minutes: int | None
    actual_makespan_minutes: int | None
    total_good_quantity: float
    total_scrap_quantity: float
    total_downtime_minutes: int
    data_quality: ExecutionDataQualityResponse
    operations: list[OperationVarianceResponse]
