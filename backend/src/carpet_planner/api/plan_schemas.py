"""Pydantic request and response schemas for production plan versioning and approval."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PlanCreateRequest(BaseModel):
    """Allowlisted fields for creating a new draft production plan version."""

    model_config = ConfigDict(extra="forbid")

    site_id: uuid.UUID
    plan_name: str = Field(min_length=1, max_length=150)
    horizon_start: datetime
    horizon_end: datetime
    objective_config: dict[str, Any] = Field(default_factory=dict)
    solver_status: str | None = Field(default=None, max_length=30)
    objective_value: Decimal | None = None

    @model_validator(mode="after")
    def _validate_horizon_and_name(self) -> PlanCreateRequest:
        if not self.plan_name.strip():
            raise ValueError("plan_name must not be blank")
        if self.horizon_start.tzinfo is None or self.horizon_start.utcoffset() is None:
            raise ValueError("horizon_start must include timezone")
        if self.horizon_end.tzinfo is None or self.horizon_end.utcoffset() is None:
            raise ValueError("horizon_end must include timezone")
        if self.horizon_end <= self.horizon_start:
            raise ValueError("horizon_end must be strictly after horizon_start")
        return self


class PlanActionRequest(BaseModel):
    """Optimistic-concurrency version token for approve, activate, and archive actions."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class PlanResponse(BaseModel):
    """Explicit DTO for production plan records."""

    id: uuid.UUID
    site_id: uuid.UUID
    plan_name: str
    version_no: int
    horizon_start: datetime
    horizon_end: datetime
    status: str
    row_version: int
    objective_config: dict[str, Any]
    solver_status: str | None
    objective_value: Decimal | None
    created_by: uuid.UUID | None
    created_by_name: str | None = None
    approved_by: uuid.UUID | None
    approved_by_name: str | None = None
    approved_at: datetime | None
    created_at: datetime


class PlanActivationResponse(BaseModel):
    """Response DTO for atomic plan activation and optional superseded predecessor."""

    plan: PlanResponse
    superseded_plan_id: uuid.UUID | None


class PlanRestoreRequest(BaseModel):
    """Optional overrides when restoring a historical plan as a new draft version."""

    model_config = ConfigDict(extra="forbid")

    plan_name: str | None = Field(default=None, min_length=1, max_length=150)

    @model_validator(mode="after")
    def _validate_name(self) -> PlanRestoreRequest:
        if self.plan_name is not None and not self.plan_name.strip():
            raise ValueError("plan_name must not be blank")
        return self


class EnrichedPlanAssignmentResponse(BaseModel):
    """Assignment DTO enriched with order, product, operation, machine, and tardiness."""

    id: uuid.UUID
    plan_id: uuid.UUID
    order_id: uuid.UUID
    order_no: str
    customer_name: str
    order_priority: int
    requested_due_at: datetime
    order_line_id: uuid.UUID
    line_no: int
    product_id: uuid.UUID
    product_code: str
    product_name: str
    product_operation_id: uuid.UUID
    sequence_no: int
    operation_code: str
    operation_name: str
    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    machine_type: str
    machine_group_code: str | None
    assigned_quantity: Decimal
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int
    setup_minutes: int
    tardiness_minutes: int
    is_late: bool
    status: str
    standard_duration_minutes: int | None = None
    predicted_duration_minutes: int | None = None
    uncertainty_half_width_minutes: float | None = None


class PlanMachineRowResponse(BaseModel):
    """Machine swimlane summary for Gantt rendering."""

    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    machine_type: str
    machine_group_code: str | None
    assignment_count: int
    total_processing_minutes: int
    total_setup_minutes: int


class PlanKpiSummaryResponse(BaseModel):
    """Aggregate KPI metrics for a persisted production plan."""

    assignment_count: int
    order_count: int
    machine_count: int
    late_orders_count: int
    total_tardiness_minutes: int
    total_setup_minutes: int
    total_processing_minutes: int
    makespan_minutes: int


class PlanMlPredictionSummaryResponse(BaseModel):
    """ML prediction accuracy, conformal uncertainty, and drift metadata attached to a plan."""

    requested_mode: str
    effective_mode: str
    model_version_id: str | None = None
    model_version_tag: str | None = None
    baseline_mae_minutes: float | None = None
    ml_mae_minutes: float | None = None
    ml_rmse_minutes: float | None = None
    mae_improvement_ratio: float | None = None
    uncertainty_half_width_minutes: float | None = None
    drift_status: str | None = None
    drift_mae_ratio: float | None = None
    fallback_reason: str | None = None


class PlanScheduleResponse(BaseModel):
    """Enriched plan schedule payload for Pilot Gantt, detail panel, and transparency."""

    plan: PlanResponse
    site_timezone: str
    kpis: PlanKpiSummaryResponse
    machines: list[PlanMachineRowResponse]
    assignments: list[EnrichedPlanAssignmentResponse]
    constraints_applied: list[str]
    assumptions_and_warnings: list[str]
    ml_prediction_summary: PlanMlPredictionSummaryResponse | None = None


class PlanComparisonKpiDeltaResponse(BaseModel):
    """Signed KPI deltas (candidate minus baseline)."""

    late_orders_delta: int
    total_tardiness_minutes_delta: int
    total_setup_minutes_delta: int
    makespan_minutes_delta: int
    assignment_count_delta: int


class PlanComparisonDiffItemResponse(BaseModel):
    """Operation-level assignment diff between baseline and candidate plans."""

    order_line_id: uuid.UUID
    product_operation_id: uuid.UUID
    order_no: str
    product_code: str
    sequence_no: int
    operation_name: str
    change_type: str
    baseline_machine_code: str | None
    candidate_machine_code: str | None
    baseline_starts_at: datetime | None
    candidate_starts_at: datetime | None
    baseline_ends_at: datetime | None
    candidate_ends_at: datetime | None
    start_delta_minutes: int | None
    end_delta_minutes: int | None


class PlanComparisonResponse(BaseModel):
    """Side-by-side plan KPI and assignment comparison DTO."""

    baseline_plan: PlanResponse
    candidate_plan: PlanResponse
    site_timezone: str
    baseline_kpis: PlanKpiSummaryResponse
    candidate_kpis: PlanKpiSummaryResponse
    kpi_delta: PlanComparisonKpiDeltaResponse
    changed_count: int
    unchanged_count: int
    diffs: list[PlanComparisonDiffItemResponse]
