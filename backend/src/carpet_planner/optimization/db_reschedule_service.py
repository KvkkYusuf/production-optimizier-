"""Database service for machine calendar events and active-plan dynamic rescheduling."""

from __future__ import annotations

import json
import math
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from carpet_planner.audit.service import SENSITIVE_KEY_FRAGMENTS, record_audit_event
from carpet_planner.auth.rbac import (
    AuthorizationError,
    Permission,
    Principal,
    authorize,
    has_permission,
    require_site_access,
)
from carpet_planner.db.models import (
    InventoryBalance,
    Machine,
    MachineCalendarEvent,
    Material,
    Operation,
    OptimizationRun,
    OrderLine,
    OrderRow,
    PlanAssignment,
    Product,
    ProductionActual,
    ProductionPlan,
    ProductMaterial,
    ProductOperation,
    RescheduleEvent,
    Site,
    User,
)
from carpet_planner.inventory.domain import (
    BomRecipeItem,
    OpenOrderDemand,
    SiteMaterialStock,
    compute_material_requirements,
)
from carpet_planner.optimization.db_loader import load_site_planning_context
from carpet_planner.optimization.rescheduler import (
    OperationChange,
    OperationProgress,
    RescheduleConfig,
    RescheduleCostImpact,
    RescheduleCostRates,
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
ALLOWED_RESCHEDULE_EVENT_TYPES = frozenset(
    {
        "breakdown",
        "maintenance",
        "planned_stop",
        "blocked",
        "urgent_order",
        "material_delay",
        "shift_change",
        "speed_deviation",
    }
)
ALLOWED_EVENT_SEVERITIES = frozenset({"low", "medium", "high", "critical"})
ALLOWED_EVENT_STATUSES = frozenset({"open", "rescheduled", "dismissed"})

_SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
_MAX_EVENT_DETAILS_BYTES = 8192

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
class RescheduleEventView:
    """Persisted operational reschedule event enriched with optional machine/order codes."""

    id: uuid.UUID
    company_id: uuid.UUID
    site_id: uuid.UUID
    machine_id: uuid.UUID | None
    machine_code: str | None
    order_id: uuid.UUID | None
    order_no: str | None
    base_plan_id: uuid.UUID | None
    draft_plan_id: uuid.UUID | None
    event_type: str
    severity: str
    status: str
    occurred_at: datetime
    ends_at: datetime | None
    summary: str
    details: dict[str, Any]
    created_by: uuid.UUID | None
    created_at: datetime


@dataclass(frozen=True)
class RescheduleTriggerItem:
    """Detected or logged condition recommending dynamic rescheduling."""

    trigger_type: str
    severity: str
    title: str
    detail: str
    recommended_event_time_utc: datetime
    entity_id: uuid.UUID | None
    machine_code: str | None
    order_no: str | None


@dataclass(frozen=True)
class RescheduleTriggerReport:
    """Site-level trigger evaluation summary across breakdowns, orders, BOM, and actuals."""

    site_id: uuid.UUID
    active_plan_id: uuid.UUID | None
    as_of_utc: datetime
    reschedule_recommended: bool
    highest_severity: str | None
    triggers: tuple[RescheduleTriggerItem, ...]


@dataclass(frozen=True)
class RescheduleHistoryItem:
    """Historical dynamic rescheduling decision paired with draft approval metadata."""

    run_id: uuid.UUID
    created_at: datetime
    requested_by: uuid.UUID | None
    requested_by_name: str | None
    solver_status: str
    solve_time_seconds: float | None
    event_time_utc: datetime | None
    base_plan_id: uuid.UUID | None
    draft_plan_id: uuid.UUID | None
    draft_plan_name: str | None
    draft_plan_version: int | None
    draft_plan_status: str | None
    draft_approved_by_name: str | None
    draft_approved_at: datetime | None
    include_urgent_orders: bool
    trigger_event_ids: tuple[str, ...]
    deviation_weight: int | None
    makespan_delta: int | None
    total_lateness_delta: int | None
    setup_delta: int | None
    cost_impact_summary: dict[str, Any] | None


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
    added_count: int = 0
    cost_impact: RescheduleCostImpact | None = None
    resolved_event_ids: tuple[uuid.UUID, ...] = ()


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _check_no_sensitive_keys(obj: Any) -> None:
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            key_str = str(k)
            lowered = key_str.lower()
            if any(frag in lowered for frag in SENSITIVE_KEY_FRAGMENTS):
                raise RescheduleValidationError(
                    f"Event details must not contain sensitive key '{key_str}'."
                )
            _check_no_sensitive_keys(v)
    elif isinstance(obj, list | tuple):
        for item in obj:
            _check_no_sensitive_keys(item)


def _validate_event_details(details: Mapping[str, Any] | None) -> dict[str, Any]:
    if details is None:
        return {}
    _check_no_sensitive_keys(details)
    try:
        serialized = json.dumps(dict(details), default=str)
    except (TypeError, ValueError) as exc:
        raise RescheduleValidationError("Event details must be JSON-serializable.") from exc
    if len(serialized.encode("utf-8")) > _MAX_EVENT_DETAILS_BYTES:
        raise RescheduleValidationError(
            f"Event details exceed {_MAX_EVENT_DETAILS_BYTES} byte limit."
        )
    parsed = json.loads(serialized)
    if not isinstance(parsed, dict):
        raise RescheduleValidationError("Event details must be a JSON object.")
    return parsed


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


def authorize_reschedule_event_write(
    principal: Principal,
    *,
    company_id: uuid.UUID,
    site_id: uuid.UUID,
) -> None:
    """Allow maintenance, machine-write, or planner users in site scope to record events."""
    if not (
        has_permission(principal.role, Permission.MAINTENANCE_WRITE)
        or has_permission(principal.role, Permission.MACHINES_WRITE)
        or has_permission(principal.role, Permission.PLANS_CREATE)
    ):
        raise AuthorizationError("PERMISSION_DENIED")
    require_site_access(principal, company_id, site_id)


def _to_reschedule_event_view(
    ev: RescheduleEvent,
    *,
    machine_code: str | None,
    order_no: str | None,
) -> RescheduleEventView:
    return RescheduleEventView(
        id=ev.id,
        company_id=ev.company_id,
        site_id=ev.site_id,
        machine_id=ev.machine_id,
        machine_code=machine_code,
        order_id=ev.order_id,
        order_no=order_no,
        base_plan_id=ev.base_plan_id,
        draft_plan_id=ev.draft_plan_id,
        event_type=ev.event_type,
        severity=ev.severity,
        status=ev.status,
        occurred_at=ev.occurred_at,
        ends_at=ev.ends_at,
        summary=ev.summary,
        details=dict(ev.details or {}),
        created_by=ev.created_by,
        created_at=ev.created_at,
    )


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


def create_reschedule_event(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    event_type: str,
    occurred_at: datetime,
    summary: str,
    severity: str = "medium",
    ends_at: datetime | None = None,
    machine_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    details: Mapping[str, Any] | None = None,
) -> RescheduleEventView:
    """Record a site operational event (urgent order, material delay, shift change, etc.)."""
    clean_type = event_type.strip()
    if clean_type not in ALLOWED_RESCHEDULE_EVENT_TYPES:
        raise RescheduleValidationError(
            f"event_type must be one of {sorted(ALLOWED_RESCHEDULE_EVENT_TYPES)}"
        )
    clean_sev = severity.strip()
    if clean_sev not in ALLOWED_EVENT_SEVERITIES:
        raise RescheduleValidationError(
            f"severity must be one of {sorted(ALLOWED_EVENT_SEVERITIES)}"
        )
    clean_summary = summary.strip()
    if not clean_summary:
        raise RescheduleValidationError("summary must not be empty.")
    if len(clean_summary) > 300:
        clean_summary = clean_summary[:300]

    occurred_utc = _ensure_utc(occurred_at)
    ends_utc = _ensure_utc(ends_at) if ends_at is not None else None
    if ends_utc is not None and ends_utc <= occurred_utc:
        raise RescheduleValidationError("ends_at must be strictly after occurred_at.")

    clean_details = _validate_event_details(details)

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize_reschedule_event_write(principal, company_id=site.company_id, site_id=site.id)

    machine_code: str | None = None
    if machine_id is not None:
        machine = db.get(Machine, machine_id)
        if machine is None or machine.site_id != site.id or machine.company_id != site.company_id:
            raise NotFoundError()
        machine_code = machine.code

    order_no: str | None = None
    if order_id is not None:
        order_row = db.get(OrderRow, order_id)
        if (
            order_row is None
            or order_row.site_id != site.id
            or order_row.company_id != site.company_id
        ):
            raise NotFoundError()
        order_no = order_row.order_no

    ev = RescheduleEvent(
        company_id=site.company_id,
        site_id=site.id,
        machine_id=machine_id,
        order_id=order_id,
        event_type=clean_type,
        severity=clean_sev,
        status="open",
        occurred_at=occurred_utc,
        ends_at=ends_utc,
        summary=clean_summary,
        details=clean_details,
        created_by=principal.user_id,
    )
    db.add(ev)
    db.flush()

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="reschedule_event",
        entity_id=ev.id,
        action="create",
        new_values={
            "site_id": site.id,
            "event_type": clean_type,
            "severity": clean_sev,
            "occurred_at": occurred_utc,
            "ends_at": ends_utc,
            "machine_id": machine_id,
            "order_id": order_id,
            "summary": clean_summary,
        },
    )
    db.commit()
    return _to_reschedule_event_view(ev, machine_code=machine_code, order_no=order_no)


