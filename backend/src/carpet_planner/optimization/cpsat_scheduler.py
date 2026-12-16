"""OR-Tools CP-SAT production scheduler with shift/downtime calendars and setup transitions."""

from __future__ import annotations

import math
from collections import defaultdict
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
    build_machine_calendars,
    build_schedule_plan,
    compute_processing_minutes,
    compute_setup_minutes,
    priority_weight,
)


@dataclass(frozen=True)
class CpSatConfig:
    """Solver configuration parameters for CP-SAT scheduling."""

    max_time_seconds: float = 15.0
    num_workers: int = 8
    use_edd_hint: bool = True
    horizon_buffer_days: int = 7

    def __post_init__(self) -> None:
        if not math.isfinite(self.max_time_seconds) or self.max_time_seconds <= 0:
            raise ValueError("max_time_seconds must be positive")
        if self.num_workers < 1:
            raise ValueError("num_workers must be >= 1")
        if self.horizon_buffer_days < 0:
            raise ValueError("horizon_buffer_days must be >= 0")


@dataclass(frozen=True)
class CpSatSolveResult:
    """Outcome and diagnostics returned by ``solve_cpsat``."""

    status: str
    plan: SchedulePlan | None
    solve_time_seconds: float
    objective_value: float | None
    best_objective_bound: float | None


@dataclass(frozen=True)
class _MachineCalendarTables:
    total_work: int
    cum_starts: tuple[int, ...]
    cum_ends: tuple[int, ...]
    offsets: tuple[int, ...]
    min_offset: int
    max_offset: int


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

    min_off = min(offsets, default=0)
    max_off = max(offsets, default=0)
    return _MachineCalendarTables(
        total_work=acc,
        cum_starts=tuple(cum_starts),
        cum_ends=tuple(cum_ends),
        offsets=tuple(offsets),
        min_offset=min_off,
        max_offset=max_off,
    )


