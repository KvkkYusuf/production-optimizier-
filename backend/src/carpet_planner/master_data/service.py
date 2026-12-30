"""Company- and site-scoped master data, routing, shifts, and order-line services."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import (
    AuditLog,
    Holiday,
    Machine,
    MachineCapabilityRow,
    MachineShift,
    Material,
    Operation,
    OrderLine,
    OrderRow,
    Product,
    ProductFamily,
    ProductMaterial,
    ProductOperation,
    Shift,
    Site,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError

_PRODUCT_WRITABLE_FIELDS = frozenset(
    {"name", "family_id", "base_uom", "width_mm", "length_mm", "pattern_code", "color_code", "is_active"}
)
_OPERATION_WRITABLE_FIELDS = frozenset({"name", "description"})


@dataclass(frozen=True)
class MachineCapabilityView:
    capability: MachineCapabilityRow
    machine_code: str
    machine_name: str
    product_code: str | None
    product_name: str | None
    operation_code: str | None
    operation_name: str | None


@dataclass(frozen=True)
class MachineShiftView:
    machine_id: uuid.UUID
    machine_code: str
    shift_id: uuid.UUID
    shift_name: str
    weekday: int
    start_time: time
    end_time: time
    crosses_midnight: bool


@dataclass(frozen=True)
class ProductOperationView:
    row: ProductOperation
    operation_code: str
    operation_name: str


@dataclass(frozen=True)
class OrderRoutingStepView:
    sequence_no: int
    operation_code: str
    operation_name: str
    machine_group_code: str | None
    fixed_setup_minutes: int
    min_wait_minutes: int
    compatible_machine_codes: tuple[str, ...]


@dataclass(frozen=True)
class OrderBomMaterialView:
    material_code: str
    material_name: str
    base_uom: str
    quantity_per_base_unit: Decimal
    scrap_factor: Decimal


@dataclass(frozen=True)
class OrderLineOverviewView:
    line: OrderLine
    product_code: str
    product_name: str
    base_uom: str
    remaining_quantity: Decimal
    routing_steps: tuple[OrderRoutingStepView, ...]
    compatible_machines: tuple[str, ...]
    bom_materials: tuple[OrderBomMaterialView, ...]
    compatibility_warnings: tuple[str, ...]


@dataclass(frozen=True)
class OrderOverviewView:
    order: OrderRow
    lines: tuple[OrderLineOverviewView, ...]
    change_history: tuple[AuditLog, ...]


def _load_scoped_site(db: Session, *, company_id: uuid.UUID, site_id: uuid.UUID) -> Site:
    site = db.scalar(select(Site).where(Site.id == site_id, Site.company_id == company_id))
    if site is None:
        raise NotFoundError()
    return site


def _load_scoped_product(db: Session, *, company_id: uuid.UUID, product_id: uuid.UUID) -> Product:
    product = db.scalar(
        select(Product).where(Product.id == product_id, Product.company_id == company_id)
    )
    if product is None:
        raise NotFoundError()
    return product


def _load_scoped_operation(
    db: Session, *, company_id: uuid.UUID, operation_id: uuid.UUID
) -> Operation:
    op = db.scalar(
        select(Operation).where(Operation.id == operation_id, Operation.company_id == company_id)
    )
    if op is None:
        raise NotFoundError()
    return op


def _load_scoped_order(db: Session, principal: Principal, *, order_id: uuid.UUID) -> OrderRow:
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


# --- Product Families ---


def list_product_families(db: Session, principal: Principal) -> list[ProductFamily]:
    authorize(principal, Permission.MACHINES_READ, company_id=principal.company_id)
    return list(
        db.scalars(
            select(ProductFamily)
            .where(ProductFamily.company_id == principal.company_id)
            .order_by(ProductFamily.name)
        )
    )


def create_product_family(
    db: Session,
    principal: Principal,
    *,
    name: str,
    description: str | None = None,
) -> ProductFamily:
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Product family name must not be blank.")

    row = ProductFamily(
        company_id=principal.company_id,
        name=clean_name,
        description=description.strip() if description else None,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="product_family",
        entity_id=row.id,
        action="create",
        new_values={"name": row.name},
    )
    db.commit()
    return row


def update_product_family(
    db: Session,
    principal: Principal,
    *,
    family_id: uuid.UUID,
    updates: dict[str, Any],
) -> ProductFamily:
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    row = db.scalar(
        select(ProductFamily).where(
            ProductFamily.id == family_id,
            ProductFamily.company_id == principal.company_id,
        )
    )
    if row is None:
        raise NotFoundError()

    old_values: dict[str, Any] = {}
    new_values: dict[str, Any] = {}
    if "name" in updates and updates["name"] is not None:
        clean = str(updates["name"]).strip()
        if not clean:
            raise ValueError("Product family name must not be blank.")
        if clean != row.name:
            old_values["name"] = row.name
            new_values["name"] = clean
            row.name = clean
    if "description" in updates:
        desc = str(updates["description"]).strip() if updates["description"] else None
        if desc != row.description:
            old_values["description"] = row.description
            new_values["description"] = desc
            row.description = desc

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
            entity_type="product_family",
            entity_id=row.id,
            action="update",
            old_values=old_values,
            new_values=new_values,
        )
        db.commit()
    return row


# --- Products ---


def list_products(db: Session, principal: Principal) -> list[Product]:
    authorize(principal, Permission.MACHINES_READ, company_id=principal.company_id)
    return list(
        db.scalars(
            select(Product)
            .where(Product.company_id == principal.company_id)
            .order_by(Product.code)
        )
    )


def create_product(
    db: Session,
    principal: Principal,
    *,
    code: str,
    name: str,
    base_uom: str,
    family_id: uuid.UUID | None = None,
    width_mm: Decimal | None = None,
    length_mm: Decimal | None = None,
    pattern_code: str | None = None,
    color_code: str | None = None,
) -> Product:
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    clean_code = code.strip()
    clean_name = name.strip()
    clean_uom = base_uom.strip()
    if not clean_code or not clean_name or not clean_uom:
        raise ValueError("code, name, and base_uom must not be blank.")

    if family_id is not None:
        fam = db.scalar(
            select(ProductFamily).where(
                ProductFamily.id == family_id,
                ProductFamily.company_id == principal.company_id,
            )
        )
        if fam is None:
            raise NotFoundError()

    row = Product(
        company_id=principal.company_id,
        family_id=family_id,
        code=clean_code,
        name=clean_name,
        base_uom=clean_uom,
        width_mm=width_mm,
        length_mm=length_mm,
        pattern_code=pattern_code.strip() if pattern_code else None,
        color_code=color_code.strip() if color_code else None,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="product",
        entity_id=row.id,
        action="create",
        new_values={"code": row.code, "name": row.name, "base_uom": row.base_uom},
    )
    db.commit()
    return row


def update_product(
    db: Session,
    principal: Principal,
    *,
    product_id: uuid.UUID,
    updates: dict[str, Any],
) -> Product:
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    row = _load_scoped_product(db, company_id=principal.company_id, product_id=product_id)

    if "family_id" in updates and updates["family_id"] is not None:
        fam = db.scalar(
            select(ProductFamily).where(
                ProductFamily.id == updates["family_id"],
                ProductFamily.company_id == principal.company_id,
            )
        )
        if fam is None:
            raise NotFoundError()

    old_values: dict[str, Any] = {}
    new_values: dict[str, Any] = {}
    for field_name, value in updates.items():
        if field_name not in _PRODUCT_WRITABLE_FIELDS:
            continue
        current = getattr(row, field_name)
        if current != value:
            old_values[field_name] = current
            new_values[field_name] = value
            setattr(row, field_name, value)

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
            entity_type="product",
            entity_id=row.id,
            action="update",
            old_values=old_values,
            new_values=new_values,
        )
        db.commit()
    return row


# --- Operations ---


def list_operations(db: Session, principal: Principal) -> list[Operation]:
    authorize(principal, Permission.MACHINES_READ, company_id=principal.company_id)
    return list(
        db.scalars(
            select(Operation)
            .where(Operation.company_id == principal.company_id)
            .order_by(Operation.code)
        )
    )


def create_operation(
    db: Session,
    principal: Principal,
    *,
    code: str,
    name: str,
    description: str | None = None,
) -> Operation:
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    clean_code = code.strip()
    clean_name = name.strip()
    if not clean_code or not clean_name:
        raise ValueError("Operation code and name must not be blank.")

    row = Operation(
        company_id=principal.company_id,
        code=clean_code,
        name=clean_name,
        description=description.strip() if description else None,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="operation",
        entity_id=row.id,
        action="create",
        new_values={"code": row.code, "name": row.name},
    )
    db.commit()
    return row


def update_operation(
    db: Session,
    principal: Principal,
    *,
    operation_id: uuid.UUID,
    updates: dict[str, Any],
) -> Operation:
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    row = _load_scoped_operation(
        db, company_id=principal.company_id, operation_id=operation_id
    )
    old_values: dict[str, Any] = {}
    new_values: dict[str, Any] = {}
    for field_name, value in updates.items():
        if field_name not in _OPERATION_WRITABLE_FIELDS:
            continue
        current = getattr(row, field_name)
        if current != value:
            old_values[field_name] = current
            new_values[field_name] = value
            setattr(row, field_name, value)

    if new_values:
        db.flush()
        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type="operation",
            entity_id=row.id,
            action="update",
            old_values=old_values,
            new_values=new_values,
        )
        db.commit()
    return row


# --- Machine Capabilities ---


def list_site_capabilities(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
) -> list[MachineCapabilityView]:
    authorize(
        principal,
        Permission.MACHINES_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    rows = db.execute(
        select(MachineCapabilityRow, Machine, Product, Operation)
        .join(Machine, MachineCapabilityRow.machine_id == Machine.id)
        .outerjoin(Product, MachineCapabilityRow.product_id == Product.id)
        .outerjoin(Operation, MachineCapabilityRow.operation_id == Operation.id)
        .where(
            Machine.company_id == principal.company_id,
            Machine.site_id == site_id,
        )
        .order_by(Machine.code, Product.code, Operation.code)
    ).all()

    return [
        MachineCapabilityView(
            capability=cap,
            machine_code=m.code,
            machine_name=m.name,
            product_code=p.code if p is not None else None,
            product_name=p.name if p is not None else None,
            operation_code=op.code if op is not None else None,
            operation_name=op.name if op is not None else None,
        )
        for cap, m, p, op in rows
    ]


def create_machine_capability(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    machine_id: uuid.UUID,
    product_id: uuid.UUID | None,
    operation_id: uuid.UUID | None,
    rate_per_hour: Decimal,
    rate_uom: str,
    setup_time_minutes: int = 0,
    efficiency_factor: Decimal = Decimal("1.0"),
    valid_from: date | None = None,
    valid_to: date | None = None,
) -> MachineCapabilityView:
    authorize(
        principal,
        Permission.MACHINES_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    if product_id is None and operation_id is None:
        raise ValueError("Either product_id or operation_id must be provided.")
    if rate_per_hour <= 0:
        raise ValueError("rate_per_hour must be positive.")
    if setup_time_minutes < 0:
        raise ValueError("setup_time_minutes must be non-negative.")
    if efficiency_factor <= 0 or efficiency_factor > Decimal("1.5"):
        raise ValueError("efficiency_factor must be > 0 and <= 1.5.")
    if valid_from is not None and valid_to is not None and valid_to < valid_from:
        raise ValueError("valid_to must be on or after valid_from.")
    clean_uom = rate_uom.strip()
    if not clean_uom:
        raise ValueError("rate_uom must not be blank.")

    machine = db.scalar(
        select(Machine).where(
            Machine.id == machine_id,
            Machine.company_id == principal.company_id,
            Machine.site_id == site_id,
        )
    )
    if machine is None:
        raise NotFoundError()

    product: Product | None = None
    if product_id is not None:
        product = _load_scoped_product(db, company_id=principal.company_id, product_id=product_id)

    operation: Operation | None = None
    if operation_id is not None:
        operation = _load_scoped_operation(
            db, company_id=principal.company_id, operation_id=operation_id
        )

    cap = MachineCapabilityRow(
        machine_id=machine.id,
        product_id=product.id if product is not None else None,
        operation_id=operation.id if operation is not None else None,
        rate_per_hour=rate_per_hour,
        rate_uom=clean_uom,
        setup_time_minutes=setup_time_minutes,
        efficiency_factor=efficiency_factor,
        valid_from=valid_from,
        valid_to=valid_to,
    )
    db.add(cap)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="machine_capability",
        entity_id=cap.id,
        action="create",
        new_values={
            "site_id": site_id,
            "machine_id": machine.id,
            "product_id": product.id if product is not None else None,
            "operation_id": operation.id if operation is not None else None,
            "rate_per_hour": rate_per_hour,
        },
    )
    db.commit()
    return MachineCapabilityView(
        capability=cap,
        machine_code=machine.code,
        machine_name=machine.name,
        product_code=product.code if product is not None else None,
        product_name=product.name if product is not None else None,
        operation_code=operation.code if operation is not None else None,
        operation_name=operation.name if operation is not None else None,
    )


def delete_machine_capability(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    capability_id: uuid.UUID,
) -> None:
    authorize(
        principal,
        Permission.MACHINES_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    cap = db.scalar(
        select(MachineCapabilityRow)
        .join(Machine, MachineCapabilityRow.machine_id == Machine.id)
        .where(
            MachineCapabilityRow.id == capability_id,
            Machine.company_id == principal.company_id,
            Machine.site_id == site_id,
        )
    )
    if cap is None:
        raise NotFoundError()

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="machine_capability",
        entity_id=cap.id,
        action="delete",
        old_values={"machine_id": cap.machine_id},
    )
    db.delete(cap)
    db.commit()


# --- Shifts, Machine Shifts & Holidays ---


def list_site_shifts(db: Session, principal: Principal, *, site_id: uuid.UUID) -> list[Shift]:
    authorize(
        principal,
        Permission.MACHINES_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)
    return list(
        db.scalars(select(Shift).where(Shift.site_id == site_id).order_by(Shift.start_time, Shift.name))
    )


def create_site_shift(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    name: str,
    start_time: time,
    end_time: time,
    crosses_midnight: bool = False,
) -> Shift:
    authorize(
        principal,
        Permission.MACHINES_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Shift name must not be blank.")
    if start_time == end_time:
        raise ValueError("Shift start_time and end_time cannot be equal.")
    if not crosses_midnight and end_time != time(0, 0) and end_time <= start_time:
        raise ValueError("Shift end_time must be after start_time unless crosses_midnight=true.")
    if crosses_midnight and end_time >= start_time:
        raise ValueError("Overnight shift must have end_time earlier than start_time.")

    shift = Shift(
        site_id=site_id,
        name=clean_name,
        start_time=start_time,
        end_time=end_time,
        crosses_midnight=crosses_midnight,
    )
    db.add(shift)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="shift",
        entity_id=shift.id,
        action="create",
        new_values={"site_id": site_id, "name": shift.name},
    )
    db.commit()
    return shift


def list_site_machine_shifts(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
) -> list[MachineShiftView]:
    authorize(
        principal,
        Permission.MACHINES_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    rows = db.execute(
        select(MachineShift, Machine, Shift)
        .join(Machine, MachineShift.machine_id == Machine.id)
        .join(Shift, MachineShift.shift_id == Shift.id)
        .where(
            Machine.company_id == principal.company_id,
            Machine.site_id == site_id,
            Shift.site_id == site_id,
        )
        .order_by(Machine.code, MachineShift.weekday, Shift.start_time)
    ).all()

    return [
        MachineShiftView(
            machine_id=ms.machine_id,
            machine_code=m.code,
            shift_id=ms.shift_id,
            shift_name=s.name,
            weekday=ms.weekday,
            start_time=s.start_time,
            end_time=s.end_time,
            crosses_midnight=s.crosses_midnight,
        )
        for ms, m, s in rows
    ]


def assign_machine_shift(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    machine_id: uuid.UUID,
    shift_id: uuid.UUID,
    weekday: int,
) -> MachineShiftView:
    authorize(
        principal,
        Permission.MACHINES_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)
    if weekday < 1 or weekday > 7:
        raise ValueError("weekday must be between 1 (Monday) and 7 (Sunday).")

    machine = db.scalar(
        select(Machine).where(
            Machine.id == machine_id,
            Machine.company_id == principal.company_id,
            Machine.site_id == site_id,
        )
    )
    shift = db.scalar(select(Shift).where(Shift.id == shift_id, Shift.site_id == site_id))
    if machine is None or shift is None:
        raise NotFoundError()

    row = MachineShift(machine_id=machine.id, shift_id=shift.id, weekday=weekday)
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="machine_shift",
        entity_id=machine.id,
        action="assign",
        new_values={"site_id": site_id, "shift_id": shift.id, "weekday": weekday},
    )
    db.commit()
    return MachineShiftView(
        machine_id=machine.id,
        machine_code=machine.code,
        shift_id=shift.id,
        shift_name=shift.name,
        weekday=weekday,
        start_time=shift.start_time,
        end_time=shift.end_time,
        crosses_midnight=shift.crosses_midnight,
    )


def delete_machine_shift(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    machine_id: uuid.UUID,
    shift_id: uuid.UUID,
    weekday: int,
) -> None:
    authorize(
        principal,
        Permission.MACHINES_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    row = db.scalar(
        select(MachineShift)
        .join(Machine, MachineShift.machine_id == Machine.id)
        .where(
            MachineShift.machine_id == machine_id,
            MachineShift.shift_id == shift_id,
            MachineShift.weekday == weekday,
            Machine.company_id == principal.company_id,
            Machine.site_id == site_id,
        )
    )
    if row is None:
        raise NotFoundError()

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="machine_shift",
        entity_id=machine_id,
        action="delete",
        old_values={"shift_id": shift_id, "weekday": weekday},
    )
    db.delete(row)
    db.commit()


def list_site_holidays(db: Session, principal: Principal, *, site_id: uuid.UUID) -> list[Holiday]:
    authorize(
        principal,
        Permission.MACHINES_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)
    return list(db.scalars(select(Holiday).where(Holiday.site_id == site_id).order_by(Holiday.day)))


def create_site_holiday(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    day: date,
) -> Holiday:
    authorize(
        principal,
        Permission.MACHINES_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    row = Holiday(site_id=site_id, day=day)
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="holiday",
        entity_id=site_id,
        action="create",
        new_values={"site_id": site_id, "day": day.isoformat()},
    )
    db.commit()
    return row


def delete_site_holiday(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    day: date,
) -> None:
    authorize(
        principal,
        Permission.MACHINES_WRITE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    row = db.scalar(select(Holiday).where(Holiday.site_id == site_id, Holiday.day == day))
    if row is None:
        raise NotFoundError()

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="holiday",
        entity_id=site_id,
        action="delete",
        old_values={"day": day.isoformat()},
    )
    db.delete(row)
    db.commit()


# --- Product Operations Routing ---


def list_product_operations(
    db: Session,
    principal: Principal,
    *,
    product_id: uuid.UUID,
) -> list[ProductOperationView]:
    authorize(principal, Permission.MACHINES_READ, company_id=principal.company_id)
    _load_scoped_product(db, company_id=principal.company_id, product_id=product_id)

    rows = db.execute(
        select(ProductOperation, Operation)
        .join(Operation, ProductOperation.operation_id == Operation.id)
        .where(
            ProductOperation.product_id == product_id,
            Operation.company_id == principal.company_id,
        )
        .order_by(ProductOperation.sequence_no)
    ).all()

    return [
        ProductOperationView(row=po, operation_code=op.code, operation_name=op.name)
        for po, op in rows
    ]


def create_product_operation(
    db: Session,
    principal: Principal,
    *,
    product_id: uuid.UUID,
    operation_id: uuid.UUID,
    sequence_no: int,
    machine_group_code: str | None = None,
    standard_rate_per_hour: Decimal | None = None,
    rate_uom: str | None = None,
    fixed_setup_minutes: int = 0,
    min_wait_minutes: int = 0,
) -> ProductOperationView:
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    product = _load_scoped_product(db, company_id=principal.company_id, product_id=product_id)
    op = _load_scoped_operation(db, company_id=principal.company_id, operation_id=operation_id)

    if sequence_no <= 0:
        raise ValueError("sequence_no must be positive.")
    if fixed_setup_minutes < 0 or min_wait_minutes < 0:
        raise ValueError("fixed_setup_minutes and min_wait_minutes must be non-negative.")
    if standard_rate_per_hour is not None and standard_rate_per_hour <= 0:
        raise ValueError("standard_rate_per_hour must be positive.")

    row = ProductOperation(
        product_id=product.id,
        operation_id=op.id,
        sequence_no=sequence_no,
        machine_group_code=machine_group_code.strip() if machine_group_code else None,
        standard_rate_per_hour=standard_rate_per_hour,
        rate_uom=rate_uom.strip() if rate_uom else None,
        fixed_setup_minutes=fixed_setup_minutes,
        min_wait_minutes=min_wait_minutes,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="product_operation",
        entity_id=row.id,
        action="create",
        new_values={
            "product_id": product.id,
            "operation_id": op.id,
            "sequence_no": sequence_no,
        },
    )
    db.commit()
    return ProductOperationView(row=row, operation_code=op.code, operation_name=op.name)


def delete_product_operation(
    db: Session,
    principal: Principal,
    *,
    product_id: uuid.UUID,
    product_operation_id: uuid.UUID,
) -> None:
    authorize(principal, Permission.MACHINES_WRITE, company_id=principal.company_id)
    _load_scoped_product(db, company_id=principal.company_id, product_id=product_id)

    row = db.scalar(
        select(ProductOperation).where(
            ProductOperation.id == product_operation_id,
            ProductOperation.product_id == product_id,
        )
    )
    if row is None:
        raise NotFoundError()

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="product_operation",
        entity_id=row.id,
        action="delete",
        old_values={"product_id": product_id, "sequence_no": row.sequence_no},
    )
    db.delete(row)
    db.commit()


# --- Order Lines & Compatibility Overview ---


def create_order_line(
    db: Session,
    principal: Principal,
    *,
    order_id: uuid.UUID,
    line_no: int,
    product_id: uuid.UUID,
    quantity: Decimal,
    completed_quantity: Decimal = Decimal(0),
    unit_price: Decimal | None = None,
    special_instructions: str | None = None,
) -> OrderLine:
    authorize(principal, Permission.ORDERS_WRITE, company_id=principal.company_id)
    order = _load_scoped_order(db, principal, order_id=order_id)
    product = _load_scoped_product(db, company_id=principal.company_id, product_id=product_id)

    if line_no <= 0:
        raise ValueError("line_no must be positive.")
    if quantity <= 0:
        raise ValueError("quantity must be strictly positive.")
    if completed_quantity < 0 or completed_quantity > quantity:
        raise ValueError("completed_quantity must be between 0 and quantity.")
    if unit_price is not None and unit_price < 0:
        raise ValueError("unit_price must be non-negative.")

    line = OrderLine(
        order_id=order.id,
        line_no=line_no,
        product_id=product.id,
        quantity=quantity,
        completed_quantity=completed_quantity,
        unit_price=unit_price,
        special_instructions=special_instructions.strip() if special_instructions else None,
    )
    db.add(line)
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
        action="add_line",
        new_values={
            "order_line_id": line.id,
            "line_no": line_no,
            "product_code": product.code,
            "quantity": quantity,
            "completed_quantity": completed_quantity,
        },
    )
    db.commit()
    return line


def update_order_line(
    db: Session,
    principal: Principal,
    *,
    order_line_id: uuid.UUID,
    quantity: Decimal | None = None,
    completed_quantity: Decimal | None = None,
    special_instructions: str | None = None,
    clear_special_instructions: bool = False,
) -> OrderLine:
    authorize(principal, Permission.ORDERS_WRITE, company_id=principal.company_id)
    if not principal.allowed_site_ids:
        raise NotFoundError()

    row_pair = db.execute(
        select(OrderLine, OrderRow)
        .join(OrderRow, OrderLine.order_id == OrderRow.id)
        .where(
            OrderLine.id == order_line_id,
            OrderRow.company_id == principal.company_id,
            OrderRow.site_id.in_(principal.allowed_site_ids),
        )
    ).first()
    if row_pair is None:
        raise NotFoundError()

    line, order = row_pair
    eff_qty = quantity if quantity is not None else line.quantity
    eff_completed = (
        completed_quantity if completed_quantity is not None else line.completed_quantity
    )
    if eff_qty <= 0:
        raise ValueError("quantity must be strictly positive.")
    if eff_completed < 0 or eff_completed > eff_qty:
        raise ValueError("completed_quantity must be between 0 and quantity.")

    old_values: dict[str, Any] = {}
    new_values: dict[str, Any] = {}
    if quantity is not None and quantity != line.quantity:
        old_values["quantity"] = line.quantity
        new_values["quantity"] = quantity
        line.quantity = quantity
    if completed_quantity is not None and completed_quantity != line.completed_quantity:
        old_values["completed_quantity"] = line.completed_quantity
        new_values["completed_quantity"] = completed_quantity
        line.completed_quantity = completed_quantity
    if clear_special_instructions and line.special_instructions is not None:
        old_values["special_instructions"] = line.special_instructions
        new_values["special_instructions"] = None
        line.special_instructions = None
    elif special_instructions is not None:
        clean_instr = special_instructions.strip() or None
        if clean_instr != line.special_instructions:
            old_values["special_instructions"] = line.special_instructions
            new_values["special_instructions"] = clean_instr
            line.special_instructions = clean_instr

    if new_values:
        order.row_version += 1
        db.flush()
        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type="order",
            entity_id=order.id,
            action="update_line",
            old_values={"order_line_id": line.id, **old_values},
            new_values={"order_line_id": line.id, **new_values},
        )
        db.commit()

    return line


def get_site_orders_overview(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    limit: int = 50,
    offset: int = 0,
) -> list[OrderOverviewView]:
    """Return site orders with line remaining qty, product routing, compatible machines, BOM, and history."""
    authorize(
        principal,
        Permission.ORDERS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    orders = list(
        db.scalars(
            select(OrderRow)
            .where(
                OrderRow.company_id == principal.company_id,
                OrderRow.site_id == site_id,
            )
            .order_by(OrderRow.requested_due_at, OrderRow.order_no, OrderRow.id)
            .offset(offset).limit(limit)
        )
    )
    if not orders:
        return []

    order_ids = [o.id for o in orders]
    line_rows = db.execute(
        select(OrderLine, Product)
        .join(Product, OrderLine.product_id == Product.id)
        .where(OrderLine.order_id.in_(order_ids))
        .order_by(OrderLine.line_no)
    ).all()

    lines_by_order: dict[uuid.UUID, list[tuple[OrderLine, Product]]] = defaultdict(list)
    product_ids: set[uuid.UUID] = set()
    for line, product in line_rows:
        lines_by_order[line.order_id].append((line, product))
        product_ids.add(product.id)

    routing_by_product: dict[uuid.UUID, list[tuple[ProductOperation, Operation]]] = defaultdict(list)
    bom_by_product: dict[uuid.UUID, list[OrderBomMaterialView]] = defaultdict(list)
    if product_ids:
        po_rows = db.execute(
            select(ProductOperation, Operation)
            .join(Operation, ProductOperation.operation_id == Operation.id)
            .where(ProductOperation.product_id.in_(product_ids))
            .order_by(ProductOperation.sequence_no)
        ).all()
        for po, op in po_rows:
            routing_by_product[po.product_id].append((po, op))

        pm_rows = db.execute(
            select(ProductMaterial, Material)
            .join(Material, ProductMaterial.material_id == Material.id)
            .where(ProductMaterial.product_id.in_(product_ids))
            .order_by(Material.code)
        ).all()
        for pm, mat in pm_rows:
            bom_by_product[pm.product_id].append(
                OrderBomMaterialView(
                    material_code=mat.code,
                    material_name=mat.name,
                    base_uom=mat.base_uom,
                    quantity_per_base_unit=pm.quantity_per_base_unit,
                    scrap_factor=pm.scrap_factor,
                )
            )

    cap_rows = db.execute(
        select(MachineCapabilityRow, Machine)
        .join(Machine, MachineCapabilityRow.machine_id == Machine.id)
        .where(
            Machine.company_id == principal.company_id,
            Machine.site_id == site_id,
            Machine.is_active.is_(True),
        )
        .order_by(Machine.code)
    ).all()

    ranked_history = (
        select(AuditLog.id, func.row_number().over(
            partition_by=AuditLog.entity_id,
            order_by=(AuditLog.created_at.desc(), AuditLog.id.desc()),
        ).label("position"))
        .where(AuditLog.company_id == principal.company_id,
               AuditLog.entity_type == "order", AuditLog.entity_id.in_(order_ids))
        .subquery()
    )
    history_rows = list(db.scalars(
        select(AuditLog).join(ranked_history, ranked_history.c.id == AuditLog.id)
        .where(ranked_history.c.position <= 20)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    ))
    history_by_order: dict[uuid.UUID, list[AuditLog]] = defaultdict(list)
    for h in history_rows:
        if h.entity_id is not None and len(history_by_order[h.entity_id]) < 20:
            history_by_order[h.entity_id].append(h)

    overview: list[OrderOverviewView] = []
    for order in orders:
        line_views: list[OrderLineOverviewView] = []
        for line, product in lines_by_order.get(order.id, []):
            steps_raw = routing_by_product.get(product.id, [])
            step_views: list[OrderRoutingStepView] = []
            warnings: list[str] = []
            all_line_machines: set[str] = set()

            if not steps_raw:
                warnings.append(f"Ürün {product.code} için operasyon rotası tanımlanmamış.")
            for po, op in steps_raw:
                matched_codes = sorted(
                    {
                        m.code
                        for cap, m in cap_rows
                        if (
                            (cap.product_id == product.id and cap.operation_id == op.id)
                            or (cap.product_id == product.id and cap.operation_id is None)
                            or (cap.product_id is None and cap.operation_id == op.id)
                        )
                    }
                )
                all_line_machines.update(matched_codes)
                if not matched_codes:
                    warnings.append(
                        f"Adım {po.sequence_no} ({op.code}) için uyumlu aktif makine yetkinliği yok."
                    )
                step_views.append(
                    OrderRoutingStepView(
                        sequence_no=po.sequence_no,
                        operation_code=op.code,
                        operation_name=op.name,
                        machine_group_code=po.machine_group_code,
                        fixed_setup_minutes=po.fixed_setup_minutes,
                        min_wait_minutes=po.min_wait_minutes,
                        compatible_machine_codes=tuple(matched_codes),
                    )
                )

            remaining = max(Decimal(0), line.quantity - line.completed_quantity)
            line_views.append(
                OrderLineOverviewView(
                    line=line,
                    product_code=product.code,
                    product_name=product.name,
                    base_uom=product.base_uom,
                    remaining_quantity=remaining,
                    routing_steps=tuple(step_views),
                    compatible_machines=tuple(sorted(all_line_machines)),
                    bom_materials=tuple(bom_by_product.get(product.id, [])),
                    compatibility_warnings=tuple(warnings),
                )
            )

        overview.append(
            OrderOverviewView(
                order=order,
                lines=tuple(line_views),
                change_history=tuple(history_by_order.get(order.id, [])),
            )
        )

    return overview
