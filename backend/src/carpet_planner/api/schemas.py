"""Pydantic request/response DTOs for the local demo comparison API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ValidationIssueDto(BaseModel):
    """Data-quality warning or validation message."""

    severity: Literal["error", "warning"]
    file_name: str
    row_number: int | None
    field: str | None
    code: str
    message: str


class MachineInfoDto(BaseModel):
    """Machine identifier and group metadata."""

    machine_code: str
    machine_group: str


class DowntimeDto(BaseModel):
    """Planned or unplanned downtime window."""

    machine_code: str
    event_type: str
    starts_at_utc: datetime
    ends_at_utc: datetime
    reason: str


class MachineKpiDto(BaseModel):
    """Per-machine utilization and workload summary."""

    machine_code: str
    operation_count: int
    processing_minutes: int
    setup_minutes: int
    available_minutes: int
    utilization_rate: float


class PlanKpiDto(BaseModel):
    """TR §8 plannable KPIs for one schedule."""

    algorithm: str
    status: str
    is_demo_data: bool
    total_orders: int
    on_time_orders: int
    late_orders: int
    on_time_delivery_rate: float
    total_lateness_minutes: int
    weighted_lateness_minutes: int
    total_setup_minutes: int
    total_processing_minutes: int
    makespan_minutes: int
    machine_utilization_rate: float
    per_machine: list[MachineKpiDto]
    unavailable_kpis: list[str]


class MetricDeltaDto(BaseModel):
    """Comparison delta between baseline (EDD) and optimized (CP-SAT)."""

    baseline: float | int
    optimized: float | int
    delta: float | int
    improvement_pct: float | None


class ComparisonDeltasDto(BaseModel):
    """KPI deltas between EDD and CP-SAT."""

    weighted_lateness: MetricDeltaDto
    total_lateness: MetricDeltaDto
    setup_minutes: MetricDeltaDto
    makespan_minutes: MetricDeltaDto
    on_time_delivery_rate: MetricDeltaDto
    machine_utilization_rate: MetricDeltaDto


class ScheduledOperationDto(BaseModel):
    """Enriched operation record for Gantt visualization and detail inspection."""

    order_no: str
    product_code: str
    pattern_code: str
    color_code: str
    quantity: float
    uom: str
    priority: int
    sequence_no: int
    operation_code: str
    machine_group: str
    machine_code: str
    setup_start_minute: int
    setup_end_minute: int
    start_minute: int
    end_minute: int
    setup_start_utc: datetime
    start_utc: datetime
    end_utc: datetime
    setup_minutes: int
    processing_minutes: int
    requested_due_at_utc: datetime
    is_late: bool
    lateness_minutes: int


class OrderSummaryDto(BaseModel):
    """Order-level completion and lateness summary."""

    order_no: str
    product_code: str
    priority: int
    requested_due_at_utc: datetime
    completed_at_utc: datetime
    lateness_minutes: int
    weighted_lateness_minutes: int


class SchedulePlanDto(BaseModel):
    """Draft schedule plan DTO (always draft in demo mode)."""

    algorithm: str
    status: str
    is_draft: bool
    is_demo_data: bool
    plan_start_utc: datetime
    site_timezone: str
    operations: list[ScheduledOperationDto]
    order_summaries: list[OrderSummaryDto]


class DemoDatasetSummaryResponse(BaseModel):
    """Summary of the loaded demo CSV dataset."""

    is_demo_data: bool
    data_disclaimer: str
    site_timezone: str
    plan_start_utc: datetime
    product_count: int
    machine_count: int
    order_count: int
    machines: list[MachineInfoDto]
    downtimes: list[DowntimeDto]
    warnings: list[ValidationIssueDto]


class DemoCompareRequest(BaseModel):
    """Parameters for running EDD vs CP-SAT comparison on the demo dataset."""

    max_time_seconds: float = Field(default=6.0, ge=1.0, le=30.0)
    include_downtime: bool = False


class DemoCompareResponse(BaseModel):
    """Full EDD vs CP-SAT comparison response for the Gantt and KPI UI."""

    is_demo_data: bool
    data_disclaimer: str
    plan_start_utc: datetime
    site_timezone: str
    include_downtime: bool
    optimized_status: str
    solver_status: str | None = None
    solution_source: str = "cp_sat"
    solve_time_seconds: float
    constraints_applied: list[str]
    warnings: list[ValidationIssueDto]
    machines: list[MachineInfoDto]
    downtimes: list[DowntimeDto]
    baseline_kpi: PlanKpiDto
    optimized_kpi: PlanKpiDto | None
    deltas: ComparisonDeltasDto | None
    baseline_plan: SchedulePlanDto
    optimized_plan: SchedulePlanDto | None


class DemoRescheduleRequest(BaseModel):
    """Parameters for simulating the demo breakdown rescheduling scenario."""

    max_time_seconds: float = Field(default=6.0, ge=1.0, le=30.0)
    deviation_weight: int = Field(default=10, ge=0, le=1000)


class OperationChangeDto(BaseModel):
    """Before/after diff for one operation after breakdown rescheduling."""

    order_no: str
    sequence_no: int
    operation_code: str
    status: Literal[
        "completed",
        "in_progress_locked",
        "in_progress_paused",
        "unchanged",
        "shifted",
        "reassigned",
        "added",
    ]
    old_machine_code: str
    new_machine_code: str
    old_start_utc: datetime
    new_start_utc: datetime
    old_end_utc: datetime
    new_end_utc: datetime
    start_shift_minutes: int
    end_shift_minutes: int


class RescheduleSummaryDto(BaseModel):
    """Counts and KPI deltas summarizing breakdown rescheduling impact."""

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


class DemoRescheduleResponse(BaseModel):
    """Full breakdown rescheduling response for the demo UI."""

    is_demo_data: bool
    data_disclaimer: str
    plan_start_utc: datetime
    site_timezone: str
    event_time_utc: datetime
    status: str
    solve_time_seconds: float
    downtimes_applied: list[DowntimeDto]
    machines: list[MachineInfoDto]
    warnings: list[ValidationIssueDto]
    summary: RescheduleSummaryDto
    original_kpi: PlanKpiDto
    rescheduled_kpi: PlanKpiDto | None
    changes: list[OperationChangeDto]
    original_plan: SchedulePlanDto
    rescheduled_plan: SchedulePlanDto | None
