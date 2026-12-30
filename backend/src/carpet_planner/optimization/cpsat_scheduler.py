"""OR-Tools CP-SAT production scheduler with shift/downtime calendars and setup transitions."""

from __future__ import annotations

import math
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, timedelta
from itertools import pairwise

from ortools.sat.python import cp_model

from carpet_planner.calendars.machine_calendar import MachineCalendar
from carpet_planner.planning.edd_scheduler import schedule_edd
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
    priority_weight,
    resolve_processing_minutes,
    verify_schedule,
)

VALID_OBJECTIVE_MODES = frozenset({"tardiness_first", "balanced", "makespan_first"})


@dataclass(frozen=True)
class CpSatConfig:
    """Solver configuration parameters for CP-SAT scheduling."""

    max_time_seconds: float = 15.0
    num_workers: int = 8
    use_edd_hint: bool = True
    horizon_buffer_days: int = 7
    objective_mode: str = "tardiness_first"
    random_seed: int = 0

    def __post_init__(self) -> None:
        if not math.isfinite(self.max_time_seconds) or self.max_time_seconds <= 0:
            raise ValueError("max_time_seconds must be positive")
        if self.num_workers < 1:
            raise ValueError("num_workers >= 1")
        if not 0 <= self.random_seed <= 2_147_483_647:
            raise ValueError("random_seed must be a nonnegative 32-bit integer")
        if self.horizon_buffer_days < 0:
            raise ValueError("horizon_buffer_days must be >= 0")
        if self.objective_mode not in VALID_OBJECTIVE_MODES:
            raise ValueError(
                f"objective_mode must be one of {sorted(VALID_OBJECTIVE_MODES)}"
            )


def _compute_objective_weights(
    late_priorities: list[int],
    *,
    scale: int,
    objective_mode: str,
) -> tuple[list[int], int]:
    if objective_mode == "balanced":
        return ([10 * priority_weight(p) for p in late_priorities], 1)
    if objective_mode == "makespan_first":
        return ([priority_weight(p) for p in late_priorities], scale)
    return ([scale * priority_weight(p) for p in late_priorities], 1)


@dataclass(frozen=True)
class CpSatSolveResult:
    """Outcome and diagnostics returned by ``solve_cpsat``."""

    status: str
    plan: SchedulePlan | None
    solve_time_seconds: float
    objective_value: float | None
    best_objective_bound: float | None
    solver_status: str | None = None
    solution_source: str = "cp_sat"


class _CancelAwareSolutionCallback(cp_model.CpSolverSolutionCallback):
    """Stop CP-SAT search cleanly when an external cancellation flag becomes true."""

    def __init__(self, cancel_check: Callable[[], bool]) -> None:
        super().__init__()
        self._cancel_check = cancel_check
        self.cancelled = False

    def on_solution_callback(self) -> None:
        if self._cancel_check():
            self.cancelled = True
            self.stop_search()


@dataclass(frozen=True)
class _MachineCalendarTables:
    total_work: int
    cum_starts: tuple[int, ...]
    cum_ends: tuple[int, ...]
    offsets: tuple[int, ...]
    min_offset: int
    max_offset: int


@dataclass(frozen=True)
class _PreCandidate:
    cap: MachineCapability
    proc_min: int
    min_dur: int
    max_dur: int


@dataclass(frozen=True)
class _CandidateVars:
    op_idx: int
    machine_code: str
    cap: MachineCapability
    proc_min: int
    x: cp_model.IntVar
    ws: cp_model.IntVar
    we: cp_model.IntVar
    dur: cp_model.IntVar | int


def _plan_rank(plan: SchedulePlan, mode: str, scale: int) -> tuple[int, int]:
    late = plan.metrics.weighted_lateness_minutes
    makespan = plan.metrics.makespan_minutes
    score = {
        "tardiness_first": late * scale + makespan,
        "balanced": 10 * late + makespan,
        "makespan_first": late + makespan * scale,
    }[mode]
    return score, plan.metrics.total_setup_minutes


def _select_incumbent(
    baseline: SchedulePlan | None,
    stage1: SchedulePlan | None,
    full: SchedulePlan | None,
    *,
    mode: str,
    scale: int,
) -> tuple[SchedulePlan | None, str]:
    """Keep a verified baseline unless another plan meets the selected quality gate."""
    candidates = [(p, source) for p, source in (
        (full, "cp_sat"), (stage1, "stage1_hybrid"), (baseline, "edd_fallback")
    ) if p is not None]
    if baseline is not None and mode == "tardiness_first":
        # The default demonstration promises no regression in either tardiness or setup.
        candidates = [(p, source) for p, source in candidates if (
            p.metrics.weighted_lateness_minutes <= baseline.metrics.weighted_lateness_minutes
            and p.metrics.total_setup_minutes <= baseline.metrics.total_setup_minutes
        )]
    if not candidates:
        return None, "none"
    return min(candidates, key=lambda item: _plan_rank(item[0], mode, scale))


