"""FastAPI routes for machine calendar events and dynamic active-plan rescheduling."""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, status

from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.rescheduling_schemas import (
    DynamicRescheduleRequest,
    DynamicRescheduleResponse,
    MachineCalendarEventCreateRequest,
    MachineCalendarEventResponse,
    RescheduleKpiSnapshotResponse,
    RescheduleOperationChangeResponse,
)
from carpet_planner.auth.rbac import AuthorizationError
from carpet_planner.optimization.db_loader import IncompleteOptimizationDataError
from carpet_planner.optimization.db_reschedule_service import (
    RescheduleValidationError,
    create_machine_calendar_event,
    list_machine_calendar_events,
    reschedule_active_plan,
)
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
    try:
        outcome = reschedule_active_plan(
            db,
            principal=principal,
            site_id=site_id,
            event_time_utc=payload.event_time_utc,
            max_time_seconds=payload.max_time_seconds,
            deviation_weight=payload.deviation_weight,
            draft_plan_name=payload.draft_plan_name,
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
        weighted_lateness_delta=outcome.weighted_lateness_delta,
        total_lateness_delta=outcome.total_lateness_delta,
        makespan_delta=outcome.makespan_delta,
        setup_delta=outcome.setup_delta,
        before_kpi=_to_kpi_snapshot(outcome.before_kpi),
        after_kpi=_to_kpi_snapshot(outcome.after_kpi) if outcome.after_kpi is not None else None,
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
            )
            for ch in outcome.changes
        ],
    )
