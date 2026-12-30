"""Load tenant- and site-scoped PostgreSQL planning data into a pure PlanningDataset."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal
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
from carpet_planner.ml.duration_estimator import (
    RidgeDurationModel,
    evaluate_live_drift,
    resolve_local_shift_name,
)
from carpet_planner.ml.service import (
    _load_site_historical_samples,
    get_active_site_duration_model,
    load_site_shift_windows,
)
from carpet_planner.planning.models import (
    DowntimeEvent,
    MachineCapability,
    OperationDurationOverride,
    Order,
    PlanningDataset,
    ProductRoutingStep,
    SetupTransition,
    ShiftWindow,
)
from carpet_planner.planning.models import (
    Product as DomainProduct,
)
from carpet_planner.planning.schedule import compute_processing_minutes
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
    ml_duration_metadata: dict[str, Any] = field(default_factory=dict)
    ml_operation_estimates: dict[tuple[str, int, str], dict[str, float]] = field(
        default_factory=dict
    )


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
    duration_source: Literal["standard_rates", "ml_if_available"] = "standard_rates",
    ml_model_version_id: uuid.UUID | None = None,
    include_completed_lines: bool = False,
) -> LoadedSitePlanningContext:
    """Load and completeness-check PostgreSQL data for a company/site optimization run."""
    site = db.scalar(select(Site).where(Site.id == site_id, Site.company_id == company_id))
    if site is None:
        raise NotFoundError()

    issues: list[dict[str, Any]] = []
    # Engineering safety envelope, not assumed factory capacity. Reject rather than
    # silently truncate an optimization input (historical rows are not solver inputs).
    max_order_rows = 500
    max_active_lines = 500
    max_operations = 2000
    max_active_machines = 200

    def ensure_budget(actual: float, maximum: int, resource: str) -> None:
        if actual > maximum:
            raise IncompleteOptimizationDataError(({
                "code": "PLANNING_INPUT_LIMIT", "resource": resource, "limit": maximum,
                "message": f"Planning {resource} exceeds {maximum}; select a smaller scope.",
            },))

    ensure_budget((horizon_end - horizon_start).total_seconds() / 86400, 90, "horizon_days")
    if order_ids is not None:
        ensure_budget(len(order_ids), max_order_rows, "orders")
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
                .order_by(OrderRow.requested_due_at, OrderRow.order_no, OrderRow.id)
                .limit(max_order_rows + 1)
            )
        )

    ensure_budget(len(db_orders), max_order_rows, "orders")
    if not db_orders:
        issues.append(
            {
                "code": "NO_OPEN_ORDER_LINES",
                "message": "No open or in-progress orders found for site.",
            }
        )
        raise IncompleteOptimizationDataError(tuple(issues))

    order_by_id = {o.id: o for o in db_orders}
    line_stmt = select(OrderLine).where(OrderLine.order_id.in_(order_by_id.keys()))
    if not include_completed_lines:
        line_stmt = line_stmt.where(OrderLine.quantity > OrderLine.completed_quantity)
    active_lines = list(db.scalars(
        line_stmt.order_by(OrderLine.order_id, OrderLine.line_no).limit(max_active_lines + 1)
    ))
    ensure_budget(len(active_lines), max_active_lines, "order_lines")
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
        raw_remaining = line.quantity - line.completed_quantity
        remaining = raw_remaining if raw_remaining > 0 else Decimal(0)
        domain_qty = float(remaining) if remaining > 0 else float(line.quantity)
        sched_no = f"{parent_order.order_no}#L{line.line_no}"
        domain_orders.append(
            Order(
                order_no=sched_no,
                site_code=site.name,
                product_code=prod.code,
                quantity=domain_qty,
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
            .limit(max_operations + 1)
        )
    )
    ensure_budget(len(db_steps), max_operations, "routing_steps")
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
            ).limit(max_active_machines + 1)
        )
    )
    machine_by_id = {m.id: m for m in db_machines}
    machine_ids_by_code = {m.code: m.id for m in db_machines}
    group_code_by_id = {
        g.id: g.code
        for g in db.scalars(select(MachineGroup).where(MachineGroup.site_id == site_id))
    }

    ensure_budget(len(db_machines), max_active_machines, "machines")
    operation_count = sum(len(steps_by_product_id[line.product_id]) for line in active_lines)
    ensure_budget(operation_count, max_operations, "operations")
    ensure_budget(operation_count * len(db_machines), 100_000, "operation_machine_candidate_envelope")

    # Load capabilities for active site machines
    cap_rows = (
        list(
            db.scalars(
                select(MachineCapabilityRow).where(
                    MachineCapabilityRow.machine_id.in_(machine_by_id.keys()),
                    MachineCapabilityRow.operation_id.in_(operation_ids),
                ).limit(100_001)
            )
        )
        if machine_by_id
        else []
    )
    ensure_budget(len(cap_rows), 100_000, "capabilities")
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

    duration_overrides: list[OperationDurationOverride] = []
    ml_operation_estimates: dict[tuple[str, int, str], dict[str, float]] = {}
    ml_duration_metadata: dict[str, Any] = {
        "requested_mode": duration_source,
        "effective_mode": "standard_rates",
        "model_version_id": None,
        "model_version_tag": None,
        "algorithm": None,
        "baseline_mae_minutes": None,
        "ml_mae_minutes": None,
        "ml_rmse_minutes": None,
        "mae_improvement_ratio": None,
        "uncertainty_half_width_minutes": None,
        "drift_status": None,
        "drift_mae_ratio": None,
        "overridden_candidates_count": 0,
        "fallback_reason": None,
    }

    if duration_source == "ml_if_available":
        model_row = get_active_site_duration_model(
            db,
            company_id=company_id,
            site_id=site_id,
            model_version_id=ml_model_version_id,
        )
        if model_row is not None and model_row.model_beats_baseline:
            ml_model = RidgeDurationModel.from_dict(model_row.artifact_payload)
            metrics_raw = dict(model_row.metrics_summary or {})
            raw_base = metrics_raw.get("baseline_test_metrics")
            base_test: dict[str, Any] = raw_base if isinstance(raw_base, dict) else {}
            raw_ml_test = metrics_raw.get("ml_test_metrics")
            ml_test: dict[str, Any] = raw_ml_test if isinstance(raw_ml_test, dict) else {}
            val_mae_raw = metrics_raw.get("validation_mae_minutes")
            val_mae = float(val_mae_raw) if val_mae_raw is not None else None
            hist_samples = _load_site_historical_samples(db, site=site)[0]
            live_drift = evaluate_live_drift(
                ml_model,
                hist_samples,
                validation_mae_minutes=val_mae,
                trained_after_utc=model_row.trained_at,
            )
            site_shifts = load_site_shift_windows(db, site_id=site.id)
            horizon_shift_name = resolve_local_shift_name(
                horizon_start, site.timezone, site_shifts
            )
            prod_by_code = {p.code: p for p in db_products}
            steps_by_prod_code: dict[str, list[ProductRoutingStep]] = defaultdict(list)
            for ds in domain_steps:
                steps_by_prod_code[ds.product_code].append(ds)
            caps_by_cand_key: dict[tuple[str, str, str, str], list[MachineCapability]] = defaultdict(
                list
            )
            for dc in domain_caps:
                caps_by_cand_key[
                    (dc.site_code, dc.product_code, dc.operation_code, dc.machine_group)
                ].append(dc)

            for dom_order in domain_orders:
                db_prod = prod_by_code.get(dom_order.product_code)
                pattern_code = db_prod.pattern_code if db_prod is not None else None
                width_mm_val = (
                    float(db_prod.width_mm)
                    if db_prod is not None and db_prod.width_mm is not None
                    else None
                )
                for step_item in steps_by_prod_code.get(dom_order.product_code, ()):
                    cand_caps = caps_by_cand_key.get(
                        (
                            dom_order.site_code,
                            dom_order.product_code,
                            step_item.operation_code,
                            step_item.machine_group,
                        ),
                        (),
                    )
                    for cap_item in cand_caps:
                        std_proc = compute_processing_minutes(
                            dom_order.quantity, cap_item.rate_per_hour
                        )
                        std_baseline_float = (dom_order.quantity / cap_item.rate_per_hour) * 60.0
                        pred = ml_model.predict_interval(
                            machine_code=cap_item.machine_code,
                            product_code=dom_order.product_code,
                            operation_code=step_item.operation_code,
                            quantity=dom_order.quantity,
                            standard_baseline_minutes=std_baseline_float,
                            setup_minutes=0,
                            planned_start_utc=horizon_start,
                            pattern_code=pattern_code,
                            width_mm=width_mm_val,
                            shift_name=horizon_shift_name,
                        )
                        low_bound = max(1, round(std_proc * 0.25))
                        high_bound = max(1, round(std_proc * 3.0))
                        pred_int = max(1, min(high_bound, max(low_bound, math.ceil(pred.point_minutes))))
                        duration_overrides.append(
                            OperationDurationOverride(
                                order_no=dom_order.order_no,
                                sequence_no=step_item.sequence_no,
                                machine_code=cap_item.machine_code,
                                processing_minutes=pred_int,
                            )
                        )
                        ml_operation_estimates[
                            (dom_order.order_no, step_item.sequence_no, cap_item.machine_code)
                        ] = {
                            "standard_minutes": float(std_proc),
                            "predicted_minutes": float(pred_int),
                            "uncertainty_half_width_minutes": float(ml_model.uncertainty_half_width),
                        }

            ml_duration_metadata = {
                "requested_mode": duration_source,
                "effective_mode": "ml_duration_model",
                "model_version_id": str(model_row.id),
                "model_version_tag": model_row.version_tag,
                "algorithm": model_row.algorithm,
                "baseline_mae_minutes": (
                    float(base_test["mae_minutes"])
                    if base_test.get("mae_minutes") is not None
                    else None
                ),
                "ml_mae_minutes": (
                    float(ml_test["mae_minutes"])
                    if ml_test.get("mae_minutes") is not None
                    else None
                ),
                "ml_rmse_minutes": (
                    float(ml_test["rmse_minutes"])
                    if ml_test.get("rmse_minutes") is not None
                    else None
                ),
                "mae_improvement_ratio": (
                    float(metrics_raw["mae_improvement_ratio"])
                    if metrics_raw.get("mae_improvement_ratio") is not None
                    else None
                ),
                "uncertainty_half_width_minutes": float(ml_model.uncertainty_half_width),
                "drift_status": live_drift.status,
                "drift_mae_ratio": live_drift.mae_ratio,
                "overridden_candidates_count": len(duration_overrides),
                "fallback_reason": None,
            }
        else:
            ml_duration_metadata["fallback_reason"] = (
                "Tesis için aktif ve doğrulama kapısını geçmiş ML süre modeli bulunmadığından "
                "standart makine hızları kullanıldı."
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
        duration_overrides=tuple(duration_overrides),
    )
    # Preserve the normalized solver inputs (not free-form data-owner / incident text).
    snapshot_dataset = asdict(dataset)
    for key, records in list(snapshot_dataset.items()):
        if isinstance(records, (list, tuple)):
            normalized = []
            for record in records:
                row = dict(record)
                row.pop("data_owner", None)
                row.pop("reason", None)
                normalized.append(json.loads(json.dumps(row, sort_keys=True, default=str)))
            snapshot_dataset[key] = sorted(normalized, key=lambda r: json.dumps(r, sort_keys=True))
    solver_inputs = {
        "dataset": snapshot_dataset,
        "site_timezone": site.timezone,
        "horizon_start": horizon_start.astimezone(UTC).isoformat(),
        "horizon_end": horizon_end.astimezone(UTC).isoformat(),
        "include_downtime": include_downtime,
        "order_lines": sorted((key, str(value)) for key, value in order_line_ids_by_sched_no.items()),
        "product_operations": sorted((key[0], key[1], str(value)) for key, value in product_operation_ids_by_key.items()),
        "machines": sorted((key, str(value)) for key, value in machine_ids_by_code.items()),
        "quantities": sorted((key, str(value)) for key, value in remaining_qty_by_sched_no.items()),
    }
    input_digest = hashlib.sha256(json.dumps(solver_inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    input_snapshot: dict[str, Any] = {
        "solver_snapshot_version": 1,
        "solver_input_sha256": input_digest,
        "solver_inputs": solver_inputs,
        "site_id": str(site_id),
        "site_timezone": site.timezone,
        "horizon_start": horizon_start.astimezone(UTC).isoformat(),
        "horizon_end": horizon_end.astimezone(UTC).isoformat(),
        "include_downtime": include_downtime,
        "order_ids": sorted(str(oid) for oid in order_by_id),
        "order_line_count": len(domain_orders),
        "product_count": len(domain_products),
        "eligible_machine_count": len(eligible_machine_ids),
        "ml_duration": ml_duration_metadata,
    }

    return LoadedSitePlanningContext(
        dataset=dataset,
        site_timezone=site.timezone,
        input_snapshot=input_snapshot,
        order_line_ids_by_sched_no=order_line_ids_by_sched_no,
        product_operation_ids_by_key=product_operation_ids_by_key,
        machine_ids_by_code=machine_ids_by_code,
        remaining_qty_by_sched_no=remaining_qty_by_sched_no,
        ml_duration_metadata=ml_duration_metadata,
        ml_operation_estimates=ml_operation_estimates,
    )
