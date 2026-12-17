"""Database-backed execution feedback service (Phase 6 / S5.3)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from carpet_planner.analytics.execution_kpis import (
    ActualExecutionRecord,
    PlannedOperationRecord,
    PlanVsActualReport,
    compute_plan_vs_actual_report,
)
from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import (
    Machine,
    Operation,
    OrderLine,
    OrderRow,
    PlanAssignment,
    Product,
    ProductionActual,
    ProductionPlan,
    ProductOperation,
    Site,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError


class ExecutionValidationError(ValueError):
    """Raised when shop-floor actual quantities, downtime, or timestamps are invalid."""


@dataclass(frozen=True)
class WorklistItem:
    """Single operator worklist operation enriched with aggregated shop-floor actuals."""

    assignment_id: uuid.UUID
    plan_id: uuid.UUID
    order_id: uuid.UUID
    order_no: str
    order_line_id: uuid.UUID
    product_code: str
    operation_code: str
    operation_name: str
    sequence_no: int
    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    assigned_quantity: Decimal
    starts_at: datetime
    ends_at: datetime
    setup_minutes: int
    status: str
    requested_due_at: datetime
    actual_started_at: datetime | None
    actual_ended_at: datetime | None
    good_quantity: Decimal
    scrap_quantity: Decimal
    downtime_minutes: int
    energy_kwh: Decimal | None


@dataclass(frozen=True)
class RecordedActualOutcome:
    """Result of starting an assignment or recording production actuals."""

    actual_id: uuid.UUID
    assignment_id: uuid.UUID
    plan_id: uuid.UUID
    assignment_status: str
    order_line_id: uuid.UUID
    order_line_completed_quantity: Decimal
    started_at: datetime | None
    ended_at: datetime | None
    good_quantity: Decimal
    scrap_quantity: Decimal
    downtime_minutes: int
    downtime_reason: str | None
    energy_kwh: Decimal | None


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def list_operator_worklist(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    machine_id: uuid.UUID | None = None,
    status_filter: str | None = None,
) -> tuple[ProductionPlan | None, list[WorklistItem]]:
    """List assignments from the site's active plan along with recorded actual totals."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    active_plan = db.scalar(
        select(ProductionPlan).where(
            ProductionPlan.site_id == site.id,
            ProductionPlan.status == "active",
        )
    )
    if active_plan is None:
        return None, []

    stmt = (
        select(
            PlanAssignment,
            OrderRow,
            OrderLine,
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
    )
    if machine_id is not None:
        stmt = stmt.where(PlanAssignment.machine_id == machine_id)
    if status_filter is not None and status_filter.strip():
        stmt = stmt.where(PlanAssignment.status == status_filter.strip())

    stmt = stmt.order_by(PlanAssignment.starts_at.asc(), ProductOperation.sequence_no.asc())
    rows = db.execute(stmt).all()
    if not rows:
        return active_plan, []

    assignment_ids = [row[0].id for row in rows]
    actuals = list(
        db.scalars(
            select(ProductionActual).where(ProductionActual.plan_assignment_id.in_(assignment_ids))
        )
    )
    actuals_by_assignment: dict[uuid.UUID, list[ProductionActual]] = defaultdict(list)
    for act in actuals:
        if act.plan_assignment_id is not None:
            actuals_by_assignment[act.plan_assignment_id].append(act)

    items: list[WorklistItem] = []
    for assignment, order_row, order_line, product, prod_op, op, machine in rows:
        linked = actuals_by_assignment.get(assignment.id, [])
        starts = [act.started_at for act in linked if act.started_at is not None]
        ends = [act.ended_at for act in linked if act.ended_at is not None]
        total_good = sum((act.good_quantity for act in linked), Decimal(0))
        total_scrap = sum((act.scrap_quantity for act in linked), Decimal(0))
        total_downtime = sum(act.downtime_minutes for act in linked)

        relevant_energy = [
            act for act in linked if act.good_quantity > 0 or act.ended_at is not None
        ]
        energy_total: Decimal | None = None
        if relevant_energy and all(act.energy_kwh is not None for act in relevant_energy):
            energy_total = sum((act.energy_kwh or Decimal(0) for act in relevant_energy), Decimal(0))

        items.append(
            WorklistItem(
                assignment_id=assignment.id,
                plan_id=active_plan.id,
                order_id=order_row.id,
                order_no=order_row.order_no,
                order_line_id=order_line.id,
                product_code=product.code,
                operation_code=op.code,
                operation_name=op.name,
                sequence_no=prod_op.sequence_no,
                machine_id=machine.id,
                machine_code=machine.code,
                machine_name=machine.name,
                assigned_quantity=assignment.assigned_quantity,
                starts_at=assignment.starts_at,
                ends_at=assignment.ends_at,
                setup_minutes=assignment.setup_minutes,
                status=assignment.status,
                requested_due_at=order_row.requested_due_at,
                actual_started_at=min(starts) if starts else None,
                actual_ended_at=max(ends) if ends else None,
                good_quantity=total_good,
                scrap_quantity=total_scrap,
                downtime_minutes=total_downtime,
                energy_kwh=energy_total,
            )
        )

    return active_plan, items


def _load_locked_assignment_context(
    db: Session,
    *,
    principal: Principal,
    assignment_id: uuid.UUID,
) -> tuple[PlanAssignment, ProductionPlan, Site, ProductOperation]:
    assignment = db.scalar(
        select(PlanAssignment).where(PlanAssignment.id == assignment_id).with_for_update()
    )
    if assignment is None:
        raise NotFoundError()

    plan = db.get(ProductionPlan, assignment.plan_id)
    if plan is None:
        raise NotFoundError()

    site = db.get(Site, plan.site_id)
    if site is None:
        raise NotFoundError()

    authorize(principal, Permission.ACTUALS_WRITE, company_id=site.company_id, site_id=site.id)

    prod_op = db.get(ProductOperation, assignment.product_operation_id)
    if prod_op is None:
        raise NotFoundError()

    return assignment, plan, site, prod_op


def start_assignment(
    db: Session,
    *,
    principal: Principal,
    assignment_id: uuid.UUID,
    started_at: datetime | None = None,
) -> RecordedActualOutcome:
    """Start a planned/released assignment on an active plan and open an actual record."""
    assignment, plan, site, prod_op = _load_locked_assignment_context(
        db, principal=principal, assignment_id=assignment_id
    )
    if plan.status != "active":
        raise ConflictError()
    if assignment.status not in {"planned", "released"}:
        raise ConflictError()

    start_ts = _ensure_utc(started_at) if started_at is not None else datetime.now(UTC)
    assignment.status = "started"

    actual = ProductionActual(
        plan_assignment_id=assignment.id,
        order_line_id=assignment.order_line_id,
        machine_id=assignment.machine_id,
        operation_id=prod_op.operation_id,
        started_at=start_ts,
        ended_at=None,
        good_quantity=Decimal(0),
        scrap_quantity=Decimal(0),
        energy_kwh=None,
        downtime_minutes=0,
        downtime_reason=None,
        source_type="manual",
        recorded_by=principal.user_id,
    )
    db.add(actual)
    db.flush()

    order_line = db.get(OrderLine, assignment.order_line_id)
    completed_qty = order_line.completed_quantity if order_line is not None else Decimal(0)

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="production_actual",
        entity_id=actual.id,
        action="start_operation",
        new_values={
            "plan_id": plan.id,
            "assignment_id": assignment.id,
            "started_at": start_ts,
            "assignment_status": assignment.status,
        },
    )
    db.commit()

    return RecordedActualOutcome(
        actual_id=actual.id,
        assignment_id=assignment.id,
        plan_id=plan.id,
        assignment_status=assignment.status,
        order_line_id=assignment.order_line_id,
        order_line_completed_quantity=completed_qty,
        started_at=actual.started_at,
        ended_at=actual.ended_at,
        good_quantity=actual.good_quantity,
        scrap_quantity=actual.scrap_quantity,
        downtime_minutes=actual.downtime_minutes,
        downtime_reason=actual.downtime_reason,
        energy_kwh=actual.energy_kwh,
    )


