"""Company- and site-scoped service operations enforcing deny-by-default RBAC."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import RowMapping, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import Machine, OrderRow, Site

_MACHINE_WRITABLE_FIELDS = frozenset(
    {"name", "status", "is_active", "capacity_per_hour", "capacity_uom"}
)
_ORDER_WRITABLE_FIELDS = frozenset({"priority", "status", "requested_due_at"})


class NotFoundError(Exception):
    """Raised when a target entity does not exist inside the caller's scope."""

    def __init__(self) -> None:
        super().__init__("Resource not found")


class ConflictError(Exception):
    """Raised when creating or updating a resource violates uniqueness constraints."""

    def __init__(self) -> None:
        super().__init__("Resource conflict")


def list_sites(db: Session, principal: Principal) -> list[Site]:
    """Return sites within the principal's company and assigned user_sites."""
    authorize(principal, Permission.SITES_READ, company_id=principal.company_id)
    if not principal.allowed_site_ids:
        return []
    stmt = (
        select(Site)
        .where(
            Site.company_id == principal.company_id,
            Site.id.in_(principal.allowed_site_ids),
        )
        .order_by(Site.name)
    )
    return list(db.scalars(stmt))


def list_machines(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Machine]:
    """List machines scoped to the principal's company and authorized sites."""
    authorize(
        principal,
        Permission.MACHINES_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    if not principal.allowed_site_ids:
        return []

    stmt = select(Machine).where(Machine.company_id == principal.company_id)
    if site_id is not None:
        stmt = stmt.where(Machine.site_id == site_id)
    else:
        stmt = stmt.where(Machine.site_id.in_(principal.allowed_site_ids))
    return list(db.scalars(stmt.order_by(Machine.code, Machine.id).offset(offset).limit(limit)))


def get_machine(
    db: Session,
    principal: Principal,
    *,
    machine_id: uuid.UUID,
) -> Machine:
    """Fetch a single machine strictly inside the caller's company/site scope."""
    authorize(principal, Permission.MACHINES_READ, company_id=principal.company_id)
    if not principal.allowed_site_ids:
        raise NotFoundError()

    machine = db.scalar(
        select(Machine).where(
            Machine.id == machine_id,
            Machine.company_id == principal.company_id,
            Machine.site_id.in_(principal.allowed_site_ids),
        )
    )
    if machine is None:
        raise NotFoundError()
    return machine


def create_machine(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    code: str,
    name: str,
    machine_type: str,
    capacity_per_hour: Decimal | None = None,
    capacity_uom: str | None = None,
) -> Machine:
    """Create a machine inside an authorized site with server-derived company_id."""
    authorize(
        principal,
        Permission.MACHINES_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    machine = Machine(
        company_id=principal.company_id,
        site_id=site_id,
        code=code,
        name=name,
        machine_type=machine_type,
        capacity_per_hour=capacity_per_hour,
        capacity_uom=capacity_uom,
    )
    db.add(machine)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="machine",
        entity_id=machine.id,
        action="create",
        new_values={
            "site_id": machine.site_id,
            "code": machine.code,
            "name": machine.name,
            "machine_type": machine.machine_type,
            "status": machine.status,
        },
    )
    db.commit()
    return machine


def update_machine(
    db: Session,
    principal: Principal,
    *,
    machine_id: uuid.UUID,
    updates: dict[str, Any],
) -> Machine:
    """Update allowlisted fields of a scoped machine and record old/new audit values."""
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    if not principal.allowed_site_ids:
        raise NotFoundError()

    machine = db.scalar(
        select(Machine).where(
            Machine.id == machine_id,
            Machine.company_id == principal.company_id,
            Machine.site_id.in_(principal.allowed_site_ids),
        )
    )
    if machine is None:
        raise NotFoundError()

    old_values: dict[str, Any] = {}
    new_values: dict[str, Any] = {}
    for field_name, value in updates.items():
        if field_name not in _MACHINE_WRITABLE_FIELDS:
            continue
        current = getattr(machine, field_name)
        if current != value:
            old_values[field_name] = current
            new_values[field_name] = value
            setattr(machine, field_name, value)

    if new_values:
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError() from exc

        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type="machine",
            entity_id=machine.id,
            action="update",
            old_values=old_values,
            new_values=new_values,
        )
        db.commit()

    return machine


