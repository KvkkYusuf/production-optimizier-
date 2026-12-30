"""API-facing application services for queueing, reading, and cancelling optimization runs."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version
from typing import TYPE_CHECKING, Any, Literal

from dramatiq.errors import BrokerError
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import OptimizationRun, PlanAssignment, ProductionPlan, Site
from carpet_planner.optimization.db_loader import load_site_planning_context
from carpet_planner.planning.lifecycle import InvalidPlanTransitionError, PlanStatus
from carpet_planner.tenancy.service import ConflictError, NotFoundError

if TYPE_CHECKING:
    from carpet_planner.worker.queue import OptimizationJobQueue

_TERMINAL_RUN_STATUSES = frozenset(
    {"optimal", "feasible", "infeasible", "unknown", "model_invalid", "cancelled", "failed"}
)
_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _compute_run_fingerprint(
    *,
    site_id: uuid.UUID,
    plan_name: str,
    horizon_start: datetime,
    horizon_end: datetime,
    order_ids: list[uuid.UUID] | None,
    max_time_seconds: float,
    include_downtime: bool,
    random_seed: int | None,
    objective_config: dict[str, Any] | None,
    duration_source: str,
) -> str:
    payload = {
        "site_id": str(site_id),
        "plan_name": plan_name,
        "horizon_start": horizon_start.isoformat(),
        "horizon_end": horizon_end.isoformat(),
        "order_ids": [str(oid) for oid in order_ids] if order_ids is not None else None,
        "max_time_seconds": float(max_time_seconds),
        "include_downtime": bool(include_downtime),
        "random_seed": random_seed,
        "objective_config": dict(objective_config) if objective_config is not None else {},
        "duration_source": duration_source,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _ortools_version() -> str:
    try:
        return pkg_version("ortools")
    except PackageNotFoundError:
        return "unknown"


def _normalize_utc(dt: datetime, *, field_name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone offset.")
    return dt.astimezone(UTC)


def _load_scoped_run(
    db: Session,
    principal: Principal,
    *,
    run_id: uuid.UUID,
    for_update: bool,
) -> OptimizationRun:
    if not principal.allowed_site_ids:
        raise NotFoundError()

    stmt = (
        select(OptimizationRun)
        .join(Site, Site.id == OptimizationRun.site_id)
        .where(
            OptimizationRun.id == run_id,
            Site.company_id == principal.company_id,
            OptimizationRun.site_id.in_(principal.allowed_site_ids),
        )
    )
    if for_update:
        stmt = stmt.with_for_update()

    run = db.scalar(stmt)
    if run is None:
        raise NotFoundError()
    return run


class QueueDispatchError(RuntimeError):
    """Committed run exists but delivery was not acknowledged by the broker."""

    def __init__(self, run_id: uuid.UUID) -> None:
        super().__init__("Optimization delivery unavailable; retry with the same idempotency key.")
        self.run_id = run_id


def _dispatch_committed_run(db: Session, queue: OptimizationJobQueue, run: OptimizationRun) -> None:
    try:
        queue.enqueue_run(run.id)
    except (BrokerError, RedisError, OSError, RuntimeError) as exc:
        current = db.scalar(
            select(OptimizationRun).where(OptimizationRun.id == run.id).with_for_update()
            .execution_options(populate_existing=True)
        )
        if current is not None and current.status == "queued":
            current.parameters = {**current.parameters, "dispatch_failed": True}
            db.commit()
        raise QueueDispatchError(run.id) from exc
    # Refresh under lock after delivery; never overwrite a worker's newer claim.
    if run.parameters.get("dispatch_failed"):
        current = db.scalar(
            select(OptimizationRun).where(OptimizationRun.id == run.id).with_for_update()
            .execution_options(populate_existing=True)
        )
        if current is not None and current.status == "queued":
            current.parameters = {**current.parameters, "dispatch_failed": False}
        db.commit()


def enqueue_optimization_run_idempotent(
    db: Session,
    principal: Principal,
    queue: OptimizationJobQueue,
    *,
    site_id: uuid.UUID,
    plan_name: str,
    horizon_start: datetime,
    horizon_end: datetime,
    order_ids: list[uuid.UUID] | None = None,
    max_time_seconds: float = 15.0,
    include_downtime: bool = True,
    random_seed: int | None = None,
    objective_config: dict[str, Any] | None = None,
    duration_source: Literal["standard_rates", "ml_if_available"] = "standard_rates",
    idempotency_key: str | None = None,
) -> tuple[OptimizationRun, bool]:
    """Validate scope, honor optional Idempotency-Key deduplication, persist run, and enqueue."""
    authorize(
        principal,
        Permission.PLANS_CREATE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    start_utc = _normalize_utc(horizon_start, field_name="horizon_start")
    end_utc = _normalize_utc(horizon_end, field_name="horizon_end")
    if end_utc <= start_utc:
        raise ValueError("horizon_end must be strictly after horizon_start.")
    if not (1.0 <= max_time_seconds <= 300.0):
        raise ValueError("max_time_seconds must be between 1 and 300.")
    if random_seed is not None and not 0 <= random_seed <= 2_147_483_647:
        raise ValueError("random_seed must be a nonnegative 32-bit integer")
    clean_name = plan_name.strip()
    if not clean_name:
        raise ValueError("plan_name must not be blank.")

    clean_idem_key: str | None = None
    if idempotency_key is not None:
        clean_idem_key = idempotency_key.strip()
        if not _IDEMPOTENCY_KEY_RE.fullmatch(clean_idem_key):
            raise ValueError("Idempotency-Key must match ^[A-Za-z0-9._:-]{1,128}$.")

    fingerprint = _compute_run_fingerprint(
        site_id=site_id,
        plan_name=clean_name,
        horizon_start=start_utc,
        horizon_end=end_utc,
        order_ids=order_ids,
        max_time_seconds=max_time_seconds,
        include_downtime=include_downtime,
        random_seed=random_seed,
        objective_config=objective_config,
        duration_source=duration_source,
    )

    if clean_idem_key is not None:
        # Lock the site row so concurrent identical POSTs serialize cleanly.
        site_row = db.scalar(
            select(Site)
            .where(Site.id == site_id, Site.company_id == principal.company_id)
            .with_for_update()
        )
        if site_row is None:
            raise NotFoundError()

        existing = db.scalar(
            select(OptimizationRun)
            .where(
                OptimizationRun.site_id == site_id,
                OptimizationRun.requested_by == principal.user_id,
                OptimizationRun.parameters["idempotency_key"].as_string() == clean_idem_key,
            )
            .order_by(OptimizationRun.created_at.desc())
            .limit(1)
        )
        if existing is not None:
            existing_fp = existing.parameters.get("request_fingerprint")
            if existing_fp != fingerprint:
                raise ConflictError()
            retry_dispatch = existing.status == "queued" and existing.parameters.get("dispatch_failed") is True
            db.commit()
            if retry_dispatch:
                _dispatch_committed_run(db, queue, existing)
            return existing, True

    ctx = load_site_planning_context(
        db,
        company_id=principal.company_id,
        site_id=site_id,
        horizon_start=start_utc,
        horizon_end=end_utc,
        order_ids=order_ids,
        include_downtime=include_downtime,
        duration_source=duration_source,
    )

    pinned_ml_model_id = ctx.ml_duration_metadata.get("model_version_id")
    model_version_tag = str(ctx.ml_duration_metadata.get("model_version_tag") or "v1")
    parameters: dict[str, Any] = {
        "plan_name": clean_name,
        "horizon_start": start_utc.isoformat(),
        "horizon_end": end_utc.isoformat(),
        "order_ids": [str(oid) for oid in order_ids] if order_ids is not None else None,
        "max_time_seconds": float(max_time_seconds),
        "include_downtime": bool(include_downtime),
        "objective_config": dict(objective_config) if objective_config is not None else {},
        "duration_source": duration_source,
        "ml_model_version_id": str(pinned_ml_model_id) if pinned_ml_model_id else None,
        "idempotency_key": clean_idem_key,
        "request_fingerprint": fingerprint,
        "attempt_count": 0,
        "max_attempts": 3,
    }

    run = OptimizationRun(
        site_id=site_id,
        requested_by=principal.user_id,
        solver_name="ortools-cpsat",
        solver_version=_ortools_version(),
        model_version=model_version_tag,
        random_seed=random_seed,
        input_snapshot=ctx.input_snapshot,
        parameters=parameters,
        status="queued",
    )
    db.add(run)
    db.flush()

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="optimization_run",
        entity_id=run.id,
        action="enqueue",
        new_values={
            "site_id": site_id,
            "plan_name": clean_name,
            "order_line_count": ctx.input_snapshot.get("order_line_count"),
            "status": run.status,
            "has_idempotency_key": clean_idem_key is not None,
        },
    )
    db.commit()

    # Enqueue ONLY after transaction commit so the worker always sees the committed row.
    _dispatch_committed_run(db, queue, run)
    return run, False


def enqueue_optimization_run(
    db: Session,
    principal: Principal,
    queue: OptimizationJobQueue,
    *,
    site_id: uuid.UUID,
    plan_name: str,
    horizon_start: datetime,
    horizon_end: datetime,
    order_ids: list[uuid.UUID] | None = None,
    max_time_seconds: float = 15.0,
    include_downtime: bool = True,
    random_seed: int | None = None,
    objective_config: dict[str, Any] | None = None,
    duration_source: Literal["standard_rates", "ml_if_available"] = "standard_rates",
    idempotency_key: str | None = None,
) -> OptimizationRun:
    """Validate site scope and input completeness, persist queued run, and dispatch run_id."""
    run, _ = enqueue_optimization_run_idempotent(
        db,
        principal,
        queue,
        site_id=site_id,
        plan_name=plan_name,
        horizon_start=horizon_start,
        horizon_end=horizon_end,
        order_ids=order_ids,
        max_time_seconds=max_time_seconds,
        include_downtime=include_downtime,
        random_seed=random_seed,
        objective_config=objective_config,
        duration_source=duration_source,
        idempotency_key=idempotency_key,
    )
    return run


def list_optimization_runs(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID | None = None,
    limit: int = 50,
) -> list[OptimizationRun]:
    """List optimization runs strictly scoped to caller's company and authorized sites."""
    authorize(
        principal,
        Permission.PLANS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    if not principal.allowed_site_ids:
        return []
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")

    stmt = (
        select(OptimizationRun)
        .join(Site, Site.id == OptimizationRun.site_id)
        .where(Site.company_id == principal.company_id)
    )
    if site_id is not None:
        stmt = stmt.where(OptimizationRun.site_id == site_id)
    else:
        stmt = stmt.where(OptimizationRun.site_id.in_(principal.allowed_site_ids))
    return list(db.scalars(stmt.order_by(OptimizationRun.created_at.desc()).limit(limit)))


def get_optimization_run(
    db: Session,
    principal: Principal,
    *,
    run_id: uuid.UUID,
) -> OptimizationRun:
    """Fetch a single optimization run strictly inside caller's company and site scope."""
    authorize(principal, Permission.PLANS_READ, company_id=principal.company_id)
    return _load_scoped_run(db, principal, run_id=run_id, for_update=False)


def cancel_optimization_run(
    db: Session,
    principal: Principal,
    *,
    run_id: uuid.UUID,
    now: datetime | None = None,
) -> OptimizationRun:
    """Cooperatively cancel a queued or running optimization run via DB flag (ADR-001)."""
    authorize(principal, Permission.PLANS_CREATE, company_id=principal.company_id)
    run = _load_scoped_run(db, principal, run_id=run_id, for_update=True)

    if run.status in _TERMINAL_RUN_STATUSES:
        raise InvalidPlanTransitionError(PlanStatus.ARCHIVED, PlanStatus.ARCHIVED)

    old_status = run.status
    current_time = now if now is not None else datetime.now(UTC)
    run.status = "cancelled"
    run.completed_at = current_time

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="optimization_run",
        entity_id=run.id,
        action="cancel",
        old_values={"status": old_status},
        new_values={"status": run.status},
    )
    db.commit()
    return run


def list_plan_assignments(
    db: Session,
    principal: Principal,
    *,
    plan_id: uuid.UUID,
    limit: int = 100,
    offset: int = 0,
) -> list[PlanAssignment]:
    """List scheduled assignments for a plan inside the caller's company and site scope."""
    authorize(principal, Permission.PLANS_READ, company_id=principal.company_id)
    if not principal.allowed_site_ids:
        raise NotFoundError()

    plan = db.scalar(
        select(ProductionPlan)
        .join(Site, Site.id == ProductionPlan.site_id)
        .where(
            ProductionPlan.id == plan_id,
            Site.company_id == principal.company_id,
            ProductionPlan.site_id.in_(principal.allowed_site_ids),
        )
    )
    if plan is None:
        raise NotFoundError()

    return list(
        db.scalars(
            select(PlanAssignment)
            .where(PlanAssignment.plan_id == plan.id)
            .order_by(PlanAssignment.starts_at, PlanAssignment.ends_at, PlanAssignment.id)
            .offset(offset).limit(limit)
        )
    )
