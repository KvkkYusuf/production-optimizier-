"""Event-driven breakdown rescheduling keeping completed and in-progress work controlled."""

from __future__ import annotations

import math
import time
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Literal

from ortools.sat.python import cp_model

from carpet_planner.calendars.machine_calendar import MachineCalendar
from carpet_planner.optimization.cpsat_scheduler import (
    _build_calendar_tables,
    _link_working_to_wall_clock,
)
from carpet_planner.planning.kpi import PlanKpiReport, compute_plan_kpis
from carpet_planner.planning.models import (
    DowntimeEvent,
    MachineCapability,
    OperationDurationOverride,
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
    priority_weight,
    resolve_processing_minutes,
    verify_schedule,
)

ChangeStatus = Literal[
    "completed",
    "in_progress_locked",
    "in_progress_paused",
    "unchanged",
    "shifted",
    "reassigned",
    "added",
]


@dataclass(frozen=True)
class OperationProgress:
    """Measured shop-floor progress for a planned operation at reschedule time."""

    status: Literal["completed", "in_progress", "not_started"]
    completed_quantity: float | None = None
    total_quantity: float | None = None
    actual_end_utc: datetime | None = None


@dataclass(frozen=True)
class RescheduleCostRates:
    """Explicit user-supplied unit cost rates for quantifying reschedule impact."""

    lateness_penalty_per_hour: float | None = None
    setup_cost_per_hour: float | None = None
    reassignment_cost_per_op: float | None = None
    currency: str = "TRY"

    def __post_init__(self) -> None:
        clean_currency = self.currency.strip().upper()
        if not (3 <= len(clean_currency) <= 8):
            raise ValueError("currency must be 3..8 characters")
        object.__setattr__(self, "currency", clean_currency)
        for field_name, val in (
            ("lateness_penalty_per_hour", self.lateness_penalty_per_hour),
            ("setup_cost_per_hour", self.setup_cost_per_hour),
            ("reassignment_cost_per_op", self.reassignment_cost_per_op),
        ):
            if val is not None and (not math.isfinite(val) or val < 0):
                raise ValueError(f"{field_name} must be finite and >= 0")


@dataclass(frozen=True)
class RescheduleCostImpact:
    """Time, lateness, disruption, and optional rate-based cost deltas across a reschedule."""

    late_orders_delta: int
    total_lateness_delta_minutes: int
    weighted_lateness_delta_minutes: int
    setup_delta_minutes: int
    makespan_delta_minutes: int
    reassigned_operations_count: int
    shifted_operations_count: int
    added_operations_count: int
    currency: str
    lateness_cost_delta: float | None
    setup_cost_delta: float | None
    reassignment_cost: float | None
    total_estimated_cost_delta: float | None
    cost_basis_note: str


def compute_reschedule_cost_impact(
    *,
    original_kpi: PlanKpiReport,
    rescheduled_kpi: PlanKpiReport,
    reassigned_count: int,
    shifted_count: int,
    added_count: int,
    cost_rates: RescheduleCostRates | None = None,
) -> RescheduleCostImpact:
    """Compute delay/disruption deltas and monetary impact only for supplied unit rates."""
    late_orders_delta = rescheduled_kpi.late_orders - original_kpi.late_orders
    total_lateness_delta = (
        rescheduled_kpi.total_lateness_minutes - original_kpi.total_lateness_minutes
    )
    weighted_lateness_delta = (
        rescheduled_kpi.weighted_lateness_minutes - original_kpi.weighted_lateness_minutes
    )
    setup_delta = rescheduled_kpi.total_setup_minutes - original_kpi.total_setup_minutes
    makespan_delta = rescheduled_kpi.makespan_minutes - original_kpi.makespan_minutes

    currency = cost_rates.currency if cost_rates is not None else "TRY"
    lateness_cost: float | None = None
    setup_cost: float | None = None
    reassignment_cost: float | None = None
    total_cost: float | None = None

    if cost_rates is not None:
        parts: list[float] = []
        if cost_rates.lateness_penalty_per_hour is not None:
            lateness_cost = round(
                (total_lateness_delta / 60.0) * cost_rates.lateness_penalty_per_hour, 2
            )
            parts.append(lateness_cost)
        if cost_rates.setup_cost_per_hour is not None:
            setup_cost = round((setup_delta / 60.0) * cost_rates.setup_cost_per_hour, 2)
            parts.append(setup_cost)
        if cost_rates.reassignment_cost_per_op is not None:
            reassignment_cost = round(
                reassigned_count * cost_rates.reassignment_cost_per_op, 2
            )
            parts.append(reassignment_cost)
        if parts:
            total_cost = round(sum(parts), 2)

    if total_cost is None:
        note = (
            "Birim maliyet oranları girilmediği için yalnızca süre ve gecikme farkları gösterilir; "
            "tahmini parasal maliyet üretilmedi."
        )
    else:
        supplied_labels: list[str] = []
        if lateness_cost is not None:
            supplied_labels.append("gecikme")
        if setup_cost is not None:
            supplied_labels.append("hazırlık")
        if reassignment_cost is not None:
            supplied_labels.append("makine değişimi")
        note = f"Kullanıcı birim oranlarıyla hesaplandı ({', '.join(supplied_labels)})."

    return RescheduleCostImpact(
        late_orders_delta=late_orders_delta,
        total_lateness_delta_minutes=total_lateness_delta,
        weighted_lateness_delta_minutes=weighted_lateness_delta,
        setup_delta_minutes=setup_delta,
        makespan_delta_minutes=makespan_delta,
        reassigned_operations_count=reassigned_count,
        shifted_operations_count=shifted_count,
        added_operations_count=added_count,
        currency=currency,
        lateness_cost_delta=lateness_cost,
        setup_cost_delta=setup_cost,
        reassignment_cost=reassignment_cost,
        total_estimated_cost_delta=total_cost,
        cost_basis_note=note,
    )