def list_orders(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID | None = None,
    limit: int = 100,
    offset: int = 0,
    schedulable: bool = False,
) -> list[RowMapping]:
    """Return explicit read-only order projections scoped to company and authorized sites."""
    authorize(
        principal,
        Permission.ORDERS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    if not principal.allowed_site_ids:
        return []

    stmt = select(OrderRow.id, OrderRow.requested_due_at, OrderRow.order_no).where(
        OrderRow.company_id == principal.company_id
    )
    if site_id is not None:
        stmt = stmt.where(OrderRow.site_id == site_id)
    else:
        stmt = stmt.where(OrderRow.site_id.in_(principal.allowed_site_ids))
    if schedulable:
        stmt = stmt.where(OrderRow.status.in_(("open", "in_progress")))
    # Page the narrow composite index first, then hydrate only the selected rows.
    # Keeps offset semantics (including ties) while avoiding skipped-row heap reads.
    page = stmt.order_by(OrderRow.requested_due_at, OrderRow.order_no, OrderRow.id).offset(offset).limit(limit).subquery()
    return list(db.execute(
        select(
            OrderRow.id, OrderRow.company_id, OrderRow.site_id, OrderRow.order_no,
            OrderRow.customer_name, OrderRow.order_date, OrderRow.requested_due_at,
            OrderRow.priority, OrderRow.status, OrderRow.row_version,
        ).join(page, page.c.id == OrderRow.id)
        .order_by(page.c.requested_due_at, page.c.order_no, page.c.id)
    ).mappings())


def get_order(
    db: Session,
    principal: Principal,
    *,
    order_id: uuid.UUID,
) -> OrderRow:
    """Fetch a single order strictly inside the caller's company/site scope."""
    authorize(principal, Permission.ORDERS_READ, company_id=principal.company_id)
    if not principal.allowed_site_ids:
        raise NotFoundError()

    order = db.scalar(
        select(OrderRow).where(
            OrderRow.id == order_id,
            OrderRow.company_id == principal.company_id,
            OrderRow.site_id.in_(principal.allowed_site_ids),
        )
    )
    if order is None:
        raise NotFoundError()
    return order


def create_order(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    order_no: str,
    customer_name: str,
    order_date: date,
    requested_due_at: datetime,
    priority: int = 3,
) -> OrderRow:
    """Create an order inside an authorized site with server-derived company_id."""
    authorize(
        principal,
        Permission.ORDERS_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    order = OrderRow(
        company_id=principal.company_id,
        site_id=site_id,
        order_no=order_no,
        customer_name=customer_name,
        order_date=order_date,
        requested_due_at=requested_due_at,
        priority=priority,
    )
    db.add(order)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="order",
        entity_id=order.id,
        action="create",
        new_values={
            "site_id": order.site_id,
            "order_no": order.order_no,
            "priority": order.priority,
            "status": order.status,
        },
    )
    db.commit()
    return order


def update_order(
    db: Session,
    principal: Principal,
    *,
    order_id: uuid.UUID,
    updates: dict[str, Any],
) -> OrderRow:
    """Update allowlisted fields of a scoped order and record old/new audit values."""
    authorize(principal, Permission.ORDERS_WRITE, company_id=principal.company_id)
    if not principal.allowed_site_ids:
        raise NotFoundError()

    order = db.scalar(
        select(OrderRow).where(
            OrderRow.id == order_id,
            OrderRow.company_id == principal.company_id,
            OrderRow.site_id.in_(principal.allowed_site_ids),
        )
    )
    if order is None:
        raise NotFoundError()

    old_values: dict[str, Any] = {}
    new_values: dict[str, Any] = {}
    for field_name, value in updates.items():
        if field_name not in _ORDER_WRITABLE_FIELDS:
            continue
        current = getattr(order, field_name)
        if current != value:
            old_values[field_name] = current
            new_values[field_name] = value
            setattr(order, field_name, value)

    if new_values:
        order.row_version += 1
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError() from exc

        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type="order",
            entity_id=order.id,
            action="update",
            old_values=old_values,
            new_values=new_values,
        )
        db.commit()

    return order