def _link_working_to_wall_clock(
    model: cp_model.CpModel,
    tables: _MachineCalendarTables,
    ws: cp_model.IntVar,
    we: cp_model.IntVar,
    op_setup_start: cp_model.IntVar,
    op_end: cp_model.IntVar,
    x: cp_model.IntVar,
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
    model.add(op_setup_start == ws + off_s).only_enforce_if(x)

    k_e = model.new_int_var(0, num_iv - 1, f"{prefix}_ke")
    cs_e = model.new_int_var(0, tables.total_work - 1, f"{prefix}_cse")
    ce_e = model.new_int_var(1, tables.total_work, f"{prefix}_cee")
    off_e = model.new_int_var(tables.min_offset, tables.max_offset, f"{prefix}_offe")
    model.add_element(k_e, cum_starts_list, cs_e)
    model.add_element(k_e, cum_ends_list, ce_e)
    model.add_element(k_e, offsets_list, off_e)
    model.add(we >= cs_e + 1)
    model.add(we <= ce_e)
    model.add(op_end == we + off_e).only_enforce_if(x)


def solve_cpsat(
    dataset: PlanningDataset,
    config: ScheduleConfig,
    solver_config: CpSatConfig | None = None,
) -> CpSatSolveResult:
    """Solve multi-machine carpet scheduling using OR-Tools CP-SAT."""
    solver_cfg = solver_config if solver_config is not None else CpSatConfig()
    plan_start = config.plan_start_utc.astimezone(UTC)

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
    op_setup_start: list[cp_model.IntVar] = [
        model.new_int_var(0, horizon_minutes, f"op_ss_{idx}") for idx in range(len(ops))
    ]
    op_end: list[cp_model.IntVar] = [
        model.new_int_var(0, horizon_minutes, f"op_end_{idx}") for idx in range(len(ops))
    ]

    candidates_by_op: list[list[_CandidateVars]] = [[] for _ in range(len(ops))]
    candidates_by_machine: dict[str, list[_CandidateVars]] = defaultdict(list)

    for op_idx, (order_obj, step_obj) in enumerate(ops):
        cap_key = (
            order_obj.site_code,
            order_obj.product_code,
            step_obj.operation_code,
            step_obj.machine_group,
        )
        eligible_caps = caps_by_key.get(cap_key, [])
        curr_pc = product_by_code[order_obj.product_code].pattern_color_key

        for cap_item in eligible_caps:
            m_code = cap_item.machine_code
            tables = tables_by_machine[m_code]
            if tables.total_work <= 0:
                continue

            proc_min = compute_processing_minutes(order_obj.quantity, cap_item.rate_per_hour)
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

            x_var = model.new_bool_var(f"x_{op_idx}_{m_code}")
            ws_var = model.new_int_var(0, tables.total_work - min_dur, f"ws_{op_idx}_{m_code}")
            we_var = model.new_int_var(min_dur, tables.total_work, f"we_{op_idx}_{m_code}")
            if min_dur == max_dur:
                dur_var: cp_model.IntVar | int = min_dur
            else:
                dur_var = model.new_int_var(
                    min_dur, min(max_dur, tables.total_work), f"dur_{op_idx}_{m_code}"
                )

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
            return CpSatSolveResult(
                status="INFEASIBLE",
                plan=None,
                solve_time_seconds=0.0,
                objective_value=None,
                best_objective_bound=None,
            )

        model.add_exactly_one([c.x for c in candidates_by_op[op_idx]])

    circuit_arcs_by_machine: dict[
        str,
        tuple[
            cp_model.IntVar,
            dict[tuple[int | None, int | None], cp_model.IntVar],
        ],
    ] = {}

    for m_code, machine_cands in candidates_by_machine.items():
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

    # Route precedence + min_wait_minutes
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

    # MVP Objective: lexicographic (1) weighted lateness, (2) makespan
    late_vars: list[cp_model.IntVar] = []
    late_weights: list[int] = []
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
        late_weights.append(scale * priority_weight(order_obj.priority))

    makespan_var = model.new_int_var(0, horizon_minutes, "makespan")
    model.add_max_equality(makespan_var, order_end_vars)
    model.minimize(
        cp_model.LinearExpr.weighted_sum([*late_vars, makespan_var], [*late_weights, 1])
    )

    # Warm-start hints from EDD schedule
    if edd_plan is not None and solver_cfg.use_edd_hint:
        edd_op_by_key = {(op.order_no, op.sequence_no): op for op in edd_plan.operations}
        edd_seq_by_machine: dict[str, list[int]] = defaultdict(list)
        for edd_op in sorted(
            edd_plan.operations, key=lambda o: (o.setup_start_minute, o.end_minute)
        ):
            op_idx = op_index_by_key[(edd_op.order_no, edd_op.sequence_no)]
            edd_seq_by_machine[edd_op.machine_code].append(op_idx)

        for op_idx, (order_obj, step_obj) in enumerate(ops):
            edd_op = edd_op_by_key[(order_obj.order_no, step_obj.sequence_no)]
            model.add_hint(op_setup_start[op_idx], edd_op.setup_start_minute)
            model.add_hint(op_end[op_idx], edd_op.end_minute)
            cal = calendars[edd_op.machine_code]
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
    solver.parameters.max_time_in_seconds = solver_cfg.max_time_seconds
    solver.parameters.num_workers = solver_cfg.num_workers
    status = solver.solve(model)
    status_name = str(solver.status_name(status))

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return CpSatSolveResult(
            status=status_name,
            plan=None,
            solve_time_seconds=float(solver.wall_time),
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

    plan = build_schedule_plan(
        dataset,
        effective_config,
        decoded_ops,
        algorithm="CP-SAT",
        status=status_name,
    )
    return CpSatSolveResult(
        status=status_name,
        plan=plan,
        solve_time_seconds=float(solver.wall_time),
        objective_value=float(solver.objective_value),
        best_objective_bound=float(solver.best_objective_bound),
    )
