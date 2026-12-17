"""Deterministic Earliest-Due-Date (EDD) baseline production scheduler."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, timedelta

from carpet_planner.planning.models import (
    MachineCapability,
    Order,
    PlanningDataset,
    Product,
    ProductRoutingStep,
)
from carpet_planner.planning.schedule import (
    ScheduleConfig,
    ScheduledOperation,
    SchedulePlan,
    build_duration_override_lookup,
    build_machine_calendars,
    build_schedule_plan,
    compute_setup_minutes,
    resolve_processing_minutes,
)


@dataclass(frozen=True)
class _PendingOp:
    order: Order
    step: ProductRoutingStep
    ready_minute: int


@dataclass(frozen=True)
class _CandidateAssignment:
    machine_code: str
    setup_start: int
    setup_end: int
    proc_start: int
    proc_end: int
    setup_minutes: int
    processing_minutes: int


def schedule_edd(dataset: PlanningDataset, config: ScheduleConfig) -> SchedulePlan:
    """Build a conflict-free baseline schedule using stage-by-stage ready-aware EDD."""
    plan_start = config.plan_start_utc.astimezone(UTC)
    override_lookup = build_duration_override_lookup(dataset)
    product_by_code: dict[str, Product] = {p.product_code: p for p in dataset.products}

    routings_by_product: dict[str, list[ProductRoutingStep]] = defaultdict(list)
    for step in dataset.product_routings:
        routings_by_product[step.product_code].append(step)
    for steps in routings_by_product.values():
        steps.sort(key=lambda s: s.sequence_no)

    caps_by_key: dict[tuple[str, str, str, str], list[MachineCapability]] = defaultdict(list)
    for cap in dataset.machine_capabilities:
        caps_by_key[
            (cap.site_code, cap.product_code, cap.operation_code, cap.machine_group)
        ].append(cap)
    for cap_list in caps_by_key.values():
        cap_list.sort(key=lambda c: c.machine_code)

    transition_lookup: dict[tuple[str, str, str], int] = {
        (t.machine_code, t.from_pattern_color, t.to_pattern_color): t.minutes
        for t in dataset.setup_transitions
    }

    calendars = build_machine_calendars(dataset, config)
    machine_free_min: dict[str, int] = {m: 0 for m in calendars}
    machine_last_pc: dict[str, str | None] = {m: None for m in calendars}

    stages: dict[int, list[tuple[Order, ProductRoutingStep]]] = defaultdict(list)
    for order in dataset.orders:
        product_steps = routings_by_product.get(order.product_code, ())
        if not product_steps:
            raise ValueError(f"Product '{order.product_code}' has no routing steps.")
        for routing_step in product_steps:
            stages[routing_step.sequence_no].append((order, routing_step))

    prev_step_end_min: dict[str, int] = {o.order_no: 0 for o in dataset.orders}
    scheduled_ops: list[ScheduledOperation] = []

    for seq_no in sorted(stages):
        pending: list[_PendingOp] = [
            _PendingOp(
                order=order_item,
                step=step_item,
                ready_minute=(
                    0
                    if seq_no == 1
                    else prev_step_end_min[order_item.order_no] + step_item.min_wait_minutes
                ),
            )
            for order_item, step_item in stages[seq_no]
        ]

        while pending:
            eligible_machines: set[str] = set()
            for pend in pending:
                key = (
                    pend.order.site_code,
                    pend.order.product_code,
                    pend.step.operation_code,
                    pend.step.machine_group,
                )
                for cap_item in caps_by_key.get(key, ()):
                    eligible_machines.add(cap_item.machine_code)

            if not eligible_machines:
                raise ValueError(f"No eligible machines available for stage {seq_no}.")

            now = min(machine_free_min[m] for m in eligible_machines)
            ready_now = [p for p in pending if p.ready_minute <= now]
            if ready_now:
                chosen = min(
                    ready_now,
                    key=lambda p: (
                        p.order.requested_due_at_utc,
                        p.order.priority,
                        p.ready_minute,
                        p.order.order_no,
                    ),
                )
            else:
                chosen = min(
                    pending,
                    key=lambda p: (
                        p.ready_minute,
                        p.order.requested_due_at_utc,
                        p.order.priority,
                        p.order.order_no,
                    ),
                )
            pending.remove(chosen)

            cap_key = (
                chosen.order.site_code,
                chosen.order.product_code,
                chosen.step.operation_code,
                chosen.step.machine_group,
            )
            eligible_caps = caps_by_key.get(cap_key, [])
            if not eligible_caps:
                raise ValueError(
                    f"No machine capability for order '{chosen.order.order_no}' ({cap_key})."
                )

            curr_pc = product_by_code[chosen.order.product_code].pattern_color_key
            best: _CandidateAssignment | None = None

            for cap_cand in eligible_caps:
                cal = calendars[cap_cand.machine_code]
                setup_min = compute_setup_minutes(
                    machine_code=cap_cand.machine_code,
                    prev_pattern_color=machine_last_pc[cap_cand.machine_code],
                    curr_pattern_color=curr_pc,
                    capability_setup_minutes=cap_cand.setup_minutes,
                    transition_lookup=transition_lookup,
                )
                proc_min = resolve_processing_minutes(
                    chosen.order.order_no,
                    chosen.step.sequence_no,
                    cap_cand.machine_code,
                    chosen.order.quantity,
                    cap_cand.rate_per_hour,
                    override_lookup,
                )
                earliest = max(machine_free_min[cap_cand.machine_code], chosen.ready_minute)
                setup_start = cal.next_working_minute(earliest)
                setup_end = cal.advance_working_minutes(setup_start, setup_min)
                proc_start = cal.next_working_minute(setup_end)
                proc_end = cal.advance_working_minutes(proc_start, proc_min)

                candidate = _CandidateAssignment(
                    machine_code=cap_cand.machine_code,
                    setup_start=setup_start,
                    setup_end=setup_end,
                    proc_start=proc_start,
                    proc_end=proc_end,
                    setup_minutes=setup_min,
                    processing_minutes=proc_min,
                )
                if best is None or (
                    candidate.proc_end,
                    candidate.setup_minutes,
                    candidate.machine_code,
                ) < (best.proc_end, best.setup_minutes, best.machine_code):
                    best = candidate

            assert best is not None
            scheduled_ops.append(
                ScheduledOperation(
                    order_no=chosen.order.order_no,
                    product_code=chosen.order.product_code,
                    sequence_no=chosen.step.sequence_no,
                    operation_code=chosen.step.operation_code,
                    machine_group=chosen.step.machine_group,
                    machine_code=best.machine_code,
                    setup_start_minute=best.setup_start,
                    setup_end_minute=best.setup_end,
                    start_minute=best.proc_start,
                    end_minute=best.proc_end,
                    setup_start_utc=plan_start + timedelta(minutes=best.setup_start),
                    start_utc=plan_start + timedelta(minutes=best.proc_start),
                    end_utc=plan_start + timedelta(minutes=best.proc_end),
                    setup_minutes=best.setup_minutes,
                    processing_minutes=best.processing_minutes,
                )
            )
            machine_free_min[best.machine_code] = best.proc_end
            machine_last_pc[best.machine_code] = curr_pc
            prev_step_end_min[chosen.order.order_no] = best.proc_end

    return build_schedule_plan(
        dataset,
        config,
        scheduled_ops,
        algorithm="EDD",
        status="FEASIBLE",
    )