def _rollup_order_line_completed_quantity(
    db: Session,
    *,
    assignment: PlanAssignment,
    prod_op: ProductOperation,
    good_quantity: Decimal,
) -> OrderLine:
    order_line = db.scalar(
        select(OrderLine).where(OrderLine.id == assignment.order_line_id).with_for_update()
    )
    if order_line is None:
        raise NotFoundError()

    max_seq = db.scalar(
        select(func.max(ProductOperation.sequence_no)).where(
            ProductOperation.product_id == prod_op.product_id
        )
    )
    if max_seq is not None and prod_op.sequence_no == int(max_seq) and good_quantity > 0:
        order_line.completed_quantity = min(
            order_line.quantity,
            order_line.completed_quantity + good_quantity,
        )
    return order_line


def pause_assignment(
    db: Session,
    *,
    principal: Principal,
    assignment_id: uuid.UUID,
    paused_at: datetime | None = None,
    good_quantity: Decimal = Decimal(0),
    scrap_quantity: Decimal = Decimal(0),
    downtime_minutes: int = 0,
    downtime_reason: str | None = None,
    energy_kwh: Decimal | None = None,
) -> RecordedActualOutcome:
    """Pause/stop a started assignment, closing its open segment and releasing it for resume."""
    if good_quantity < 0:
        raise ExecutionValidationError("good_quantity must be >= 0.")
    if scrap_quantity < 0:
        raise ExecutionValidationError("scrap_quantity must be >= 0.")
    if downtime_minutes < 0:
        raise ExecutionValidationError("downtime_minutes must be >= 0.")
    if energy_kwh is not None and energy_kwh < 0:
        raise ExecutionValidationError("energy_kwh must be >= 0 when provided.")

    assignment, plan, site, prod_op = _load_locked_assignment_context(
        db, principal=principal, assignment_id=assignment_id
    )
    if plan.status != "active":
        raise ConflictError()
    if assignment.status != "started":
        raise ConflictError()

    open_actual = db.scalar(
        select(ProductionActual)
        .where(
            ProductionActual.plan_assignment_id == assignment.id,
            ProductionActual.ended_at.is_(None),
        )
        .order_by(ProductionActual.created_at.desc())
    )

    if paused_at is not None:
        resolved_pause = _ensure_utc(paused_at)
        if (
            open_actual is not None
            and open_actual.started_at is not None
            and resolved_pause <= _ensure_utc(open_actual.started_at)
        ):
            raise ExecutionValidationError("paused_at must be strictly after started_at.")
    else:
        resolved_pause = datetime.now(UTC)
        if (
            open_actual is not None
            and open_actual.started_at is not None
            and resolved_pause <= _ensure_utc(open_actual.started_at)
        ):
            resolved_pause = _ensure_utc(open_actual.started_at) + timedelta(seconds=1)

    clean_reason = (
        downtime_reason.strip()[:150] if downtime_reason and downtime_reason.strip() else None
    )

    if open_actual is not None:
        actual = open_actual
        actual.ended_at = resolved_pause
        actual.good_quantity = good_quantity
        actual.scrap_quantity = scrap_quantity
        actual.downtime_minutes = downtime_minutes
        actual.downtime_reason = clean_reason
        actual.energy_kwh = energy_kwh
        actual.recorded_by = principal.user_id
    else:
        actual = ProductionActual(
            plan_assignment_id=assignment.id,
            order_line_id=assignment.order_line_id,
            machine_id=assignment.machine_id,
            operation_id=prod_op.operation_id,
            started_at=resolved_pause,
            ended_at=resolved_pause,
            good_quantity=good_quantity,
            scrap_quantity=scrap_quantity,
            energy_kwh=energy_kwh,
            downtime_minutes=downtime_minutes,
            downtime_reason=clean_reason,
            source_type="manual",
            recorded_by=principal.user_id,
        )
        db.add(actual)
        db.flush()

    assignment.status = "released"
    order_line = _rollup_order_line_completed_quantity(
        db,
        assignment=assignment,
        prod_op=prod_op,
        good_quantity=good_quantity,
    )

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="production_actual",
        entity_id=actual.id,
        action="pause_operation",
        new_values={
            "plan_id": plan.id,
            "assignment_id": assignment.id,
            "assignment_status": assignment.status,
            "paused_at": resolved_pause,
            "good_quantity": good_quantity,
            "scrap_quantity": scrap_quantity,
            "downtime_minutes": downtime_minutes,
            "downtime_reason": clean_reason,
            "energy_kwh": energy_kwh,
            "order_line_completed_quantity": order_line.completed_quantity,
        },
    )
    db.commit()

    return RecordedActualOutcome(
        actual_id=actual.id,
        assignment_id=assignment.id,
        plan_id=plan.id,
        assignment_status=assignment.status,
        order_line_id=order_line.id,
        order_line_completed_quantity=order_line.completed_quantity,
        started_at=actual.started_at,
        ended_at=actual.ended_at,
        good_quantity=actual.good_quantity,
        scrap_quantity=actual.scrap_quantity,
        downtime_minutes=actual.downtime_minutes,
        downtime_reason=actual.downtime_reason,
        energy_kwh=actual.energy_kwh,
    )


