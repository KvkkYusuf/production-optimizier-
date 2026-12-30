"""FastAPI routes for production plan drafting, versioning, approval, and activation."""

from __future__ import annotations

import re
import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.optimization_schemas import PlanAssignmentResponse
from carpet_planner.api.plan_schemas import (
    EnrichedPlanAssignmentResponse,
    PlanActionRequest,
    PlanActivationResponse,
    PlanComparisonDiffItemResponse,
    PlanComparisonKpiDeltaResponse,
    PlanComparisonResponse,
    PlanCreateRequest,
    PlanKpiSummaryResponse,
    PlanMachineRowResponse,
    PlanMlPredictionSummaryResponse,
    PlanResponse,
    PlanRestoreRequest,
    PlanScheduleResponse,
)
from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import AuthorizationError, Principal
from carpet_planner.db.models import ProductionPlan, User
from carpet_planner.optimization.run_service import list_plan_assignments
from carpet_planner.planning.lifecycle import (
    InvalidPlanTransitionError,
    PlanStatus,
    SelfApprovalForbiddenError,
    StalePlanVersionError,
)
from carpet_planner.planning.plan_service import (
    activate_plan,
    approve_plan,
    archive_plan,
    create_draft_plan,
    get_active_plan,
    get_plan,
    list_plans,
)
from carpet_planner.planning.schedule_view import (
    PlanKpiSummary,
    build_plan_schedule_view,
    compare_plans,
    render_plan_schedule_csv,
    restore_plan_as_draft,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError

router = APIRouter(prefix="/api/v1/plans", tags=["plans"])


def _resolve_user_names(
    db: Session,
    plans: list[ProductionPlan],
) -> dict[uuid.UUID, str]:
    user_ids = {
        uid
        for plan in plans
        for uid in (plan.created_by, plan.approved_by)
        if uid is not None
    }
    if not user_ids:
        return {}
    rows = db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).all()
    return {row[0]: row[1] for row in rows}


def _to_plan_response(
    plan: ProductionPlan,
    user_names: dict[uuid.UUID, str] | None = None,
) -> PlanResponse:
    names = user_names or {}
    return PlanResponse(
        id=plan.id,
        site_id=plan.site_id,
        plan_name=plan.plan_name,
        version_no=plan.version_no,
        horizon_start=plan.horizon_start,
        horizon_end=plan.horizon_end,
        status=plan.status,
        row_version=plan.row_version,
        objective_config=dict(plan.objective_config),
        solver_status=plan.solver_status,
        objective_value=plan.objective_value,
        created_by=plan.created_by,
        created_by_name=names.get(plan.created_by) if plan.created_by is not None else None,
        approved_by=plan.approved_by,
        approved_by_name=names.get(plan.approved_by) if plan.approved_by is not None else None,
        approved_at=plan.approved_at,
        created_at=plan.created_at,
    )


def _to_kpi_response(kpis: PlanKpiSummary) -> PlanKpiSummaryResponse:
    return PlanKpiSummaryResponse(
        assignment_count=kpis.assignment_count,
        order_count=kpis.order_count,
        machine_count=kpis.machine_count,
        late_orders_count=kpis.late_orders_count,
        total_tardiness_minutes=kpis.total_tardiness_minutes,
        total_setup_minutes=kpis.total_setup_minutes,
        total_processing_minutes=kpis.total_processing_minutes,
        makespan_minutes=kpis.makespan_minutes,
    )


def _raise_plan_authz_error(
    db: Session,
    principal: Principal,
    exc: AuthorizationError,
    *,
    target_site_id: uuid.UUID | None = None,
) -> NoReturn:
    if exc.code == "SITE_SCOPE_DENIED":
        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type="production_plan",
            action="access_denied",
            entity_id=target_site_id,
            new_values={"reason": exc.code},
        )
        db.commit()
    raise HTTPException(status_code=403, detail="Forbidden") from exc


