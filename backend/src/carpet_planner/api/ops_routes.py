"""Company-scoped operational SLO metrics, alerts, posture, and Phase 10 pilot endpoints."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal, NoReturn, cast

from dramatiq.errors import BrokerError
from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from carpet_planner.api.auth_deps import (
    CsrfProtectedPrincipal,
    CurrentPrincipal,
    DbSession,
    get_optimization_queue,
)
from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import AuthorizationError, Permission, Principal, require_permission
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.models import (
    Machine,
    MachineEvent,
    MlModelVersion,
    OptimizationRun,
    PilotKpiBaseline,
    Site,
    User,
    UserSession,
)
from carpet_planner.observability.hardening import (
    evaluate_operational_alerts,
    evaluate_security_posture,
)
from carpet_planner.observability.metrics import RuntimeMetricsCollector, compute_percentile
from carpet_planner.observability.pilot_service import (
    FeedbackCategory,
    FeedbackOutcome,
    KpiDataSource,
    KpiPeriodType,
    create_pilot_feedback,
    create_pilot_kpi_snapshot,
    get_pilot_governance_summary,
    get_pilot_kpi_evaluation,
    list_pilot_feedback,
)
from carpet_planner.tenancy.service import NotFoundError
from carpet_planner.worker.optimization_worker import reclaim_stale_running_runs

router = APIRouter(prefix="/api/v1/ops", tags=["ops"])

_COMPLETED_RUN_STATUSES = ("optimal", "feasible", "infeasible", "unknown")
_STALE_RUN_SECONDS = 900
_STALE_OT_SECONDS = 900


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


class OperationalAlertResponse(BaseModel):
    """Actionable runtime alert DTO."""

    code: str
    severity: Literal["warning", "critical"]
    title: str
    detail: str
    metric_value: float | int | None = None
    threshold_value: float | int | None = None


class RecentErrorResponse(BaseModel):
    """Secret-free HTTP 5xx error entry."""

    timestamp_utc: str
    request_id: str
    method: str
    route_template: str
    status_code: int


class SecurityPostureCheckResponse(BaseModel):
    """Individual security/TLS check DTO."""

    key: str
    status: Literal["pass", "warn", "fail"]
    summary: str


class SecurityPostureResponse(BaseModel):
    """Secret-free runtime security & TLS readiness summary."""

    app_env: str
    overall_status: Literal["pass", "warn", "fail"]
    checks: list[SecurityPostureCheckResponse]


class OpsMetricsResponse(BaseModel):
    """Company-scoped operational health, latency, alerts, security posture, and solver summary."""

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
    stale_running_runs_count: int = 0
    alerts: list[OperationalAlertResponse] = Field(default_factory=list)
    recent_errors: list[RecentErrorResponse] = Field(default_factory=list)
    security_posture: SecurityPostureResponse


class ReclaimedRunItemResponse(BaseModel):
    """Single reclaimed stale optimization run outcome."""

    run_id: uuid.UUID
    site_id: uuid.UUID
    new_status: str
    attempt_count: int
    max_attempts: int
    dispatch_status: Literal["sent", "failed", "not_required"] = "not_required"


class ReclaimStaleRunsResponse(BaseModel):
    """Result of reclaiming stale 'running' optimization jobs."""

    reclaimed_count: int
    runs: list[ReclaimedRunItemResponse]


class PilotFeedbackCreateRequest(BaseModel):
    """Validated input for recording operator/manager feedback or UAT sign-off."""

    model_config = ConfigDict(extra="forbid")

    site_id: uuid.UUID
    plan_id: uuid.UUID | None = None
    category: FeedbackCategory
    workflow_area: str = Field(min_length=1, max_length=60)
    outcome: FeedbackOutcome
    rating: int | None = Field(default=None, ge=1, le=5)
    summary: str = Field(min_length=1, max_length=300)
    details: dict[str, object] = Field(default_factory=dict)


class PilotFeedbackResponse(BaseModel):
    """Serialized pilot feedback or UAT record."""

    id: uuid.UUID
    site_id: uuid.UUID
    plan_id: uuid.UUID | None
    author_user_id: uuid.UUID
    author_name: str | None
    author_role: str
    category: str
    workflow_area: str
    outcome: str
    rating: int | None
    summary: str
    details: dict[str, object]
    created_at: datetime


class PilotKpiSnapshotCreateRequest(BaseModel):
    """Validated input for recording a baseline or pilot KPI snapshot."""

    model_config = ConfigDict(extra="forbid")

    site_id: uuid.UUID
    label: str = Field(min_length=1, max_length=120)
    period_type: KpiPeriodType
    data_source: KpiDataSource
    period_start: datetime
    period_end: datetime
    measurement_method: str = Field(min_length=1, max_length=400)
    on_time_delivery_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    machine_utilization_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    makespan_minutes: int | None = Field(default=None, ge=0)
    overtime_minutes: int | None = Field(default=None, ge=0)
    schedule_adherence_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    scrap_rate_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    energy_per_unit_kwh: float | None = Field(default=None, ge=0.0)
    data_quality_notes: str | None = Field(default=None, max_length=500)


class PilotKpiSnapshotResponse(BaseModel):
    """Serialized baseline or pilot KPI snapshot."""

    id: uuid.UUID
    site_id: uuid.UUID
    label: str
    period_type: str
    data_source: str
    period_start: datetime
    period_end: datetime
    measurement_method: str
    on_time_delivery_ratio: Decimal | None
    machine_utilization_ratio: Decimal | None
    makespan_minutes: int | None
    overtime_minutes: int | None
    schedule_adherence_ratio: Decimal | None
    scrap_rate_ratio: Decimal | None
    energy_per_unit_kwh: Decimal | None
    data_quality_notes: str | None
    recorded_by: uuid.UUID
    created_at: datetime


class PilotKpiDeltaResponse(BaseModel):
    """Measured KPI change from baseline to pilot period."""

    on_time_delivery_delta: float | None
    machine_utilization_delta: float | None
    makespan_minutes_delta: int | None
    overtime_minutes_delta: int | None
    schedule_adherence_delta: float | None
    scrap_rate_delta: float | None
    energy_per_unit_kwh_delta: float | None


class PilotKpiEvaluationResponse(BaseModel):
    """Site-scoped baseline-vs-pilot KPI evaluation summary."""

    site_id: uuid.UUID
    baseline: PilotKpiSnapshotResponse | None
    pilot: PilotKpiSnapshotResponse | None
    snapshots: list[PilotKpiSnapshotResponse]
    deltas: PilotKpiDeltaResponse
    is_real_factory_evaluated: bool
    warnings: list[str]


class PilotGovernanceResponse(BaseModel):
    """Advisory-mode guardrails and Phase 10 pilot exit readiness summary."""

    site_id: uuid.UUID
    advisory_mode_enforced: bool
    auto_activation_disabled: bool
    self_approval_forbidden: bool
    draft_plans_count: int
    approved_plans_count: int
    active_plans_count: int
    feedback_count: int
    uat_approved_count: int
    uat_blocked_count: int
    has_measured_baseline: bool
    has_measured_pilot: bool
    exit_blockers: list[str]


def _raise_ops_authz_error(
    db: Session,
    principal: Principal,
    exc: AuthorizationError,
    *,
    entity_type: str,
    target_site_id: uuid.UUID | None = None,
) -> NoReturn:
    if exc.code == "SITE_SCOPE_DENIED":
        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type=entity_type,
            action="access_denied",
            entity_id=target_site_id,
            new_values={"reason": exc.code},
        )
        db.commit()
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc


def _to_kpi_snapshot_response(row: PilotKpiBaseline) -> PilotKpiSnapshotResponse:
    return PilotKpiSnapshotResponse(
        id=row.id,
        site_id=row.site_id,
        label=row.label,
        period_type=row.period_type,
        data_source=row.data_source,
        period_start=row.period_start,
        period_end=row.period_end,
        measurement_method=row.measurement_method,
        on_time_delivery_ratio=row.on_time_delivery_ratio,
        machine_utilization_ratio=row.machine_utilization_ratio,
        makespan_minutes=row.makespan_minutes,
        overtime_minutes=row.overtime_minutes,
        schedule_adherence_ratio=row.schedule_adherence_ratio,
        scrap_rate_ratio=row.scrap_rate_ratio,
        energy_per_unit_kwh=row.energy_per_unit_kwh,
        data_quality_notes=row.data_quality_notes,
        recorded_by=row.recorded_by,
        created_at=row.created_at,
    )


@router.get("/metrics", response_model=OpsMetricsResponse)
def get_ops_metrics(
    request: Request,
    principal: CurrentPrincipal,
    db: DbSession,
) -> OpsMetricsResponse:
    """Return runtime HTTP SLO metrics, security posture, alerts, and tenant-scoped counts."""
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

    stale_cutoff = now_utc - timedelta(seconds=_STALE_RUN_SECONDS)
    running_runs = list(
        db.scalars(
            select(OptimizationRun)
            .join(Site, OptimizationRun.site_id == Site.id)
            .where(
                Site.company_id == principal.company_id,
                OptimizationRun.status == "running",
            )
        )
    )
    stale_running_runs_count = 0
    for run in running_runs:
        raw_attempt_ts = run.parameters.get("last_attempt_at")
        attempt_ts: datetime | None = None
        if isinstance(raw_attempt_ts, str) and raw_attempt_ts.strip():
            try:
                parsed = datetime.fromisoformat(raw_attempt_ts)
                attempt_ts = (
                    parsed.astimezone(UTC) if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
                )
            except ValueError:
                attempt_ts = None
        effective_ts = attempt_ts or (
            run.created_at.astimezone(UTC)
            if run.created_at.tzinfo is not None
            else run.created_at.replace(tzinfo=UTC)
        )
        if effective_ts <= stale_cutoff:
            stale_running_runs_count += 1

    failed_cutoff = now_utc - timedelta(hours=24)
    recent_failed_runs_count = int(
        db.scalar(
            select(func.count(OptimizationRun.id))
            .join(Site, OptimizationRun.site_id == Site.id)
            .where(
                Site.company_id == principal.company_id,
                OptimizationRun.status == "failed",
                OptimizationRun.created_at >= failed_cutoff,
            )
        )
        or 0
    )

    active_ml_models = list(
        db.scalars(
            select(MlModelVersion)
            .join(Site, MlModelVersion.site_id == Site.id)
            .where(
                Site.company_id == principal.company_id,
                MlModelVersion.status == "active",
            )
        )
    )
    drifted_ml_models_count = 0
    for model_row in active_ml_models:
        drift_info = (model_row.metrics_summary or {}).get("drift")
        if isinstance(drift_info, dict) and drift_info.get("status") in {
            "drift_detected",
            "warning",
        }:
            drifted_ml_models_count += 1

    ot_cutoff = now_utc - timedelta(seconds=_STALE_OT_SECONDS)
    latest_ot_rows = db.execute(
        select(MachineEvent.machine_id, func.max(MachineEvent.occurred_at))
        .join(Machine, MachineEvent.machine_id == Machine.id)
        .where(Machine.company_id == principal.company_id)
        .group_by(MachineEvent.machine_id)
    ).all()
    stale_ot_machines_count = sum(
        1
        for _, last_seen in latest_ot_rows
        if last_seen is not None
        and (last_seen.astimezone(UTC) if last_seen.tzinfo else last_seen.replace(tzinfo=UTC))
        <= ot_cutoff
    )

    collector = cast(RuntimeMetricsCollector, request.app.state.metrics)
    snap = collector.snapshot()
    slo_targets = SloTargetsResponse()

    alerts = evaluate_operational_alerts(
        http_error_5xx=snap.error_5xx,
        read_p95_ms=snap.read_latency.p95_ms,
        write_p95_ms=snap.write_latency.p95_ms,
        stale_running_runs_count=stale_running_runs_count,
        recent_failed_runs_count=recent_failed_runs_count,
        drifted_ml_models_count=drifted_ml_models_count,
        stale_ot_machines_count=stale_ot_machines_count,
        read_target_ms=slo_targets.standard_read_p95_ms,
        write_target_ms=slo_targets.standard_write_p95_ms,
    )

    auth_settings = cast(AuthSettings, request.app.state.auth_settings)
    posture = evaluate_security_posture(
        app_env=os.environ.get("APP_ENV", "development"),
        cookie_secure=auth_settings.cookie_secure,
        csrf_secret=auth_settings.csrf_secret,
        allowed_origins=auth_settings.allowed_origins,
        database_url=os.environ.get("DATABASE_URL"),
        redis_url=os.environ.get("REDIS_URL"),
    )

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
        slo_targets=slo_targets,
        stale_running_runs_count=stale_running_runs_count,
        alerts=[
            OperationalAlertResponse(
                code=a.code,
                severity=a.severity,
                title=a.title,
                detail=a.detail,
                metric_value=a.metric_value,
                threshold_value=a.threshold_value,
            )
            for a in alerts
        ],
        recent_errors=[
            RecentErrorResponse(
                timestamp_utc=err.timestamp_utc,
                request_id=err.request_id,
                method=err.method,
                route_template=err.route_template,
                status_code=err.status_code,
            )
            for err in reversed(snap.recent_errors)
        ],
        security_posture=SecurityPostureResponse(
            app_env=posture.app_env,
            overall_status=posture.overall_status,
            checks=[
                SecurityPostureCheckResponse(
                    key=c.key,
                    status=c.status,
                    summary=c.summary,
                )
                for c in posture.checks
            ],
        ),
    )


@router.post("/reclaim-stale-runs", response_model=ReclaimStaleRunsResponse)
def post_reclaim_stale_runs(
    request: Request,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
    stale_after_seconds: int = Query(default=900, ge=60, le=86400),
) -> ReclaimStaleRunsResponse:
    """Reclaim company-scoped stale 'running' optimization runs back to queue or failed."""
    try:
        require_permission(principal, Permission.SITES_MANAGE)
    except AuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc

    reclaimed = reclaim_stale_running_runs(
        db,
        company_id=principal.company_id,
        stale_after_seconds=stale_after_seconds,
        actor_user_id=principal.user_id,
        allowed_site_ids=principal.allowed_site_ids,
    )
    # SQL claim is committed before enqueue. Duplicate delivery is safe; failed sends
    # remain queued for a later authorized redrive after the threshold.
    for item in reclaimed:
        item["dispatch_status"] = "not_required"
        if item["new_status"] == "queued":
            try:
                get_optimization_queue(request).enqueue_run(item["run_id"])
                item["dispatch_status"] = "sent"
            except (BrokerError, RedisError, OSError, RuntimeError):
                item["dispatch_status"] = "failed"
    return ReclaimStaleRunsResponse(
        reclaimed_count=len(reclaimed),
        runs=[
            ReclaimedRunItemResponse(
                run_id=item["run_id"],
                site_id=item["site_id"],
                new_status=str(item["new_status"]),
                attempt_count=int(item["attempt_count"]),
                max_attempts=int(item["max_attempts"]),
                dispatch_status=item["dispatch_status"],
            )
            for item in reclaimed
        ],
    )


@router.get("/pilot/governance", response_model=PilotGovernanceResponse)
def get_pilot_governance(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> PilotGovernanceResponse:
    """Return site-scoped advisory-mode enforcement and pilot exit readiness summary."""
    try:
        summary = get_pilot_governance_summary(db, principal, site_id=site_id)
    except AuthorizationError as exc:
        _raise_ops_authz_error(
            db, principal, exc, entity_type="pilot_governance", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc

    return PilotGovernanceResponse(
        site_id=summary.site_id,
        advisory_mode_enforced=summary.advisory_mode_enforced,
        auto_activation_disabled=summary.auto_activation_disabled,
        self_approval_forbidden=summary.self_approval_forbidden,
        draft_plans_count=summary.draft_plans_count,
        approved_plans_count=summary.approved_plans_count,
        active_plans_count=summary.active_plans_count,
        feedback_count=summary.feedback_count,
        uat_approved_count=summary.uat_approved_count,
        uat_blocked_count=summary.uat_blocked_count,
        has_measured_baseline=summary.has_measured_baseline,
        has_measured_pilot=summary.has_measured_pilot,
        exit_blockers=list(summary.exit_blockers),
    )


@router.get("/pilot/feedback", response_model=list[PilotFeedbackResponse])
def get_pilot_feedback_list(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[PilotFeedbackResponse]:
    """List pilot feedback and UAT entries for an authorized site."""
    try:
        items = list_pilot_feedback(db, principal, site_id=site_id, limit=limit)
    except AuthorizationError as exc:
        _raise_ops_authz_error(
            db, principal, exc, entity_type="pilot_feedback", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return [
        PilotFeedbackResponse(
            id=item.entry.id,
            site_id=item.entry.site_id,
            plan_id=item.entry.plan_id,
            author_user_id=item.entry.author_user_id,
            author_name=item.author_name,
            author_role=item.entry.author_role,
            category=item.entry.category,
            workflow_area=item.entry.workflow_area,
            outcome=item.entry.outcome,
            rating=item.entry.rating,
            summary=item.entry.summary,
            details=dict(item.entry.details),
            created_at=item.entry.created_at,
        )
        for item in items
    ]


@router.post(
    "/pilot/feedback",
    response_model=PilotFeedbackResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_pilot_feedback(
    payload: PilotFeedbackCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> PilotFeedbackResponse:
    """Create a pilot feedback or UAT verification entry for an authorized site."""
    try:
        item = create_pilot_feedback(
            db,
            principal,
            site_id=payload.site_id,
            category=payload.category,
            workflow_area=payload.workflow_area,
            outcome=payload.outcome,
            summary=payload.summary,
            plan_id=payload.plan_id,
            rating=payload.rating,
            details=dict(payload.details),
        )
    except AuthorizationError as exc:
        _raise_ops_authz_error(
            db, principal, exc, entity_type="pilot_feedback", target_site_id=payload.site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return PilotFeedbackResponse(
        id=item.entry.id,
        site_id=item.entry.site_id,
        plan_id=item.entry.plan_id,
        author_user_id=item.entry.author_user_id,
        author_name=item.author_name,
        author_role=item.entry.author_role,
        category=item.entry.category,
        workflow_area=item.entry.workflow_area,
        outcome=item.entry.outcome,
        rating=item.entry.rating,
        summary=item.entry.summary,
        details=dict(item.entry.details),
        created_at=item.entry.created_at,
    )


@router.get("/pilot/kpi-evaluation", response_model=PilotKpiEvaluationResponse)
def get_pilot_kpi_eval(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> PilotKpiEvaluationResponse:
    """Return site-scoped baseline vs pilot KPI comparison with measurement provenance."""
    try:
        report = get_pilot_kpi_evaluation(db, principal, site_id=site_id)
    except AuthorizationError as exc:
        _raise_ops_authz_error(
            db, principal, exc, entity_type="pilot_kpi_baseline", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc

    return PilotKpiEvaluationResponse(
        site_id=report.site_id,
        baseline=_to_kpi_snapshot_response(report.baseline) if report.baseline is not None else None,
        pilot=_to_kpi_snapshot_response(report.pilot) if report.pilot is not None else None,
        snapshots=[_to_kpi_snapshot_response(s) for s in report.snapshots],
        deltas=PilotKpiDeltaResponse(
            on_time_delivery_delta=report.deltas.on_time_delivery_delta,
            machine_utilization_delta=report.deltas.machine_utilization_delta,
            makespan_minutes_delta=report.deltas.makespan_minutes_delta,
            overtime_minutes_delta=report.deltas.overtime_minutes_delta,
            schedule_adherence_delta=report.deltas.schedule_adherence_delta,
            scrap_rate_delta=report.deltas.scrap_rate_delta,
            energy_per_unit_kwh_delta=report.deltas.energy_per_unit_kwh_delta,
        ),
        is_real_factory_evaluated=report.is_real_factory_evaluated,
        warnings=list(report.warnings),
    )


@router.post(
    "/pilot/kpi-snapshots",
    response_model=PilotKpiSnapshotResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_pilot_kpi_snapshot(
    payload: PilotKpiSnapshotCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> PilotKpiSnapshotResponse:
    """Record a baseline or pilot KPI snapshot with explicit measurement method & data source."""
    try:
        row = create_pilot_kpi_snapshot(
            db,
            principal,
            site_id=payload.site_id,
            label=payload.label,
            period_type=payload.period_type,
            data_source=payload.data_source,
            period_start=payload.period_start,
            period_end=payload.period_end,
            measurement_method=payload.measurement_method,
            on_time_delivery_ratio=payload.on_time_delivery_ratio,
            machine_utilization_ratio=payload.machine_utilization_ratio,
            makespan_minutes=payload.makespan_minutes,
            overtime_minutes=payload.overtime_minutes,
            schedule_adherence_ratio=payload.schedule_adherence_ratio,
            scrap_rate_ratio=payload.scrap_rate_ratio,
            energy_per_unit_kwh=payload.energy_per_unit_kwh,
            data_quality_notes=payload.data_quality_notes,
        )
    except AuthorizationError as exc:
        _raise_ops_authz_error(
            db, principal, exc, entity_type="pilot_kpi_baseline", target_site_id=payload.site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return _to_kpi_snapshot_response(row)
