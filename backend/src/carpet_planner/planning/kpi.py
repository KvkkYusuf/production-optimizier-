"""TR §8 plannable KPI calculations for schedule plans."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from carpet_planner.planning.models import PlanningDataset
from carpet_planner.planning.schedule import (
    ScheduleConfig,
    ScheduledOperation,
    SchedulePlan,
    build_machine_calendars,
)

UNAVAILABLE_KPIS: tuple[str, ...] = (
    "schedule_adherence",
    "scrap_rate",
    "energy_per_unit",
    "oee",
)


@dataclass(frozen=True)
class MachineKpi:
    """Per-machine utilization and workload summary."""

    machine_code: str
    operation_count: int
    processing_minutes: int
    setup_minutes: int
    available_minutes: int
    utilization_rate: float


@dataclass(frozen=True)
class PlanKpiReport:
    """TR §8 plannable KPI report for a single schedule."""

    algorithm: str
    status: str
    is_demo_data: bool
    total_orders: int
    on_time_orders: int
    late_orders: int
    on_time_delivery_rate: float
    total_lateness_minutes: int
    weighted_lateness_minutes: int
    total_setup_minutes: int
    total_processing_minutes: int
    makespan_minutes: int
    machine_utilization_rate: float
    per_machine: tuple[MachineKpi, ...]
    unavailable_kpis: tuple[str, ...] = UNAVAILABLE_KPIS


def compute_plan_kpis(
    dataset: PlanningDataset,
    plan: SchedulePlan,
    config: ScheduleConfig,
) -> PlanKpiReport:
    """Compute TR §8 KPIs for a validated schedule plan."""
    ops = plan.operations
    if ops:
        min_start = min(op.setup_start_minute for op in ops)
        max_end = max(op.end_minute for op in ops)
        makespan_minutes = max_end - min_start
    else:
        min_start = 0
        max_end = 0
        makespan_minutes = 0

    required_horizon_days = (
        max(config.horizon_days, math.ceil(max_end / 1440) + 1)
        if max_end > 0
        else config.horizon_days
    )
    cal_config = (
        config
        if required_horizon_days == config.horizon_days
        else ScheduleConfig(
            plan_start_utc=config.plan_start_utc,
            site_timezone=config.site_timezone,
            horizon_days=required_horizon_days,
            include_downtime=config.include_downtime,
        )
    )
    calendars = build_machine_calendars(dataset, cal_config)

    ops_by_machine: dict[str, list[ScheduledOperation]] = defaultdict(list)
    for op in ops:
        ops_by_machine[op.machine_code].append(op)

    per_machine: list[MachineKpi] = []
    total_available = 0
    for machine_code in sorted(calendars):
        cal = calendars[machine_code]
        m_ops = ops_by_machine.get(machine_code, [])
        proc_min = sum(op.processing_minutes for op in m_ops)
        setup_min = sum(op.setup_minutes for op in m_ops)
        avail_min = cal.working_minutes_between(min_start, max_end) if max_end > min_start else 0
        total_available += avail_min
        util = round(proc_min / avail_min, 6) if avail_min > 0 else 0.0
        per_machine.append(
            MachineKpi(
                machine_code=machine_code,
                operation_count=len(m_ops),
                processing_minutes=proc_min,
                setup_minutes=setup_min,
                available_minutes=avail_min,
                utilization_rate=util,
            )
        )

    total_orders = plan.metrics.total_orders
    late_orders = plan.metrics.late_orders
    on_time_orders = total_orders - late_orders
    on_time_delivery_rate = round(on_time_orders / total_orders, 6) if total_orders > 0 else 1.0
    machine_utilization_rate = (
        round(plan.metrics.total_processing_minutes / total_available, 6)
        if total_available > 0
        else 0.0
    )

    return PlanKpiReport(
        algorithm=plan.algorithm,
        status=plan.status,
        is_demo_data=plan.is_demo_data,
        total_orders=total_orders,
        on_time_orders=on_time_orders,
        late_orders=late_orders,
        on_time_delivery_rate=on_time_delivery_rate,
        total_lateness_minutes=plan.metrics.total_lateness_minutes,
        weighted_lateness_minutes=plan.metrics.weighted_lateness_minutes,
        total_setup_minutes=plan.metrics.total_setup_minutes,
        total_processing_minutes=plan.metrics.total_processing_minutes,
        makespan_minutes=makespan_minutes,
        machine_utilization_rate=machine_utilization_rate,
        per_machine=tuple(per_machine),
        unavailable_kpis=UNAVAILABLE_KPIS,
    )
