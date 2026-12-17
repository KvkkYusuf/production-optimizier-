"""FastAPI routes for operator worklist, shop-floor actuals, and Plan-vs-Actual KPIs."""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, status

from carpet_planner.analytics.execution_kpis import MeasuredKpiValue
from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.execution_schemas import (
    ExecutionActualResponse,
    ExecutionDataQualityResponse,
    MeasuredKpiResponse,
    OperationVarianceResponse,
    OperatorWorklistResponse,
    PauseAssignmentRequest,
    PlanVsActualReportResponse,
    RecordActualRequest,
    StartAssignmentRequest,
    WorklistItemResponse,
)
from carpet_planner.auth.rbac import AuthorizationError
from carpet_planner.execution.service import (
    ExecutionValidationError,
    RecordedActualOutcome,
    build_plan_vs_actual_report,
    list_operator_worklist,
    pause_assignment,
    record_assignment_actual,
    start_assignment,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError

router = APIRouter(prefix="/api/v1/execution", tags=["execution"])


def _handle_domain_error(exc: Exception) -> NoReturn:
    if isinstance(exc, AuthorizationError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, ConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, ExecutionValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    raise exc


def _to_outcome_response(outcome: RecordedActualOutcome) -> ExecutionActualResponse:
    return ExecutionActualResponse(
        actual_id=outcome.actual_id,
        assignment_id=outcome.assignment_id,
        plan_id=outcome.plan_id,
        assignment_status=outcome.assignment_status,
        order_line_id=outcome.order_line_id,
        order_line_completed_quantity=str(outcome.order_line_completed_quantity),
        started_at=outcome.started_at,
        ended_at=outcome.ended_at,
        good_quantity=str(outcome.good_quantity),
        scrap_quantity=str(outcome.scrap_quantity),
        downtime_minutes=outcome.downtime_minutes,
        downtime_reason=outcome.downtime_reason,
        energy_kwh=str(outcome.energy_kwh) if outcome.energy_kwh is not None else None,
    )


def _to_kpi_response(kpi: MeasuredKpiValue) -> MeasuredKpiResponse:
    return MeasuredKpiResponse(
        value=kpi.value,
        numerator=kpi.numerator,
        denominator=kpi.denominator,
        unit=kpi.unit,
        basis=kpi.basis,
        unavailable_reason=kpi.unavailable_reason,
    )


@router.get("/sites/{site_id}/worklist", response_model=OperatorWorklistResponse)
def get_site_worklist(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    machine_id: Annotated[uuid.UUID | None, Query()] = None,
    assignment_status: Annotated[str | None, Query(alias="status")] = None,
) -> OperatorWorklistResponse:
    """Return active-plan operator worklist items for a site."""
    try:
        active_plan, items = list_operator_worklist(
            db,
            principal=principal,
            site_id=site_id,
            machine_id=machine_id,
            status_filter=assignment_status,
        )
    except (AuthorizationError, NotFoundError) as exc:
        _handle_domain_error(exc)

    return OperatorWorklistResponse(
        site_id=site_id,
        active_plan_id=active_plan.id if active_plan is not None else None,
        active_plan_name=active_plan.plan_name if active_plan is not None else None,
        active_plan_version=active_plan.version_no if active_plan is not None else None,
        items=[
            WorklistItemResponse(
                assignment_id=item.assignment_id,
                plan_id=item.plan_id,
                order_id=item.order_id,
                order_no=item.order_no,
                order_line_id=item.order_line_id,
                product_code=item.product_code,
                operation_code=item.operation_code,
                operation_name=item.operation_name,
                sequence_no=item.sequence_no,
                machine_id=item.machine_id,
                machine_code=item.machine_code,
                machine_name=item.machine_name,
                assigned_quantity=str(item.assigned_quantity),
                starts_at=item.starts_at,
                ends_at=item.ends_at,
                setup_minutes=item.setup_minutes,
                status=item.status,
                requested_due_at=item.requested_due_at,
                actual_started_at=item.actual_started_at,
                actual_ended_at=item.actual_ended_at,
                good_quantity=str(item.good_quantity),
                scrap_quantity=str(item.scrap_quantity),
                downtime_minutes=item.downtime_minutes,
                energy_kwh=str(item.energy_kwh) if item.energy_kwh is not None else None,
            )
            for item in items
        ],
    )


@router.post(
    "/assignments/{assignment_id}/start",
    response_model=ExecutionActualResponse,
)
def start_worklist_assignment(
    assignment_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
    payload: StartAssignmentRequest | None = None,
) -> ExecutionActualResponse:
    """Mark an active-plan assignment as started and record the start timestamp."""
    try:
        outcome = start_assignment(
            db,
            principal=principal,
            assignment_id=assignment_id,
            started_at=payload.started_at if payload is not None else None,
        )
    except (AuthorizationError, NotFoundError, ConflictError, ExecutionValidationError) as exc:
        _handle_domain_error(exc)
    return _to_outcome_response(outcome)


@router.post(
    "/assignments/{assignment_id}/pause",
    response_model=ExecutionActualResponse,
)
def pause_worklist_assignment(
    assignment_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
    payload: PauseAssignmentRequest | None = None,
) -> ExecutionActualResponse:
    """Pause/stop a started assignment, closing its open actual segment for later resume."""
    req = payload or PauseAssignmentRequest()
    try:
        outcome = pause_assignment(
            db,
            principal=principal,
            assignment_id=assignment_id,
            paused_at=req.paused_at,
            good_quantity=req.good_quantity,
            scrap_quantity=req.scrap_quantity,
            downtime_minutes=req.downtime_minutes,
            downtime_reason=req.downtime_reason,
            energy_kwh=req.energy_kwh,
        )
    except (AuthorizationError, NotFoundError, ConflictError, ExecutionValidationError) as exc:
        _handle_domain_error(exc)
    return _to_outcome_response(outcome)


@router.post(
    "/assignments/{assignment_id}/record-actual",
    response_model=ExecutionActualResponse,
)
def record_worklist_actual(
    assignment_id: uuid.UUID,
    payload: RecordActualRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ExecutionActualResponse:
    """Record good/scrap quantities, downtime, and optional energy for an assignment."""
    try:
        outcome = record_assignment_actual(
            db,
            principal=principal,
            assignment_id=assignment_id,
            started_at=payload.started_at,
            ended_at=payload.ended_at,
            good_quantity=payload.good_quantity,
            scrap_quantity=payload.scrap_quantity,
            downtime_minutes=payload.downtime_minutes,
            downtime_reason=payload.downtime_reason,
            energy_kwh=payload.energy_kwh,
            mark_completed=payload.mark_completed,
        )
    except (AuthorizationError, NotFoundError, ConflictError, ExecutionValidationError) as exc:
        _handle_domain_error(exc)
    return _to_outcome_response(outcome)


@router.get("/plans/{plan_id}/kpi-report", response_model=PlanVsActualReportResponse)
def get_plan_kpi_report(
    plan_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    adherence_tolerance_minutes: Annotated[int, Query(ge=0, le=240)] = 15,
) -> PlanVsActualReportResponse:
    """Return Plan-vs-Actual variance rows and measured KPI summary for a plan."""
    try:
        report = build_plan_vs_actual_report(
            db,
            principal=principal,
            plan_id=plan_id,
            adherence_tolerance_minutes=adherence_tolerance_minutes,
        )
    except (AuthorizationError, NotFoundError, ExecutionValidationError) as exc:
        _handle_domain_error(exc)

    return PlanVsActualReportResponse(
        plan_id=report.plan_id,
        plan_name=report.plan_name,
        period_start_utc=report.period_start_utc,
        period_end_utc=report.period_end_utc,
        adherence_tolerance_minutes=report.adherence_tolerance_minutes,
        schedule_adherence=_to_kpi_response(report.schedule_adherence),
        on_time_delivery=_to_kpi_response(report.on_time_delivery),
        scrap_rate=_to_kpi_response(report.scrap_rate),
        machine_utilization=_to_kpi_response(report.machine_utilization),
        energy_per_good_unit=_to_kpi_response(report.energy_per_good_unit),
        planned_makespan_minutes=report.planned_makespan_minutes,
        actual_makespan_minutes=report.actual_makespan_minutes,
        total_good_quantity=report.total_good_quantity,
        total_scrap_quantity=report.total_scrap_quantity,
        total_downtime_minutes=report.total_downtime_minutes,
        data_quality=ExecutionDataQualityResponse(
            planned_operations_count=report.data_quality.planned_operations_count,
            operations_with_actuals_count=report.data_quality.operations_with_actuals_count,
            completed_operations_count=report.data_quality.completed_operations_count,
            missing_actuals_count=report.data_quality.missing_actuals_count,
            energy_measured_count=report.data_quality.energy_measured_count,
            total_downtime_minutes=report.data_quality.total_downtime_minutes,
            warnings=list(report.data_quality.warnings),
        ),
        operations=[
            OperationVarianceResponse(
                assignment_id=op.assignment_id,
                order_no=op.order_no,
                product_code=op.product_code,
                operation_code=op.operation_code,
                sequence_no=op.sequence_no,
                machine_code=op.machine_code,
                assignment_status=op.assignment_status,
                planned_start_utc=op.planned_start_utc,
                planned_end_utc=op.planned_end_utc,
                actual_start_utc=op.actual_start_utc,
                actual_end_utc=op.actual_end_utc,
                start_delay_minutes=op.start_delay_minutes,
                end_delay_minutes=op.end_delay_minutes,
                planned_duration_minutes=op.planned_duration_minutes,
                actual_duration_minutes=op.actual_duration_minutes,
                planned_quantity=op.planned_quantity,
                good_quantity=op.good_quantity,
                scrap_quantity=op.scrap_quantity,
                downtime_minutes=op.downtime_minutes,
                energy_kwh=op.energy_kwh,
                adherent=op.adherent,
                has_actual=op.has_actual,
            )
            for op in report.operations
        ],
    )
