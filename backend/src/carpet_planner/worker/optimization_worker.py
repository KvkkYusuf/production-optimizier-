"""Background optimization worker executing DB -> CP-SAT -> Draft Plan workflow."""

from __future__ import annotations

import math
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Role, has_permission
from carpet_planner.db.models import (
    OptimizationRun,
    PlanAssignment,
    ProductionPlan,
    Site,
    User,
    UserSite,
)
from carpet_planner.optimization.cpsat_scheduler import (
    VALID_OBJECTIVE_MODES,
    CpSatConfig,
    solve_cpsat,
)
from carpet_planner.optimization.db_loader import (
    IncompleteOptimizationDataError,
    load_site_planning_context,
)
from carpet_planner.planning.schedule import ScheduleConfig

_SOLVER_STATUS_TO_DB = {
    "OPTIMAL": "optimal",
    "FEASIBLE": "feasible",
    "INFEASIBLE": "infeasible",
    "MODEL_INVALID": "model_invalid",
    "UNKNOWN": "unknown",
    "CANCELLED": "cancelled",
}


def _decimal_4(value: float | None) -> Decimal | None:
    if value is None or not math.isfinite(value):
        return None
    return Decimal(f"{value:.4f}")


def _compute_gap_percent(
    *,
    status_name: str,
    objective_value: float | None,
    best_bound: float | None,
) -> Decimal | None:
    if status_name == "OPTIMAL":
        return Decimal("0.0000")
    if objective_value is None or best_bound is None:
        return None
    if not (math.isfinite(objective_value) and math.isfinite(best_bound)):
        return None
    denom = max(1.0, abs(objective_value))
    gap = min(9999.9999, abs(objective_value - best_bound) / denom * 100.0)
    return Decimal(f"{gap:.4f}")


def _verify_worker_requester(db: Session, *, run: OptimizationRun, site: Site) -> bool:
    if run.requested_by is None:
        return False
    user = db.get(User, run.requested_by)
    if user is None or not user.is_active:
        return False
    if user.company_id != site.company_id:
        return False
    if not has_permission(Role(user.role), Permission.PLANS_CREATE):
        return False
    user_site = db.scalar(
        select(UserSite).where(
            UserSite.company_id == user.company_id,
            UserSite.user_id == user.id,
            UserSite.site_id == site.id,
        )
    )
    return user_site is not None


def _owns_attempt(run: OptimizationRun, attempt_count: int) -> bool:
    """A reclaimed/retried worker may never publish results from its superseded claim."""
    return (
        run.plan_id is None
        and run.status == "running"
        and run.parameters.get("attempt_count") == attempt_count
    )


