"""TR §8 KPI computation and identical-data EDD vs CP-SAT schedule comparison."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from carpet_planner.optimization.cpsat_scheduler import (
    CpSatConfig,
    CpSatSolveResult,
    solve_cpsat,
)
from carpet_planner.planning.edd_scheduler import schedule_edd
from carpet_planner.planning.models import PlanningDataset
from carpet_planner.planning.schedule import (
    ScheduleConfig,
    ScheduledOperation,
    SchedulePlan,
    build_machine_calendars,
    verify_schedule,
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


@dataclass(frozen=True)
class MetricDelta:
    """Comparison delta between baseline and optimized values."""

    baseline: float | int
    optimized: float | int
    delta: float | int
    improvement_pct: float | None


@dataclass(frozen=True)
class ScheduleComparison:
    """Side-by-side comparison of EDD baseline vs CP-SAT optimized schedule."""

    is_demo_data: bool
    data_disclaimer: str
    plan_start_utc: datetime
    site_timezone: str
    include_downtime: bool
    baseline_plan: SchedulePlan
    optimized_plan: SchedulePlan | None
    optimized_status: str
    solve_time_seconds: float
    baseline_kpi: PlanKpiReport
    optimized_kpi: PlanKpiReport | None
    weighted_lateness: MetricDelta | None
    total_lateness: MetricDelta | None
    setup_minutes: MetricDelta | None
    makespan_minutes: MetricDelta | None
    on_time_delivery_rate: MetricDelta | None
    machine_utilization_rate: MetricDelta | None

    def format_summary(self) -> str:
        """Render a concise human-readable comparison report."""
        lines = [
            f"Schedule Comparison ({self.data_disclaimer})",
            (
                f"Plan start (UTC): {self.plan_start_utc.isoformat()} | TZ: {self.site_timezone} | "
                f"Downtime included: {self.include_downtime}"
            ),
            (
                f"Baseline: {self.baseline_kpi.algorithm} ({self.baseline_kpi.status}) | "
                f"Optimized: CP-SAT ({self.optimized_status}, {self.solve_time_seconds:.2f}s)"
            ),
        ]
        if (
            self.optimized_kpi is None
            or self.weighted_lateness is None
            or self.total_lateness is None
            or self.setup_minutes is None
            or self.makespan_minutes is None
            or self.on_time_delivery_rate is None
            or self.machine_utilization_rate is None
        ):
            lines.append(
                f"Optimized plan unavailable (status={self.optimized_status}). "
                f"Baseline weighted_lateness={self.baseline_kpi.weighted_lateness_minutes} min, "
                f"setup={self.baseline_kpi.total_setup_minutes} min, "
                f"makespan={self.baseline_kpi.makespan_minutes} min."
            )
        else:
            rows = [
                ("Weighted lateness (min)", self.weighted_lateness),
                ("Total lateness (min)", self.total_lateness),
                ("Setup time (min)", self.setup_minutes),
                ("Makespan (min)", self.makespan_minutes),
                ("On-time delivery rate", self.on_time_delivery_rate),
                ("Machine utilization rate", self.machine_utilization_rate),
            ]
            for label, md in rows:
                pct_str = "n/a" if md.improvement_pct is None else f"{md.improvement_pct:+.2f}%"
                lines.append(
                    f"  - {label}: EDD={md.baseline} | CP-SAT={md.optimized} | "
                    f"delta={md.delta} ({pct_str})"
                )

        lines.append(
            "Unavailable KPIs (missing actual/scrap/energy data): "
            + ", ".join(self.baseline_kpi.unavailable_kpis)
        )
        return "\n".join(lines)


def _metric_delta(
    baseline: float,
    optimized: float,
    *,
    lower_is_better: bool,
) -> MetricDelta:
    if isinstance(baseline, int) and isinstance(optimized, int):
        delta: float | int = optimized - baseline
    else:
        delta = round(float(optimized) - float(baseline), 6)

    if baseline == 0:
        improvement_pct: float | None = None
    elif lower_is_better:
        improvement_pct = round((float(baseline) - float(optimized)) / float(baseline) * 100.0, 2)
    else:
        improvement_pct = round((float(optimized) - float(baseline)) / float(baseline) * 100.0, 2)

    return MetricDelta(
        baseline=baseline,
        optimized=optimized,
        delta=delta,
        improvement_pct=improvement_pct,
    )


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
        max(config.horizon_days, math.ceil(max_end / 1440) + 1) if max_end > 0 else config.horizon_days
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


def compare_plans(
    dataset: PlanningDataset,
    config: ScheduleConfig,
    baseline_plan: SchedulePlan,
    optimized_result: CpSatSolveResult,
) -> ScheduleComparison:
    """Compare an EDD baseline plan against a CP-SAT solve result on identical inputs."""
    baseline_kpi = compute_plan_kpis(dataset, baseline_plan, config)
    disclaimer = (
        "Demo verisi - gercek fabrika basarisi degildir"
        if dataset.is_demo_data
        else "Dogrulanmis veri"
    )
    plan_start = config.plan_start_utc.astimezone(UTC)

    if optimized_result.plan is None:
        return ScheduleComparison(
            is_demo_data=dataset.is_demo_data,
            data_disclaimer=disclaimer,
            plan_start_utc=plan_start,
            site_timezone=config.site_timezone,
            include_downtime=config.include_downtime,
            baseline_plan=baseline_plan,
            optimized_plan=None,
            optimized_status=optimized_result.status,
            solve_time_seconds=optimized_result.solve_time_seconds,
            baseline_kpi=baseline_kpi,
            optimized_kpi=None,
            weighted_lateness=None,
            total_lateness=None,
            setup_minutes=None,
            makespan_minutes=None,
            on_time_delivery_rate=None,
            machine_utilization_rate=None,
        )

    optimized_kpi = compute_plan_kpis(dataset, optimized_result.plan, config)
    return ScheduleComparison(
        is_demo_data=dataset.is_demo_data,
        data_disclaimer=disclaimer,
        plan_start_utc=plan_start,
        site_timezone=config.site_timezone,
        include_downtime=config.include_downtime,
        baseline_plan=baseline_plan,
        optimized_plan=optimized_result.plan,
        optimized_status=optimized_result.status,
        solve_time_seconds=optimized_result.solve_time_seconds,
        baseline_kpi=baseline_kpi,
        optimized_kpi=optimized_kpi,
        weighted_lateness=_metric_delta(
            baseline_kpi.weighted_lateness_minutes,
            optimized_kpi.weighted_lateness_minutes,
            lower_is_better=True,
        ),
        total_lateness=_metric_delta(
            baseline_kpi.total_lateness_minutes,
            optimized_kpi.total_lateness_minutes,
            lower_is_better=True,
        ),
        setup_minutes=_metric_delta(
            baseline_kpi.total_setup_minutes,
            optimized_kpi.total_setup_minutes,
            lower_is_better=True,
        ),
        makespan_minutes=_metric_delta(
            baseline_kpi.makespan_minutes,
            optimized_kpi.makespan_minutes,
            lower_is_better=True,
        ),
        on_time_delivery_rate=_metric_delta(
            baseline_kpi.on_time_delivery_rate,
            optimized_kpi.on_time_delivery_rate,
            lower_is_better=False,
        ),
        machine_utilization_rate=_metric_delta(
            baseline_kpi.machine_utilization_rate,
            optimized_kpi.machine_utilization_rate,
            lower_is_better=False,
        ),
    )


def compare_edd_vs_cpsat(
    dataset: PlanningDataset,
    config: ScheduleConfig,
    solver_config: CpSatConfig | None = None,
) -> ScheduleComparison:
    """Run EDD and CP-SAT on identical inputs, verify both plans, and return comparison KPIs."""
    baseline_plan = schedule_edd(dataset, config)
    baseline_violations = verify_schedule(dataset, baseline_plan, config)
    if baseline_violations:
        raise RuntimeError(
            "EDD baseline plan failed verification: " + "; ".join(baseline_violations)
        )

    optimized_result = solve_cpsat(dataset, config, solver_config)
    if optimized_result.plan is not None:
        optimized_violations = verify_schedule(dataset, optimized_result.plan, config)
        if optimized_violations:
            raise RuntimeError(
                "CP-SAT plan failed verification: " + "; ".join(optimized_violations)
            )

    return compare_plans(dataset, config, baseline_plan, optimized_result)