@dataclass(frozen=True)
class RescheduleConfig:
    """Configuration for dynamic rescheduling after a downtime/breakdown event."""

    event_time_utc: datetime
    max_time_seconds: float = 6.0
    num_workers: int = 8
    deviation_weight: int = 10
    cost_rates: RescheduleCostRates | None = None

    def __post_init__(self) -> None:
        if self.event_time_utc.tzinfo is None or self.event_time_utc.utcoffset() is None:
            raise ValueError("event_time_utc must be timezone-aware")
        if not math.isfinite(self.max_time_seconds) or self.max_time_seconds <= 0:
            raise ValueError("max_time_seconds must be positive")
        if self.num_workers < 1:
            raise ValueError("num_workers must be >= 1")
        if self.deviation_weight < 0:
            raise ValueError("deviation_weight must be >= 0")


@dataclass(frozen=True)
class OperationChange:
    """Before/after diff for a single operation across a reschedule event."""

    order_no: str
    sequence_no: int
    operation_code: str
    status: ChangeStatus
    old_machine_code: str
    new_machine_code: str
    old_start_utc: datetime
    new_start_utc: datetime
    old_end_utc: datetime
    new_end_utc: datetime
    start_shift_minutes: int
    end_shift_minutes: int
    remaining_minutes: int = 0


@dataclass(frozen=True)
class RescheduleResult:
    """Full outcome of rescheduling remaining work around downtime events."""

    event_time_utc: datetime
    downtimes_applied: tuple[DowntimeEvent, ...]
    status: str
    solve_time_seconds: float
    original_plan: SchedulePlan
    rescheduled_plan: SchedulePlan | None
    original_kpi: PlanKpiReport
    rescheduled_kpi: PlanKpiReport | None
    changes: tuple[OperationChange, ...]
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
    added_count: int = 0
    cost_impact: RescheduleCostImpact | None = None


@dataclass(frozen=True)
class _ResidualCandidate:
    op_idx: int
    machine_code: str
    cap: MachineCapability
    proc_min: int
    x: cp_model.IntVar
    ws: cp_model.IntVar
    we: cp_model.IntVar
    dur: cp_model.IntVar | int


def _reschedule_remaining_edd(
    dataset: PlanningDataset,
    config_dt: ScheduleConfig,
    event_minute: int,
    frozen_ops: list[ScheduledOperation],
    unstarted_ops: list[ScheduledOperation],
    calendars_dt: dict[str, MachineCalendar],
    product_by_code: dict[str, Product],
    order_by_no: dict[str, Order],
    routings_by_product: dict[str, list[ProductRoutingStep]],
    caps_by_key: dict[tuple[str, str, str, str], list[MachineCapability]],
    transition_lookup: dict[tuple[str, str, str], int],
    machine_avail_min: dict[str, int],
    frozen_last_pc: dict[str, str | None],
) -> SchedulePlan:
    plan_start = config_dt.plan_start_utc.astimezone(UTC)
    override_lookup = build_duration_override_lookup(dataset)
    all_ops = list(frozen_ops)
    machine_free = dict(machine_avail_min)
    machine_last_pc = dict(frozen_last_pc)

    prev_step_end_min: dict[str, int] = {o.order_no: 0 for o in dataset.orders}
    for fop in sorted(frozen_ops, key=lambda o: o.sequence_no):
        prev_step_end_min[fop.order_no] = fop.end_minute

    step_by_key: dict[tuple[str, int], ProductRoutingStep] = {
        (step.product_code, step.sequence_no): step
        for steps in routings_by_product.values()
        for step in steps
    }

    stages: dict[int, list[tuple[Order, ProductRoutingStep]]] = defaultdict(list)
    for uop in unstarted_ops:
        order_obj = order_by_no[uop.order_no]
        step_obj = step_by_key[(uop.product_code, uop.sequence_no)]
        stages[uop.sequence_no].append((order_obj, step_obj))

    for seq_no in sorted(stages):
        pending = [
            (
                order_obj,
                step_obj,
                max(
                    event_minute,
                    (
                        0
                        if seq_no == 1
                        else prev_step_end_min[order_obj.order_no] + step_obj.min_wait_minutes
                    ),
                ),
            )
            for order_obj, step_obj in stages[seq_no]
        ]

        while pending:
            eligible_machines = {
                cap_item.machine_code
                for order_obj, step_obj, _ in pending
                for cap_item in caps_by_key[
                    (
                        order_obj.site_code,
                        order_obj.product_code,
                        step_obj.operation_code,
                        step_obj.machine_group,
                    )
                ]
            }
            now = min(machine_free[m] for m in eligible_machines)
            ready_now = [item for item in pending if item[2] <= now]
            if ready_now:
                chosen = min(
                    ready_now,
                    key=lambda item: (
                        item[0].requested_due_at_utc,
                        item[0].priority,
                        item[2],
                        item[0].order_no,
                    ),
                )
            else:
                chosen = min(
                    pending,
                    key=lambda item: (
                        item[2],
                        item[0].requested_due_at_utc,
                        item[0].priority,
                        item[0].order_no,
                    ),
                )
            pending.remove(chosen)
            order_c, step_c, ready_min = chosen
            curr_pc = product_by_code[order_c.product_code].pattern_color_key

            best_cand: tuple[int, int, str, int, int, int, int] | None = None
            for cap_cand in caps_by_key[
                (
                    order_c.site_code,
                    order_c.product_code,
                    step_c.operation_code,
                    step_c.machine_group,
                )
            ]:
                cal = calendars_dt[cap_cand.machine_code]
                sm = compute_setup_minutes(
                    cap_cand.machine_code,
                    machine_last_pc[cap_cand.machine_code],
                    curr_pc,
                    cap_cand.setup_minutes,
                    transition_lookup,
                )
                pm = resolve_processing_minutes(
                    order_c.order_no,
                    step_c.sequence_no,
                    cap_cand.machine_code,
                    order_c.quantity,
                    cap_cand.rate_per_hour,
                    override_lookup,
                )
                earliest = max(machine_free[cap_cand.machine_code], ready_min)
                ss = cal.next_working_minute(earliest)
                se = cal.advance_working_minutes(ss, sm)
                ps = cal.next_working_minute(se)
                pe = cal.advance_working_minutes(ps, pm)
                cand_tuple = (pe, sm, cap_cand.machine_code, ss, se, ps, pm)
                if best_cand is None or cand_tuple[:3] < best_cand[:3]:
                    best_cand = cand_tuple

            assert best_cand is not None
            pe, sm, mc, ss, se, ps, pm = best_cand
            all_ops.append(
                ScheduledOperation(
                    order_no=order_c.order_no,
                    product_code=order_c.product_code,
                    sequence_no=step_c.sequence_no,
                    operation_code=step_c.operation_code,
                    machine_group=step_c.machine_group,
                    machine_code=mc,
                    setup_start_minute=ss,
                    setup_end_minute=se,
                    start_minute=ps,
                    end_minute=pe,
                    setup_start_utc=plan_start + timedelta(minutes=ss),
                    start_utc=plan_start + timedelta(minutes=ps),
                    end_utc=plan_start + timedelta(minutes=pe),
                    setup_minutes=sm,
                    processing_minutes=pm,
                )
            )
            machine_free[mc] = pe
            machine_last_pc[mc] = curr_pc
            prev_step_end_min[order_c.order_no] = pe

    return build_schedule_plan(
        dataset, config_dt, all_ops, algorithm="CP-SAT-RESCHEDULE", status="FEASIBLE"
    )


