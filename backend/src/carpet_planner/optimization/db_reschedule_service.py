"""Database service for machine calendar events and active-plan dynamic rescheduling."""

from __future__ import annotations

import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import (
    AuthorizationError,
    Permission,
    Principal,
    authorize,
    has_permission,
    require_site_access,
)
from carpet_planner.db.models import (
    Machine,
    MachineCalendarEvent,
    Operation,
    OptimizationRun,
    OrderLine,
    OrderRow,
    PlanAssignment,
    Product,
    ProductionPlan,
    ProductOperation,
    Site,
)
from carpet_planner.optimization.db_loader import load_site_planning_context
from carpet_planner.optimization.rescheduler import (
    OperationChange,
    RescheduleConfig,
    reschedule_after_downtime,
)
from carpet_planner.planning.kpi import PlanKpiReport
from carpet_planner.planning.schedule import (
    ScheduleConfig,
    ScheduledOperation,
    build_machine_calendars,
    build_schedule_plan,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError

ALLOWED_CALENDAR_EVENT_TYPES = frozenset({"maintenance", "planned_stop", "breakdown", "blocked"})

_SOLVER_STATUS_TO_DB = {
    "OPTIMAL": "optimal",
    "FEASIBLE": "feasible",
    "INFEASIBLE": "infeasible",
    "MODEL_INVALID": "model_invalid",
    "UNKNOWN": "unknown",
    "CANCELLED": "cancelled",
}


class RescheduleValidationError(ValueError):
    """Raised when calendar event bounds or reschedule parameters are invalid."""


@dataclass(frozen=True)
class MachineCalendarEventView:
    """Site machine unavailability/breakdown calendar event paired with machine metadata."""

    id: uuid.UUID
    site_id: uuid.UUID
    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    event_type: str
    starts_at: datetime
    ends_at: datetime
    reason: str | None


@dataclass(frozen=True)
class DbRescheduleOutcome:
    """Outcome of rescheduling an active plan around downtimes into a new draft plan."""

    run_id: uuid.UUID
    base_plan_id: uuid.UUID
    base_plan_name: str
    base_plan_version: int
    draft_plan_id: uuid.UUID | None
    draft_plan_name: str | None
    draft_plan_version: int | None
    solver_status: str
    solve_time_seconds: float
    event_time_utc: datetime
    completed_count: int
    in_progress_locked_count: int
    in_progress_paused_count: int
    reassigned_count: int
    shifted_count: int
    unchanged_unstarted_count: int
    weighted_lateness_delta: int | None
    total_lateness_delta: int | None
    makespan_delta: int | None
    setup_delta: int | None
    before_kpi: PlanKpiReport
    after_kpi: PlanKpiReport | None
    changes: tuple[OperationChange, ...]


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def authorize_calendar_event_write(
    principal: Principal,
    *,
    company_id: uuid.UUID,
    site_id: uuid.UUID,
) -> None:
    """Allow maintenance/planner/admin users assigned to the target site to log events."""
    if not (
        has_permission(principal.role, Permission.MAINTENANCE_WRITE)
        or has_permission(principal.role, Permission.MACHINES_WRITE)
    ):
        raise AuthorizationError("PERMISSION_DENIED")
    require_site_access(principal, company_id, site_id)


def list_machine_calendar_events(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    machine_id: uuid.UUID | None = None,
    event_type: str | None = None,
) -> list[MachineCalendarEventView]:
    """List machine breakdown, maintenance, and planned-stop events for a site."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.MACHINES_READ, company_id=site.company_id, site_id=site.id)

    stmt = (
        select(MachineCalendarEvent, Machine)
        .join(Machine, MachineCalendarEvent.machine_id == Machine.id)
        .where(Machine.site_id == site.id)
    )
    if machine_id is not None:
        stmt = stmt.where(MachineCalendarEvent.machine_id == machine_id)
    if event_type is not None and event_type.strip():
        clean_type = event_type.strip()
        if clean_type not in ALLOWED_CALENDAR_EVENT_TYPES:
            raise RescheduleValidationError(f"Unsupported event_type: {clean_type!r}")
        stmt = stmt.where(MachineCalendarEvent.event_type == clean_type)

    stmt = stmt.order_by(MachineCalendarEvent.starts_at.desc(), MachineCalendarEvent.id.desc())
    rows = db.execute(stmt).all()
    return [
        MachineCalendarEventView(
            id=ev.id,
            site_id=machine.site_id,
            machine_id=ev.machine_id,
            machine_code=machine.code,
            machine_name=machine.name,
            event_type=ev.event_type,
            starts_at=ev.starts_at,
            ends_at=ev.ends_at,
            reason=ev.reason,
        )
        for ev, machine in rows
    ]


def create_machine_calendar_event(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    machine_id: uuid.UUID,
    event_type: str,
    starts_at: datetime,
    ends_at: datetime,
    reason: str | None = None,
) -> MachineCalendarEventView:
    """Record a machine breakdown, maintenance, or planned unavailability interval."""
    clean_type = event_type.strip()
    if clean_type not in ALLOWED_CALENDAR_EVENT_TYPES:
        raise RescheduleValidationError(
            f"event_type must be one of {sorted(ALLOWED_CALENDAR_EVENT_TYPES)}"
        )

    starts_utc = _ensure_utc(starts_at)
    ends_utc = _ensure_utc(ends_at)
    if ends_utc <= starts_utc:
        raise RescheduleValidationError("ends_at must be strictly after starts_at.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()

    authorize_calendar_event_write(principal, company_id=site.company_id, site_id=site.id)

    machine = db.get(Machine, machine_id)
    if machine is None or machine.site_id != site.id or machine.company_id != site.company_id:
        raise NotFoundError()

    clean_reason = reason.strip()[:500] if reason and reason.strip() else None
    event = MachineCalendarEvent(
        machine_id=machine.id,
        event_type=clean_type,
        starts_at=starts_utc,
        ends_at=ends_utc,
        reason=clean_reason,
    )
    db.add(event)
    db.flush()

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="machine_calendar_event",
        entity_id=event.id,
        action="create",
        new_values={
            "site_id": site.id,
            "machine_id": machine.id,
            "machine_code": machine.code,
            "event_type": clean_type,
            "starts_at": starts_utc,
            "ends_at": ends_utc,
            "reason": clean_reason,
        },
    )
    db.commit()

    return MachineCalendarEventView(
        id=event.id,
        site_id=site.id,
        machine_id=machine.id,
        machine_code=machine.code,
        machine_name=machine.name,
        event_type=event.event_type,
        starts_at=event.starts_at,
        ends_at=event.ends_at,
        reason=event.reason,
    )


def reschedule_active_plan(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    event_time_utc: datetime,
    max_time_seconds: float = 6.0,
    deviation_weight: int = 10,
    draft_plan_name: str | None = None,
) -> DbRescheduleOutcome:
    """Re-optimize remaining active-plan work around site downtimes into a new draft plan."""
    if not math.isfinite(max_time_seconds) or max_time_seconds < 0.5 or max_time_seconds > 60.0:
        raise RescheduleValidationError("max_time_seconds must be between 0.5 and 60.0.")
    if deviation_weight < 0 or deviation_weight > 1000:
        raise RescheduleValidationError("deviation_weight must be between 0 and 1000.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_CREATE, company_id=site.company_id, site_id=site.id)

    active_plan = db.scalar(
        select(ProductionPlan).where(
            ProductionPlan.site_id == site.id,
            ProductionPlan.status == "active",
        )
    )
    if active_plan is None:
        raise ConflictError()

    plan_start_utc = _ensure_utc(active_plan.horizon_start)
    plan_end_utc = _ensure_utc(active_plan.horizon_end)
    event_utc = _ensure_utc(event_time_utc)
    if event_utc < plan_start_utc:
        raise RescheduleValidationError("event_time_utc must not precede active plan horizon_start.")

    asgn_rows: Sequence[Any] = db.execute(
        select(
            PlanAssignment,
            OrderLine,
            OrderRow,
            Product,
            ProductOperation,
            Operation,
            Machine,
        )
        .join(OrderLine, PlanAssignment.order_line_id == OrderLine.id)
        .join(OrderRow, OrderLine.order_id == OrderRow.id)
        .join(Product, OrderLine.product_id == Product.id)
        .join(ProductOperation, PlanAssignment.product_operation_id == ProductOperation.id)
        .join(Operation, ProductOperation.operation_id == Operation.id)
        .join(Machine, PlanAssignment.machine_id == Machine.id)
        .where(PlanAssignment.plan_id == active_plan.id)
        .order_by(PlanAssignment.starts_at.asc(), ProductOperation.sequence_no.asc())
    ).all()
    if not asgn_rows:
        raise ConflictError()

    active_order_ids = list({row[2].id for row in asgn_rows})
    ctx = load_site_planning_context(
        db,
        company_id=site.company_id,
        site_id=site.id,
        horizon_start=plan_start_utc,
        horizon_end=plan_end_utc,
        order_ids=active_order_ids,
        include_downtime=True,
    )

    horizon_days = max(1, math.ceil((plan_end_utc - plan_start_utc).total_seconds() / 86400))
    base_cfg = ScheduleConfig(
        plan_start_utc=plan_start_utc,
        site_timezone=ctx.site_timezone,
        horizon_days=horizon_days,
        include_downtime=False,
    )
    calendars_no_dt = build_machine_calendars(ctx.dataset, base_cfg)
    sched_no_by_line = {
        line_id: sched_no for sched_no, line_id in ctx.order_line_ids_by_sched_no.items()
    }
    routing_group_by_key = {
        (step.product_code, step.sequence_no): step.machine_group
        for step in ctx.dataset.product_routings
    }

    base_ops: list[ScheduledOperation] = []
    for asgn, order_line, _, product, prod_op, op, machine in asgn_rows:
        sched_no = sched_no_by_line.get(order_line.id)
        if sched_no is None:
            raise ConflictError()
        cal = calendars_no_dt[machine.code]
        setup_start_min = int((_ensure_utc(asgn.starts_at) - plan_start_utc).total_seconds() // 60)
        end_min = int((_ensure_utc(asgn.ends_at) - plan_start_utc).total_seconds() // 60)
        if asgn.setup_minutes > 0:
            setup_end_min = cal.advance_working_minutes(setup_start_min, asgn.setup_minutes)
            start_min = cal.next_working_minute(setup_end_min)
        else:
            setup_end_min = setup_start_min
            start_min = setup_start_min
        proc_min = max(1, cal.working_minutes_between(start_min, end_min))
        mg = routing_group_by_key.get(
            (product.code, prod_op.sequence_no),
            prod_op.machine_group_code or "DEFAULT",
        )
        base_ops.append(
            ScheduledOperation(
                order_no=sched_no,
                product_code=product.code,
                sequence_no=prod_op.sequence_no,
                operation_code=op.code,
                machine_group=mg,
                machine_code=machine.code,
                setup_start_minute=setup_start_min,
                setup_end_minute=setup_end_min,
                start_minute=start_min,
                end_minute=end_min,
                setup_start_utc=plan_start_utc + timedelta(minutes=setup_start_min),
                start_utc=plan_start_utc + timedelta(minutes=start_min),
                end_utc=plan_start_utc + timedelta(minutes=end_min),
                setup_minutes=asgn.setup_minutes,
                processing_minutes=proc_min,
            )
        )

    base_plan = build_schedule_plan(
        ctx.dataset,
        base_cfg,
        base_ops,
        algorithm="DB-ACTIVE",
        status="OPTIMAL",
    )

    res = reschedule_after_downtime(
        ctx.dataset,
        base_plan,
        base_cfg,
        RescheduleConfig(
            event_time_utc=event_utc,
            max_time_seconds=max_time_seconds,
            deviation_weight=deviation_weight,
        ),
    )

    site_locked = db.scalar(select(Site).where(Site.id == site.id).with_for_update())
    if site_locked is None:
        raise NotFoundError()

    now_utc = datetime.now(UTC)
    db_status = _SOLVER_STATUS_TO_DB.get(res.status, "unknown")
    run = OptimizationRun(
        site_id=site.id,
        requested_by=principal.user_id,
        solver_name="ortools_cpsat_reschedule",
        input_snapshot=ctx.input_snapshot,
        parameters={
            "base_plan_id": str(active_plan.id),
            "event_time_utc": event_utc.isoformat(),
            "max_time_seconds": max_time_seconds,
            "deviation_weight": deviation_weight,
        },
        status=db_status,
        runtime_seconds=Decimal(f"{res.solve_time_seconds:.3f}"),
        completed_at=now_utc,
    )
    db.add(run)
    db.flush()

    draft_plan: ProductionPlan | None = None
    if res.rescheduled_plan is not None and res.status in {"OPTIMAL", "FEASIBLE"}:
        target_name = (
            draft_plan_name.strip()
            if draft_plan_name and draft_plan_name.strip()
            else f"{active_plan.plan_name} (Reschedule)"
        )
        current_max = db.scalar(
            select(func.coalesce(func.max(ProductionPlan.version_no), 0)).where(
                ProductionPlan.site_id == site.id,
                ProductionPlan.plan_name == target_name,
            )
        )
        next_version = int(current_max or 0) + 1
        draft_plan = ProductionPlan(
            site_id=site.id,
            plan_name=target_name,
            version_no=next_version,
            horizon_start=plan_start_utc,
            horizon_end=plan_end_utc,
            status="draft",
            row_version=1,
            objective_config={"deviation_weight": deviation_weight},
            solver_status=res.status,
            objective_value=None,
            created_by=principal.user_id,
            approved_by=None,
            approved_at=None,
        )
        db.add(draft_plan)
        db.flush()

        change_status_by_key = {(ch.order_no, ch.sequence_no): ch.status for ch in res.changes}
        for op in res.rescheduled_plan.operations:
            ch_status = change_status_by_key.get((op.order_no, op.sequence_no))
            if ch_status == "completed":
                asgn_status = "completed"
            elif ch_status in {"in_progress_locked", "in_progress_paused"}:
                asgn_status = "started"
            else:
                asgn_status = "planned"

            db.add(
                PlanAssignment(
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
                    status=asgn_status,
                )
            )
        run.plan_id = draft_plan.id
    else:
        run.infeasibility_report = {
            "solver_status": res.status,
            "message": "Dynamic reschedule could not produce a feasible draft plan.",
        }

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="production_plan",
        entity_id=draft_plan.id if draft_plan is not None else active_plan.id,
        action="dynamic_reschedule",
        new_values={
            "run_id": run.id,
            "base_plan_id": active_plan.id,
            "draft_plan_id": draft_plan.id if draft_plan is not None else None,
            "event_time_utc": event_utc,
            "solver_status": res.status,
            "completed_count": res.completed_count,
            "reassigned_count": res.reassigned_count,
            "shifted_count": res.shifted_count,
            "makespan_delta": res.makespan_delta,
            "setup_delta": res.setup_delta,
        },
    )
    db.commit()

    return DbRescheduleOutcome(
        run_id=run.id,
        base_plan_id=active_plan.id,
        base_plan_name=active_plan.plan_name,
        base_plan_version=active_plan.version_no,
        draft_plan_id=draft_plan.id if draft_plan is not None else None,
        draft_plan_name=draft_plan.plan_name if draft_plan is not None else None,
        draft_plan_version=draft_plan.version_no if draft_plan is not None else None,
        solver_status=res.status,
        solve_time_seconds=res.solve_time_seconds,
        event_time_utc=res.event_time_utc,
        completed_count=res.completed_count,
        in_progress_locked_count=res.in_progress_locked_count,
        in_progress_paused_count=res.in_progress_paused_count,
        reassigned_count=res.reassigned_count,
        shifted_count=res.shifted_count,
        unchanged_unstarted_count=res.unchanged_unstarted_count,
        weighted_lateness_delta=res.weighted_lateness_delta,
        total_lateness_delta=res.total_lateness_delta,
        makespan_delta=res.makespan_delta,
        setup_delta=res.setup_delta,
        before_kpi=res.original_kpi,
        after_kpi=res.rescheduled_kpi,
        changes=res.changes,
    )
