"""Idempotent, production-blocked synthetic pilot PostgreSQL seeder for lab environments."""

from __future__ import annotations

import os
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.db.models import (
    InventoryBalance,
    Machine,
    MachineCalendarEvent,
    MachineCapabilityRow,
    MachineGroup,
    MachineShift,
    Material,
    Operation,
    OrderLine,
    OrderRow,
    Product,
    ProductFamily,
    ProductMaterial,
    ProductOperation,
    SetupTransitionRow,
    Shift,
    Site,
)
from carpet_planner.integrations.demo_csv_loader import load_demo_dataset

_ALLOWED_DB_EVENT_TYPES = frozenset({"maintenance", "planned_stop", "breakdown", "blocked"})
_SEED_ENTITY_KEYS = (
    "product_families",
    "products",
    "operations",
    "machine_groups",
    "machines",
    "machine_capabilities",
    "product_operations",
    "setup_transitions",
    "shifts",
    "machine_shifts",
    "orders",
    "order_lines",
    "downtime_events",
    "materials",
    "product_materials",
    "inventory_balances",
)
_SYNTHETIC_MATERIALS: tuple[tuple[str, str, str], ...] = (
    ("SYN-MAT-YARN-PP", "Sentetik Polipropilen Iplik", "kg"),
    ("SYN-MAT-YARN-ACR", "Sentetik Akrilik Iplik", "kg"),
    ("SYN-MAT-LATEX", "Sentetik Lateks Kaplama", "kg"),
    ("SYN-MAT-BACKING", "Sentetik Taban Kumas", "m2"),
)


@dataclass(frozen=True)
class SyntheticSeedSummary:
    """Outcome counts returned by an idempotent synthetic pilot database seed run."""

    company_id: uuid.UUID
    site_id: uuid.UUID
    dry_run: bool
    created_counts: dict[str, int]
    existing_counts: dict[str, int]

    def to_dict(self) -> dict[str, object]:
        """Serialize summary to JSON-safe dictionary without secrets."""
        return {
            "company_id": str(self.company_id),
            "site_id": str(self.site_id),
            "dry_run": self.dry_run,
            "synthetic": True,
            "is_real_factory_data": False,
            "created_counts": dict(self.created_counts),
            "existing_counts": dict(self.existing_counts),
        }


def assert_not_production_env(app_env: str | None = None) -> None:
    """Refuse to run synthetic data seeding when APP_ENV is production."""
    resolved = (app_env if app_env is not None else os.environ.get("APP_ENV", "development"))
    if resolved.strip().lower() == "production":
        raise RuntimeError("Synthetic pilot seeding is forbidden when APP_ENV=production.")


def map_downtime_event_type(raw: str) -> str:
    """Map CSV downtime event types into DB machine_calendar_events CHECK values."""
    normalized = raw.strip().lower()
    if normalized == "planned_maintenance":
        return "maintenance"
    if normalized in _ALLOWED_DB_EVENT_TYPES:
        return normalized
    raise ValueError(f"Unsupported downtime event_type: {raw!r}")


def _minutes_to_time(minutes: int) -> time:
    if minutes == 1440:
        return time(0, 0)
    hour, minute = divmod(minutes, 60)
    return time(hour, minute)