def execute_optimization_run(
    session_factory: sessionmaker[Session],
    run_id: uuid.UUID,
) -> str:
    """Claim a queued optimization_run, re-authorize, solve via CP-SAT, and save draft plan."""
    started_clock = time.monotonic()

    # Phase 1: Claim run & re-verify DB permissions (ADR-001).
    with session_factory() as db:
        run = db.scalar(
            select(OptimizationRun).where(OptimizationRun.id == run_id).with_for_update()
        )
        if run is None:
            return "missing"
        if run.plan_id is not None or run.status != "queued":
            db.commit()
            return run.status

        site = db.get(Site, run.site_id)
        if site is None or not _verify_worker_requester(db, run=run, site=site):
            now_utc = datetime.now(UTC)
            run.status = "failed"
            run.infeasibility_report = {
                "code": "AUTHORIZATION_REVOKED",
                "message": "Requester is inactive or no longer authorized for site.",
            }
            run.completed_at = now_utc
            if site is not None:
                record_audit_event(
                    db,
                    company_id=site.company_id,
                    user_id=run.requested_by,
                    entity_type="optimization_run",
                    entity_id=run.id,
                    action="auth_rejected",
                    new_values={"status": "failed", "code": "AUTHORIZATION_REVOKED"},
                )
            db.commit()
            return "failed"

        params = dict(run.parameters)
        expected_digest = run.input_snapshot.get("solver_input_sha256")
        effective_seed = int(run.random_seed if run.random_seed is not None else 0)
        run.random_seed = effective_seed
        params["solver_config"] = {"random_seed": effective_seed, "num_workers": 8}
        attempt_count = int(params.get("attempt_count") or 0) + 1
        max_attempts = max(1, int(params.get("max_attempts") or 3))
        params["attempt_count"] = attempt_count
        params["max_attempts"] = max_attempts
        params["last_attempt_at"] = datetime.now(UTC).isoformat()

        run.parameters = params
        run.status = "running"
        company_id = site.company_id
        site_id = site.id
        db.commit()

    # Phase 2: Load inputs & solve outside long database row locks.
    horizon_start = datetime.fromisoformat(str(params["horizon_start"])).astimezone(UTC)
    horizon_end = datetime.fromisoformat(str(params["horizon_end"])).astimezone(UTC)
    raw_order_ids = params.get("order_ids")
    order_ids = (
        [uuid.UUID(str(oid)) for oid in raw_order_ids]
        if isinstance(raw_order_ids, list)
        else None
    )
    include_downtime = bool(params.get("include_downtime", True))
    max_time_seconds = float(params.get("max_time_seconds", 15.0))
    plan_name = str(params.get("plan_name") or f"CP-SAT-{run_id.hex[:8]}")
    raw_duration_source = params.get("duration_source")
    duration_source: Literal["standard_rates", "ml_if_available"] = (
        "ml_if_available" if raw_duration_source == "ml_if_available" else "standard_rates"
    )
    raw_ml_model_id = params.get("ml_model_version_id")
    ml_model_version_id = (
        uuid.UUID(str(raw_ml_model_id)) if isinstance(raw_ml_model_id, str) and raw_ml_model_id else None
    )

    try:
        with session_factory() as db:
            try:
                ctx = load_site_planning_context(
                    db,
                    company_id=company_id,
                    site_id=site_id,
                    horizon_start=horizon_start,
                    horizon_end=horizon_end,
                    order_ids=order_ids,
                    include_downtime=include_downtime,
                    duration_source=duration_source,
                    ml_model_version_id=ml_model_version_id,
                )
            except IncompleteOptimizationDataError as exc:
                with session_factory() as err_db:
                    err_run = err_db.scalar(
                        select(OptimizationRun).where(OptimizationRun.id == run_id).with_for_update()
                    )
                    if err_run is not None and _owns_attempt(err_run, attempt_count):
                        err_run.status = "failed"
                        err_run.infeasibility_report = {
                            "code": "INCOMPLETE_DATA",
                            "issues": list(exc.issues),
                        }
                        err_run.runtime_seconds = Decimal(
                            f"{time.monotonic() - started_clock:.3f}"
                        )
                        err_run.completed_at = datetime.now(UTC)
                        err_db.commit()
                return "failed"

        # Never solve a silently changed set of inputs or an unverifiable legacy run.
        if not isinstance(expected_digest, str) or ctx.input_snapshot.get("solver_input_sha256") != expected_digest:
            with session_factory() as stale_db:
                stale_run = stale_db.scalar(
                    select(OptimizationRun).where(OptimizationRun.id == run_id).with_for_update()
                )
                if stale_run is None:
                    return "missing"
                if not _owns_attempt(stale_run, attempt_count):
                    return stale_run.status
                stale_run.status = "failed"
                stale_run.completed_at = datetime.now(UTC)
                stale_run.runtime_seconds = Decimal(f"{time.monotonic() - started_clock:.3f}")
                stale_run.infeasibility_report = {
                    "code": "STALE_INPUT_SNAPSHOT",
                    "message": "Planning inputs changed or snapshot is unverifiable; submit a new run.",
                }
                record_audit_event(stale_db, company_id=company_id, user_id=stale_run.requested_by,
                                   entity_type="optimization_run", entity_id=stale_run.id,
                                   action="snapshot_rejected", new_values={"code": "STALE_INPUT_SNAPSHOT"})
                stale_db.commit()
                return "failed"

        last_cancel_poll = 0.0
        cached_cancelled = False

        def cancel_check() -> bool:
            nonlocal last_cancel_poll, cached_cancelled
            if cached_cancelled:
                return True
            now_mono = time.monotonic()
            if now_mono - last_cancel_poll < 0.5:
                return False
            last_cancel_poll = now_mono
            with session_factory() as check_db:
                current_run = check_db.get(OptimizationRun, run_id)
                if current_run is None or not _owns_attempt(current_run, attempt_count):
                    cached_cancelled = True
            return cached_cancelled

        horizon_days = max(1, math.ceil((horizon_end - horizon_start).total_seconds() / 86400))
        schedule_cfg = ScheduleConfig(
            plan_start_utc=horizon_start,
            site_timezone=ctx.site_timezone,
            horizon_days=horizon_days,
            include_downtime=include_downtime,
        )
        raw_obj_cfg = params.get("objective_config")
        objective_config = dict(raw_obj_cfg) if isinstance(raw_obj_cfg, dict) else {}
        raw_mode = objective_config.get("objective_mode")
        objective_mode = str(raw_mode) if raw_mode in VALID_OBJECTIVE_MODES else "tardiness_first"
        solver_cfg = CpSatConfig(
            max_time_seconds=max_time_seconds, objective_mode=objective_mode,
            random_seed=effective_seed, num_workers=8,
        )
        result = solve_cpsat(
            ctx.dataset,
            schedule_cfg,
            solver_cfg,
            cancel_check=cancel_check,
        )
    except Exception:
        with session_factory() as err_db:
            err_run = err_db.scalar(
                select(OptimizationRun).where(OptimizationRun.id == run_id).with_for_update()
            )
            if err_run is not None and _owns_attempt(err_run, attempt_count):
                if attempt_count < max_attempts:
                    err_run.status = "queued"
                    err_run.infeasibility_report = {
                        "code": "TRANSIENT_WORKER_ERROR",
                        "attempt": attempt_count,
                        "max_attempts": max_attempts,
                        "message": "Transient worker failure; queued for retry.",
                    }
                    record_audit_event(
                        err_db,
                        company_id=company_id,
                        user_id=err_run.requested_by,
                        entity_type="optimization_run",
                        entity_id=err_run.id,
                        action="worker_retry_scheduled",
                        new_values={"attempt": attempt_count, "max_attempts": max_attempts},
                    )
                    err_db.commit()
                    raise
                err_run.status = "failed"
                err_run.runtime_seconds = Decimal(f"{time.monotonic() - started_clock:.3f}")
                err_run.completed_at = datetime.now(UTC)
                err_run.infeasibility_report = {
                    "code": "WORKER_ERROR",
                    "attempt": attempt_count,
                    "max_attempts": max_attempts,
                    "message": "Optimization worker failed after maximum retries.",
                }
                record_audit_event(
                    err_db,
                    company_id=company_id,
                    user_id=err_run.requested_by,
                    entity_type="optimization_run",
                    entity_id=err_run.id,
                    action="worker_failed",
                    new_values={"attempt": attempt_count, "max_attempts": max_attempts},
                )
                err_db.commit()
                return "failed"
        raise

    elapsed_sec = time.monotonic() - started_clock

    # Phase 3: Persist draft ProductionPlan + PlanAssignments atomically.
    with session_factory() as db:
        run = db.scalar(
            select(OptimizationRun).where(OptimizationRun.id == run_id).with_for_update()
        )
        if run is None:
            return "missing"
        if not _owns_attempt(run, attempt_count):
            db.commit()
            return run.status

        site_locked = db.scalar(
            select(Site).where(Site.id == run.site_id).with_for_update()
        )
        if site_locked is None:
            return "missing"

        now_utc = datetime.now(UTC)
        if not _verify_worker_requester(db, run=run, site=site_locked):
            run.status = "failed"
            run.completed_at = now_utc
            run.infeasibility_report = {
                "code": "AUTHORIZATION_REVOKED",
                "message": "Requester is no longer authorized for site.",
            }
            record_audit_event(
                db, company_id=company_id, user_id=run.requested_by,
                entity_type="optimization_run", entity_id=run.id,
                action="auth_rejected", new_values={"status": "failed"},
            )
            db.commit()
            return "failed"
        if result.status == "CANCELLED":
            run.status = "cancelled"
            run.runtime_seconds = Decimal(f"{elapsed_sec:.3f}")
            run.completed_at = run.completed_at or now_utc
            db.commit()
            return "cancelled"

        db_status = _SOLVER_STATUS_TO_DB.get(result.status, "unknown")
        solution_metadata = {
            "source": result.solution_source,
            "solver_status": result.solver_status or result.status,
            "selected_status": result.status,
        }
        run.parameters = {**run.parameters, "solution": solution_metadata}
        run.runtime_seconds = Decimal(f"{elapsed_sec:.3f}")
        run.objective_value = _decimal_4(result.objective_value)
        run.lower_bound = _decimal_4(result.best_objective_bound)
        run.gap_percent = _compute_gap_percent(
            status_name=result.status,
            objective_value=result.objective_value,
            best_bound=result.best_objective_bound,
        )
        run.completed_at = now_utc

        if result.status in {"OPTIMAL", "FEASIBLE"} and result.plan is not None:
            current_max = db.scalar(
                select(func.coalesce(func.max(ProductionPlan.version_no), 0)).where(
                    ProductionPlan.site_id == run.site_id,
                    ProductionPlan.plan_name == plan_name,
                )
            )
            next_version = int(current_max or 0) + 1
            base_obj_cfg = {**dict(params.get("objective_config") or {}),
                            "solution": solution_metadata}
            draft_plan = ProductionPlan(
                site_id=run.site_id,
                plan_name=plan_name,
                version_no=next_version,
                horizon_start=horizon_start,
                horizon_end=horizon_end,
                status="draft",
                row_version=1,
                objective_config=base_obj_cfg,
                solver_status=result.status,
                objective_value=run.objective_value,
                created_by=run.requested_by,
                approved_by=None,
                approved_at=None,
            )
            db.add(draft_plan)
            db.flush()

            created_assignments: list[tuple[PlanAssignment, tuple[str, int, str]]] = []
            for op in result.plan.operations:
                assignment_row = PlanAssignment(
                    plan_id=draft_plan.id,
                    order_line_id=ctx.order_line_ids_by_sched_no[op.order_no],
                    product_operation_id=ctx.product_operation_ids_by_key[
                        (op.product_code, op.sequence_no)
                    ],
                    machine_id=ctx.machine_ids_by_code[op.machine_code],
                    assigned_quantity=ctx.remaining_qty_by_sched_no[op.order_no],
                    starts_at=op.setup_start_utc,
                    ends_at=op.end_utc,
                    setup_minutes=op.setup_minutes,
                    status="planned",
                )
                db.add(assignment_row)
                created_assignments.append(
                    (assignment_row, (op.order_no, op.sequence_no, op.machine_code))
                )

            if ctx.ml_duration_metadata.get("requested_mode") == "ml_if_available":
                db.flush()
                assignment_estimates: dict[str, dict[str, float]] = {}
                if ctx.ml_duration_metadata.get("effective_mode") == "ml_duration_model":
                    for assignment_row, est_key in created_assignments:
                        est = ctx.ml_operation_estimates.get(est_key)
                        if est is not None:
                            assignment_estimates[str(assignment_row.id)] = est
                draft_plan.objective_config = {
                    **base_obj_cfg,
                    "ml_duration": {
                        **ctx.ml_duration_metadata,
                        "assignment_estimates": assignment_estimates,
                    },
                }

            run.plan_id = draft_plan.id
            run.status = db_status
            audit_payload: dict[str, Any] = {
                "status": db_status,
                "plan_id": draft_plan.id,
                "plan_version_no": next_version,
                "assignment_count": len(result.plan.operations),
            }
            record_audit_event(
                db,
                company_id=site_locked.company_id,
                user_id=run.requested_by,
                entity_type="optimization_run",
                entity_id=run.id,
                action="complete",
                new_values=audit_payload,
            )
        else:
            run.status = db_status
            run.infeasibility_report = {
                "solver_status": result.status,
                "message": "Solver did not produce a feasible production schedule.",
            }
            record_audit_event(
                db,
                company_id=site_locked.company_id,
                user_id=run.requested_by,
                entity_type="optimization_run",
                entity_id=run.id,
                action="complete",
                new_values={"status": db_status},
            )

        db.commit()
        return run.status