def record_assignment_actual(
    db: Session,
    *,
    principal: Principal,
    assignment_id: uuid.UUID,
    started_at: datetime | None,
    ended_at: datetime,
    good_quantity: Decimal,
    scrap_quantity: Decimal = Decimal(0),
    downtime_minutes: int = 0,
    downtime_reason: str | None = None,
    energy_kwh: Decimal | None = None,
    mark_completed: bool = True,
) -> RecordedActualOutcome:
    """Record measured shop-floor production output, downtime, and optional energy."""
    if good_quantity < 0:
        raise ExecutionValidationError("good_quantity must be >= 0.")
    if scrap_quantity < 0:
        raise ExecutionValidationError("scrap_quantity must be >= 0.")
    if downtime_minutes < 0:
        raise ExecutionValidationError("downtime_minutes must be >= 0.")
    if energy_kwh is not None and energy_kwh < 0:
        raise ExecutionValidationError("energy_kwh must be >= 0 when provided.")

    assignment, plan, site, prod_op = _load_locked_assignment_context(
        db, principal=principal, assignment_id=assignment_id
    )
    if plan.status != "active":
        raise ConflictError()
    if assignment.status not in {"planned", "released", "started"}:
        raise ConflictError()

    open_actual = db.scalar(
        select(ProductionActual)
        .where(
            ProductionActual.plan_assignment_id == assignment.id,
            ProductionActual.ended_at.is_(None),
        )
        .order_by(ProductionActual.created_at.desc())
    )

    resolved_start: datetime | None = (
        _ensure_utc(started_at)
        if started_at is not None
        else (_ensure_utc(open_actual.started_at) if open_actual and open_actual.started_at else None)
    )
    if resolved_start is None:
        raise ExecutionValidationError(
            "started_at is required when the assignment has no prior start timestamp."
        )
    resolved_end = _ensure_utc(ended_at)
    if resolved_end <= resolved_start:
        raise ExecutionValidationError("ended_at must be strictly after started_at.")

    clean_reason = downtime_reason.strip()[:150] if downtime_reason and downtime_reason.strip() else None

    if open_actual is not None:
        actual = open_actual
        actual.started_at = resolved_start
        actual.ended_at = resolved_end
        actual.good_quantity = good_quantity
        actual.scrap_quantity = scrap_quantity
        actual.downtime_minutes = downtime_minutes
        actual.downtime_reason = clean_reason
        actual.energy_kwh = energy_kwh
        actual.recorded_by = principal.user_id
    else:
        actual = ProductionActual(
            plan_assignment_id=assignment.id,
            order_line_id=assignment.order_line_id,
            machine_id=assignment.machine_id,
            operation_id=prod_op.operation_id,
            started_at=resolved_start,
            ended_at=resolved_end,
            good_quantity=good_quantity,
            scrap_quantity=scrap_quantity,
            energy_kwh=energy_kwh,
            downtime_minutes=downtime_minutes,
            downtime_reason=clean_reason,
            source_type="manual",
            recorded_by=principal.user_id,
        )
        db.add(actual)
        db.flush()

    if mark_completed:
        assignment.status = "completed"
    elif assignment.status in {"planned", "released"}:
        assignment.status = "started"

    order_line = _rollup_order_line_completed_quantity(
        db,
        assignment=assignment,
        prod_op=prod_op,
        good_quantity=good_quantity,
    )

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="production_actual",
        entity_id=actual.id,
        action="record_actual",
        new_values={
            "plan_id": plan.id,
            "assignment_id": assignment.id,
            "assignment_status": assignment.status,
            "good_quantity": good_quantity,
            "scrap_quantity": scrap_quantity,
            "downtime_minutes": downtime_minutes,
            "energy_kwh": energy_kwh,
            "order_line_completed_quantity": order_line.completed_quantity,
        },
    )
    db.commit()

    return RecordedActualOutcome(
        actual_id=actual.id,
        assignment_id=assignment.id,
        plan_id=plan.id,
        assignment_status=assignment.status,
        order_line_id=order_line.id,
        order_line_completed_quantity=order_line.completed_quantity,
        started_at=actual.started_at,
        ended_at=actual.ended_at,
        good_quantity=actual.good_quantity,
        scrap_quantity=actual.scrap_quantity,
        downtime_minutes=actual.downtime_minutes,
        downtime_reason=actual.downtime_reason,
        energy_kwh=actual.energy_kwh,
    )