def _build_calendar_tables(cal: MachineCalendar) -> _MachineCalendarTables:
    cum_starts: list[int] = []
    cum_ends: list[int] = []
    offsets: list[int] = []
    acc = 0
    for iv in cal.intervals:
        length = iv.end_minute - iv.start_minute
        cum_starts.append(acc)
        acc += length
        cum_ends.append(acc)
        offsets.append(iv.start_minute - cum_starts[-1])

    return _MachineCalendarTables(
        total_work=acc,
        cum_starts=tuple(cum_starts),
        cum_ends=tuple(cum_ends),
        offsets=tuple(offsets),
        min_offset=min(offsets, default=0),
        max_offset=max(offsets, default=0),
    )


def _link_working_to_wall_clock(
    model: cp_model.CpModel,
    tables: _MachineCalendarTables,
    ws: cp_model.IntVar,
    we: cp_model.IntVar,
    op_setup_start: cp_model.IntVar,
    op_end: cp_model.IntVar,
    x: cp_model.IntVar | None,
    prefix: str,
) -> None:
    num_iv = len(tables.cum_starts)
    cum_starts_list = list(tables.cum_starts)
    cum_ends_list = list(tables.cum_ends)
    offsets_list = list(tables.offsets)

    k_s = model.new_int_var(0, num_iv - 1, f"{prefix}_ks")
    cs_s = model.new_int_var(0, tables.total_work - 1, f"{prefix}_css")
    ce_s = model.new_int_var(1, tables.total_work, f"{prefix}_ces")
    off_s = model.new_int_var(tables.min_offset, tables.max_offset, f"{prefix}_offs")
    model.add_element(k_s, cum_starts_list, cs_s)
    model.add_element(k_s, cum_ends_list, ce_s)
    model.add_element(k_s, offsets_list, off_s)
    model.add(ws >= cs_s)
    model.add(ws <= ce_s - 1)

    k_e = model.new_int_var(0, num_iv - 1, f"{prefix}_ke")
    cs_e = model.new_int_var(0, tables.total_work - 1, f"{prefix}_cse")
    ce_e = model.new_int_var(1, tables.total_work, f"{prefix}_cee")
    off_e = model.new_int_var(tables.min_offset, tables.max_offset, f"{prefix}_offe")
    model.add_element(k_e, cum_starts_list, cs_e)
    model.add_element(k_e, cum_ends_list, ce_e)
    model.add_element(k_e, offsets_list, off_e)
    model.add(we >= cs_e + 1)
    model.add(we <= ce_e)

    if x is None:
        model.add(op_setup_start == ws + off_s)
        model.add(op_end == we + off_e)
    else:
        model.add(op_setup_start == ws + off_s).only_enforce_if(x)
        model.add(op_end == we + off_e).only_enforce_if(x)