def _solve_residual_cpsat(
    dataset: PlanningDataset,
    config_dt: ScheduleConfig,
    reschedule_config: RescheduleConfig,
    event_minute: int,
    frozen_ops: list[ScheduledOperation],
    unstarted_ops: list[ScheduledOperation],
    edd_residual_plan: SchedulePlan,
    product_by_code: dict[str, Product],
    order_by_no: dict[str, Order],
    routings_by_product: dict[str, list[ProductRoutingStep]],
    caps_by_key: dict[tuple[str, str, str, str], list[MachineCapability]],
    transition_lookup: dict[tuple[str, str, str], int],
    transition_machines: set[str],
    machine_avail_min: dict[str, int],
    frozen_last_pc: dict[str, str | None],
    added_keys: set[tuple[str, int]],
) -> tuple[str, SchedulePlan | None, float]:
    start_clock = time.perf_counter()
    plan_start = config_dt.plan_start_utc.astimezone(UTC)
    override_lookup = build_duration_override_lookup(dataset)

    edd_days = math.ceil(edd_residual_plan.metrics.makespan_minutes / 1440)
    tight_days = max(1, min(config_dt.horizon_days, edd_days + 7))
    tight_config = ScheduleConfig(
        plan_start_utc=plan_start,
        site_timezone=config_dt.site_timezone,
        horizon_days=tight_days,
        include_downtime=True,
    )
    calendars_dt = build_machine_calendars(dataset, tight_config)
    tables_by_machine = {m: _build_calendar_tables(cal) for m, cal in calendars_dt.items()}
    horizon_minutes = tight_days * 1440

    step_by_key: dict[tuple[str, int], ProductRoutingStep] = {
        (step.product_code, step.sequence_no): step
        for steps in routings_by_product.values()
        for step in steps
    }

    frozen_by_key = {(op.order_no, op.sequence_no): op for op in frozen_ops}
    ordered_unstarted = sorted(unstarted_ops, key=lambda op: (op.order_no, op.sequence_no))
    unstarted_idx_by_key = {
        (op.order_no, op.sequence_no): idx for idx, op in enumerate(ordered_unstarted)
    }

    model = cp_model.CpModel()
    op_setup_start = [
        model.new_int_var(event_minute, horizon_minutes, f"res_ss_{idx}")
        for idx in range(len(ordered_unstarted))
    ]
    op_end = [
        model.new_int_var(event_minute, horizon_minutes, f"res_end_{idx}")
        for idx in range(len(ordered_unstarted))
    ]

    candidates_by_op: list[list[_ResidualCandidate]] = [[] for _ in range(len(ordered_unstarted))]
    candidates_by_machine: dict[str, list[_ResidualCandidate]] = defaultdict(list)

    for op_idx, orig_op in enumerate(ordered_unstarted):
        order_obj = order_by_no[orig_op.order_no]
        step_obj = step_by_key[(orig_op.product_code, orig_op.sequence_no)]
        cap_key = (
            order_obj.site_code,
            order_obj.product_code,
            step_obj.operation_code,
            step_obj.machine_group,
        )
        curr_pc = product_by_code[order_obj.product_code].pattern_color_key

        for cap_item in caps_by_key.get(cap_key, []):
            m_code = cap_item.machine_code
            cal = calendars_dt[m_code]
            tables = tables_by_machine[m_code]
            if tables.total_work <= 0:
                continue

            ws_min = cal.working_minutes_between(0, machine_avail_min[m_code])
            proc_min = resolve_processing_minutes(
                order_obj.order_no,
                orig_op.sequence_no,
                m_code,
                order_obj.quantity,
                cap_item.rate_per_hour,
                override_lookup,
            )
            first_setup = compute_setup_minutes(
                m_code,
                frozen_last_pc[m_code],
                curr_pc,
                cap_item.setup_minutes,
                transition_lookup,
            )

            if m_code in transition_machines:
                possible_setups = [first_setup]
                for other_op in ordered_unstarted:
                    other_order = order_by_no[other_op.order_no]
                    other_step = step_by_key[(other_op.product_code, other_op.sequence_no)]
                    other_key = (
                        other_order.site_code,
                        other_order.product_code,
                        other_step.operation_code,
                        other_step.machine_group,
                    )
                    if any(c.machine_code == m_code for c in caps_by_key.get(other_key, ())):
                        prev_pc = product_by_code[other_order.product_code].pattern_color_key
                        if (m_code, prev_pc, curr_pc) in transition_lookup:
                            possible_setups.append(transition_lookup[(m_code, prev_pc, curr_pc)])
                min_setup = min(possible_setups)
                max_setup = max(possible_setups)
            else:
                min_setup = first_setup
                max_setup = first_setup

            min_dur = min_setup + proc_min
            max_dur = max_setup + proc_min
            max_ws = tables.total_work - min_dur
            if ws_min > max_ws:
                continue

            x_var = model.new_bool_var(f"rx_{op_idx}_{m_code}")
            ws_var = model.new_int_var(ws_min, max_ws, f"rws_{op_idx}_{m_code}")
            we_var = model.new_int_var(ws_min + min_dur, tables.total_work, f"rwe_{op_idx}_{m_code}")
            if min_dur == max_dur:
                dur_var: cp_model.IntVar | int = min_dur
            else:
                dur_var = model.new_int_var(
                    min_dur, min(max_dur, tables.total_work - ws_min), f"rdur_{op_idx}_{m_code}"
                )

            _link_working_to_wall_clock(
                model,
                tables,
                ws_var,
                we_var,
                op_setup_start[op_idx],
                op_end[op_idx],
                x_var,
                prefix=f"res{op_idx}_{m_code}",
            )

            cand = _ResidualCandidate(
                op_idx=op_idx,
                machine_code=m_code,
                cap=cap_item,
                proc_min=proc_min,
                x=x_var,
                ws=ws_var,
                we=we_var,
                dur=dur_var,
            )
            candidates_by_op[op_idx].append(cand)
            candidates_by_machine[m_code].append(cand)

        if not candidates_by_op[op_idx]:
            return "INFEASIBLE", None, time.perf_counter() - start_clock

        model.add_exactly_one([c.x for c in candidates_by_op[op_idx]])

    circuit_arcs_by_machine: dict[
        str,
        tuple[
            cp_model.IntVar,
            dict[tuple[int | None, int | None], cp_model.IntVar],
        ],
    ] = {}

    for m_code, machine_cands in candidates_by_machine.items():
        intervals = [
            model.new_optional_interval_var(
                cand.ws, cand.dur, cand.we, cand.x, f"riv_{cand.op_idx}_{m_code}"
            )
            for cand in machine_cands
        ]
        model.add_no_overlap(intervals)

        if m_code in transition_machines:
            idle_var = model.new_bool_var(f"ridle_{m_code}")
            arcs: list[tuple[int, int, cp_model.LiteralT]] = [(0, 0, idle_var)]
            arc_lits: dict[tuple[int | None, int | None], cp_model.IntVar] = {}

            for local_i, cand_i in enumerate(machine_cands):
                node_i = local_i + 1
                first_lit = model.new_bool_var(f"rfirst_{m_code}_{cand_i.op_idx}")
                last_lit = model.new_bool_var(f"rlast_{m_code}_{cand_i.op_idx}")
                arcs.append((0, node_i, first_lit))
                arcs.append((node_i, 0, last_lit))
                arcs.append((node_i, node_i, cand_i.x.Not()))

                pc_i = product_by_code[ordered_unstarted[cand_i.op_idx].product_code].pattern_color_key
                first_setup = compute_setup_minutes(
                    m_code,
                    frozen_last_pc[m_code],
                    pc_i,
                    cand_i.cap.setup_minutes,
                    transition_lookup,
                )
                first_dur = first_setup + cand_i.proc_min
                model.add(cand_i.dur == first_dur).only_enforce_if(first_lit)
                model.add(cand_i.we == cand_i.ws + first_dur).only_enforce_if(first_lit)
                arc_lits[(None, cand_i.op_idx)] = first_lit
                arc_lits[(cand_i.op_idx, None)] = last_lit

            for local_i, cand_i in enumerate(machine_cands):
                node_i = local_i + 1
                pc_i = product_by_code[ordered_unstarted[cand_i.op_idx].product_code].pattern_color_key
                for local_j, cand_j in enumerate(machine_cands):
                    if local_i == local_j:
                        continue
                    node_j = local_j + 1
                    pc_j = product_by_code[
                        ordered_unstarted[cand_j.op_idx].product_code
                    ].pattern_color_key
                    setup_ij = compute_setup_minutes(
                        m_code,
                        pc_i,
                        pc_j,
                        cand_j.cap.setup_minutes,
                        transition_lookup,
                    )
                    dur_ij = setup_ij + cand_j.proc_min
                    arc_lit = model.new_bool_var(f"rarc_{m_code}_{cand_i.op_idx}_{cand_j.op_idx}")
                    arcs.append((node_i, node_j, arc_lit))
                    model.add(cand_j.ws >= cand_i.we).only_enforce_if(arc_lit)
                    model.add(cand_j.dur == dur_ij).only_enforce_if(arc_lit)
                    model.add(cand_j.we == cand_j.ws + dur_ij).only_enforce_if(arc_lit)
                    arc_lits[(cand_i.op_idx, cand_j.op_idx)] = arc_lit

            model.add_circuit(arcs)
            circuit_arcs_by_machine[m_code] = (idle_var, arc_lits)
        else:
            for cand in machine_cands:
                model.add(cand.we == cand.ws + cand.dur).only_enforce_if(cand.x)

    # Precedence across frozen->unstarted and unstarted->unstarted boundaries
    for order_obj in dataset.orders:
        steps = routings_by_product[order_obj.product_code]
        for idx in range(1, len(steps)):
            prev_key = (order_obj.order_no, steps[idx - 1].sequence_no)
            next_key = (order_obj.order_no, steps[idx].sequence_no)
            if next_key not in unstarted_idx_by_key:
                continue
            next_idx = unstarted_idx_by_key[next_key]
            wait_min = steps[idx].min_wait_minutes
            if prev_key in frozen_by_key:
                model.add(op_setup_start[next_idx] >= frozen_by_key[prev_key].end_minute + wait_min)
            else:
                prev_idx = unstarted_idx_by_key[prev_key]
                model.add(op_setup_start[next_idx] >= op_end[prev_idx] + wait_min)

    # Objective: weighted lateness + makespan + plan deviation penalty
    late_vars: list[cp_model.IntVar] = []
    late_weights: list[int] = []
    order_end_exprs: list[cp_model.IntVar] = []
    frozen_max_end = max((f.end_minute for f in frozen_ops), default=0)

    scale = horizon_minutes + (reschedule_config.deviation_weight * 2) * len(ordered_unstarted) + 1
    for order_obj in sorted(dataset.orders, key=lambda o: o.order_no):
        last_step = routings_by_product[order_obj.product_code][-1]
        last_key = (order_obj.order_no, last_step.sequence_no)
        due_min = math.floor((order_obj.requested_due_at_utc - plan_start).total_seconds() / 60)

        if last_key in unstarted_idx_by_key:
            end_var = op_end[unstarted_idx_by_key[last_key]]
            order_end_exprs.append(end_var)
            late_ub = max(0, horizon_minutes - due_min)
            lv = model.new_int_var(0, late_ub, f"rlate_{order_obj.order_no}")
            model.add(lv >= end_var - due_min)
            late_vars.append(lv)
            late_weights.append(scale * priority_weight(order_obj.priority))

    makespan_var = model.new_int_var(frozen_max_end, horizon_minutes, "rmakespan")
    if order_end_exprs:
        model.add_max_equality(makespan_var, order_end_exprs)

    deviation_lits: list[cp_model.LinearExprT] = []
    deviation_weights: list[int] = []
    if reschedule_config.deviation_weight > 0:
        for op_idx, orig_op in enumerate(ordered_unstarted):
            key = (orig_op.order_no, orig_op.sequence_no)
            if key in added_keys:
                continue
            orig_cand = next(
                (c for c in candidates_by_op[op_idx] if c.machine_code == orig_op.machine_code),
                None,
            )
            if orig_cand is not None:
                deviation_lits.append(orig_cand.x.Not())
                deviation_weights.append(reschedule_config.deviation_weight)
            if event_minute <= orig_op.setup_start_minute <= horizon_minutes:
                shift_lit = model.new_bool_var(f"rshift_{op_idx}")
                model.add(op_setup_start[op_idx] == orig_op.setup_start_minute).only_enforce_if(
                    shift_lit.Not()
                )
                deviation_lits.append(shift_lit)
                deviation_weights.append(max(1, reschedule_config.deviation_weight // 2))

    model.minimize(
        cp_model.LinearExpr.weighted_sum(
            [*late_vars, makespan_var, *deviation_lits],
            [*late_weights, 1, *deviation_weights],
        )
    )

    # Warm-start from residual EDD plan
    edd_by_key = {(op.order_no, op.sequence_no): op for op in edd_residual_plan.operations}
    edd_seq_by_machine: dict[str, list[int]] = defaultdict(list)
    for edd_op in sorted(
        edd_residual_plan.operations, key=lambda o: (o.setup_start_minute, o.end_minute)
    ):
        key = (edd_op.order_no, edd_op.sequence_no)
        if key in unstarted_idx_by_key:
            edd_seq_by_machine[edd_op.machine_code].append(unstarted_idx_by_key[key])

    for op_idx, orig_op in enumerate(ordered_unstarted):
        edd_op = edd_by_key[(orig_op.order_no, orig_op.sequence_no)]
        model.add_hint(op_setup_start[op_idx], edd_op.setup_start_minute)
        model.add_hint(op_end[op_idx], edd_op.end_minute)
        cal = calendars_dt[edd_op.machine_code]
        ws_val = cal.working_minutes_between(0, edd_op.setup_start_minute)
        we_val = cal.working_minutes_between(0, edd_op.end_minute)
        for cand in candidates_by_op[op_idx]:
            is_chosen = cand.machine_code == edd_op.machine_code
            model.add_hint(cand.x, int(is_chosen))
            if is_chosen:
                model.add_hint(cand.ws, ws_val)
                model.add_hint(cand.we, we_val)

    for m_code, (idle_var, arc_lits) in circuit_arcs_by_machine.items():
        seq = edd_seq_by_machine.get(m_code, [])
        model.add_hint(idle_var, int(len(seq) == 0))
        path: list[int | None] = [None, *seq, None]
        chosen_pairs = set(pairwise(path))
        for pair, arc_lit in arc_lits.items():
            model.add_hint(arc_lit, int(pair in chosen_pairs))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = reschedule_config.max_time_seconds
    solver.parameters.num_workers = reschedule_config.num_workers
    status = solver.solve(model)
    status_name = str(solver.status_name(status))
    elapsed = time.perf_counter() - start_clock

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if status == cp_model.UNKNOWN:
            return "FEASIBLE", edd_residual_plan, elapsed
        return status_name, None, elapsed

    chosen_by_machine: dict[str, list[tuple[int, _ResidualCandidate]]] = defaultdict(list)
    for op_idx in range(len(ordered_unstarted)):
        for cand in candidates_by_op[op_idx]:
            if solver.boolean_value(cand.x):
                chosen_by_machine[cand.machine_code].append((int(solver.value(cand.ws)), cand))
                break

    all_ops = list(frozen_ops)
    for m_code, assigned in chosen_by_machine.items():
        cal = calendars_dt[m_code]
        assigned.sort(key=lambda pair: pair[0])
        prev_pc_dec = frozen_last_pc[m_code]
        for _, cand in assigned:
            orig_op = ordered_unstarted[cand.op_idx]
            curr_pc_dec = product_by_code[orig_op.product_code].pattern_color_key
            sm = compute_setup_minutes(
                m_code, prev_pc_dec, curr_pc_dec, cand.cap.setup_minutes, transition_lookup
            )
            ss = int(solver.value(op_setup_start[cand.op_idx]))
            se = cal.advance_working_minutes(ss, sm)
            ps = cal.next_working_minute(se)
            pe = cal.advance_working_minutes(ps, cand.proc_min)
            all_ops.append(
                ScheduledOperation(
                    order_no=orig_op.order_no,
                    product_code=orig_op.product_code,
                    sequence_no=orig_op.sequence_no,
                    operation_code=orig_op.operation_code,
                    machine_group=orig_op.machine_group,
                    machine_code=m_code,
                    setup_start_minute=ss,
                    setup_end_minute=se,
                    start_minute=ps,
                    end_minute=pe,
                    setup_start_utc=plan_start + timedelta(minutes=ss),
                    start_utc=plan_start + timedelta(minutes=ps),
                    end_utc=plan_start + timedelta(minutes=pe),
                    setup_minutes=sm,
                    processing_minutes=cand.proc_min,
                )
            )
            prev_pc_dec = curr_pc_dec

    rescheduled_plan = build_schedule_plan(
        dataset, config_dt, all_ops, algorithm="CP-SAT-RESCHEDULE", status=status_name
    )
    return status_name, rescheduled_plan, elapsed


def reschedule_after_downtime(
    dataset: PlanningDataset,
    base_plan: SchedulePlan,
    config: ScheduleConfig,
    reschedule_config: RescheduleConfig,
    *,
    operation_progress: Mapping[tuple[str, int], OperationProgress] | None = None,
) -> RescheduleResult:
    """Freeze completed/active operations and reschedule remaining work around downtime events."""
    plan_start = config.plan_start_utc.astimezone(UTC)
    event_utc = reschedule_config.event_time_utc.astimezone(UTC)
    if event_utc < plan_start:
        raise ValueError("event_time_utc must not precede plan_start_utc")

    event_minute = int((event_utc - plan_start).total_seconds() // 60)
    config_no_dt = ScheduleConfig(
        plan_start_utc=plan_start,
        site_timezone=config.site_timezone,
        horizon_days=config.horizon_days,
        include_downtime=False,
    )
    config_dt = ScheduleConfig(
        plan_start_utc=plan_start,
        site_timezone=config.site_timezone,
        horizon_days=config.horizon_days,
        include_downtime=True,
    )
    calendars_no_dt = build_machine_calendars(dataset, config_no_dt)
    calendars_dt = build_machine_calendars(dataset, config_dt)
    original_kpi = compute_plan_kpis(dataset, base_plan, config)

    product_by_code: dict[str, Product] = {p.product_code: p for p in dataset.products}
    order_by_no: dict[str, Order] = {o.order_no: o for o in dataset.orders}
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
    transition_machines = {t.machine_code for t in dataset.setup_transitions}

    frozen_ops: list[ScheduledOperation] = []
    unstarted_ops: list[ScheduledOperation] = []
    frozen_status: dict[tuple[str, int], ChangeStatus] = {}
    remaining_by_key: dict[tuple[str, int], int] = {}
    skip_calendar_keys: set[tuple[str, int]] = set()
    extra_overrides: list[OperationDurationOverride] = list(dataset.duration_overrides)
    overrides_changed = False
    base_plan_keys: set[tuple[str, int]] = set()

    for op in sorted(base_plan.operations, key=lambda o: (o.setup_start_minute, o.end_minute)):
        key = (op.order_no, op.sequence_no)
        base_plan_keys.add(key)
        progress = operation_progress.get(key) if operation_progress is not None else None
        is_completed = (
            progress is not None and progress.status == "completed"
        ) or (progress is None and op.end_minute <= event_minute)
        is_in_progress = not is_completed and (
            (progress is not None and progress.status == "in_progress")
            or (progress is None and op.setup_start_minute < event_minute < op.end_minute)
        )

        if is_completed:
            frozen_ops.append(op)
            frozen_status[key] = "completed"
            remaining_by_key[key] = 0
            cal_dt = calendars_dt[op.machine_code]
            if progress is not None and (
                not cal_dt.is_working_minute(op.setup_start_minute)
                or not cal_dt.is_working_minute(op.start_minute)
                or cal_dt.working_minutes_between(op.setup_start_minute, op.setup_end_minute)
                != op.setup_minutes
                or cal_dt.working_minutes_between(op.start_minute, op.end_minute)
                != op.processing_minutes
            ):
                skip_calendar_keys.add(key)
        elif is_in_progress:
            cal_no_dt = calendars_no_dt[op.machine_code]
            cal_dt = calendars_dt[op.machine_code]
            elapsed_proc_work = (
                cal_no_dt.working_minutes_between(
                    op.start_minute, min(event_minute, op.end_minute)
                )
                if event_minute > op.start_minute
                else 0
            )
            if (
                progress is not None
                and progress.completed_quantity is not None
                and progress.total_quantity is not None
                and progress.total_quantity > 0
                and progress.completed_quantity > 0
            ):
                remaining_ratio = max(
                    0.0, 1.0 - min(1.0, progress.completed_quantity / progress.total_quantity)
                )
                remaining_proc = (
                    max(1, math.ceil(op.processing_minutes * remaining_ratio))
                    if remaining_ratio > 0
                    else 1
                )
                effective_proc = max(1, elapsed_proc_work + remaining_proc)
                extra_overrides = [
                    ovr
                    for ovr in extra_overrides
                    if (ovr.order_no, ovr.sequence_no, ovr.machine_code)
                    != (op.order_no, op.sequence_no, op.machine_code)
                ]
                extra_overrides.append(
                    OperationDurationOverride(
                        order_no=op.order_no,
                        sequence_no=op.sequence_no,
                        machine_code=op.machine_code,
                        processing_minutes=effective_proc,
                    )
                )
                overrides_changed = True
            else:
                effective_proc = op.processing_minutes

            new_se = cal_dt.advance_working_minutes(op.setup_start_minute, op.setup_minutes)
            new_ps = cal_dt.next_working_minute(new_se)
            new_pe = cal_dt.advance_working_minutes(new_ps, effective_proc)
            remaining_by_key[key] = (
                cal_dt.working_minutes_between(min(event_minute, new_pe), new_pe)
                if new_pe > event_minute
                else 0
            )
            if (new_se, new_ps, new_pe, effective_proc) == (
                op.setup_end_minute,
                op.start_minute,
                op.end_minute,
                op.processing_minutes,
            ):
                frozen_ops.append(op)
                frozen_status[key] = "in_progress_locked"
            else:
                paused_op = ScheduledOperation(
                    order_no=op.order_no,
                    product_code=op.product_code,
                    sequence_no=op.sequence_no,
                    operation_code=op.operation_code,
                    machine_group=op.machine_group,
                    machine_code=op.machine_code,
                    setup_start_minute=op.setup_start_minute,
                    setup_end_minute=new_se,
                    start_minute=new_ps,
                    end_minute=new_pe,
                    setup_start_utc=op.setup_start_utc,
                    start_utc=plan_start + timedelta(minutes=new_ps),
                    end_utc=plan_start + timedelta(minutes=new_pe),
                    setup_minutes=op.setup_minutes,
                    processing_minutes=effective_proc,
                )
                frozen_ops.append(paused_op)
                frozen_status[key] = "in_progress_paused"
        else:
            unstarted_ops.append(op)

    added_keys: set[tuple[str, int]] = set()
    for order_obj in sorted(dataset.orders, key=lambda o: o.order_no):
        for step in routings_by_product.get(order_obj.product_code, ()):
            key = (order_obj.order_no, step.sequence_no)
            if key not in base_plan_keys:
                added_keys.add(key)
                unstarted_ops.append(
                    ScheduledOperation(
                        order_no=order_obj.order_no,
                        product_code=order_obj.product_code,
                        sequence_no=step.sequence_no,
                        operation_code=step.operation_code,
                        machine_group=step.machine_group,
                        machine_code="",
                        setup_start_minute=event_minute,
                        setup_end_minute=event_minute,
                        start_minute=event_minute,
                        end_minute=event_minute + 1,
                        setup_start_utc=event_utc,
                        start_utc=event_utc,
                        end_utc=event_utc + timedelta(minutes=1),
                        setup_minutes=0,
                        processing_minutes=1,
                    )
                )

    working_dataset = (
        replace(dataset, duration_overrides=tuple(extra_overrides))
        if overrides_changed
        else dataset
    )

    machine_avail_min: dict[str, int] = {m: event_minute for m in calendars_dt}
    frozen_last_pc: dict[str, str | None] = {m: None for m in calendars_dt}
    for fop in sorted(frozen_ops, key=lambda o: (o.setup_start_minute, o.end_minute)):
        machine_avail_min[fop.machine_code] = max(
            machine_avail_min[fop.machine_code], fop.end_minute
        )
        frozen_last_pc[fop.machine_code] = product_by_code[fop.product_code].pattern_color_key

    if not unstarted_ops:
        rescheduled_plan: SchedulePlan | None = build_schedule_plan(
            working_dataset, config_dt, frozen_ops, algorithm="CP-SAT-RESCHEDULE", status="OPTIMAL"
        )
        status_name = "OPTIMAL"
        solve_seconds = 0.0
    else:
        try:
            edd_residual = _reschedule_remaining_edd(
                dataset=working_dataset,
                config_dt=config_dt,
                event_minute=event_minute,
                frozen_ops=frozen_ops,
                unstarted_ops=unstarted_ops,
                calendars_dt=calendars_dt,
                product_by_code=product_by_code,
                order_by_no=order_by_no,
                routings_by_product=routings_by_product,
                caps_by_key=caps_by_key,
                transition_lookup=transition_lookup,
                machine_avail_min=machine_avail_min,
                frozen_last_pc=frozen_last_pc,
            )
        except ValueError:
            edd_residual = None

        if edd_residual is None:
            status_name = "INFEASIBLE"
            rescheduled_plan = None
            solve_seconds = 0.0
        else:
            status_name, rescheduled_plan, solve_seconds = _solve_residual_cpsat(
                dataset=working_dataset,
                config_dt=config_dt,
                reschedule_config=reschedule_config,
                event_minute=event_minute,
                frozen_ops=frozen_ops,
                unstarted_ops=unstarted_ops,
                edd_residual_plan=edd_residual,
                product_by_code=product_by_code,
                order_by_no=order_by_no,
                routings_by_product=routings_by_product,
                caps_by_key=caps_by_key,
                transition_lookup=transition_lookup,
                transition_machines=transition_machines,
                machine_avail_min=machine_avail_min,
                frozen_last_pc=frozen_last_pc,
                added_keys=added_keys,
            )

    if rescheduled_plan is None:
        return RescheduleResult(
            event_time_utc=event_utc,
            downtimes_applied=dataset.downtimes,
            status=status_name,
            solve_time_seconds=solve_seconds,
            original_plan=base_plan,
            rescheduled_plan=None,
            original_kpi=original_kpi,
            rescheduled_kpi=None,
            changes=(),
            completed_count=sum(1 for s in frozen_status.values() if s == "completed"),
            in_progress_locked_count=sum(
                1 for s in frozen_status.values() if s == "in_progress_locked"
            ),
            in_progress_paused_count=sum(
                1 for s in frozen_status.values() if s == "in_progress_paused"
            ),
            reassigned_count=0,
            shifted_count=0,
            unchanged_unstarted_count=0,
            weighted_lateness_delta=None,
            total_lateness_delta=None,
            makespan_delta=None,
            setup_delta=None,
            added_count=0,
            cost_impact=None,
        )

    violations = verify_schedule(
        working_dataset,
        rescheduled_plan,
        config_dt,
        skip_calendar_keys=frozenset(skip_calendar_keys),
    )
    if violations:
        raise RuntimeError("Rescheduled plan failed verification: " + "; ".join(violations))

    rescheduled_kpi = compute_plan_kpis(working_dataset, rescheduled_plan, config_dt)
    new_by_key = {(op.order_no, op.sequence_no): op for op in rescheduled_plan.operations}

    changes: list[OperationChange] = []
    for orig_op in sorted(base_plan.operations, key=lambda o: (o.order_no, o.sequence_no)):
        key = (orig_op.order_no, orig_op.sequence_no)
        new_op = new_by_key[key]
        if key in frozen_status:
            ch_status = frozen_status[key]
            rem_minutes = remaining_by_key.get(key, 0)
        elif new_op.machine_code != orig_op.machine_code:
            ch_status = "reassigned"
            rem_minutes = new_op.setup_minutes + new_op.processing_minutes
        elif (
            new_op.setup_start_minute != orig_op.setup_start_minute
            or new_op.end_minute != orig_op.end_minute
        ):
            ch_status = "shifted"
            rem_minutes = new_op.setup_minutes + new_op.processing_minutes
        else:
            ch_status = "unchanged"
            rem_minutes = new_op.setup_minutes + new_op.processing_minutes

        changes.append(
            OperationChange(
                order_no=orig_op.order_no,
                sequence_no=orig_op.sequence_no,
                operation_code=orig_op.operation_code,
                status=ch_status,
                old_machine_code=orig_op.machine_code,
                new_machine_code=new_op.machine_code,
                old_start_utc=orig_op.setup_start_utc,
                new_start_utc=new_op.setup_start_utc,
                old_end_utc=orig_op.end_utc,
                new_end_utc=new_op.end_utc,
                start_shift_minutes=new_op.setup_start_minute - orig_op.setup_start_minute,
                end_shift_minutes=new_op.end_minute - orig_op.end_minute,
                remaining_minutes=rem_minutes,
            )
        )

    for key in sorted(added_keys):
        new_op = new_by_key[key]
        changes.append(
            OperationChange(
                order_no=new_op.order_no,
                sequence_no=new_op.sequence_no,
                operation_code=new_op.operation_code,
                status="added",
                old_machine_code="",
                new_machine_code=new_op.machine_code,
                old_start_utc=new_op.setup_start_utc,
                new_start_utc=new_op.setup_start_utc,
                old_end_utc=new_op.end_utc,
                new_end_utc=new_op.end_utc,
                start_shift_minutes=0,
                end_shift_minutes=0,
                remaining_minutes=new_op.setup_minutes + new_op.processing_minutes,
            )
        )

    reassigned_count = sum(1 for c in changes if c.status == "reassigned")
    shifted_count = sum(1 for c in changes if c.status == "shifted")
    added_count = sum(1 for c in changes if c.status == "added")
    cost_impact = compute_reschedule_cost_impact(
        original_kpi=original_kpi,
        rescheduled_kpi=rescheduled_kpi,
        reassigned_count=reassigned_count,
        shifted_count=shifted_count,
        added_count=added_count,
        cost_rates=reschedule_config.cost_rates,
    )

    return RescheduleResult(
        event_time_utc=event_utc,
        downtimes_applied=dataset.downtimes,
        status=status_name,
        solve_time_seconds=solve_seconds,
        original_plan=base_plan,
        rescheduled_plan=rescheduled_plan,
        original_kpi=original_kpi,
        rescheduled_kpi=rescheduled_kpi,
        changes=tuple(changes),
        completed_count=sum(1 for c in changes if c.status == "completed"),
        in_progress_locked_count=sum(1 for c in changes if c.status == "in_progress_locked"),
        in_progress_paused_count=sum(1 for c in changes if c.status == "in_progress_paused"),
        reassigned_count=reassigned_count,
        shifted_count=shifted_count,
        unchanged_unstarted_count=sum(1 for c in changes if c.status == "unchanged"),
        weighted_lateness_delta=cost_impact.weighted_lateness_delta_minutes,
        total_lateness_delta=cost_impact.total_lateness_delta_minutes,
        makespan_delta=cost_impact.makespan_delta_minutes,
        setup_delta=cost_impact.setup_delta_minutes,
        added_count=added_count,
        cost_impact=cost_impact,
    )
