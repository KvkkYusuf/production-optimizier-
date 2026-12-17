"""Schedule domain models, shared KPI/duration helpers, and invariant verification."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fractions import Fraction

from carpet_planner.calendars.machine_calendar import MachineCalendar
from carpet_planner.planning.models import (
    MachineCapability,
    Order,
    PlanningDataset,
    Product,
    ProductRoutingStep,
)


@dataclass(frozen=True)
class ScheduleConfig:
    """Configuration controlling calendar horizon, site timezone, and downtime inclusion."""

    plan_start_utc: datetime
    site_timezone: str = "Europe/Istanbul"
    horizon_days: int = 60
    include_downtime: bool = False

    def __post_init__(self) -> None:
        if self.plan_start_utc.tzinfo is None or self.plan_start_utc.utcoffset() is None:
            raise ValueError("plan_start_utc must be timezone-aware")
        if self.horizon_days <= 0:
            raise ValueError("horizon_days must be positive")


@dataclass(frozen=True)
class ScheduledOperation:
    """Single scheduled operation with setup and processing intervals."""

    order_no: str
    product_code: str
    sequence_no: int
    operation_code: str
    machine_group: str
    machine_code: str
    setup_start_minute: int
    setup_end_minute: int
    start_minute: int
    end_minute: int
    setup_start_utc: datetime
    start_utc: datetime
    end_utc: datetime
    setup_minutes: int
    processing_minutes: int


@dataclass(frozen=True)
class OrderScheduleSummary:
    """Order-level completion and lateness metrics."""

    order_no: str
    product_code: str
    priority: int
    requested_due_at_utc: datetime
    completed_at_utc: datetime
    lateness_minutes: int
    weighted_lateness_minutes: int


@dataclass(frozen=True)
class ScheduleMetrics:
    """Aggregate schedule KPIs."""

    total_orders: int
    late_orders: int
    total_lateness_minutes: int
    weighted_lateness_minutes: int
    total_setup_minutes: int
    total_processing_minutes: int
    makespan_minutes: int


@dataclass(frozen=True)
class SchedulePlan:
    """Complete candidate schedule returned by a scheduler or solver."""

    algorithm: str
    status: str
    is_demo_data: bool
    plan_start_utc: datetime
    site_timezone: str
    operations: tuple[ScheduledOperation, ...]
    order_summaries: tuple[OrderScheduleSummary, ...]
    metrics: ScheduleMetrics


def priority_weight(priority: int) -> int:
    """Convert order priority (1=most urgent..5=lowest) into lateness weight."""
    if priority < 1 or priority > 5:
        raise ValueError(f"priority must be in 1..5, got {priority}")
    return 6 - priority


def compute_processing_minutes(quantity: float, rate_per_hour: float) -> int:
    """Compute exact ceiling processing duration in minutes from quantity and hourly rate."""
    if not math.isfinite(quantity) or quantity <= 0:
        raise ValueError(f"quantity must be finite and > 0, got {quantity}")
    if not math.isfinite(rate_per_hour) or rate_per_hour <= 0:
        raise ValueError(f"rate_per_hour must be finite and > 0, got {rate_per_hour}")
    exact_minutes = (Fraction(str(quantity)) * 60) / Fraction(str(rate_per_hour))
    return math.ceil(exact_minutes)


def build_duration_override_lookup(dataset: PlanningDataset) -> dict[tuple[str, int, str], int]:
    """Index per-(order_no, sequence_no, machine_code) ML processing minute overrides."""
    lookup: dict[tuple[str, int, str], int] = {}
    for item in dataset.duration_overrides:
        if item.processing_minutes < 1:
            raise ValueError(
                f"Duration override for {item.order_no}#{item.sequence_no} on {item.machine_code} "
                f"must be >= 1, got {item.processing_minutes}."
            )
        lookup[(item.order_no, item.sequence_no, item.machine_code)] = int(item.processing_minutes)
    return lookup


def resolve_processing_minutes(
    order_no: str,
    sequence_no: int,
    machine_code: str,
    quantity: float,
    rate_per_hour: float,
    duration_overrides: Mapping[tuple[str, int, str], int] | None = None,
) -> int:
    """Return validated ML duration override when present, else standard capability minutes."""
    if duration_overrides is not None:
        override = duration_overrides.get((order_no, sequence_no, machine_code))
        if override is not None:
            if override < 1:
                raise ValueError(f"Duration override must be >= 1, got {override}")
            return override
    return compute_processing_minutes(quantity, rate_per_hour)


def compute_setup_minutes(
    machine_code: str,
    prev_pattern_color: str | None,
    curr_pattern_color: str,
    capability_setup_minutes: int,
    transition_lookup: Mapping[tuple[str, str, str], int],
) -> int:
    """Determine setup minutes using transition matrix when applicable, else capability setup."""
    if prev_pattern_color is not None:
        key = (machine_code, prev_pattern_color, curr_pattern_color)
        if key in transition_lookup:
            return transition_lookup[key]
    return capability_setup_minutes


def build_machine_calendars(
    dataset: PlanningDataset, config: ScheduleConfig
) -> dict[str, MachineCalendar]:
    """Construct a ``MachineCalendar`` for every machine in ``dataset.machine_capabilities``."""
    machine_codes = sorted({cap.machine_code for cap in dataset.machine_capabilities})
    downtimes = dataset.downtimes if config.include_downtime else ()
    return {
        machine_code: MachineCalendar.from_shifts(
            machine_code=machine_code,
            shifts=dataset.shifts,
            plan_start_utc=config.plan_start_utc,
            site_timezone=config.site_timezone,
            horizon_days=config.horizon_days,
            downtimes=downtimes,
        )
        for machine_code in machine_codes
    }


def _ceil_timedelta_minutes(delta: timedelta) -> int:
    if delta <= timedelta(0):
        return 0
    total_seconds = delta.days * 86400 + delta.seconds
    if delta.microseconds > 0:
        total_seconds += 1
    return (total_seconds + 59) // 60


def build_schedule_plan(
    dataset: PlanningDataset,
    config: ScheduleConfig,
    operations: Sequence[ScheduledOperation],
    *,
    algorithm: str,
    status: str,
) -> SchedulePlan:
    """Assemble ``OrderScheduleSummary`` and ``ScheduleMetrics`` from scheduled operations."""
    plan_start = config.plan_start_utc.astimezone(UTC)
    ops_by_order: dict[str, list[ScheduledOperation]] = defaultdict(list)
    for op in operations:
        ops_by_order[op.order_no].append(op)

    summaries: list[OrderScheduleSummary] = []
    for order in sorted(dataset.orders, key=lambda o: o.order_no):
        order_ops = ops_by_order.get(order.order_no, [])
        if not order_ops:
            raise ValueError(f"Missing scheduled operations for order '{order.order_no}'.")
        completed_at = max(op.end_utc for op in order_ops)
        lateness = _ceil_timedelta_minutes(completed_at - order.requested_due_at_utc)
        weighted = priority_weight(order.priority) * lateness
        summaries.append(
            OrderScheduleSummary(
                order_no=order.order_no,
                product_code=order.product_code,
                priority=order.priority,
                requested_due_at_utc=order.requested_due_at_utc,
                completed_at_utc=completed_at,
                lateness_minutes=lateness,
                weighted_lateness_minutes=weighted,
            )
        )

    ordered_ops = tuple(
        sorted(operations, key=lambda op: (op.setup_start_minute, op.machine_code, op.order_no))
    )
    makespan = max((op.end_minute for op in ordered_ops), default=0)
    metrics = ScheduleMetrics(
        total_orders=len(summaries),
        late_orders=sum(1 for s in summaries if s.lateness_minutes > 0),
        total_lateness_minutes=sum(s.lateness_minutes for s in summaries),
        weighted_lateness_minutes=sum(s.weighted_lateness_minutes for s in summaries),
        total_setup_minutes=sum(op.setup_minutes for op in ordered_ops),
        total_processing_minutes=sum(op.processing_minutes for op in ordered_ops),
        makespan_minutes=makespan,
    )
    return SchedulePlan(
        algorithm=algorithm,
        status=status,
        is_demo_data=dataset.is_demo_data,
        plan_start_utc=plan_start,
        site_timezone=config.site_timezone,
        operations=ordered_ops,
        order_summaries=tuple(summaries),
        metrics=metrics,
    )


def verify_schedule(
    dataset: PlanningDataset,
    plan: SchedulePlan,
    config: ScheduleConfig,
    *,
    skip_calendar_keys: frozenset[tuple[str, int]] = frozenset(),
) -> list[str]:
    """Independently verify completeness, eligibility, no-overlap, setup/durations, and precedence."""
    violations: list[str] = []

    product_by_code: dict[str, Product] = {p.product_code: p for p in dataset.products}
    order_by_no: dict[str, Order] = {o.order_no: o for o in dataset.orders}
    routings_by_product: dict[str, list[ProductRoutingStep]] = defaultdict(list)
    for step in dataset.product_routings:
        routings_by_product[step.product_code].append(step)
    for steps in routings_by_product.values():
        steps.sort(key=lambda s: s.sequence_no)

    cap_lookup: dict[tuple[str, str, str, str], MachineCapability] = {
        (c.site_code, c.machine_code, c.operation_code, c.product_code): c
        for c in dataset.machine_capabilities
    }
    transition_lookup: dict[tuple[str, str, str], int] = {
        (t.machine_code, t.from_pattern_color, t.to_pattern_color): t.minutes
        for t in dataset.setup_transitions
    }
    override_lookup = build_duration_override_lookup(dataset)
    calendars = build_machine_calendars(dataset, config)

    expected_keys: set[tuple[str, int]] = set()
    for order in dataset.orders:
        for step in routings_by_product.get(order.product_code, ()):
            expected_keys.add((order.order_no, step.sequence_no))

    seen_keys: set[tuple[str, int]] = set()
    ops_by_order: dict[str, dict[int, ScheduledOperation]] = defaultdict(dict)
    ops_by_machine: dict[str, list[ScheduledOperation]] = defaultdict(list)

    for op in plan.operations:
        op_key = (op.order_no, op.sequence_no)
        if op_key in seen_keys:
            violations.append(f"Duplicate scheduled operation {op_key}.")
        seen_keys.add(op_key)
        if op_key not in expected_keys:
            violations.append(f"Unexpected scheduled operation {op_key}.")
        ops_by_order[op.order_no][op.sequence_no] = op
        ops_by_machine[op.machine_code].append(op)

    for missing_key in sorted(expected_keys - seen_keys):
        violations.append(f"Missing scheduled operation {missing_key}.")

    for machine_code, machine_ops in sorted(ops_by_machine.items()):
        cal = calendars.get(machine_code)
        if cal is None:
            violations.append(f"Unknown machine '{machine_code}' in schedule.")
            continue

        ordered_machine_ops = sorted(
            machine_ops, key=lambda o: (o.setup_start_minute, o.end_minute)
        )
        prev_op: ScheduledOperation | None = None
        prev_pattern_color: str | None = None

        for curr_op in ordered_machine_ops:
            if prev_op is not None and curr_op.setup_start_minute < prev_op.end_minute:
                violations.append(
                    f"Overlap on {machine_code}: {prev_op.order_no}#{prev_op.sequence_no} "
                    f"ends at {prev_op.end_minute}, {curr_op.order_no}#{curr_op.sequence_no} "
                    f"starts setup at {curr_op.setup_start_minute}."
                )

            order_obj = order_by_no.get(curr_op.order_no)
            if order_obj is None:
                violations.append(f"Unknown order '{curr_op.order_no}' on {machine_code}.")
                prev_op = curr_op
                continue

            cap = cap_lookup.get(
                (
                    order_obj.site_code,
                    machine_code,
                    curr_op.operation_code,
                    curr_op.product_code,
                )
            )
            if cap is None or cap.machine_group != curr_op.machine_group:
                violations.append(
                    f"Ineligible machine '{machine_code}' for {curr_op.order_no} "
                    f"({curr_op.product_code}/{curr_op.operation_code}/{curr_op.machine_group})."
                )
            else:
                expected_proc = resolve_processing_minutes(
                    curr_op.order_no,
                    curr_op.sequence_no,
                    machine_code,
                    order_obj.quantity,
                    cap.rate_per_hour,
                    override_lookup,
                )
                if curr_op.processing_minutes != expected_proc:
                    violations.append(
                        f"Processing duration mismatch for {curr_op.order_no}#{curr_op.sequence_no}"
                        f" on {machine_code}: expected {expected_proc}, got "
                        f"{curr_op.processing_minutes}."
                    )
                curr_pc = product_by_code[curr_op.product_code].pattern_color_key
                expected_setup = compute_setup_minutes(
                    machine_code=machine_code,
                    prev_pattern_color=prev_pattern_color,
                    curr_pattern_color=curr_pc,
                    capability_setup_minutes=cap.setup_minutes,
                    transition_lookup=transition_lookup,
                )
                if curr_op.setup_minutes != expected_setup:
                    violations.append(
                        f"Setup duration mismatch for {curr_op.order_no}#{curr_op.sequence_no} "
                        f"on {machine_code}: expected {expected_setup}, got "
                        f"{curr_op.setup_minutes}."
                    )
                prev_pattern_color = curr_pc

            if not (
                0
                <= curr_op.setup_start_minute
                <= curr_op.setup_end_minute
                <= curr_op.start_minute
                < curr_op.end_minute
            ):
                violations.append(
                    f"Invalid interval ordering for {curr_op.order_no}#{curr_op.sequence_no}: "
                    f"setup=[{curr_op.setup_start_minute},{curr_op.setup_end_minute}), "
                    f"proc=[{curr_op.start_minute},{curr_op.end_minute})."
                )
            else:
                curr_op_key = (curr_op.order_no, curr_op.sequence_no)
                if curr_op_key not in skip_calendar_keys:
                    if not cal.is_working_minute(curr_op.setup_start_minute):
                        violations.append(
                            f"Setup start {curr_op.setup_start_minute} for "
                            f"{curr_op.order_no}#{curr_op.sequence_no} on {machine_code} is off-shift."
                        )
                    if not cal.is_working_minute(curr_op.start_minute):
                        violations.append(
                            f"Processing start {curr_op.start_minute} for "
                            f"{curr_op.order_no}#{curr_op.sequence_no} on {machine_code} is off-shift."
                        )
                    setup_work = cal.working_minutes_between(
                        curr_op.setup_start_minute, curr_op.setup_end_minute
                    )
                    if setup_work != curr_op.setup_minutes:
                        violations.append(
                            f"Calendar setup work mismatch for {curr_op.order_no}#"
                            f"{curr_op.sequence_no} on {machine_code}: expected "
                            f"{curr_op.setup_minutes}, got {setup_work}."
                        )
                    gap_work = cal.working_minutes_between(
                        curr_op.setup_end_minute, curr_op.start_minute
                    )
                    if gap_work != 0:
                        violations.append(
                            f"Non-zero working gap ({gap_work} min) between setup and processing "
                            f"for {curr_op.order_no}#{curr_op.sequence_no} on {machine_code}."
                        )
                    proc_work = cal.working_minutes_between(curr_op.start_minute, curr_op.end_minute)
                    if proc_work != curr_op.processing_minutes:
                        violations.append(
                            f"Calendar processing work mismatch for {curr_op.order_no}#"
                            f"{curr_op.sequence_no} on {machine_code}: expected "
                            f"{curr_op.processing_minutes}, got {proc_work}."
                        )

            prev_op = curr_op

    for order_check in dataset.orders:
        steps = routings_by_product.get(order_check.product_code, [])
        order_step_ops = ops_by_order.get(order_check.order_no, {})
        for idx in range(1, len(steps)):
            prev_step = steps[idx - 1]
            next_step = steps[idx]
            op_a = order_step_ops.get(prev_step.sequence_no)
            op_b = order_step_ops.get(next_step.sequence_no)
            if op_a is None or op_b is None:
                continue
            earliest_next = op_a.end_minute + next_step.min_wait_minutes
            if op_b.setup_start_minute < earliest_next:
                violations.append(
                    f"Precedence violation for {order_check.order_no}: "
                    f"step {next_step.sequence_no} starts at {op_b.setup_start_minute}, "
                    f"must be >= {earliest_next}."
                )

    return violations