def list_reschedule_events(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    status_filter: str | None = None,
    event_type: str | None = None,
    limit: int = 50,
) -> list[RescheduleEventView]:
    """List operational reschedule events for a site."""
    if limit < 1 or limit > 200:
        raise RescheduleValidationError("limit must be between 1 and 200.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    stmt = (
        select(RescheduleEvent, Machine.code, OrderRow.order_no)
        .outerjoin(Machine, RescheduleEvent.machine_id == Machine.id)
        .outerjoin(OrderRow, RescheduleEvent.order_id == OrderRow.id)
        .where(RescheduleEvent.site_id == site.id)
    )
    if status_filter is not None and status_filter.strip():
        clean_status = status_filter.strip()
        if clean_status not in ALLOWED_EVENT_STATUSES:
            raise RescheduleValidationError(f"Unsupported status_filter: {clean_status!r}")
        stmt = stmt.where(RescheduleEvent.status == clean_status)
    if event_type is not None and event_type.strip():
        clean_type = event_type.strip()
        if clean_type not in ALLOWED_RESCHEDULE_EVENT_TYPES:
            raise RescheduleValidationError(f"Unsupported event_type: {clean_type!r}")
        stmt = stmt.where(RescheduleEvent.event_type == clean_type)

    stmt = stmt.order_by(
        RescheduleEvent.occurred_at.desc(),
        RescheduleEvent.created_at.desc(),
        RescheduleEvent.id.desc(),
    ).limit(limit)
    rows = db.execute(stmt).all()
    return [
        _to_reschedule_event_view(
            ev,
            machine_code=str(m_code) if m_code is not None else None,
            order_no=str(o_no) if o_no is not None else None,
        )
        for ev, m_code, o_no in rows
    ]


