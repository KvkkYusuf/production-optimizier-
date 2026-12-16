"""FastAPI routes for production plan drafting, versioning, approval, and activation."""

from __future__ import annotations

import uuid
from typing import NoReturn

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.orm import Session

from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.optimization_schemas import PlanAssignmentResponse
from carpet_planner.api.plan_schemas import (
    PlanActionRequest,
    PlanActivationResponse,
    PlanCreateRequest,
    PlanResponse,
)
from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import AuthorizationError, Principal
from carpet_planner.db.models import ProductionPlan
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
from carpet_planner.tenancy.service import ConflictError, NotFoundError

router = APIRouter(prefix="/api/v1/plans", tags=["plans"])


def _to_plan_response(plan: ProductionPlan) -> PlanResponse:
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
        approved_by=plan.approved_by,
        approved_at=plan.approved_at,
        created_at=plan.created_at,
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
    principal: CurrentPrincipal,
    db: DbSession,
    site_id: uuid.UUID | None = None,
    plan_status: PlanStatus | None = None,
) -> list[PlanResponse]:
    """List production plans scoped to caller's company and authorized sites."""
    try:
        plans = list_plans(db, principal, site_id=site_id, status=plan_status)
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc, target_site_id=site_id)
    return [_to_plan_response(plan) for plan in plans]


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
    return _to_plan_response(plan)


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
    return _to_plan_response(plan)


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
    return _to_plan_response(plan)


@router.get("/{plan_id}/assignments", response_model=list[PlanAssignmentResponse])
def get_plan_assignments(
    plan_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[PlanAssignmentResponse]:
    """List scheduled assignments for a plan inside caller's company and site scope."""
    try:
        rows = list_plan_assignments(db, principal, plan_id=plan_id)
    except AuthorizationError as exc:
        _raise_plan_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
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
    return _to_plan_response(plan)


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
        plan=_to_plan_response(result.plan),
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
    return _to_plan_response(plan)