def _parse_attempt_timestamp(run: OptimizationRun) -> datetime:
    raw = run.parameters.get("last_attempt_at")
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = datetime.fromisoformat(raw)
            return parsed.astimezone(UTC) if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    created = run.created_at
    return created.astimezone(UTC) if created.tzinfo is not None else created.replace(tzinfo=UTC)


def reclaim_stale_running_runs(
    db: Session,
    *,
    company_id: uuid.UUID,
    stale_after_seconds: int = 900,
    actor_user_id: uuid.UUID | None = None,
    now: datetime | None = None,
    allowed_site_ids: frozenset[uuid.UUID] | None = None,
) -> list[dict[str, Any]]:
    """Reclaim stale running/queued jobs and return bounded, site-scoped redrive candidates."""
    if stale_after_seconds < 60 or stale_after_seconds > 86400:
        raise ValueError("stale_after_seconds must be between 60 and 86400.")
    current_time = now if now is not None else datetime.now(UTC)
    cutoff = current_time - timedelta(seconds=stale_after_seconds)

    last_attempt = OptimizationRun.parameters["last_attempt_at"].as_string()
    last_redrive = OptimizationRun.parameters["last_redrive_at"].as_string()
    cutoff_text = cutoff.astimezone(UTC).isoformat()
    stmt = (
        select(OptimizationRun)
        .join(Site, Site.id == OptimizationRun.site_id)
        .where(Site.company_id == company_id,
               OptimizationRun.status.in_(("running", "queued")),
               OptimizationRun.plan_id.is_(None),
               OptimizationRun.created_at <= cutoff,
               or_(last_attempt.is_(None), last_attempt <= cutoff_text),
               or_(OptimizationRun.status == "running", last_redrive.is_(None), last_redrive <= cutoff_text))
        .order_by(OptimizationRun.created_at, OptimizationRun.id)
        .limit(200)
    )
    if allowed_site_ids is not None:
        stmt = stmt.where(OptimizationRun.site_id.in_(allowed_site_ids))
    running_rows = db.scalars(stmt.with_for_update(of=OptimizationRun, skip_locked=True)).all()

    reclaimed: list[dict[str, Any]] = []
    for run in running_rows:
        attempt_ts = _parse_attempt_timestamp(run)
        if attempt_ts > cutoff:
            continue
        params = dict(run.parameters)
        if run.status == "queued":
            raw_dispatch = params.get("last_redrive_at")
            if isinstance(raw_dispatch, str):
                try:
                    if datetime.fromisoformat(raw_dispatch) > cutoff:
                        continue
                except ValueError:
                    pass
        old_status = run.status
        attempt_count = int(params.get("attempt_count") or 0)
        max_attempts = max(1, int(params.get("max_attempts") or 3))

        if attempt_count < max_attempts:
            run.status = "queued"
            run.infeasibility_report = {
                "code": "STALE_RECLAIMED",
                "attempt": attempt_count,
                "max_attempts": max_attempts,
                "message": "Stale running job reclaimed and re-queued for retry.",
            }
            new_status = "queued"
        else:
            run.status = "failed"
            run.completed_at = current_time
            run.infeasibility_report = {
                "code": "WORKER_TIMEOUT_STALE",
                "attempt": attempt_count,
                "max_attempts": max_attempts,
                "message": "Optimization run exceeded stale threshold after max attempts.",
            }
            new_status = "failed"

        run.parameters = {**params, "last_redrive_at": current_time.isoformat()}
        record_audit_event(
            db,
            company_id=company_id,
            user_id=actor_user_id or run.requested_by,
            entity_type="optimization_run",
            entity_id=run.id,
            action="stale_run_reclaimed",
            old_values={"status": old_status},
            new_values={
                "status": new_status,
                "attempt_count": attempt_count,
                "max_attempts": max_attempts,
            },
        )
        reclaimed.append(
            {
                "run_id": run.id,
                "site_id": run.site_id,
                "new_status": new_status,
                "attempt_count": attempt_count,
                "max_attempts": max_attempts,
            }
        )
        if len(reclaimed) >= 100:
            break

    if reclaimed:
        db.commit()
    return reclaimed
