"""Load tenant- and site-scoped PostgreSQL planning data into a pure PlanningDataset."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from carpet_planner.db.models import (
    Holiday,
    Machine,
    MachineCalendarEvent,
    MachineCapabilityRow,
    MachineGroup,
    MachineShift,
    Operation,
    OrderLine,
    OrderRow,
    Product,
    ProductOperation,
    SetupTransitionRow,
    Shift,
    Site,
)
from carpet_planner.planning.models import (
    DowntimeEvent,
    MachineCapability,
    Order,
    PlanningDataset,
    ProductRoutingStep,
    SetupTransition,
    ShiftWindow,
)
from carpet_planner.planning.models import (
    Product as DomainProduct,
)
from carpet_planner.tenancy.service import NotFoundError


class IncompleteOptimizationDataError(ValueError):
    """Raised when required routing, capability, shift, or order data is incomplete."""

    def __init__(self, issues: tuple[dict[str, Any], ...]) -> None:
        self.issues = issues
        summary = "; ".join(f"{i.get('code')}: {i.get('message')}" for i in issues)
        super().__init__(f"Incomplete optimization input data: {summary}")


@dataclass(frozen=True)
class LoadedSitePlanningContext:
    """Pure PlanningDataset paired with DB primary-key maps for persisting PlanAssignments."""

    dataset: PlanningDataset
    site_timezone: str
    input_snapshot: dict[str, Any]
    order_line_ids_by_sched_no: dict[str, uuid.UUID]
    product_operation_ids_by_key: dict[tuple[str, int], uuid.UUID]
    machine_ids_by_code: dict[str, uuid.UUID]
    remaining_qty_by_sched_no: dict[str, Decimal]


def expand_shift_windows(
    *,
    machine_code: str,
    shift_name: str,
    weekday: int,
    start_time: time,
    end_time: time,
    crosses_midnight: bool,
) -> list[ShiftWindow]:
    """Convert a DB Shift + MachineShift row into non-negative 0..1440 daily ShiftWindows."""
    start_min = start_time.hour * 60 + start_time.minute
    end_min = 1440 if end_time == time(0, 0) else end_time.hour * 60 + end_time.minute

    if crosses_midnight and end_min > 0 and end_min <= start_min:
        next_weekday = (weekday % 7) + 1
        return [
            ShiftWindow(
                machine_code=machine_code,
                shift_name=shift_name,
                weekday=weekday,
                start_minute=start_min,
                end_minute=1440,
            ),
            ShiftWindow(
                machine_code=machine_code,
                shift_name=f"{shift_name} (+1d)",
                weekday=next_weekday,
                start_minute=0,
                end_minute=end_min,
            ),
        ]

    if end_min <= start_min:
        raise ValueError(
            f"Shift '{shift_name}' on machine '{machine_code}' has invalid time range "
            f"{start_time.isoformat()}..{end_time.isoformat()}."
        )

    return [
        ShiftWindow(
            machine_code=machine_code,
            shift_name=shift_name,
            weekday=weekday,
            start_minute=start_min,
            end_minute=end_min,
        )
    ]


def load_site_planning_context(
    db: Session,
    *,
    company_id: uuid.UUID,
    site_id: uuid.UUID,
    horizon_start: datetime,
    horizon_end: datetime,
    order_ids: list[uuid.UUID] | None = None,
    include_downtime: bool = True,
) -> LoadedSitePlanningContext:
    """Load and completeness-check PostgreSQL data for a company/site optimization run."""
    site = db.scalar(select(Site).where(Site.id == site_id, Site.company_id == company_id))
    if site is None:
        raise NotFoundError()

    issues: list[dict[str, Any]] = []
    if order_ids is not None:
        unique_order_ids = list(dict.fromkeys(order_ids))
        if not unique_order_ids:
            issues.append(
                {
                    "code": "NO_OPEN_ORDER_LINES",
                    "message": "order_ids list is empty; at least one order is required.",
                }
            )
            raise IncompleteOptimizationDataError(tuple(issues))
        db_orders = list(
            db.scalars(
                select(OrderRow).where(
                    OrderRow.company_id == company_id,
                    OrderRow.site_id == site_id,
                    OrderRow.id.in_(unique_order_ids),
                )
            )
        )
        if len(db_orders) != len(unique_order_ids):
            raise NotFoundError()
    else:
        db_orders = list(
            db.scalars(
                select(OrderRow)
                .where(
                    OrderRow.company_id == company_id,
                    OrderRow.site_id == site_id,
                    OrderRow.status.in_(("open", "in_progress")),
                )
                .order_by(OrderRow.requested_due_at, OrderRow.order_no)
            )
        )

    if not db_orders:
        issues.append(
            {
                "code": "NO_OPEN_ORDER_LINES",
                "message": "No open or in-progress orders found for site.",
            }
        )
        raise IncompleteOptimizationDataError(tuple(issues))

    order_by_id = {o.id: o for o in db_orders}
    db_lines = list(
        db.scalars(
            select(OrderLine)
            .where(OrderLine.order_id.in_(order_by_id.keys()))
            .order_by(OrderLine.order_id, OrderLine.line_no)
        )
    )
    active_lines = [line for line in db_lines if line.quantity - line.completed_quantity > 0]
    if not active_lines:
        issues.append(
            {
                "code": "NO_OPEN_ORDER_LINES",
                "message": "Selected orders have no remaining schedulable line quantities.",
            }
        )
        raise IncompleteOptimizationDataError(tuple(issues))

    ordered_product_ids = {line.product_id for line in active_lines}
    db_products = list(
        db.scalars(
            select(Product).where(
                Product.company_id == company_id,
                Product.id.in_(ordered_product_ids),
            )
        )
    )
    product_by_id = {p.id: p for p in db_products}
    if len(product_by_id) != len(ordered_product_ids):
        raise NotFoundError()

    domain_orders: list[Order] = []
    order_line_ids_by_sched_no: dict[str, uuid.UUID] = {}
    remaining_qty_by_sched_no: dict[str, Decimal] = {}
    for line in active_lines:
        parent_order = order_by_id[line.order_id]
        prod = product_by_id[line.product_id]
        remaining = line.quantity - line.completed_quantity
        sched_no = f"{parent_order.order_no}#L{line.line_no}"
        domain_orders.append(
            Order(
                order_no=sched_no,
                site_code=site.name,
                product_code=prod.code,
                quantity=float(remaining),
                uom=prod.base_uom,
                requested_due_at_utc=parent_order.requested_due_at.astimezone(UTC),
                priority=parent_order.priority,
            )
        )
        order_line_ids_by_sched_no[sched_no] = line.id
        remaining_qty_by_sched_no[sched_no] = remaining

    domain_products = tuple(
        DomainProduct(
            product_code=p.code,
            pattern_code=p.pattern_code or p.code,
            color_code=p.color_code or "DEFAULT",
            uom=p.base_uom,
        )
        for p in sorted(db_products, key=lambda item: item.code)
    )

    # Load product routings + operations
    db_steps = list(
        db.scalars(
            select(ProductOperation)
            .where(ProductOperation.product_id.in_(ordered_product_ids))
            .order_by(ProductOperation.product_id, ProductOperation.sequence_no)
        )
    )
    steps_by_product_id: dict[uuid.UUID, list[ProductOperation]] = defaultdict(list)
    operation_ids: set[uuid.UUID] = set()
    for step in db_steps:
        steps_by_product_id[step.product_id].append(step)
        operation_ids.add(step.operation_id)

    for prod_id in sorted(ordered_product_ids, key=str):
        if not steps_by_product_id.get(prod_id):
            prod = product_by_id[prod_id]
            issues.append(
                {
                    "code": "MISSING_PRODUCT_ROUTING",
                    "product_code": prod.code,
                    "message": f"Product '{prod.code}' has no production routing steps.",
                }
            )

    op_by_id = (
        {
            op.id: op
            for op in db.scalars(
                select(Operation).where(
                    Operation.company_id == company_id,
                    Operation.id.in_(operation_ids),
                )
            )
        }
        if operation_ids
        else {}
    )

    # Load site machines & groups
    db_machines = list(
        db.scalars(
            select(Machine).where(
                Machine.company_id == company_id,
                Machine.site_id == site_id,
                Machine.is_active.is_(True),
                Machine.status != "inactive",
            )
        )
    )
    machine_by_id = {m.id: m for m in db_machines}
    machine_ids_by_code = {m.code: m.id for m in db_machines}
    group_code_by_id = {
        g.id: g.code
        for g in db.scalars(select(MachineGroup).where(MachineGroup.site_id == site_id))
    }

    # Load capabilities for active site machines
    cap_rows = (
        list(
            db.scalars(
                select(MachineCapabilityRow).where(
                    MachineCapabilityRow.machine_id.in_(machine_by_id.keys()),
                )
            )
        )
        if machine_by_id
        else []
    )
    # Index exact (machine_id, product_id, operation_id) and wildcard (machine_id, None, op_id)
    cap_lookup: dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID], MachineCapabilityRow] = {}
    for cr in cap_rows:
        if cr.operation_id is not None:
            cap_lookup[(cr.machine_id, cr.product_id, cr.operation_id)] = cr

    domain_steps: list[ProductRoutingStep] = []
    product_operation_ids_by_key: dict[tuple[str, int], uuid.UUID] = {}
    emitted_cap_keys: set[tuple[str, str, str, str]] = set()
    domain_caps: list[MachineCapability] = []
    eligible_machine_ids: set[uuid.UUID] = set()

    for prod_id in sorted(ordered_product_ids, key=lambda pid: product_by_id[pid].code):
        prod = product_by_id[prod_id]
        for step in steps_by_product_id.get(prod_id, []):
            op_obj = op_by_id.get(step.operation_id)
            if op_obj is None:
                continue
            step_group = step.machine_group_code if step.machine_group_code else "__ANY__"
            domain_steps.append(
                ProductRoutingStep(
                    product_code=prod.code,
                    sequence_no=step.sequence_no,
                    operation_code=op_obj.code,
                    machine_group=step_group,
                    fixed_setup_minutes=step.fixed_setup_minutes,
                    min_wait_minutes=step.min_wait_minutes,
                    verified=True,
                )
            )
            product_operation_ids_by_key[(prod.code, step.sequence_no)] = step.id

            matched_machines_for_step = 0
            for m_id, machine in machine_by_id.items():
                if step.machine_group_code is not None:
                    m_group = group_code_by_id.get(machine.group_id) if machine.group_id else None
                    if m_group != step.machine_group_code:
                        continue
                chosen_cap = cap_lookup.get((m_id, prod_id, op_obj.id)) or cap_lookup.get(
                    (m_id, None, op_obj.id)
                )
                if chosen_cap is None:
                    continue
                matched_machines_for_step += 1
                eligible_machine_ids.add(m_id)
                dedup_key = (machine.code, prod.code, op_obj.code, step_group)
                if dedup_key not in emitted_cap_keys:
                    emitted_cap_keys.add(dedup_key)
                    eff_rate = float(chosen_cap.rate_per_hour * chosen_cap.efficiency_factor)
                    setup_mins = max(step.fixed_setup_minutes, chosen_cap.setup_time_minutes)
                    domain_caps.append(
                        MachineCapability(
                            site_code=site.name,
                            machine_code=machine.code,
                            machine_group=step_group,
                            operation_code=op_obj.code,
                            product_code=prod.code,
                            rate_per_hour=eff_rate,
                            rate_uom=chosen_cap.rate_uom,
                            setup_minutes=setup_mins,
                            data_owner="postgres",
                            verified=True,
                        )
                    )

            if matched_machines_for_step == 0:
                issues.append(
                    {
                        "code": "MISSING_MACHINE_CAPABILITY",
                        "product_code": prod.code,
                        "operation_code": op_obj.code,
                        "machine_group": step_group,
                        "message": (
                            f"No active machine capability for product '{prod.code}', "
                            f"operation '{op_obj.code}' (group '{step_group}')."
                        ),
                    }
                )

    # Load shifts for eligible machines
    shift_rows = (
        db.execute(
            select(MachineShift, Shift)
            .join(Shift, Shift.id == MachineShift.shift_id)
            .where(
                Shift.site_id == site_id,
                MachineShift.machine_id.in_(eligible_machine_ids),
            )
        ).all()
        if eligible_machine_ids
        else []
    )
    shifts_by_machine_id: dict[uuid.UUID, list[ShiftWindow]] = defaultdict(list)
    for m_shift, shift_obj in shift_rows:
        machine = machine_by_id[m_shift.machine_id]
        windows = expand_shift_windows(
            machine_code=machine.code,
            shift_name=shift_obj.name,
            weekday=m_shift.weekday,
            start_time=shift_obj.start_time,
            end_time=shift_obj.end_time,
            crosses_midnight=shift_obj.crosses_midnight,
        )
        shifts_by_machine_id[m_shift.machine_id].extend(windows)

    domain_shifts: list[ShiftWindow] = []
    for m_id in sorted(eligible_machine_ids, key=lambda mid: machine_by_id[mid].code):
        machine = machine_by_id[m_id]
        m_windows = shifts_by_machine_id.get(m_id, [])
        if not m_windows:
            issues.append(
                {
                    "code": "MISSING_MACHINE_SHIFT",
                    "machine_code": machine.code,
                    "message": f"Eligible machine '{machine.code}' has no assigned shifts.",
                }
            )
        domain_shifts.extend(m_windows)

    if issues:
        raise IncompleteOptimizationDataError(tuple(issues))

    # Setup transitions for eligible machines
    transition_rows = list(
        db.scalars(
            select(SetupTransitionRow).where(
                SetupTransitionRow.machine_id.in_(eligible_machine_ids)
            )
        )
    )
    domain_transitions = tuple(
        SetupTransition(
            machine_code=machine_by_id[tr.machine_id].code,
            from_pattern_color=tr.from_key,
            to_pattern_color=tr.to_key,
            minutes=tr.minutes,
            verified=True,
        )
        for tr in transition_rows
    )

    # Machine calendar downtime events + site holidays
    domain_downtimes: list[DowntimeEvent] = []
    if include_downtime and eligible_machine_ids:
        cal_events = list(
            db.scalars(
                select(MachineCalendarEvent).where(
                    MachineCalendarEvent.machine_id.in_(eligible_machine_ids),
                    MachineCalendarEvent.ends_at > horizon_start,
                    MachineCalendarEvent.starts_at < horizon_end,
                )
            )
        )
        for ev in cal_events:
            domain_downtimes.append(
                DowntimeEvent(
                    machine_code=machine_by_id[ev.machine_id].code,
                    event_type=ev.event_type,
                    starts_at_utc=ev.starts_at.astimezone(UTC),
                    ends_at_utc=ev.ends_at.astimezone(UTC),
                    reason=ev.reason or ev.event_type,
                )
            )

        site_tz = ZoneInfo(site.timezone)
        start_local_date = horizon_start.astimezone(site_tz).date()
        end_local_date = horizon_end.astimezone(site_tz).date()
        holidays = list(
            db.scalars(
                select(Holiday).where(
                    Holiday.site_id == site_id,
                    Holiday.day >= start_local_date,
                    Holiday.day <= end_local_date,
                )
            )
        )
        for hol in holidays:
            day_start_local = datetime.combine(hol.day, time(0, 0), tzinfo=site_tz)
            day_end_local = day_start_local + timedelta(days=1)
            for m_id in sorted(eligible_machine_ids, key=lambda mid: machine_by_id[mid].code):
                domain_downtimes.append(
                    DowntimeEvent(
                        machine_code=machine_by_id[m_id].code,
                        event_type="planned_stop",
                        starts_at_utc=day_start_local.astimezone(UTC),
                        ends_at_utc=day_end_local.astimezone(UTC),
                        reason="holiday",
                    )
                )

    dataset = PlanningDataset(
        products=domain_products,
        machine_capabilities=tuple(domain_caps),
        product_routings=tuple(domain_steps),
        setup_transitions=domain_transitions,
        shifts=tuple(domain_shifts),
        orders=tuple(domain_orders),
        downtimes=tuple(domain_downtimes),
        is_demo_data=False,
    )
    input_snapshot: dict[str, Any] = {
        "site_id": str(site_id),
        "site_timezone": site.timezone,
        "horizon_start": horizon_start.astimezone(UTC).isoformat(),
        "horizon_end": horizon_end.astimezone(UTC).isoformat(),
        "include_downtime": include_downtime,
        "order_ids": sorted(str(oid) for oid in order_by_id),
        "order_line_count": len(domain_orders),
        "product_count": len(domain_products),
        "eligible_machine_count": len(eligible_machine_ids),
    }

    return LoadedSitePlanningContext(
        dataset=dataset,
        site_timezone=site.timezone,
        input_snapshot=input_snapshot,
        order_line_ids_by_sched_no=order_line_ids_by_sched_no,
        product_operation_ids_by_key=product_operation_ids_by_key,
        machine_ids_by_code=machine_ids_by_code,
        remaining_qty_by_sched_no=remaining_qty_by_sched_no,
    )