def build_plan_vs_actual_report(
    db: Session,
    *,
    principal: Principal,
    plan_id: uuid.UUID,
    adherence_tolerance_minutes: int = 15,
) -> PlanVsActualReport:
    """Build a Plan-vs-Actual variance and measured KPI report for a site plan."""
    if adherence_tolerance_minutes < 0:
        raise ExecutionValidationError("adherence_tolerance_minutes must be >= 0.")

    plan = db.get(ProductionPlan, plan_id)
    if plan is None:
        raise NotFoundError()

    site = db.get(Site, plan.site_id)
    if site is None:
        raise NotFoundError()

    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    assignment_rows = db.execute(
        select(
            PlanAssignment,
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
        .where(PlanAssignment.plan_id == plan.id)
        .order_by(PlanAssignment.starts_at.asc(), ProductOperation.sequence_no.asc())
    ).all()

    planned_records = [
        PlannedOperationRecord(
            assignment_id=assignment.id,
            order_no=order_row.order_no,
            product_code=product.code,
            operation_code=operation.code,
            sequence_no=prod_op.sequence_no,
            machine_code=machine.code,
            assigned_quantity=float(assignment.assigned_quantity),
            planned_start_utc=assignment.starts_at,
            planned_end_utc=assignment.ends_at,
            setup_minutes=assignment.setup_minutes,
            status=assignment.status,
            requested_due_at_utc=order_row.requested_due_at,
        )
        for assignment, order_row, product, prod_op, operation, machine in assignment_rows
    ]

    assignment_ids = [rec.assignment_id for rec in planned_records]
    actual_records: list[ActualExecutionRecord] = []
    if assignment_ids:
        actual_rows = db.execute(
            select(ProductionActual, Machine.code, Operation.code)
            .join(Machine, ProductionActual.machine_id == Machine.id)
            .join(Operation, ProductionActual.operation_id == Operation.id)
            .where(ProductionActual.plan_assignment_id.in_(assignment_ids))
            .order_by(ProductionActual.created_at.asc())
        ).all()
        actual_records = [
            ActualExecutionRecord(
                actual_id=act.id,
                plan_assignment_id=act.plan_assignment_id,
                machine_code=str(machine_code),
                operation_code=str(op_code),
                started_at_utc=act.started_at,
                ended_at_utc=act.ended_at,
                good_quantity=float(act.good_quantity),
                scrap_quantity=float(act.scrap_quantity),
                energy_kwh=float(act.energy_kwh) if act.energy_kwh is not None else None,
                downtime_minutes=act.downtime_minutes,
                downtime_reason=act.downtime_reason,
                source_type=act.source_type,
            )
            for act, machine_code, op_code in actual_rows
        ]

    return compute_plan_vs_actual_report(
        plan.id,
        f"{plan.plan_name} v{plan.version_no}",
        planned_records,
        actual_records,
        adherence_tolerance_minutes=adherence_tolerance_minutes,
    )
