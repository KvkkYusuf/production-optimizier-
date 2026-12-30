"""FastAPI routes for enqueueing, tracking, and cancelling optimization runs."""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from carpet_planner.api.auth_deps import (
    CsrfProtectedPrincipal,
    CurrentPrincipal,
    DbSession,
    get_optimization_queue,
    get_optimization_rate_limiter,
)
from carpet_planner.api.optimization_schemas import (
    OptimizationRunCreateRequest,
    OptimizationRunResponse,
)
from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rate_limiter import RateLimitExceededError
from carpet_planner.auth.rbac import AuthorizationError, Principal
from carpet_planner.db.models import OptimizationRun
from carpet_planner.optimization.db_loader import IncompleteOptimizationDataError
from carpet_planner.optimization.run_service import (
    QueueDispatchError,
    cancel_optimization_run,
    enqueue_optimization_run_idempotent,
    get_optimization_run,
    list_optimization_runs,
)
from carpet_planner.planning.lifecycle import InvalidPlanTransitionError
from carpet_planner.tenancy.service import ConflictError, NotFoundError

router = APIRouter(prefix="/api/v1/optimization-runs", tags=["optimization"])


def _to_run_response(run: OptimizationRun) -> OptimizationRunResponse:
    return OptimizationRunResponse(
        id=run.id,
        plan_id=run.plan_id,
        site_id=run.site_id,
        requested_by=run.requested_by,
        solver_name=run.solver_name,
        solver_version=run.solver_version,
        model_version=run.model_version,
        random_seed=run.random_seed,
        input_snapshot={k: v for k, v in run.input_snapshot.items() if k != "solver_inputs"},
        parameters=dict(run.parameters),
        status=run.status,
        runtime_seconds=run.runtime_seconds,
        objective_value=run.objective_value,
        lower_bound=run.lower_bound,
        gap_percent=run.gap_percent,
        infeasibility_report=(
            dict(run.infeasibility_report) if run.infeasibility_report is not None else None
        ),
        created_at=run.created_at,
        completed_at=run.completed_at,
    )


def _raise_opt_authz_error(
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
            entity_type="optimization_run",
            action="access_denied",
            entity_id=target_site_id,
            new_values={"reason": exc.code},
        )
        db.commit()
    raise HTTPException(status_code=403, detail="Forbidden") from exc


@router.post(
    "",
    response_model=OptimizationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def post_optimization_run(
    payload: OptimizationRunCreateRequest,
    request: Request,
    response: Response,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> OptimizationRunResponse | JSONResponse:
    """Enqueue an asynchronous CP-SAT optimization run for an authorized site."""
    header_idem = request.headers.get("Idempotency-Key")
    clean_header_idem = header_idem.strip() if header_idem is not None else None
    if (
        clean_header_idem
        and payload.idempotency_key is not None
        and clean_header_idem != payload.idempotency_key
    ):
        raise HTTPException(
            status_code=422,
            detail="Idempotency-Key header and body field do not match",
        )
    effective_idem = clean_header_idem or payload.idempotency_key

    limiter = get_optimization_rate_limiter(request)
    client_ip = request.client.host if request.client is not None else "unknown"
    try:
        limiter.consume(client_ip, str(principal.user_id))
    except RateLimitExceededError as exc:
        raise HTTPException(
            status_code=429,
            detail="Too many optimization requests",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc

    queue = get_optimization_queue(request)
    try:
        run, replayed = enqueue_optimization_run_idempotent(
            db,
            principal,
            queue,
            site_id=payload.site_id,
            plan_name=payload.plan_name,
            horizon_start=payload.horizon_start,
            horizon_end=payload.horizon_end,
            order_ids=payload.order_ids,
            max_time_seconds=payload.max_time_seconds,
            include_downtime=payload.include_downtime,
            random_seed=payload.random_seed,
            objective_config=payload.objective_config,
            duration_source=payload.duration_source,
            idempotency_key=effective_idem,
        )
    except QueueDispatchError as exc:
        return JSONResponse(
            status_code=503, headers={"Retry-After": "5"},
            content={"detail": str(exc), "run_id": str(exc.run_id)},
        )
    except AuthorizationError as exc:
        _raise_opt_authz_error(db, principal, exc, target_site_id=payload.site_id)
    except IncompleteOptimizationDataError as exc:
        return JSONResponse(
            status_code=422,
            content={"detail": str(exc), "issues": list(exc.issues)},
        )
    except ConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail="Idempotency-Key already used with different parameters",
        ) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if replayed:
        response.headers["X-Idempotent-Replay"] = "true"
    return _to_run_response(run)


@router.get("", response_model=list[OptimizationRunResponse])
def get_optimization_runs(
    principal: CurrentPrincipal,
    db: DbSession,
    site_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[OptimizationRunResponse]:
    """List optimization runs strictly scoped to caller's company and authorized sites."""
    try:
        runs = list_optimization_runs(db, principal, site_id=site_id, limit=limit)
    except AuthorizationError as exc:
        _raise_opt_authz_error(db, principal, exc, target_site_id=site_id)
    return [_to_run_response(run) for run in runs]


@router.get("/{run_id}", response_model=OptimizationRunResponse)
def get_optimization_run_detail(
    run_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> OptimizationRunResponse:
    """Retrieve a single optimization run within caller's company and site scope."""
    try:
        run = get_optimization_run(db, principal, run_id=run_id)
    except AuthorizationError as exc:
        _raise_opt_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return _to_run_response(run)


@router.post("/{run_id}/cancel", response_model=OptimizationRunResponse)
def post_cancel_optimization_run(
    run_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> OptimizationRunResponse:
    """Request cooperative cancellation for a queued or running optimization run."""
    try:
        run = cancel_optimization_run(db, principal, run_id=run_id)
    except AuthorizationError as exc:
        _raise_opt_authz_error(db, principal, exc)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except InvalidPlanTransitionError as exc:
        raise HTTPException(
            status_code=409,
            detail="Optimization run is already in a terminal state",
        ) from exc
    return _to_run_response(run)