def seed_synthetic_pilot_site(
    db: Session,
    *,
    company_id: uuid.UUID,
    site_id: uuid.UUID,
    data_dir: Path,
    dry_run: bool = False,
    app_env: str | None = None,
) -> SyntheticSeedSummary:
    """Load synthetic lab CSV data (plus synthetic BOM/inventory) into a PostgreSQL site."""
    assert_not_production_env(app_env)

    load_result = load_demo_dataset(data_dir)
    if load_result.errors or load_result.dataset is None:
        details = "; ".join(err.format_line() for err in load_result.errors)
        raise ValueError(f"Failed to load synthetic dataset from {data_dir}: {details}")
    dataset = load_result.dataset

    site = db.scalar(
        select(Site).where(Site.id == site_id, Site.company_id == company_id)
    )
    if site is None:
        raise ValueError(f"Site {site_id} not found for company {company_id}.")

    created = dict.fromkeys(_SEED_ENTITY_KEYS, 0)
    existing = dict.fromkeys(_SEED_ENTITY_KEYS, 0)

    # 1. Product families
    family_by_name: dict[str, ProductFamily] = {}
    for pattern_code in sorted({p.pattern_code for p in dataset.products}):
        fam = db.scalar(
            select(ProductFamily).where(
                ProductFamily.company_id == company_id,
                ProductFamily.name == pattern_code,
            )
        )
        if fam is None:
            fam = ProductFamily(
                company_id=company_id,
                name=pattern_code,
                description=f"Sentetik urun ailesi: {pattern_code}",
            )
            db.add(fam)
            db.flush()
            created["product_families"] += 1
        else:
            existing["product_families"] += 1
        family_by_name[pattern_code] = fam

    # 2. Products
    product_by_code: dict[str, Product] = {}
    for p in sorted(dataset.products, key=lambda item: item.product_code):
        prod = db.scalar(
            select(Product).where(
                Product.company_id == company_id,
                Product.code == p.product_code,
            )
        )
        if prod is None:
            prod = Product(
                company_id=company_id,
                family_id=family_by_name[p.pattern_code].id,
                code=p.product_code,
                name=f"Sentetik {p.pattern_code} {p.color_code}",
                base_uom=p.uom,
                pattern_code=p.pattern_code,
                color_code=p.color_code,
                width_mm=Decimal(2000),
                length_mm=Decimal(3000),
                is_active=True,
            )
            db.add(prod)
            db.flush()
            created["products"] += 1
        else:
            existing["products"] += 1
        product_by_code[p.product_code] = prod

    # 3. Operations
    op_codes = sorted(
        {c.operation_code for c in dataset.machine_capabilities}
        | {s.operation_code for s in dataset.product_routings}
    )
    op_by_code: dict[str, Operation] = {}
    for op_code in op_codes:
        op_row = db.scalar(
            select(Operation).where(
                Operation.company_id == company_id,
                Operation.code == op_code,
            )
        )
        if op_row is None:
            op_row = Operation(
                company_id=company_id,
                code=op_code,
                name=f"Sentetik Operasyon {op_code}",
                description=f"Sentetik laboratuvar operasyonu ({op_code})",
            )
            db.add(op_row)
            db.flush()
            created["operations"] += 1
        else:
            existing["operations"] += 1
        op_by_code[op_code] = op_row

    # 4. Machine groups
    group_codes = sorted({c.machine_group for c in dataset.machine_capabilities})
    group_by_code: dict[str, MachineGroup] = {}
    for grp_code in group_codes:
        grp_row = db.scalar(
            select(MachineGroup).where(
                MachineGroup.site_id == site_id,
                MachineGroup.code == grp_code,
            )
        )
        if grp_row is None:
            grp_row = MachineGroup(site_id=site_id, code=grp_code)
            db.add(grp_row)
            db.flush()
            created["machine_groups"] += 1
        else:
            existing["machine_groups"] += 1
        group_by_code[grp_code] = grp_row

    # 5. Machines
    caps_by_machine: dict[str, list[tuple[str, float, str]]] = defaultdict(list)
    for cap in dataset.machine_capabilities:
        caps_by_machine[cap.machine_code].append(
            (cap.machine_group, cap.rate_per_hour, cap.rate_uom)
        )

    machine_by_code: dict[str, Machine] = {}
    for m_code in sorted(caps_by_machine):
        entries = caps_by_machine[m_code]
        m_group = entries[0][0]
        avg_rate = round(sum(r for _, r, _ in entries) / len(entries), 2)
        cap_uom = entries[0][2]
        mach = db.scalar(
            select(Machine).where(Machine.site_id == site_id, Machine.code == m_code)
        )
        if mach is None:
            mach = Machine(
                company_id=company_id,
                site_id=site_id,
                group_id=group_by_code[m_group].id,
                code=m_code,
                name=f"Sentetik {m_group} Makinesi {m_code}",
                machine_type=m_group,
                capacity_per_hour=Decimal(str(avg_rate)),
                capacity_uom=cap_uom,
                status="available",
                is_active=True,
            )
            db.add(mach)
            db.flush()
            created["machines"] += 1
        else:
            existing["machines"] += 1
        machine_by_code[m_code] = mach

    # 6. Machine capabilities
    for cap in dataset.machine_capabilities:
        m_id = machine_by_code[cap.machine_code].id
        p_id = product_by_code[cap.product_code].id
        op_id = op_by_code[cap.operation_code].id
        existing_cap = db.scalar(
            select(MachineCapabilityRow).where(
                MachineCapabilityRow.machine_id == m_id,
                MachineCapabilityRow.product_id == p_id,
                MachineCapabilityRow.operation_id == op_id,
                MachineCapabilityRow.valid_from.is_(None),
            )
        )
        if existing_cap is None:
            db.add(
                MachineCapabilityRow(
                    machine_id=m_id,
                    product_id=p_id,
                    operation_id=op_id,
                    rate_per_hour=Decimal(str(cap.rate_per_hour)),
                    rate_uom=cap.rate_uom,
                    setup_time_minutes=cap.setup_minutes,
                    efficiency_factor=Decimal("1.0"),
                    valid_from=None,
                    valid_to=None,
                )
            )
            created["machine_capabilities"] += 1
        else:
            existing["machine_capabilities"] += 1

    # 7. Product routing operations
    for step in dataset.product_routings:
        p_id = product_by_code[step.product_code].id
        op_id = op_by_code[step.operation_code].id
        existing_step = db.scalar(
            select(ProductOperation).where(
                ProductOperation.product_id == p_id,
                ProductOperation.sequence_no == step.sequence_no,
            )
        )
        if existing_step is None:
            db.add(
                ProductOperation(
                    product_id=p_id,
                    operation_id=op_id,
                    sequence_no=step.sequence_no,
                    machine_group_code=step.machine_group,
                    fixed_setup_minutes=step.fixed_setup_minutes,
                    min_wait_minutes=step.min_wait_minutes,
                )
            )
            created["product_operations"] += 1
        else:
            existing["product_operations"] += 1

    # 8. Setup transitions
    for tr in dataset.setup_transitions:
        m_id = machine_by_code[tr.machine_code].id
        existing_tr = db.scalar(
            select(SetupTransitionRow).where(
                SetupTransitionRow.machine_id == m_id,
                SetupTransitionRow.from_key == tr.from_pattern_color,
                SetupTransitionRow.to_key == tr.to_pattern_color,
            )
        )
        if existing_tr is None:
            db.add(
                SetupTransitionRow(
                    machine_id=m_id,
                    from_key=tr.from_pattern_color,
                    to_key=tr.to_pattern_color,
                    minutes=tr.minutes,
                )
            )
            created["setup_transitions"] += 1
        else:
            existing["setup_transitions"] += 1

    # 9. Shifts & machine shifts
    shift_by_name: dict[str, Shift] = {}
    unique_shifts: dict[str, tuple[int, int]] = {}
    for sw in dataset.shifts:
        unique_shifts.setdefault(sw.shift_name, (sw.start_minute, sw.end_minute))

    for shift_name in sorted(unique_shifts):
        start_min, end_min = unique_shifts[shift_name]
        shift_row = db.scalar(
            select(Shift).where(Shift.site_id == site_id, Shift.name == shift_name)
        )
        if shift_row is None:
            shift_row = Shift(
                site_id=site_id,
                name=shift_name,
                start_time=_minutes_to_time(start_min),
                end_time=_minutes_to_time(end_min),
                crosses_midnight=False,
            )
            db.add(shift_row)
            db.flush()
            created["shifts"] += 1
        else:
            existing["shifts"] += 1
        shift_by_name[shift_name] = shift_row

    for sw in dataset.shifts:
        m_id = machine_by_code[sw.machine_code].id
        s_id = shift_by_name[sw.shift_name].id
        existing_ms = db.scalar(
            select(MachineShift).where(
                MachineShift.machine_id == m_id,
                MachineShift.shift_id == s_id,
                MachineShift.weekday == sw.weekday,
            )
        )
        if existing_ms is None:
            db.add(MachineShift(machine_id=m_id, shift_id=s_id, weekday=sw.weekday))
            created["machine_shifts"] += 1
        else:
            existing["machine_shifts"] += 1

    # 10. Orders & order lines
    for idx, ord_item in enumerate(dataset.orders):
        order_row = db.scalar(
            select(OrderRow).where(
                OrderRow.site_id == site_id,
                OrderRow.order_no == ord_item.order_no,
            )
        )
        if order_row is None:
            order_row = OrderRow(
                company_id=company_id,
                site_id=site_id,
                order_no=ord_item.order_no,
                customer_name=f"Sentetik Musteri {(idx % 6) + 1}",
                order_date=date(2026, 12, 20),
                requested_due_at=ord_item.requested_due_at_utc,
                priority=ord_item.priority,
                status="open",
            )
            db.add(order_row)
            db.flush()
            created["orders"] += 1
        else:
            existing["orders"] += 1

        existing_line = db.scalar(
            select(OrderLine).where(
                OrderLine.order_id == order_row.id,
                OrderLine.line_no == 1,
            )
        )
        if existing_line is None:
            db.add(
                OrderLine(
                    order_id=order_row.id,
                    line_no=1,
                    product_id=product_by_code[ord_item.product_code].id,
                    quantity=Decimal(str(ord_item.quantity)),
                    completed_quantity=Decimal(0),
                )
            )
            created["order_lines"] += 1
        else:
            existing["order_lines"] += 1

    # 11. Machine calendar downtime events
    for ev in dataset.downtimes:
        m_id = machine_by_code[ev.machine_code].id
        db_event_type = map_downtime_event_type(ev.event_type)
        existing_ev = db.scalar(
            select(MachineCalendarEvent).where(
                MachineCalendarEvent.machine_id == m_id,
                MachineCalendarEvent.event_type == db_event_type,
                MachineCalendarEvent.starts_at == ev.starts_at_utc,
                MachineCalendarEvent.ends_at == ev.ends_at_utc,
            )
        )
        if existing_ev is None:
            db.add(
                MachineCalendarEvent(
                    machine_id=m_id,
                    event_type=db_event_type,
                    starts_at=ev.starts_at_utc,
                    ends_at=ev.ends_at_utc,
                    reason=ev.reason,
                )
            )
            created["downtime_events"] += 1
        else:
            existing["downtime_events"] += 1

    # 12. Synthetic BOM materials, product BOM lines & opening inventory balances
    material_by_code: dict[str, Material] = {}
    for mat_code, mat_name, mat_uom in _SYNTHETIC_MATERIALS:
        mat_row = db.scalar(
            select(Material).where(
                Material.company_id == company_id,
                Material.code == mat_code,
            )
        )
        if mat_row is None:
            mat_row = Material(
                company_id=company_id,
                code=mat_code,
                name=mat_name,
                base_uom=mat_uom,
                is_active=True,
            )
            db.add(mat_row)
            db.flush()
            created["materials"] += 1
        else:
            existing["materials"] += 1
        material_by_code[mat_code] = mat_row

    for p in sorted(dataset.products, key=lambda item: item.product_code):
        p_id = product_by_code[p.product_code].id
        yarn_code = "SYN-MAT-YARN-ACR" if p.pattern_code == "AKRILIK" else "SYN-MAT-YARN-PP"
        yarn_qty = Decimal("1.800000") if p.pattern_code == "AKRILIK" else Decimal("1.600000")
        bom_specs = (
            (yarn_code, yarn_qty),
            ("SYN-MAT-LATEX", Decimal("0.450000")),
            ("SYN-MAT-BACKING", Decimal("1.020000")),
        )
        for mat_code, qty_per_unit in bom_specs:
            mat_id = material_by_code[mat_code].id
            existing_bom = db.scalar(
                select(ProductMaterial).where(
                    ProductMaterial.product_id == p_id,
                    ProductMaterial.material_id == mat_id,
                )
            )
            if existing_bom is None:
                db.add(
                    ProductMaterial(
                        product_id=p_id,
                        material_id=mat_id,
                        quantity_per_base_unit=qty_per_unit,
                        scrap_factor=Decimal("0.03000"),
                    )
                )
                created["product_materials"] += 1
            else:
                existing["product_materials"] += 1

    for mat_row in material_by_code.values():
        existing_bal = db.scalar(
            select(InventoryBalance).where(
                InventoryBalance.site_id == site_id,
                InventoryBalance.material_id == mat_row.id,
            )
        )
        if existing_bal is None:
            db.add(
                InventoryBalance(
                    site_id=site_id,
                    material_id=mat_row.id,
                    on_hand=Decimal(25000),
                    reserved=Decimal(0),
                )
            )
            created["inventory_balances"] += 1
        else:
            existing["inventory_balances"] += 1

    if not dry_run:
        record_audit_event(
            db,
            company_id=company_id,
            user_id=None,
            entity_type="site",
            entity_id=site_id,
            action="synthetic_lab_seed",
            new_values={
                "synthetic": True,
                "is_real_factory_data": False,
                "data_dir": data_dir.as_posix(),
                "created_counts": created,
            },
        )
        db.commit()
    else:
        db.rollback()

    return SyntheticSeedSummary(
        company_id=company_id,
        site_id=site_id,
        dry_run=dry_run,
        created_counts=created,
        existing_counts=existing,
    )
