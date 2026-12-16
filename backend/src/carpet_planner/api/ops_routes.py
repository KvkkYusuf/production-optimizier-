"""Company-scoped operational SLO metrics endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import cast

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select

from carpet_planner.api.auth_deps import CurrentPrincipal, DbSession
from carpet_planner.auth.rbac import AuthorizationError, Permission, require_permission
from carpet_planner.db.models import OptimizationRun, Site, User, UserSession
from carpet_planner.observability.metrics import RuntimeMetricsCollector, compute_percentile

router = APIRouter(prefix="/api/v1/ops", tags=["ops"])

_COMPLETED_RUN_STATUSES = ("optimal", "feasible", "infeasible", "unknown")


class LatencySummaryResponse(BaseModel):
    """Percentile latency breakdown in milliseconds."""

    sample_count: int
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    max_ms: float | None


class OptimizationStatsResponse(BaseModel):
    """Company-scoped optimization run statistics."""

    total_runs: int
    by_status: dict[str, int]
    completed_runtime_p50_seconds: float | None
    completed_runtime_p95_seconds: float | None


class SloTargetsResponse(BaseModel):
    """Engineering SLO baseline targets documented in docs/04_PERFORMANCE_SLOS.md."""

    standard_read_p95_ms: float = 500.0
    standard_write_p95_ms: float = 700.0
    solver_submission_ms: float = 1000.0


class OpsMetricsResponse(BaseModel):
    """Company-scoped operational health, latency, and solver summary."""

    company_id: uuid.UUID
    uptime_seconds: float
    http_total_requests: int
    http_error_4xx: int
    http_error_5xx: int
    read_latency: LatencySummaryResponse
    write_latency: LatencySummaryResponse
    active_site_count: int
    active_session_count: int
    optimization_runs: OptimizationStatsResponse
    slo_targets: SloTargetsResponse


@router.get("/metrics", response_model=OpsMetricsResponse)
def get_ops_metrics(
    request: Request,
    principal: CurrentPrincipal,
    db: DbSession,
) -> OpsMetricsResponse:
    """Return runtime HTTP SLO metrics and tenant-scoped DB/solver operational counts."""
    try:
        require_permission(principal, Permission.AUDIT_READ)
    except AuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc

    now_utc = datetime.now(UTC)

    active_site_count = int(
        db.scalar(select(func.count(Site.id)).where(Site.company_id == principal.company_id))
        or 0
    )
    active_session_count = int(
        db.scalar(
            select(func.count(UserSession.token_hash))
            .join(User, UserSession.user_id == User.id)
            .where(
                User.company_id == principal.company_id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now_utc,
            )
        )
        or 0
    )

    status_rows = db.execute(
        select(OptimizationRun.status, func.count(OptimizationRun.id))
        .join(Site, OptimizationRun.site_id == Site.id)
        .where(Site.company_id == principal.company_id)
        .group_by(OptimizationRun.status)
    ).all()
    by_status: dict[str, int] = {str(row[0]): int(row[1]) for row in status_rows}
    total_runs = sum(by_status.values())

    runtime_rows = db.scalars(
        select(OptimizationRun.runtime_seconds)
        .join(Site, OptimizationRun.site_id == Site.id)
        .where(
            Site.company_id == principal.company_id,
            OptimizationRun.status.in_(_COMPLETED_RUN_STATUSES),
            OptimizationRun.runtime_seconds.is_not(None),
        )
    ).all()
    ordered_runtimes = sorted(float(val) for val in runtime_rows if val is not None)

    collector = cast(RuntimeMetricsCollector, request.app.state.metrics)
    snap = collector.snapshot()

    return OpsMetricsResponse(
        company_id=principal.company_id,
        uptime_seconds=snap.uptime_seconds,
        http_total_requests=snap.total_requests,
        http_error_4xx=snap.error_4xx,
        http_error_5xx=snap.error_5xx,
        read_latency=LatencySummaryResponse(
            sample_count=snap.read_latency.sample_count,
            p50_ms=snap.read_latency.p50_ms,
            p95_ms=snap.read_latency.p95_ms,
            p99_ms=snap.read_latency.p99_ms,
            max_ms=snap.read_latency.max_ms,
        ),
        write_latency=LatencySummaryResponse(
            sample_count=snap.write_latency.sample_count,
            p50_ms=snap.write_latency.p50_ms,
            p95_ms=snap.write_latency.p95_ms,
            p99_ms=snap.write_latency.p99_ms,
            max_ms=snap.write_latency.max_ms,
        ),
        active_site_count=active_site_count,
        active_session_count=active_session_count,
        optimization_runs=OptimizationStatsResponse(
            total_runs=total_runs,
            by_status=by_status,
            completed_runtime_p50_seconds=compute_percentile(ordered_runtimes, 50.0),
            completed_runtime_p95_seconds=compute_percentile(ordered_runtimes, 95.0),
        ),
        slo_targets=SloTargetsResponse(),
    )