def _complete_downstream_stages(
    dataset: PlanningDataset,
    config: ScheduleConfig,
    stage1_ops: list[ScheduledOperation],
    calendars: dict[str, MachineCalendar],
    product_by_code: dict[str, Product],
    routings_by_product: dict[str, list[ProductRoutingStep]],
    caps_by_key: dict[tuple[str, str, str, str], list[MachineCapability]],
    transition_lookup: dict[tuple[str, str, str], int],
) -> SchedulePlan:
    plan_start = config.plan_start_utc.astimezone(UTC)
    override_lookup = build_duration_override_lookup(dataset)
    all_ops = list(stage1_ops)
    prev_step_end_min = {op.order_no: op.end_minute for op in stage1_ops}
    machine_free_min: dict[str, int] = {m: 0 for m in calendars}
    machine_last_pc: dict[str, str | None] = {m: None for m in calendars}
    for op in sorted(stage1_ops, key=lambda o: (o.setup_start_minute, o.end_minute)):
        machine_free_min[op.machine_code] = max(machine_free_min[op.machine_code], op.end_minute)
        machine_last_pc[op.machine_code] = product_by_code[op.product_code].pattern_color_key

    stages: dict[int, list[tuple[Order, ProductRoutingStep]]] = defaultdict(list)
    for order_obj in dataset.orders:
        for step_obj in routings_by_product[order_obj.product_code]:
            if step_obj.sequence_no >= 2:
                stages[step_obj.sequence_no].append((order_obj, step_obj))

    for seq_no in sorted(stages):
        pending = [
            (
                order_obj,
                step_obj,
                prev_step_end_min[order_obj.order_no] + step_obj.min_wait_minutes,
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
            now = min(machine_free_min[m] for m in eligible_machines)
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

            best_tuple: tuple[int, int, str, int, int, int, int] | None = None
            for cap_cand in caps_by_key[
                (
                    order_c.site_code,
                    order_c.product_code,
                    step_c.operation_code,
                    step_c.machine_group,
                )
            ]:
                cal = calendars[cap_cand.machine_code]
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
                ss = cal.next_working_minute(max(machine_free_min[cap_cand.machine_code], ready_min))
                se = cal.advance_working_minutes(ss, sm)
                ps = cal.next_working_minute(se)
                pe = cal.advance_working_minutes(ps, pm)
                cand_tuple = (pe, sm, cap_cand.machine_code, ss, se, ps, pm)
                if best_tuple is None or cand_tuple[:3] < best_tuple[:3]:
                    best_tuple = cand_tuple

            assert best_tuple is not None
            pe, sm, mc, ss, se, ps, pm = best_tuple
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
            machine_free_min[mc] = pe
            machine_last_pc[mc] = curr_pc
            prev_step_end_min[order_c.order_no] = pe

    return build_schedule_plan(
        dataset, config, all_ops, algorithm="CP-SAT", status="FEASIBLE"
    )


def _solve_stage1_warm_start(
    dataset: PlanningDataset,
    effective_config: ScheduleConfig,
    edd_plan: SchedulePlan,
    calendars: dict[str, MachineCalendar],
    tables_by_machine: dict[str, _MachineCalendarTables],
    product_by_code: dict[str, Product],
    routings_by_product: dict[str, list[ProductRoutingStep]],
    caps_by_key: dict[tuple[str, str, str, str], list[MachineCapability]],
    transition_lookup: dict[tuple[str, str, str], int],
    transition_machines: set[str],
    stage1_time: float,
    num_workers: int,
    objective_mode: str = "tardiness_first",
    random_seed: int = 0,
    cancel_check: Callable[[], bool] | None = None,
) -> SchedulePlan | None:
    stage_deadline = time.perf_counter() + stage1_time
    orders = sorted(dataset.orders, key=lambda o: o.order_no)
    if len(orders) < 6 or stage1_time < 1.0:
        return None
    override_lookup = build_duration_override_lookup(dataset)

    stage1_machines = sorted(
        {
            cap_item.machine_code
            for order_obj in orders
            for cap_item in caps_by_key[
                (
                    order_obj.site_code,
                    order_obj.product_code,
                    routings_by_product[order_obj.product_code][0].operation_code,
                    routings_by_product[order_obj.product_code][0].machine_group,
                )
            ]
        }
    )
    if not stage1_machines:
        return None
    if not all(m in transition_machines for m in stage1_machines):
        return None

    ref_intervals = calendars[stage1_machines[0]].intervals
    if not ref_intervals:
        return None
    if any(calendars[m].intervals != ref_intervals for m in stage1_machines[1:]):
        return None

    plan_start = effective_config.plan_start_utc.astimezone(UTC)
    tables = tables_by_machine[stage1_machines[0]]
    total_work = tables.total_work
    wall_horizon = ref_intervals[-1].end_minute

    model = cp_model.CpModel()
    override_lookup = build_duration_override_lookup(dataset)
    proc_start = [model.new_int_var(0, total_work - 1, f"s1_s_{i}") for i in range(len(orders))]
    proc_end = [model.new_int_var(1, total_work, f"s1_e_{i}") for i in range(len(orders))]
    wall_end = [model.new_int_var(1, wall_horizon, f"s1_we_{i}") for i in range(len(orders))]

    num_iv = len(tables.cum_starts)
    cum_starts_list = list(tables.cum_starts)
    cum_ends_list = list(tables.cum_ends)
    offsets_list = list(tables.offsets)
    for i in range(len(orders)):
        k_e = model.new_int_var(0, num_iv - 1, f"s1_ke_{i}")
        cs_e = model.new_int_var(0, total_work - 1, f"s1_cse_{i}")
        ce_e = model.new_int_var(1, total_work, f"s1_cee_{i}")
        off_e = model.new_int_var(tables.min_offset, tables.max_offset, f"s1_offe_{i}")
        model.add_element(k_e, cum_starts_list, cs_e)
        model.add_element(k_e, cum_ends_list, ce_e)
        model.add_element(k_e, offsets_list, off_e)
        model.add(proc_end[i] >= cs_e + 1)
        model.add(proc_end[i] <= ce_e)
        model.add(wall_end[i] == proc_end[i] + off_e)

    used: list[list[cp_model.IntVar]] = [[] for _ in range(len(orders))]
    lits: dict[tuple[str, int | None, int | None], cp_model.IntVar] = {}
    idle_vars: dict[str, cp_model.IntVar] = {}

    for m_code in stage1_machines:
        ok: list[int] = []
        cap_m: dict[int, MachineCapability] = {}
        for i, order_obj in enumerate(orders):
            step1 = routings_by_product[order_obj.product_code][0]
            for cap_item in caps_by_key[
                (
                    order_obj.site_code,
                    order_obj.product_code,
                    step1.operation_code,
                    step1.machine_group,
                )
            ]:
                if cap_item.machine_code == m_code:
                    ok.append(i)
                    cap_m[i] = cap_item

        idle_var = model.new_bool_var(f"s1_idle_{m_code}")
        idle_vars[m_code] = idle_var
        arcs: list[tuple[int, int, cp_model.LiteralT]] = [(0, 0, idle_var)]
        for i in ok:
            x_var = model.new_bool_var(f"s1_x_{i}_{m_code}")
            used[i].append(x_var)
            step1_o = routings_by_product[orders[i].product_code][0]
            dur = resolve_processing_minutes(
                orders[i].order_no,
                step1_o.sequence_no,
                m_code,
                orders[i].quantity,
                cap_m[i].rate_per_hour,
                override_lookup,
            )
            model.add(proc_end[i] == proc_start[i] + dur).only_enforce_if(x_var)
            first_lit = model.new_bool_var(f"s1_f_{m_code}_{i}")
            last_lit = model.new_bool_var(f"s1_l_{m_code}_{i}")
            arcs += [(0, i + 1, first_lit), (i + 1, 0, last_lit), (i + 1, i + 1, x_var.Not())]
            model.add(proc_start[i] >= cap_m[i].setup_minutes).only_enforce_if(first_lit)
            lits[(m_code, None, i)] = first_lit
            lits[(m_code, i, None)] = last_lit

        for i in ok:
            pc_i = product_by_code[orders[i].product_code].pattern_color_key
            for j in ok:
                if i == j:
                    continue
                pc_j = product_by_code[orders[j].product_code].pattern_color_key
                arc_lit = model.new_bool_var(f"s1_a_{m_code}_{i}_{j}")
                arcs.append((i + 1, j + 1, arc_lit))
                st_ij = compute_setup_minutes(
                    m_code, pc_i, pc_j, cap_m[j].setup_minutes, transition_lookup
                )
                model.add(proc_start[j] >= proc_end[i] + st_ij).only_enforce_if(arc_lit)
                lits[(m_code, i, j)] = arc_lit
        model.add_circuit(arcs)

    late_vars: list[cp_model.IntVar] = []
    late_priorities: list[int] = []
    scale = wall_horizon + 1
    for i, order_obj in enumerate(orders):
        if not used[i]:
            return None
        model.add_exactly_one(used[i])
        due_wall = math.floor((order_obj.requested_due_at_utc - plan_start).total_seconds() / 60)
        downstream_min = 0
        for step_later in routings_by_product[order_obj.product_code][1:]:
            later_caps = caps_by_key[
                (
                    order_obj.site_code,
                    order_obj.product_code,
                    step_later.operation_code,
                    step_later.machine_group,
                )
            ]
            if later_caps:
                min_step_dur = min(
                    c.setup_minutes
                    + resolve_processing_minutes(
                        order_obj.order_no,
                        step_later.sequence_no,
                        c.machine_code,
                        order_obj.quantity,
                        c.rate_per_hour,
                        override_lookup,
                    )
                    for c in later_caps
                )
                downstream_min += step_later.min_wait_minutes + min_step_dur
        target_due = due_wall - downstream_min
        late_ub = max(0, wall_horizon - target_due)
        lv = model.new_int_var(0, late_ub, f"s1_late_{i}")
        model.add(lv >= wall_end[i] - target_due)
        late_vars.append(lv)
        late_priorities.append(order_obj.priority)

    late_weights, makespan_weight = _compute_objective_weights(
        late_priorities,
        scale=scale,
        objective_mode=objective_mode,
    )
    makespan_var = model.new_int_var(0, wall_horizon, "s1_ms")
    model.add_max_equality(makespan_var, wall_end)
    model.minimize(
        cp_model.LinearExpr.weighted_sum([*late_vars, makespan_var], [*late_weights, makespan_weight])
    )

    order_to_idx = {o.order_no: i for i, o in enumerate(orders)}
    edd_s1 = [op for op in edd_plan.operations if op.sequence_no == 1]
    for m_code in stage1_machines:
        seq = [
            order_to_idx[op.order_no]
            for op in sorted(edd_s1, key=lambda o: (o.setup_start_minute, o.end_minute))
            if op.machine_code == m_code
        ]
        model.add_hint(idle_vars[m_code], int(len(seq) == 0))
        path: list[int | None] = [None, *seq, None]
        chosen_pairs = set(pairwise(path))
        for (mm, a, b), lit in lits.items():
            if mm == m_code:
                model.add_hint(lit, int((a, b) in chosen_pairs))

    solver = cp_model.CpSolver()
    remaining = stage_deadline - time.perf_counter()
    if remaining <= 0 or (cancel_check is not None and cancel_check()):
        return None
    solver.parameters.max_time_in_seconds = remaining
    solver.parameters.num_workers = num_workers
    solver.parameters.random_seed = random_seed
    callback = _CancelAwareSolutionCallback(cancel_check) if cancel_check is not None else None
    status = solver.solve(model, callback)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None

    stage1_ops: list[ScheduledOperation] = []
    for m_code in stage1_machines:
        nxt = {
            a: b
            for (mm, a, b), lit in lits.items()
            if mm == m_code and solver.boolean_value(lit)
        }
        seq_indices: list[int] = []
        cur = nxt.get(None)
        while cur is not None:
            seq_indices.append(cur)
            cur = nxt[cur]

        cal = calendars[m_code]
        free = 0
        last_pc: str | None = None
        for idx in seq_indices:
            order_obj = orders[idx]
            step1 = routings_by_product[order_obj.product_code][0]
            cap_item = next(
                c
                for c in caps_by_key[
                    (
                        order_obj.site_code,
                        order_obj.product_code,
                        step1.operation_code,
                        step1.machine_group,
                    )
                ]
                if c.machine_code == m_code
            )
            curr_pc = product_by_code[order_obj.product_code].pattern_color_key
            sm = compute_setup_minutes(m_code, last_pc, curr_pc, cap_item.setup_minutes, transition_lookup)
            pm = resolve_processing_minutes(
                order_obj.order_no,
                step1.sequence_no,
                m_code,
                order_obj.quantity,
                cap_item.rate_per_hour,
                override_lookup,
            )
            ss = cal.next_working_minute(free)
            se = cal.advance_working_minutes(ss, sm)
            ps = cal.next_working_minute(se)
            pe = cal.advance_working_minutes(ps, pm)
            stage1_ops.append(
                ScheduledOperation(
                    order_no=order_obj.order_no,
                    product_code=order_obj.product_code,
                    sequence_no=step1.sequence_no,
                    operation_code=step1.operation_code,
                    machine_group=step1.machine_group,
                    machine_code=m_code,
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
            free = pe
            last_pc = curr_pc

    try:
        candidate_plan = _complete_downstream_stages(
            dataset=dataset,
            config=effective_config,
            stage1_ops=stage1_ops,
            calendars=calendars,
            product_by_code=product_by_code,
            routings_by_product=routings_by_product,
            caps_by_key=caps_by_key,
            transition_lookup=transition_lookup,
        )
    except ValueError:
        return None

    if verify_schedule(dataset, candidate_plan, effective_config):
        return None
    return candidate_plan


def solve_cpsat(
    dataset: PlanningDataset,
    config: ScheduleConfig,
    solver_config: CpSatConfig | None = None,
    *,
    cancel_check: Callable[[], bool] | None = None,
) -> CpSatSolveResult:
    """Solve multi-machine carpet scheduling using OR-Tools CP-SAT."""
    total_start = time.perf_counter()
    solver_cfg = solver_config if solver_config is not None else CpSatConfig()
    plan_start = config.plan_start_utc.astimezone(UTC)
    deadline = total_start + solver_cfg.max_time_seconds

    if cancel_check is not None and cancel_check():
        return CpSatSolveResult(
            status="CANCELLED",
            plan=None,
            solve_time_seconds=time.perf_counter() - total_start,
            objective_value=None,
            best_objective_bound=None,
        )

    if not dataset.orders:
        empty_plan = build_schedule_plan(
            dataset, config, (), algorithm="CP-SAT", status="OPTIMAL"
        )
        return CpSatSolveResult(
            status="OPTIMAL",
            plan=empty_plan,
            solve_time_seconds=0.0,
            objective_value=0.0,
            best_objective_bound=0.0,
        )

    edd_plan: SchedulePlan | None = None
    effective_config = config
    if solver_cfg.use_edd_hint:
        try:
            edd_plan = schedule_edd(dataset, config)
            if verify_schedule(dataset, edd_plan, config):
                edd_plan = None
        except ValueError:
            edd_plan = None

    if edd_plan is not None:
        edd_days = math.ceil(edd_plan.metrics.makespan_minutes / 1440)
        tight_days = max(1, min(config.horizon_days, edd_days + solver_cfg.horizon_buffer_days))
        effective_config = ScheduleConfig(
            plan_start_utc=plan_start,
            site_timezone=config.site_timezone,
            horizon_days=tight_days,
            include_downtime=config.include_downtime,
        )

    calendars = build_machine_calendars(dataset, effective_config)
    tables_by_machine = {m: _build_calendar_tables(cal) for m, cal in calendars.items()}
    horizon_minutes = effective_config.horizon_days * 1440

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
    transition_machines = {t.machine_code for t in dataset.setup_transitions}

    stage1_plan: SchedulePlan | None = None
    if edd_plan is not None and solver_cfg.use_edd_hint and solver_cfg.max_time_seconds >= 2.0:
        if cancel_check is not None and cancel_check():
            return CpSatSolveResult(
                status="CANCELLED",
                plan=None,
                solve_time_seconds=time.perf_counter() - total_start,
                objective_value=None,
                best_objective_bound=None,
            )
        stage1_plan = _solve_stage1_warm_start(
            dataset=dataset,
            effective_config=effective_config,
            edd_plan=edd_plan,
            calendars=calendars,
            tables_by_machine=tables_by_machine,
            product_by_code=product_by_code,
            routings_by_product=routings_by_product,
            caps_by_key=caps_by_key,
            transition_lookup=transition_lookup,
            transition_machines=transition_machines,
            stage1_time=min(solver_cfg.max_time_seconds * 0.35, max(0.0, deadline - time.perf_counter())),
            num_workers=solver_cfg.num_workers,
            objective_mode=solver_cfg.objective_mode,
            random_seed=solver_cfg.random_seed,
            cancel_check=cancel_check,
        )

    scale = horizon_minutes + 1
    best_hint_plan, _ = _select_incumbent(
        edd_plan, stage1_plan, None, mode=solver_cfg.objective_mode, scale=scale
    )

    def fallback(raw_status: str) -> CpSatSolveResult:
        if cancel_check is not None and cancel_check():
            return CpSatSolveResult("CANCELLED", None, time.perf_counter() - total_start, None, None)
        candidate, source = _select_incumbent(
            edd_plan, stage1_plan, None, mode=solver_cfg.objective_mode, scale=scale
        )
        return CpSatSolveResult(
            status="FEASIBLE" if candidate is not None else raw_status,
            plan=candidate,
            solve_time_seconds=time.perf_counter() - total_start,
            objective_value=None,
            best_objective_bound=None,
            solver_status=raw_status,
            solution_source=source,
        )

    if time.perf_counter() >= deadline:
        return fallback("UNKNOWN")

    ops: list[tuple[Order, ProductRoutingStep]] = []
    op_index_by_key: dict[tuple[str, int], int] = {}
    for order in sorted(dataset.orders, key=lambda o: o.order_no):
        product_steps = routings_by_product.get(order.product_code, [])
        if not product_steps:
            raise ValueError(f"Product '{order.product_code}' has no routing steps.")
        for routing_step in product_steps:
            op_idx = len(ops)
            ops.append((order, routing_step))
            op_index_by_key[(order.order_no, routing_step.sequence_no)] = op_idx

    model = cp_model.CpModel()
    override_lookup = build_duration_override_lookup(dataset)
    op_setup_start: list[cp_model.IntVar] = [
        model.new_int_var(0, horizon_minutes, f"op_ss_{idx}") for idx in range(len(ops))
    ]
    op_end: list[cp_model.IntVar] = [
        model.new_int_var(0, horizon_minutes, f"op_end_{idx}") for idx in range(len(ops))
    ]

    candidates_by_op: list[list[_CandidateVars]] = [[] for _ in range(len(ops))]
    candidates_by_machine: dict[str, list[_CandidateVars]] = defaultdict(list)

    for op_idx, (order_obj, step_obj) in enumerate(ops):
        if time.perf_counter() >= deadline:
            return fallback("UNKNOWN")
        cap_key = (
            order_obj.site_code,
            order_obj.product_code,
            step_obj.operation_code,
            step_obj.machine_group,
        )
        eligible_caps = caps_by_key.get(cap_key, [])
        curr_pc = product_by_code[order_obj.product_code].pattern_color_key

        pre_cands: list[_PreCandidate] = []
        for cap_item in eligible_caps:
            m_code = cap_item.machine_code
            tables = tables_by_machine[m_code]
            if tables.total_work <= 0:
                continue

            proc_min = resolve_processing_minutes(
                order_obj.order_no,
                step_obj.sequence_no,
                m_code,
                order_obj.quantity,
                cap_item.rate_per_hour,
                override_lookup,
            )
            if m_code in transition_machines:
                possible_setups = [cap_item.setup_minutes]
                for other_order, other_step in ops:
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
                min_setup = cap_item.setup_minutes
                max_setup = cap_item.setup_minutes

            min_dur = min_setup + proc_min
            max_dur = max_setup + proc_min
            if min_dur > tables.total_work:
                continue
            pre_cands.append(
                _PreCandidate(cap=cap_item, proc_min=proc_min, min_dur=min_dur, max_dur=max_dur)
            )

        if not pre_cands:
            return CpSatSolveResult(
                status="INFEASIBLE",
                plan=None,
                solve_time_seconds=time.perf_counter() - total_start,
                objective_value=None,
                best_objective_bound=None,
            )

        cal_signatures = {calendars[pc.cap.machine_code].intervals for pc in pre_cands}
        use_shared_calendar = len(cal_signatures) == 1 and len(pre_cands) > 1
        shared_ws: cp_model.IntVar | None = None
        shared_we: cp_model.IntVar | None = None

        if use_shared_calendar:
            first_tables = tables_by_machine[pre_cands[0].cap.machine_code]
            min_dur_all = min(pc.min_dur for pc in pre_cands)
            shared_ws = model.new_int_var(
                0, first_tables.total_work - min_dur_all, f"op_ws_{op_idx}"
            )
            shared_we = model.new_int_var(min_dur_all, first_tables.total_work, f"op_we_{op_idx}")
            _link_working_to_wall_clock(
                model,
                first_tables,
                shared_ws,
                shared_we,
                op_setup_start[op_idx],
                op_end[op_idx],
                None,
                prefix=f"op{op_idx}_shared",
            )

        for pc_item in pre_cands:
            m_code = pc_item.cap.machine_code
            tables = tables_by_machine[m_code]
            x_var = model.new_bool_var(f"x_{op_idx}_{m_code}")
            ws_var = model.new_int_var(
                0, tables.total_work - pc_item.min_dur, f"ws_{op_idx}_{m_code}"
            )
            we_var = model.new_int_var(
                pc_item.min_dur, tables.total_work, f"we_{op_idx}_{m_code}"
            )
            if pc_item.min_dur == pc_item.max_dur:
                dur_var: cp_model.IntVar | int = pc_item.min_dur
            else:
                dur_var = model.new_int_var(
                    pc_item.min_dur,
                    min(pc_item.max_dur, tables.total_work),
                    f"dur_{op_idx}_{m_code}",
                )

            if shared_ws is not None and shared_we is not None:
                model.add(ws_var == shared_ws).only_enforce_if(x_var)
                model.add(we_var == shared_we).only_enforce_if(x_var)
            else:
                _link_working_to_wall_clock(
                    model,
                    tables,
                    ws_var,
                    we_var,
                    op_setup_start[op_idx],
                    op_end[op_idx],
                    x_var,
                    prefix=f"op{op_idx}_{m_code}",
                )

            cand = _CandidateVars(
                op_idx=op_idx,
                machine_code=m_code,
                cap=pc_item.cap,
                proc_min=pc_item.proc_min,
                x=x_var,
                ws=ws_var,
                we=we_var,
                dur=dur_var,
            )
            candidates_by_op[op_idx].append(cand)
            candidates_by_machine[m_code].append(cand)

        model.add_exactly_one([c.x for c in candidates_by_op[op_idx]])

    circuit_arcs_by_machine: dict[
        str,
        tuple[
            cp_model.IntVar,
            dict[tuple[int | None, int | None], cp_model.IntVar],
        ],
    ] = {}

    for m_code, machine_cands in candidates_by_machine.items():
        if time.perf_counter() >= deadline:
            return fallback("UNKNOWN")
        intervals: list[cp_model.IntervalVar] = []
        for cand in machine_cands:
            iv_var = model.new_optional_interval_var(
                cand.ws,
                cand.dur,
                cand.we,
                cand.x,
                f"iv_{cand.op_idx}_{m_code}",
            )
            intervals.append(iv_var)
        model.add_no_overlap(intervals)

        if m_code in transition_machines:
            idle_var = model.new_bool_var(f"idle_{m_code}")
            arcs: list[tuple[int, int, cp_model.LiteralT]] = [(0, 0, idle_var)]
            arc_lits: dict[tuple[int | None, int | None], cp_model.IntVar] = {}

            for local_i, cand_i in enumerate(machine_cands):
                node_i = local_i + 1
                first_lit = model.new_bool_var(f"first_{m_code}_{cand_i.op_idx}")
                last_lit = model.new_bool_var(f"last_{m_code}_{cand_i.op_idx}")
                arcs.append((0, node_i, first_lit))
                arcs.append((node_i, 0, last_lit))
                arcs.append((node_i, node_i, cand_i.x.Not()))

                first_dur = cand_i.cap.setup_minutes + cand_i.proc_min
                model.add(cand_i.dur == first_dur).only_enforce_if(first_lit)
                model.add(cand_i.we == cand_i.ws + first_dur).only_enforce_if(first_lit)
                arc_lits[(None, cand_i.op_idx)] = first_lit
                arc_lits[(cand_i.op_idx, None)] = last_lit

            for local_i, cand_i in enumerate(machine_cands):
                if time.perf_counter() >= deadline:
                    return fallback("UNKNOWN")
                node_i = local_i + 1
                pc_i = product_by_code[ops[cand_i.op_idx][0].product_code].pattern_color_key
                for local_j, cand_j in enumerate(machine_cands):
                    if local_i == local_j:
                        continue
                    node_j = local_j + 1
                    pc_j = product_by_code[ops[cand_j.op_idx][0].product_code].pattern_color_key
                    setup_ij = compute_setup_minutes(
                        machine_code=m_code,
                        prev_pattern_color=pc_i,
                        curr_pattern_color=pc_j,
                        capability_setup_minutes=cand_j.cap.setup_minutes,
                        transition_lookup=transition_lookup,
                    )
                    dur_ij = setup_ij + cand_j.proc_min
                    arc_lit = model.new_bool_var(
                        f"arc_{m_code}_{cand_i.op_idx}_{cand_j.op_idx}"
                    )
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

    order_last_op_idx: dict[str, int] = {}
    for order_obj in dataset.orders:
        steps = routings_by_product[order_obj.product_code]
        for idx in range(1, len(steps)):
            prev_idx = op_index_by_key[(order_obj.order_no, steps[idx - 1].sequence_no)]
            next_idx = op_index_by_key[(order_obj.order_no, steps[idx].sequence_no)]
            model.add(op_setup_start[next_idx] >= op_end[prev_idx] + steps[idx].min_wait_minutes)
        order_last_op_idx[order_obj.order_no] = op_index_by_key[
            (order_obj.order_no, steps[-1].sequence_no)
        ]

    late_vars: list[cp_model.IntVar] = []
    late_priorities: list[int] = []
    order_end_vars: list[cp_model.IntVar] = []
    scale = horizon_minutes + 1
    for order_obj in sorted(dataset.orders, key=lambda o: o.order_no):
        last_idx = order_last_op_idx[order_obj.order_no]
        last_end_var = op_end[last_idx]
        order_end_vars.append(last_end_var)

        due_min = math.floor((order_obj.requested_due_at_utc - plan_start).total_seconds() / 60)
        late_ub = max(0, horizon_minutes - due_min)
        late_var = model.new_int_var(0, late_ub, f"late_{order_obj.order_no}")
        model.add(late_var >= last_end_var - due_min)
        late_vars.append(late_var)
        late_priorities.append(order_obj.priority)

    late_weights, makespan_weight = _compute_objective_weights(
        late_priorities,
        scale=scale,
        objective_mode=solver_cfg.objective_mode,
    )
    makespan_var = model.new_int_var(0, horizon_minutes, "makespan")
    model.add_max_equality(makespan_var, order_end_vars)
    model.minimize(
        cp_model.LinearExpr.weighted_sum([*late_vars, makespan_var], [*late_weights, makespan_weight])
    )

    if best_hint_plan is not None and solver_cfg.use_edd_hint:
        hint_op_by_key = {(op.order_no, op.sequence_no): op for op in best_hint_plan.operations}
        hint_seq_by_machine: dict[str, list[int]] = defaultdict(list)
        for hint_op in sorted(
            best_hint_plan.operations, key=lambda o: (o.setup_start_minute, o.end_minute)
        ):
            op_idx = op_index_by_key[(hint_op.order_no, hint_op.sequence_no)]
            hint_seq_by_machine[hint_op.machine_code].append(op_idx)

        for op_idx, (order_obj, step_obj) in enumerate(ops):
            hint_op = hint_op_by_key[(order_obj.order_no, step_obj.sequence_no)]
            model.add_hint(op_setup_start[op_idx], hint_op.setup_start_minute)
            model.add_hint(op_end[op_idx], hint_op.end_minute)
            cal = calendars[hint_op.machine_code]
            ws_val = cal.working_minutes_between(0, hint_op.setup_start_minute)
            we_val = cal.working_minutes_between(0, hint_op.end_minute)
            for cand in candidates_by_op[op_idx]:
                is_chosen = cand.machine_code == hint_op.machine_code
                model.add_hint(cand.x, int(is_chosen))
                if is_chosen:
                    model.add_hint(cand.ws, ws_val)
                    model.add_hint(cand.we, we_val)

        for m_code, (idle_var, arc_lits) in circuit_arcs_by_machine.items():
            seq = hint_seq_by_machine.get(m_code, [])
            model.add_hint(idle_var, int(len(seq) == 0))
            path: list[int | None] = [None, *seq, None]
            chosen_pairs = set(pairwise(path))
            for pair, arc_lit in arc_lits.items():
                model.add_hint(arc_lit, int(pair in chosen_pairs))

    if cancel_check is not None and cancel_check():
        return CpSatSolveResult(
            status="CANCELLED",
            plan=None,
            solve_time_seconds=time.perf_counter() - total_start,
            objective_value=None,
            best_objective_bound=None,
        )

    remaining_time = deadline - time.perf_counter()
    if remaining_time <= 0:
        return fallback("UNKNOWN")
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = remaining_time
    solver.parameters.num_workers = solver_cfg.num_workers
    solver.parameters.random_seed = solver_cfg.random_seed
    callback = _CancelAwareSolutionCallback(cancel_check) if cancel_check is not None else None
    status = solver.solve(model, callback)
    status_name = str(solver.status_name(status))
    total_elapsed = time.perf_counter() - total_start

    if callback is not None and (callback.cancelled or (cancel_check is not None and cancel_check())):
        return CpSatSolveResult(
            status="CANCELLED",
            plan=None,
            solve_time_seconds=total_elapsed,
            objective_value=None,
            best_objective_bound=None,
        )

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if status == cp_model.UNKNOWN:
            return fallback(status_name)
        return CpSatSolveResult(
            status=status_name,
            plan=None,
            solve_time_seconds=total_elapsed,
            objective_value=None,
            best_objective_bound=None,
        )

    chosen_by_machine: dict[str, list[tuple[int, _CandidateVars]]] = defaultdict(list)
    for op_idx in range(len(ops)):
        for cand in candidates_by_op[op_idx]:
            if solver.boolean_value(cand.x):
                chosen_by_machine[cand.machine_code].append((int(solver.value(cand.ws)), cand))
                break

    decoded_ops: list[ScheduledOperation] = []
    for m_code, assigned in chosen_by_machine.items():
        cal = calendars[m_code]
        assigned.sort(key=lambda pair: pair[0])
        prev_pc_dec: str | None = None
        for _, cand in assigned:
            order_dec, step_dec = ops[cand.op_idx]
            curr_pc_dec = product_by_code[order_dec.product_code].pattern_color_key
            setup_min = compute_setup_minutes(
                machine_code=m_code,
                prev_pattern_color=prev_pc_dec,
                curr_pattern_color=curr_pc_dec,
                capability_setup_minutes=cand.cap.setup_minutes,
                transition_lookup=transition_lookup,
            )
            setup_start_min = int(solver.value(op_setup_start[cand.op_idx]))
            setup_end_min = cal.advance_working_minutes(setup_start_min, setup_min)
            proc_start_min = cal.next_working_minute(setup_end_min)
            proc_end_min = cal.advance_working_minutes(proc_start_min, cand.proc_min)

            decoded_ops.append(
                ScheduledOperation(
                    order_no=order_dec.order_no,
                    product_code=order_dec.product_code,
                    sequence_no=step_dec.sequence_no,
                    operation_code=step_dec.operation_code,
                    machine_group=step_dec.machine_group,
                    machine_code=m_code,
                    setup_start_minute=setup_start_min,
                    setup_end_minute=setup_end_min,
                    start_minute=proc_start_min,
                    end_minute=proc_end_min,
                    setup_start_utc=plan_start + timedelta(minutes=setup_start_min),
                    start_utc=plan_start + timedelta(minutes=proc_start_min),
                    end_utc=plan_start + timedelta(minutes=proc_end_min),
                    setup_minutes=setup_min,
                    processing_minutes=cand.proc_min,
                )
            )
            prev_pc_dec = curr_pc_dec

    full_plan = build_schedule_plan(
        dataset,
        effective_config,
        decoded_ops,
        algorithm="CP-SAT",
        status=status_name,
    )
    if verify_schedule(dataset, full_plan, config):
        raise RuntimeError("CP-SAT returned a schedule that failed verification")
    selected, source = _select_incumbent(
        edd_plan, stage1_plan, full_plan, mode=solver_cfg.objective_mode, scale=scale
    )
    if source != "cp_sat":
        # Do not attach another solution's objective/bound or claim optimality.
        return CpSatSolveResult(
            status="FEASIBLE" if selected is not None else "UNKNOWN",
            plan=selected,
            solve_time_seconds=time.perf_counter() - total_start,
            objective_value=None,
            best_objective_bound=None,
            solver_status=status_name,
            solution_source=source,
        )
    return CpSatSolveResult(
        status=status_name,
        plan=full_plan,
        solve_time_seconds=time.perf_counter() - total_start,
        objective_value=float(solver.objective_value),
        best_objective_bound=float(solver.best_objective_bound),
        solver_status=status_name,
    )
