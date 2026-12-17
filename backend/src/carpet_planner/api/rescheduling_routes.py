"""FastAPI routes for machine calendar events and dynamic active-plan rescheduling."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, status

from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.rescheduling_schemas import (
    DynamicRescheduleRequest,
    DynamicRescheduleResponse,
    MachineCalendarEventCreateRequest,
    MachineCalendarEventResponse,
    RescheduleCostImpactResponse,
    RescheduleEventCreateRequest,
    RescheduleEventResponse,
    RescheduleHistoryItemResponse,
    RescheduleKpiSnapshotResponse,
    RescheduleOperationChangeResponse,
    RescheduleTriggerItemResponse,
    RescheduleTriggerReportResponse,
)
from carpet_planner.auth.rbac import AuthorizationError
from carpet_planner.optimization.db_loader import IncompleteOptimizationDataError
from carpet_planner.optimization.db_reschedule_service import (
    RescheduleEventView,
    RescheduleValidationError,
    create_machine_calendar_event,
    create_reschedule_event,
    dismiss_reschedule_event,
    evaluate_reschedule_triggers,
    list_machine_calendar_events,
    list_reschedule_events,
    list_reschedule_history,
    reschedule_active_plan,
)
from carpet_planner.optimization.rescheduler import RescheduleCostRates
from carpet_planner.planning.kpi import PlanKpiReport
from carpet_planner.tenancy.service import ConflictError, NotFoundError

router = APIRouter(prefix="/api/v1/rescheduling", tags=["rescheduling"])


def _handle_domain_error(exc: Exception) -> NoReturn:
    if isinstance(exc, AuthorizationError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, ConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, RescheduleValidationError | IncompleteOptimizationDataError | ValueError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    raise exc


def _to_kpi_snapshot(report: PlanKpiReport) -> RescheduleKpiSnapshotResponse:
    return RescheduleKpiSnapshotResponse(
        makespan_minutes=report.makespan_minutes,
        total_setup_minutes=report.total_setup_minutes,
        total_lateness_minutes=report.total_lateness_minutes,
        weighted_lateness_minutes=report.weighted_lateness_minutes,
        late_orders=report.late_orders,
    )


def _to_reschedule_event_response(ev: RescheduleEventView) -> RescheduleEventResponse:
    return RescheduleEventResponse(
        id=ev.id,
        company_id=ev.company_id,
        site_id=ev.site_id,
        machine_id=ev.machine_id,
        machine_code=ev.machine_code,
        order_id=ev.order_id,
        order_no=ev.order_no,
        base_plan_id=ev.base_plan_id,
        draft_plan_id=ev.draft_plan_id,
        event_type=ev.event_type,
        severity=ev.severity,
        status=ev.status,
        occurred_at=ev.occurred_at,
        ends_at=ev.ends_at,
        summary=ev.summary,
        details=ev.details,
        created_by=ev.created_by,
        created_at=ev.created_at,
    )


@router.get(
    "/sites/{site_id}/events",
    response_model=list[MachineCalendarEventResponse],
)
def get_site_calendar_events(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    machine_id: Annotated[uuid.UUID | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
) -> list[MachineCalendarEventResponse]:
    """List machine breakdown, maintenance, and planned-stop events for a site."""
    try:
        rows = list_machine_calendar_events(
            db,
            principal=principal,
            site_id=site_id,
            machine_id=machine_id,
            event_type=event_type,
        )
    except (AuthorizationError, NotFoundError, RescheduleValidationError) as exc:
        _handle_domain_error(exc)
    return [
        MachineCalendarEventResponse(
            id=ev.id,
            site_id=ev.site_id,
            machine_id=ev.machine_id,
            machine_code=ev.machine_code,
            machine_name=ev.machine_name,
            event_type=ev.event_type,
            starts_at=ev.starts_at,
            ends_at=ev.ends_at,
            reason=ev.reason,
        )
        for ev in rows
    ]


@router.post(
    "/sites/{site_id}/events",
    response_model=MachineCalendarEventResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_site_calendar_event(
    site_id: uuid.UUID,
    payload: MachineCalendarEventCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> MachineCalendarEventResponse:
    """Create a breakdown, maintenance, planned_stop, or blocked calendar event."""
    try:
        ev = create_machine_calendar_event(
            db,
            principal=principal,
            site_id=site_id,
            machine_id=payload.machine_id,
            event_type=payload.event_type,
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            reason=payload.reason,
        )
    except (AuthorizationError, NotFoundError, RescheduleValidationError) as exc:
        _handle_domain_error(exc)
    return MachineCalendarEventResponse(
        id=ev.id,
        site_id=ev.site_id,
        machine_id=ev.machine_id,
        machine_code=ev.machine_code,
        machine_name=ev.machine_name,
        event_type=ev.event_type,
        starts_at=ev.starts_at,
        ends_at=ev.ends_at,
        reason=ev.reason,
    )


@router.get(
    "/sites/{site_id}/triggers",
    response_model=RescheduleTriggerReportResponse,
)
def get_site_reschedule_triggers(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    as_of_utc: Annotated[datetime | None, Query()] = None,
    speed_deviation_threshold: Annotated[float, Query(gt=0.0, le=1.0)] = 0.15,
) -> RescheduleTriggerReportResponse:
    """Evaluate active-plan disruptions across breakdowns, urgent orders, BOM, and actuals."""
    try:
        report = evaluate_reschedule_triggers(
            db,
            principal=principal,
            site_id=site_id,
            as_of_utc=as_of_utc,
            speed_deviation_threshold=speed_deviation_threshold,
        )
    except (AuthorizationError, NotFoundError, RescheduleValidationError, ValueError) as exc:
        _handle_domain_error(exc)
    return RescheduleTriggerReportResponse(
        site_id=report.site_id,
        active_plan_id=report.active_plan_id,
        as_of_utc=report.as_of_utc,
        reschedule_recommended=report.reschedule_recommended,
        highest_severity=report.highest_severity,
        triggers=[
            RescheduleTriggerItemResponse(
                trigger_type=item.trigger_type,
                severity=item.severity,
                title=item.title,
                detail=item.detail,
                recommended_event_time_utc=item.recommended_event_time_utc,
                entity_id=item.entity_id,
                machine_code=item.machine_code,
                order_no=item.order_no,
            )
            for item in report.triggers
        ],
    )


@router.get(
    "/sites/{site_id}/operational-events",
    response_model=list[RescheduleEventResponse],
)
def get_site_operational_events(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    status_filter: Annotated[str | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[RescheduleEventResponse]:
    """List operational reschedule events for a site."""
    try:
        rows = list_reschedule_events(
            db,
            principal=principal,
            site_id=site_id,
            status_filter=status_filter,
            event_type=event_type,
            limit=limit,
        )
    except (AuthorizationError, NotFoundError, RescheduleValidationError) as exc:
        _handle_domain_error(exc)
    return [_to_reschedule_event_response(ev) for ev in rows]


@router.post(
    "/sites/{site_id}/operational-events",
    response_model=RescheduleEventResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_site_operational_event(
    site_id: uuid.UUID,
    payload: RescheduleEventCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> RescheduleEventResponse:
    """Record an operational disruption/trigger event for a site."""
    try:
        ev = create_reschedule_event(
            db,
            principal=principal,
            site_id=site_id,
            event_type=payload.event_type,
            severity=payload.severity,
            occurred_at=payload.occurred_at,
            ends_at=payload.ends_at,
            machine_id=payload.machine_id,
            order_id=payload.order_id,
            summary=payload.summary,
            details=payload.details,
        )
    except (AuthorizationError, NotFoundError, RescheduleValidationError, ValueError) as exc:
        _handle_domain_error(exc)
    return _to_reschedule_event_response(ev)


@router.post(
    "/sites/{site_id}/operational-events/{event_id}/dismiss",
    response_model=RescheduleEventResponse,
)
def post_dismiss_operational_event(
    site_id: uuid.UUID,
    event_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> RescheduleEventResponse:
    """Dismiss an open operational reschedule event."""
    try:
        ev = dismiss_reschedule_event(
            db,
            principal=principal,
            site_id=site_id,
            event_id=event_id,
        )
    except (AuthorizationError, NotFoundError, ConflictError, RescheduleValidationError) as exc:
        _handle_domain_error(exc)
    return _to_reschedule_event_response(ev)


@router.get(
    "/sites/{site_id}/history",
    response_model=list[RescheduleHistoryItemResponse],
)
def get_site_reschedule_history(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
) -> list[RescheduleHistoryItemResponse]:
    """List historical dynamic rescheduling runs and draft approval state for a site."""
    try:
        rows = list_reschedule_history(
            db,
            principal=principal,
            site_id=site_id,
            limit=limit,
        )
    except (AuthorizationError, NotFoundError, RescheduleValidationError) as exc:
        _handle_domain_error(exc)
    return [
        RescheduleHistoryItemResponse(
            run_id=item.run_id,
            created_at=item.created_at,
            requested_by=item.requested_by,
            requested_by_name=item.requested_by_name,
            solver_status=item.solver_status,
            solve_time_seconds=item.solve_time_seconds,
            event_time_utc=item.event_time_utc,
            base_plan_id=item.base_plan_id,
            draft_plan_id=item.draft_plan_id,
            draft_plan_name=item.draft_plan_name,
            draft_plan_version=item.draft_plan_version,
            draft_plan_status=item.draft_plan_status,
            draft_approved_by_name=item.draft_approved_by_name,
            draft_approved_at=item.draft_approved_at,
            include_urgent_orders=item.include_urgent_orders,
            trigger_event_ids=list(item.trigger_event_ids),
            deviation_weight=item.deviation_weight,
            makespan_delta=item.makespan_delta,
            total_lateness_delta=item.total_lateness_delta,
            setup_delta=item.setup_delta,
            cost_impact_summary=item.cost_impact_summary,
        )
        for item in rows
    ]


@router.post(
    "/sites/{site_id}/reschedule",
    response_model=DynamicRescheduleResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_site_dynamic_reschedule(
    site_id: uuid.UUID,
    payload: DynamicRescheduleRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> DynamicRescheduleResponse:
    """Re-optimize remaining active-plan operations into a new draft without altering active."""
    cost_rates: RescheduleCostRates | None = None
    if (
        payload.lateness_penalty_per_hour is not None
        or payload.setup_cost_per_hour is not None
        or payload.reassignment_cost_per_op is not None
    ):
        try:
            cost_rates = RescheduleCostRates(
                lateness_penalty_per_hour=payload.lateness_penalty_per_hour,
                setup_cost_per_hour=payload.setup_cost_per_hour,
                reassignment_cost_per_op=payload.reassignment_cost_per_op,
                currency=payload.currency,
            )
        except ValueError as exc:
            _handle_domain_error(exc)

    try:
        outcome = reschedule_active_plan(
            db,
            principal=principal,
            site_id=site_id,
            event_time_utc=payload.event_time_utc,
            max_time_seconds=payload.max_time_seconds,
            deviation_weight=payload.deviation_weight,
            draft_plan_name=payload.draft_plan_name,
            include_urgent_orders=payload.include_urgent_orders,
            urgent_order_ids=payload.urgent_order_ids,
            trigger_event_ids=payload.trigger_event_ids,
            cost_rates=cost_rates,
        )
    except (
        AuthorizationError,
        NotFoundError,
        ConflictError,
        RescheduleValidationError,
        IncompleteOptimizationDataError,
        ValueError,
    ) as exc:
        _handle_domain_error(exc)

    return DynamicRescheduleResponse(
        run_id=outcome.run_id,
        base_plan_id=outcome.base_plan_id,
        base_plan_name=outcome.base_plan_name,
        base_plan_version=outcome.base_plan_version,
        draft_plan_id=outcome.draft_plan_id,
        draft_plan_name=outcome.draft_plan_name,
        draft_plan_version=outcome.draft_plan_version,
        solver_status=outcome.solver_status,
        solve_time_seconds=outcome.solve_time_seconds,
        event_time_utc=outcome.event_time_utc,
        completed_count=outcome.completed_count,
        in_progress_locked_count=outcome.in_progress_locked_count,
        in_progress_paused_count=outcome.in_progress_paused_count,
        reassigned_count=outcome.reassigned_count,
        shifted_count=outcome.shifted_count,
        unchanged_unstarted_count=outcome.unchanged_unstarted_count,
        added_count=outcome.added_count,
        weighted_lateness_delta=outcome.weighted_lateness_delta,
        total_lateness_delta=outcome.total_lateness_delta,
        makespan_delta=outcome.makespan_delta,
        setup_delta=outcome.setup_delta,
        before_kpi=_to_kpi_snapshot(outcome.before_kpi),
        after_kpi=_to_kpi_snapshot(outcome.after_kpi) if outcome.after_kpi is not None else None,
        cost_impact=(
            RescheduleCostImpactResponse(
                late_orders_delta=outcome.cost_impact.late_orders_delta,
                total_lateness_delta_minutes=outcome.cost_impact.total_lateness_delta_minutes,
                weighted_lateness_delta_minutes=outcome.cost_impact.weighted_lateness_delta_minutes,
                setup_delta_minutes=outcome.cost_impact.setup_delta_minutes,
                makespan_delta_minutes=outcome.cost_impact.makespan_delta_minutes,
                reassigned_operations_count=outcome.cost_impact.reassigned_operations_count,
                shifted_operations_count=outcome.cost_impact.shifted_operations_count,
                added_operations_count=outcome.cost_impact.added_operations_count,
                currency=outcome.cost_impact.currency,
                lateness_cost_delta=outcome.cost_impact.lateness_cost_delta,
                setup_cost_delta=outcome.cost_impact.setup_cost_delta,
                reassignment_cost=outcome.cost_impact.reassignment_cost,
                total_estimated_cost_delta=outcome.cost_impact.total_estimated_cost_delta,
                cost_basis_note=outcome.cost_impact.cost_basis_note,
            )
            if outcome.cost_impact is not None
            else None
        ),
        resolved_event_ids=list(outcome.resolved_event_ids),
        changes=[
            RescheduleOperationChangeResponse(
                order_no=ch.order_no,
                sequence_no=ch.sequence_no,
                operation_code=ch.operation_code,
                status=ch.status,
                old_machine_code=ch.old_machine_code,
                new_machine_code=ch.new_machine_code,
                old_start_utc=ch.old_start_utc,
                new_start_utc=ch.new_start_utc,
                old_end_utc=ch.old_end_utc,
                new_end_utc=ch.new_end_utc,
                start_shift_minutes=ch.start_shift_minutes,
                end_shift_minutes=ch.end_shift_minutes,
                remaining_minutes=ch.remaining_minutes,
            )
            for ch in outcome.changes
        ],
    )