def dismiss_reschedule_event(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    event_id: uuid.UUID,
) -> RescheduleEventView:
    """Dismiss an open operational reschedule event with audit trail."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize_reschedule_event_write(principal, company_id=site.company_id, site_id=site.id)

    ev = db.scalar(
        select(RescheduleEvent)
        .where(RescheduleEvent.id == event_id, RescheduleEvent.site_id == site.id)
        .with_for_update()
    )
    if ev is None:
        raise NotFoundError()
    if ev.status != "open":
        raise ConflictError()

    ev.status = "dismissed"
    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="reschedule_event",
        entity_id=ev.id,
        action="dismiss",
        old_values={"status": "open"},
        new_values={"status": "dismissed"},
    )
    db.commit()

    machine_code = (
        db.scalar(select(Machine.code).where(Machine.id == ev.machine_id))
        if ev.machine_id is not None
        else None
    )
    order_no = (
        db.scalar(select(OrderRow.order_no).where(OrderRow.id == ev.order_id))
        if ev.order_id is not None
        else None
    )
    return _to_reschedule_event_view(
        ev,
        machine_code=str(machine_code) if machine_code is not None else None,
        order_no=str(order_no) if order_no is not None else None,
    )


def evaluate_reschedule_triggers(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    as_of_utc: datetime | None = None,
    speed_deviation_threshold: float = 0.15,
) -> RescheduleTriggerReport:
    """Detect active-plan disruptions across breakdowns, urgent orders, BOM shortages, and actuals."""
    if (
        not math.isfinite(speed_deviation_threshold)
        or speed_deviation_threshold <= 0
        or speed_deviation_threshold > 1.0
    ):
        raise RescheduleValidationError("speed_deviation_threshold must be in (0, 1.0].")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    now_utc = _ensure_utc(as_of_utc) if as_of_utc is not None else datetime.now(UTC)
    active_plan = db.scalar(
        select(ProductionPlan).where(
            ProductionPlan.site_id == site.id,
            ProductionPlan.status == "active",
        )
    )

    triggers: list[RescheduleTriggerItem] = []

    if active_plan is not None:
        horizon_start = _ensure_utc(active_plan.horizon_start)
        horizon_end = _ensure_utc(active_plan.horizon_end)

        asgn_rows = db.execute(
            select(PlanAssignment, OrderLine, OrderRow, Machine, Operation)
            .join(OrderLine, PlanAssignment.order_line_id == OrderLine.id)
            .join(OrderRow, OrderLine.order_id == OrderRow.id)
            .join(Machine, PlanAssignment.machine_id == Machine.id)
            .join(ProductOperation, PlanAssignment.product_operation_id == ProductOperation.id)
            .join(Operation, ProductOperation.operation_id == Operation.id)
            .where(PlanAssignment.plan_id == active_plan.id)
            .order_by(PlanAssignment.starts_at.asc())
        ).all()

        # 1. Machine breakdown / maintenance overlaps with non-completed active assignments
        cal_events = db.execute(
            select(MachineCalendarEvent, Machine)
            .join(Machine, MachineCalendarEvent.machine_id == Machine.id)
            .where(
                Machine.site_id == site.id,
                MachineCalendarEvent.ends_at > horizon_start,
                MachineCalendarEvent.starts_at < horizon_end,
            )
            .order_by(MachineCalendarEvent.starts_at.asc())
        ).all()
        for cal_ev, machine in cal_events:
            ev_start = _ensure_utc(cal_ev.starts_at)
            ev_end = _ensure_utc(cal_ev.ends_at)
            impacted_orders = sorted(
                {
                    order_row.order_no
                    for asgn, _, order_row, _, _ in asgn_rows
                    if asgn.machine_id == cal_ev.machine_id
                    and asgn.status != "completed"
                    and _ensure_utc(asgn.starts_at) < ev_end
                    and _ensure_utc(asgn.ends_at) > ev_start
                }
            )
            if impacted_orders:
                sev = "critical" if cal_ev.event_type == "breakdown" else "high"
                triggers.append(
                    RescheduleTriggerItem(
                        trigger_type=cal_ev.event_type,
                        severity=sev,
                        title=f"{machine.code} {cal_ev.event_type} aktif planla çakışıyor",
                        detail=(
                            f"Etkilenen siparişler: {', '.join(impacted_orders)}"
                            + (f" ({cal_ev.reason})" if cal_ev.reason else "")
                        ),
                        recommended_event_time_utc=max(horizon_start, ev_start),
                        entity_id=cal_ev.id,
                        machine_code=machine.code,
                        order_no=impacted_orders[0],
                    )
                )

        # 2. Urgent / unscheduled open orders not present in active plan
        assigned_line_ids = {asgn.order_line_id for asgn, *_ in asgn_rows}
        open_lines = db.execute(
            select(OrderRow, OrderLine)
            .join(OrderLine, OrderLine.order_id == OrderRow.id)
            .where(
                OrderRow.site_id == site.id,
                OrderRow.status.in_(("open", "in_progress")),
            )
            .order_by(OrderRow.priority.asc(), OrderRow.requested_due_at.asc())
        ).all()
        unscheduled_by_order: dict[uuid.UUID, tuple[OrderRow, Decimal]] = {}
        for order_row, line in open_lines:
            rem = line.quantity - line.completed_quantity
            if rem > 0 and line.id not in assigned_line_ids:
                prev = unscheduled_by_order.get(order_row.id)
                prev_rem = prev[1] if prev is not None else Decimal(0)
                unscheduled_by_order[order_row.id] = (order_row, prev_rem + rem)

        for order_row, rem_total in unscheduled_by_order.values():
            due_utc = _ensure_utc(order_row.requested_due_at)
            sev = "high" if (order_row.priority <= 2 or due_utc <= horizon_end) else "medium"
            triggers.append(
                RescheduleTriggerItem(
                    trigger_type="urgent_order",
                    severity=sev,
                    title=f"Plan dışı sipariş: {order_row.order_no}",
                    detail=(
                        f"Öncelik {order_row.priority}, kalan miktar {rem_total}, "
                        f"termin {due_utc.isoformat()}"
                    ),
                    recommended_event_time_utc=max(now_utc, horizon_start),
                    entity_id=order_row.id,
                    machine_code=None,
                    order_no=order_row.order_no,
                )
            )

        # 4. Production speed / downtime deviation on active plan assignments
        asgn_ids = [asgn.id for asgn, *_ in asgn_rows]
        actuals_by_asgn: dict[uuid.UUID, list[ProductionActual]] = defaultdict(list)
        if asgn_ids:
            for act in db.scalars(
                select(ProductionActual).where(ProductionActual.plan_assignment_id.in_(asgn_ids))
            ):
                if act.plan_assignment_id is not None:
                    actuals_by_asgn[act.plan_assignment_id].append(act)

        for asgn, _, order_row, machine, op in asgn_rows:
            if asgn.status == "cancelled":
                continue
            linked = actuals_by_asgn.get(asgn.id, [])
            if not linked:
                continue
            planned_min = max(
                1,
                int((_ensure_utc(asgn.ends_at) - _ensure_utc(asgn.starts_at)).total_seconds() // 60),
            )
            total_downtime = sum(a.downtime_minutes for a in linked)
            starts = [_ensure_utc(a.started_at) for a in linked if a.started_at is not None]
            ends = [_ensure_utc(a.ended_at) for a in linked if a.ended_at is not None]
            rel_dev = 0.0
            overrun_ratio = 0.0
            if starts and ends:
                actual_span = max(0, int((max(ends) - min(starts)).total_seconds() // 60))
                rel_dev = abs(actual_span - planned_min) / planned_min
            elif asgn.status == "started" and now_utc > _ensure_utc(asgn.ends_at):
                overrun_ratio = (now_utc - _ensure_utc(asgn.ends_at)).total_seconds() / 60.0 / planned_min

            dev_score = max(rel_dev, overrun_ratio, total_downtime / planned_min)
            if dev_score >= speed_deviation_threshold or total_downtime > 0:
                sev = "high" if dev_score >= 0.30 else "medium"
                triggers.append(
                    RescheduleTriggerItem(
                        trigger_type="speed_deviation",
                        severity=sev,
                        title=f"Süre/duruş sapması: {order_row.order_no} ({machine.code})",
                        detail=(
                            f"{op.code} planlanan {planned_min} dk; duruş {total_downtime} dk, "
                            f"sapma oranı %{round(dev_score * 100)}."
                        ),
                        recommended_event_time_utc=max(now_utc, horizon_start),
                        entity_id=asgn.id,
                        machine_code=machine.code,
                        order_no=order_row.order_no,
                    )
                )

    # 3. BOM material shortages across open site orders
    demand_rows = db.execute(
        select(OrderRow, OrderLine, Product)
        .join(OrderLine, OrderLine.order_id == OrderRow.id)
        .join(Product, OrderLine.product_id == Product.id)
        .where(
            OrderRow.site_id == site.id,
            OrderRow.status.in_(("open", "in_progress")),
        )
    ).all()
    demands: list[OpenOrderDemand] = []
    demanded_product_ids: set[uuid.UUID] = set()
    for order_row, order_line, product in demand_rows:
        rem = order_line.quantity - order_line.completed_quantity
        if rem > 0:
            demands.append(
                OpenOrderDemand(
                    order_no=order_row.order_no,
                    product_code=product.code,
                    remaining_quantity=rem,
                )
            )
            demanded_product_ids.add(product.id)

    if demands:
        bom_rows = db.execute(
            select(ProductMaterial, Product, Material)
            .join(Product, ProductMaterial.product_id == Product.id)
            .join(Material, ProductMaterial.material_id == Material.id)
            .where(ProductMaterial.product_id.in_(demanded_product_ids))
        ).all()
        bom_items = [
            BomRecipeItem(
                product_code=prod.code,
                material_id=mat.id,
                material_code=mat.code,
                material_name=mat.name,
                base_uom=mat.base_uom,
                quantity_per_base_unit=pm.quantity_per_base_unit,
                scrap_factor=pm.scrap_factor,
            )
            for pm, prod, mat in bom_rows
        ]
        stock_rows = db.execute(
            select(InventoryBalance, Material)
            .join(Material, InventoryBalance.material_id == Material.id)
            .where(InventoryBalance.site_id == site.id)
        ).all()
        stocks = [
            SiteMaterialStock(
                material_id=mat.id,
                material_code=mat.code,
                on_hand=bal.on_hand,
                reserved=bal.reserved,
            )
            for bal, mat in stock_rows
        ]
        req_report = compute_material_requirements(site.id, demands, bom_items, stocks)
        rec_time = (
            max(now_utc, _ensure_utc(active_plan.horizon_start))
            if active_plan is not None
            else now_utc
        )
        for row in req_report.rows:
            if not row.is_sufficient:
                triggers.append(
                    RescheduleTriggerItem(
                        trigger_type="material_delay",
                        severity="high",
                        title=f"Hammadde eksiği: {row.material_code}",
                        detail=(
                            f"Eksik miktar {row.shortage_quantity} {row.base_uom}; "
                            f"siparişler: {', '.join(row.contributing_orders)}"
                        ),
                        recommended_event_time_utc=rec_time,
                        entity_id=row.material_id,
                        machine_code=None,
                        order_no=row.contributing_orders[0] if row.contributing_orders else None,
                    )
                )

    # 5. Open manually logged reschedule_events
    open_events = db.execute(
        select(RescheduleEvent, Machine.code, OrderRow.order_no)
        .outerjoin(Machine, RescheduleEvent.machine_id == Machine.id)
        .outerjoin(OrderRow, RescheduleEvent.order_id == OrderRow.id)
        .where(
            RescheduleEvent.site_id == site.id,
            RescheduleEvent.status == "open",
        )
        .order_by(RescheduleEvent.occurred_at.asc())
    ).all()
    for ev, m_code, o_no in open_events:
        rec_time = _ensure_utc(ev.occurred_at)
        if active_plan is not None:
            rec_time = max(rec_time, _ensure_utc(active_plan.horizon_start))
        triggers.append(
            RescheduleTriggerItem(
                trigger_type=ev.event_type,
                severity=ev.severity,
                title=ev.summary,
                detail=f"Kayıtlı açık olay ({ev.event_type})",
                recommended_event_time_utc=rec_time,
                entity_id=ev.id,
                machine_code=str(m_code) if m_code is not None else None,
                order_no=str(o_no) if o_no is not None else None,
            )
        )

    triggers.sort(
        key=lambda item: (-_SEVERITY_RANK.get(item.severity, 0), item.recommended_event_time_utc)
    )
    highest = triggers[0].severity if triggers else None
    return RescheduleTriggerReport(
        site_id=site.id,
        active_plan_id=active_plan.id if active_plan is not None else None,
        as_of_utc=now_utc,
        reschedule_recommended=bool(triggers) and active_plan is not None,
        highest_severity=highest,
        triggers=tuple(triggers),
    )


def list_reschedule_history(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    limit: int = 30,
) -> list[RescheduleHistoryItem]:
    """List recent dynamic rescheduling runs along with draft approval status and deltas."""
    if limit < 1 or limit > 200:
        raise RescheduleValidationError("limit must be between 1 and 200.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    runs = list(
        db.scalars(
            select(OptimizationRun)
            .where(
                OptimizationRun.site_id == site.id,
                OptimizationRun.solver_name == "ortools_cpsat_reschedule",
            )
            .order_by(OptimizationRun.created_at.desc(), OptimizationRun.id.desc())
            .limit(limit)
        )
    )
    if not runs:
        return []

    plan_ids = {r.plan_id for r in runs if r.plan_id is not None}
    plans_by_id = (
        {
            p.id: p
            for p in db.scalars(select(ProductionPlan).where(ProductionPlan.id.in_(plan_ids)))
        }
        if plan_ids
        else {}
    )
    user_ids = {r.requested_by for r in runs if r.requested_by is not None} | {
        p.approved_by for p in plans_by_id.values() if p.approved_by is not None
    }
    users_by_id = (
        {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(user_ids)))}
        if user_ids
        else {}
    )

    items: list[RescheduleHistoryItem] = []
    for run in runs:
        params = dict(run.parameters or {})
        raw_ev_time = params.get("event_time_utc")
        parsed_ev_time: datetime | None = None
        if isinstance(raw_ev_time, str) and raw_ev_time:
            try:
                parsed_ev_time = _ensure_utc(datetime.fromisoformat(raw_ev_time))
            except ValueError:
                parsed_ev_time = None

        raw_base_id = params.get("base_plan_id")
        parsed_base_id: uuid.UUID | None = None
        if isinstance(raw_base_id, str) and raw_base_id:
            try:
                parsed_base_id = uuid.UUID(raw_base_id)
            except ValueError:
                parsed_base_id = None

        draft = plans_by_id.get(run.plan_id) if run.plan_id is not None else None
        raw_trig_ids = params.get("trigger_event_ids")
        trig_ids = (
            tuple(str(item) for item in raw_trig_ids)
            if isinstance(raw_trig_ids, list)
            else ()
        )
        raw_cost = params.get("cost_impact")
        cost_summary = dict(raw_cost) if isinstance(raw_cost, dict) else None

        items.append(
            RescheduleHistoryItem(
                run_id=run.id,
                created_at=run.created_at,
                requested_by=run.requested_by,
                requested_by_name=(
                    users_by_id.get(run.requested_by) if run.requested_by is not None else None
                ),
                solver_status=run.status,
                solve_time_seconds=(
                    float(run.runtime_seconds) if run.runtime_seconds is not None else None
                ),
                event_time_utc=parsed_ev_time,
                base_plan_id=parsed_base_id,
                draft_plan_id=draft.id if draft is not None else None,
                draft_plan_name=draft.plan_name if draft is not None else None,
                draft_plan_version=draft.version_no if draft is not None else None,
                draft_plan_status=draft.status if draft is not None else None,
                draft_approved_by_name=(
                    users_by_id.get(draft.approved_by)
                    if draft is not None and draft.approved_by is not None
                    else None
                ),
                draft_approved_at=draft.approved_at if draft is not None else None,
                include_urgent_orders=bool(params.get("include_urgent_orders", False)),
                trigger_event_ids=trig_ids,
                deviation_weight=(
                    int(params["deviation_weight"])
                    if params.get("deviation_weight") is not None
                    else None
                ),
                makespan_delta=(
                    int(params["makespan_delta"])
                    if params.get("makespan_delta") is not None
                    else None
                ),
                total_lateness_delta=(
                    int(params["total_lateness_delta"])
                    if params.get("total_lateness_delta") is not None
                    else None
                ),
                setup_delta=(
                    int(params["setup_delta"]) if params.get("setup_delta") is not None else None
                ),
                cost_impact_summary=cost_summary,
            )
        )
    return items


def reschedule_active_plan(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    event_time_utc: datetime,
    max_time_seconds: float = 6.0,
    deviation_weight: int = 10,
    draft_plan_name: str | None = None,
    include_urgent_orders: bool = False,
    urgent_order_ids: list[uuid.UUID] | None = None,
    trigger_event_ids: list[uuid.UUID] | None = None,
    cost_rates: RescheduleCostRates | None = None,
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

    unique_trigger_ids = list(dict.fromkeys(trigger_event_ids or []))
    trigger_events: list[RescheduleEvent] = []
    if unique_trigger_ids:
        trigger_events = list(
            db.scalars(
                select(RescheduleEvent).where(
                    RescheduleEvent.id.in_(unique_trigger_ids),
                    RescheduleEvent.site_id == site.id,
                    RescheduleEvent.company_id == site.company_id,
                )
            )
        )
        if len(trigger_events) != len(unique_trigger_ids):
            raise NotFoundError()

    unique_urgent_ids = list(dict.fromkeys(urgent_order_ids or []))
    if unique_urgent_ids:
        urgent_rows = list(
            db.scalars(
                select(OrderRow.id).where(
                    OrderRow.id.in_(unique_urgent_ids),
                    OrderRow.site_id == site.id,
                    OrderRow.company_id == site.company_id,
                )
            )
        )
        if len(urgent_rows) != len(unique_urgent_ids):
            raise NotFoundError()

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

    active_order_ids = list(dict.fromkeys(row[2].id for row in asgn_rows))
    target_order_ids = list(active_order_ids)
    for oid in unique_urgent_ids:
        if oid not in target_order_ids:
            target_order_ids.append(oid)
    if include_urgent_orders:
        open_site_order_ids = list(
            db.scalars(
                select(OrderRow.id)
                .join(OrderLine, OrderLine.order_id == OrderRow.id)
                .where(
                    OrderRow.site_id == site.id,
                    OrderRow.company_id == site.company_id,
                    OrderRow.status.in_(("open", "in_progress")),
                    OrderLine.quantity > OrderLine.completed_quantity,
                )
                .distinct()
            )
        )
        for oid in open_site_order_ids:
            if oid not in target_order_ids:
                target_order_ids.append(oid)

    ctx = load_site_planning_context(
        db,
        company_id=site.company_id,
        site_id=site.id,
        horizon_start=plan_start_utc,
        horizon_end=plan_end_utc,
        order_ids=target_order_ids,
        include_downtime=True,
        include_completed_lines=True,
    )

    asgn_ids = [row[0].id for row in asgn_rows]
    actuals_by_asgn: dict[uuid.UUID, list[ProductionActual]] = defaultdict(list)
    if asgn_ids:
        for act in db.scalars(
            select(ProductionActual).where(ProductionActual.plan_assignment_id.in_(asgn_ids))
        ):
            if act.plan_assignment_id is not None:
                actuals_by_asgn[act.plan_assignment_id].append(act)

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
    operation_progress: dict[tuple[str, int], OperationProgress] = {}
    orig_assigned_qty_by_key: dict[tuple[str, int], Decimal] = {}
    for asgn, order_line, _, product, prod_op, op, machine in asgn_rows:
        sched_no = sched_no_by_line.get(order_line.id)
        if sched_no is None:
            raise ConflictError()
        op_key = (sched_no, prod_op.sequence_no)
        orig_assigned_qty_by_key[op_key] = asgn.assigned_quantity

        linked_actuals = actuals_by_asgn.get(asgn.id, [])
        total_good = float(sum((a.good_quantity for a in linked_actuals), Decimal(0)))
        if asgn.status == "completed":
            ends = [_ensure_utc(a.ended_at) for a in linked_actuals if a.ended_at is not None]
            operation_progress[op_key] = OperationProgress(
                status="completed",
                completed_quantity=total_good if total_good > 0 else float(asgn.assigned_quantity),
                total_quantity=float(asgn.assigned_quantity),
                actual_end_utc=max(ends) if ends else None,
            )
        elif asgn.status == "started":
            operation_progress[op_key] = OperationProgress(
                status="in_progress",
                completed_quantity=total_good,
                total_quantity=float(asgn.assigned_quantity),
            )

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

    base_order_nos = {op.order_no for op in base_ops}
    base_dataset = replace(
        ctx.dataset,
        orders=tuple(o for o in ctx.dataset.orders if o.order_no in base_order_nos),
    )
    base_plan = build_schedule_plan(
        base_dataset,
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
            cost_rates=cost_rates,
        ),
        operation_progress=operation_progress or None,
    )

    site_locked = db.scalar(select(Site).where(Site.id == site.id).with_for_update())
    if site_locked is None:
        raise NotFoundError()

    cost_impact_summary: dict[str, Any] | None = None
    if res.cost_impact is not None:
        cost_impact_summary = {
            "late_orders_delta": res.cost_impact.late_orders_delta,
            "total_lateness_delta_minutes": res.cost_impact.total_lateness_delta_minutes,
            "weighted_lateness_delta_minutes": res.cost_impact.weighted_lateness_delta_minutes,
            "setup_delta_minutes": res.cost_impact.setup_delta_minutes,
            "makespan_delta_minutes": res.cost_impact.makespan_delta_minutes,
            "reassigned_operations_count": res.cost_impact.reassigned_operations_count,
            "shifted_operations_count": res.cost_impact.shifted_operations_count,
            "added_operations_count": res.cost_impact.added_operations_count,
            "currency": res.cost_impact.currency,
            "lateness_cost_delta": res.cost_impact.lateness_cost_delta,
            "setup_cost_delta": res.cost_impact.setup_cost_delta,
            "reassignment_cost": res.cost_impact.reassignment_cost,
            "total_estimated_cost_delta": res.cost_impact.total_estimated_cost_delta,
            "cost_basis_note": res.cost_impact.cost_basis_note,
        }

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
            "include_urgent_orders": include_urgent_orders,
            "trigger_event_ids": [str(eid) for eid in unique_trigger_ids],
            "makespan_delta": res.makespan_delta,
            "total_lateness_delta": res.total_lateness_delta,
            "setup_delta": res.setup_delta,
            "added_count": res.added_count,
            "cost_impact": cost_impact_summary,
        },
        status=db_status,
        runtime_seconds=Decimal(f"{res.solve_time_seconds:.3f}"),
        completed_at=now_utc,
    )
    db.add(run)
    db.flush()

    draft_plan: ProductionPlan | None = None
    resolved_event_ids: list[uuid.UUID] = []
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
            objective_config={
                "deviation_weight": deviation_weight,
                "include_urgent_orders": include_urgent_orders,
            },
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
            op_key = (op.order_no, op.sequence_no)
            ch_status = change_status_by_key.get(op_key)
            if ch_status == "completed":
                asgn_status = "completed"
            elif ch_status in {"in_progress_locked", "in_progress_paused"}:
                asgn_status = "started"
            else:
                asgn_status = "planned"

            assigned_qty = orig_assigned_qty_by_key.get(
                op_key, ctx.remaining_qty_by_sched_no[op.order_no]
            )
            if assigned_qty <= 0:
                assigned_qty = Decimal(1)

            db.add(
                PlanAssignment(
                    plan_id=draft_plan.id,
                    order_line_id=ctx.order_line_ids_by_sched_no[op.order_no],
                    product_operation_id=ctx.product_operation_ids_by_key[
                        (op.product_code, op.sequence_no)
                    ],
                    machine_id=ctx.machine_ids_by_code[op.machine_code],
                    assigned_quantity=assigned_qty,
                    starts_at=op.setup_start_utc,
                    ends_at=op.end_utc,
                    setup_minutes=op.setup_minutes,
                    status=asgn_status,
                )
            )
        run.plan_id = draft_plan.id

        for trig_ev in trigger_events:
            if trig_ev.status == "open":
                trig_ev.status = "rescheduled"
                trig_ev.base_plan_id = active_plan.id
                trig_ev.draft_plan_id = draft_plan.id
                resolved_event_ids.append(trig_ev.id)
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
            "added_count": res.added_count,
            "makespan_delta": res.makespan_delta,
            "setup_delta": res.setup_delta,
            "resolved_event_ids": [str(eid) for eid in resolved_event_ids],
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
        added_count=res.added_count,
        cost_impact=res.cost_impact,
        resolved_event_ids=tuple(resolved_event_ids),
    )