@router.get("", response_model=list[PlanResponse])
def get_plans(
    response: Response,
    principal: CurrentPrincipal,
    db: DbSession,
    site_id: uuid.UUID | None = None,
    plan_status: PlanStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> list[PlanResponse]:
    """List production plans scoped to caller's company and authorized sites."""
    try:
        plans = list_plans(db, principal, site_id=site_id, status=plan_status, limit=limit + 1, offset=offset)
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc, target_site_id=site_id)
    if len(plans) > limit:
        response.headers["X-Next-Offset"] = str(offset + limit)
    plans = plans[:limit]
    names = _resolve_user_names(db, plans)
    return [_to_plan_response(plan, names) for plan in plans]


@router.post("", response_model=PlanResponse, status_code=status.HTTP_201_CREATED)
def post_plan(
    payload: PlanCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> PlanResponse:
    """Create a new versioned draft production plan in an authorized site."""
    try:
        plan = create_draft_plan(
            db,
            principal,
            site_id=payload.site_id,
            plan_name=payload.plan_name,
            horizon_start=payload.horizon_start,
            horizon_end=payload.horizon_end,
            objective_config=payload.objective_config,
            solver_status=payload.solver_status,
            objective_value=payload.objective_value,
        )
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc, target_site_id=payload.site_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Resource conflict") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _to_plan_response(plan, _resolve_user_names(db, [plan]))


@router.get("/active", response_model=PlanResponse)
def get_site_active_plan(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> PlanResponse:
    """Return the single active plan for an authorized site."""
    try:
        plan = get_active_plan(db, principal, site_id=site_id)
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc, target_site_id=site_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="No active production plan found")
    return _to_plan_response(plan, _resolve_user_names(db, [plan]))


@router.get("/{plan_id}", response_model=PlanResponse)
def get_plan_detail(
    plan_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> PlanResponse:
    """Retrieve a single plan within caller's company/site scope."""
    try:
        plan = get_plan(db, principal, plan_id=plan_id)
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return _to_plan_response(plan, _resolve_user_names(db, [plan]))


@router.get("/{plan_id}/assignments", response_model=list[PlanAssignmentResponse])
def get_plan_assignments(
    plan_id: uuid.UUID,
    response: Response,
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> list[PlanAssignmentResponse]:
    """List scheduled assignments for a plan inside caller's company and site scope."""
    try:
        rows = list_plan_assignments(db, principal, plan_id=plan_id, limit=limit + 1, offset=offset)
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    if len(rows) > limit:
        response.headers["X-Next-Offset"] = str(offset + limit)
    rows = rows[:limit]
    return [
        PlanAssignmentResponse(
            id=row.id,
            plan_id=row.plan_id,
            order_line_id=row.order_line_id,
            product_operation_id=row.product_operation_id,
            machine_id=row.machine_id,
            assigned_quantity=row.assigned_quantity,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            setup_minutes=row.setup_minutes,
            status=row.status,
        )
        for row in rows
    ]


@router.post("/{plan_id}/approve", response_model=PlanResponse)
def post_approve_plan(
    plan_id: uuid.UUID,
    payload: PlanActionRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> PlanResponse:
    """Approve a draft plan (requires production_manager approval role)."""
    try:
        plan = approve_plan(
            db,
            principal,
            plan_id=plan_id,
            expected_row_version=payload.expected_row_version,
        )
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except SelfApprovalForbiddenError as exc:
        raise HTTPException(status_code=403, detail="Self-approval is forbidden") from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except StalePlanVersionError as exc:
        raise HTTPException(
            status_code=409,
            detail="Plan version conflict; reload and retry",
        ) from exc
    except InvalidPlanTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _to_plan_response(plan, _resolve_user_names(db, [plan]))


@router.post("/{plan_id}/activate", response_model=PlanActivationResponse)
def post_activate_plan(
    plan_id: uuid.UUID,
    payload: PlanActionRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> PlanActivationResponse:
    """Activate an approved plan and atomically supersede any previous active site plan."""
    try:
        result = activate_plan(
            db,
            principal,
            plan_id=plan_id,
            expected_row_version=payload.expected_row_version,
        )
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except StalePlanVersionError as exc:
        raise HTTPException(
            status_code=409,
            detail="Plan version conflict; reload and retry",
        ) from exc
    except InvalidPlanTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Resource conflict") from exc
    return PlanActivationResponse(
        plan=_to_plan_response(result.plan, _resolve_user_names(db, [result.plan])),
        superseded_plan_id=result.superseded_plan_id,
    )


@router.post("/{plan_id}/archive", response_model=PlanResponse)
def post_archive_plan(
    plan_id: uuid.UUID,
    payload: PlanActionRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> PlanResponse:
    """Archive a draft, approved, or superseded production plan."""
    try:
        plan = archive_plan(
            db,
            principal,
            plan_id=plan_id,
            expected_row_version=payload.expected_row_version,
        )
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except StalePlanVersionError as exc:
        raise HTTPException(
            status_code=409,
            detail="Plan version conflict; reload and retry",
        ) from exc
    except InvalidPlanTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _to_plan_response(plan, _resolve_user_names(db, [plan]))


@router.get("/{plan_id}/schedule", response_model=PlanScheduleResponse)
def get_plan_schedule(
    plan_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> PlanScheduleResponse:
    """Return enriched assignments, machine rows, KPIs, and constraints for Pilot Gantt."""
    try:
        view = build_plan_schedule_view(db, principal, plan_id=plan_id)
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc

    user_names: dict[uuid.UUID, str] = {}
    if view.plan.created_by is not None and view.created_by_name is not None:
        user_names[view.plan.created_by] = view.created_by_name
    if view.plan.approved_by is not None and view.approved_by_name is not None:
        user_names[view.plan.approved_by] = view.approved_by_name

    return PlanScheduleResponse(
        plan=_to_plan_response(view.plan, user_names),
        site_timezone=view.site_timezone,
        kpis=_to_kpi_response(view.kpis),
        machines=[
            PlanMachineRowResponse(
                machine_id=m.machine_id,
                machine_code=m.machine_code,
                machine_name=m.machine_name,
                machine_type=m.machine_type,
                machine_group_code=m.machine_group_code,
                assignment_count=m.assignment_count,
                total_processing_minutes=m.total_processing_minutes,
                total_setup_minutes=m.total_setup_minutes,
            )
            for m in view.machines
        ],
        assignments=[
            EnrichedPlanAssignmentResponse(
                id=a.id,
                plan_id=a.plan_id,
                order_id=a.order_id,
                order_no=a.order_no,
                customer_name=a.customer_name,
                order_priority=a.order_priority,
                requested_due_at=a.requested_due_at,
                order_line_id=a.order_line_id,
                line_no=a.line_no,
                product_id=a.product_id,
                product_code=a.product_code,
                product_name=a.product_name,
                product_operation_id=a.product_operation_id,
                sequence_no=a.sequence_no,
                operation_code=a.operation_code,
                operation_name=a.operation_name,
                machine_id=a.machine_id,
                machine_code=a.machine_code,
                machine_name=a.machine_name,
                machine_type=a.machine_type,
                machine_group_code=a.machine_group_code,
                assigned_quantity=a.assigned_quantity,
                starts_at=a.starts_at,
                ends_at=a.ends_at,
                duration_minutes=a.duration_minutes,
                setup_minutes=a.setup_minutes,
                tardiness_minutes=a.tardiness_minutes,
                is_late=a.is_late,
                status=a.status,
                standard_duration_minutes=a.standard_duration_minutes,
                predicted_duration_minutes=a.predicted_duration_minutes,
                uncertainty_half_width_minutes=a.uncertainty_half_width_minutes,
            )
            for a in view.assignments
        ],
        constraints_applied=view.constraints_applied,
        assumptions_and_warnings=view.assumptions_and_warnings,
        ml_prediction_summary=(
            PlanMlPredictionSummaryResponse(
                requested_mode=view.ml_prediction_summary.requested_mode,
                effective_mode=view.ml_prediction_summary.effective_mode,
                model_version_id=view.ml_prediction_summary.model_version_id,
                model_version_tag=view.ml_prediction_summary.model_version_tag,
                baseline_mae_minutes=view.ml_prediction_summary.baseline_mae_minutes,
                ml_mae_minutes=view.ml_prediction_summary.ml_mae_minutes,
                ml_rmse_minutes=view.ml_prediction_summary.ml_rmse_minutes,
                mae_improvement_ratio=view.ml_prediction_summary.mae_improvement_ratio,
                uncertainty_half_width_minutes=view.ml_prediction_summary.uncertainty_half_width_minutes,
                drift_status=view.ml_prediction_summary.drift_status,
                drift_mae_ratio=view.ml_prediction_summary.drift_mae_ratio,
                fallback_reason=view.ml_prediction_summary.fallback_reason,
            )
            if view.ml_prediction_summary is not None
            else None
        ),
    )


@router.get("/{plan_id}/compare", response_model=PlanComparisonResponse)
def get_plan_comparison(
    plan_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    baseline_plan_id: uuid.UUID | None = None,
) -> PlanComparisonResponse:
    """Compare a plan against a baseline plan (defaults to site's active plan)."""
    try:
        comp = compare_plans(
            db,
            principal,
            candidate_plan_id=plan_id,
            baseline_plan_id=baseline_plan_id,
        )
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    names = _resolve_user_names(db, [comp.baseline_plan, comp.candidate_plan])
    return PlanComparisonResponse(
        baseline_plan=_to_plan_response(comp.baseline_plan, names),
        candidate_plan=_to_plan_response(comp.candidate_plan, names),
        site_timezone=comp.site_timezone,
        baseline_kpis=_to_kpi_response(comp.baseline_kpis),
        candidate_kpis=_to_kpi_response(comp.candidate_kpis),
        kpi_delta=PlanComparisonKpiDeltaResponse(
            late_orders_delta=comp.kpi_delta.late_orders_delta,
            total_tardiness_minutes_delta=comp.kpi_delta.total_tardiness_minutes_delta,
            total_setup_minutes_delta=comp.kpi_delta.total_setup_minutes_delta,
            makespan_minutes_delta=comp.kpi_delta.makespan_minutes_delta,
            assignment_count_delta=comp.kpi_delta.assignment_count_delta,
        ),
        changed_count=comp.changed_count,
        unchanged_count=comp.unchanged_count,
        diffs=[
            PlanComparisonDiffItemResponse(
                order_line_id=d.order_line_id,
                product_operation_id=d.product_operation_id,
                order_no=d.order_no,
                product_code=d.product_code,
                sequence_no=d.sequence_no,
                operation_name=d.operation_name,
                change_type=d.change_type,
                baseline_machine_code=d.baseline_machine_code,
                candidate_machine_code=d.candidate_machine_code,
                baseline_starts_at=d.baseline_starts_at,
                candidate_starts_at=d.candidate_starts_at,
                baseline_ends_at=d.baseline_ends_at,
                candidate_ends_at=d.candidate_ends_at,
                start_delta_minutes=d.start_delta_minutes,
                end_delta_minutes=d.end_delta_minutes,
            )
            for d in comp.diffs
        ],
    )


@router.post("/{plan_id}/restore-draft", response_model=PlanResponse, status_code=status.HTTP_201_CREATED)
def post_restore_plan_draft(
    plan_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
    payload: PlanRestoreRequest | None = None,
) -> PlanResponse:
    """Restore a superseded, archived, or active plan as a new draft version."""
    try:
        draft = restore_plan_as_draft(
            db,
            principal,
            source_plan_id=plan_id,
            plan_name=payload.plan_name if payload is not None else None,
        )
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except InvalidPlanTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _to_plan_response(draft, _resolve_user_names(db, [draft]))


@router.get("/{plan_id}/export.csv")
def export_plan_csv(
    plan_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> Response:
    """Export an enriched plan schedule as UTF-8 BOM CSV with formula neutralization."""
    try:
        view = build_plan_schedule_view(db, principal, plan_id=plan_id)
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc

    csv_content = render_plan_schedule_csv(view)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", view.plan.plan_name).strip("_") or "plan"
    filename = f"{slug}_v{view.plan.version_no}.csv"
    return Response(
        content=csv_content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
