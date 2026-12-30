"""Application service mapping demo CSV dataset and comparison analytics to API DTOs."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from carpet_planner.analytics import MetricDelta, PlanKpiReport, compare_edd_vs_cpsat
from carpet_planner.api.schemas import (
    ComparisonDeltasDto,
    DemoCompareRequest,
    DemoCompareResponse,
    DemoDatasetSummaryResponse,
    DemoRescheduleRequest,
    DemoRescheduleResponse,
    DowntimeDto,
    MachineInfoDto,
    MachineKpiDto,
    MetricDeltaDto,
    OperationChangeDto,
    OrderSummaryDto,
    PlanKpiDto,
    RescheduleSummaryDto,
    ScheduledOperationDto,
    SchedulePlanDto,
    ValidationIssueDto,
)
from carpet_planner.integrations import load_demo_dataset
from carpet_planner.optimization import (
    CpSatConfig,
    RescheduleConfig,
    reschedule_after_downtime,
    solve_cpsat,
)
from carpet_planner.planning import (
    PlanningDataset,
    ScheduleConfig,
    SchedulePlan,
    ValidationIssue,
    schedule_edd,
)

DEMO_SITE_TIMEZONE = "Europe/Istanbul"
DEMO_PLAN_START_UTC = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
_DEFAULT_DEMO_DIR = Path(__file__).resolve().parents[4] / "data" / "demo"


def _resolve_demo_dir(data_dir: Path | None) -> Path:
    return data_dir if data_dir is not None else _DEFAULT_DEMO_DIR


def _load_valid_demo(data_dir: Path | None) -> tuple[PlanningDataset, tuple[ValidationIssue, ...]]:
    result = load_demo_dataset(_resolve_demo_dir(data_dir))
    if not result.is_valid or result.dataset is None:
        raise ValueError(result.format_report())
    return result.dataset, result.warnings


def _map_machines(dataset: PlanningDataset) -> list[MachineInfoDto]:
    seen: dict[str, str] = {}
    for cap in dataset.machine_capabilities:
        seen.setdefault(cap.machine_code, cap.machine_group)
    return [
        MachineInfoDto(machine_code=code, machine_group=seen[code])
        for code in sorted(seen)
    ]


def _map_warnings(warnings: tuple[ValidationIssue, ...]) -> list[ValidationIssueDto]:
    return [
        ValidationIssueDto(
            severity=w.severity,
            file_name=w.file_name,
            row_number=w.row_number,
            field=w.field,
            code=w.code,
            message=w.message,
        )
        for w in warnings
    ]


def _map_downtimes(dataset: PlanningDataset) -> list[DowntimeDto]:
    return [
        DowntimeDto(
            machine_code=dt.machine_code,
            event_type=dt.event_type,
            starts_at_utc=dt.starts_at_utc,
            ends_at_utc=dt.ends_at_utc,
            reason=dt.reason,
        )
        for dt in dataset.downtimes
    ]


def _map_kpi(report: PlanKpiReport) -> PlanKpiDto:
    return PlanKpiDto(
        algorithm=report.algorithm,
        status=report.status,
        is_demo_data=report.is_demo_data,
        total_orders=report.total_orders,
        on_time_orders=report.on_time_orders,
        late_orders=report.late_orders,
        on_time_delivery_rate=report.on_time_delivery_rate,
        total_lateness_minutes=report.total_lateness_minutes,
        weighted_lateness_minutes=report.weighted_lateness_minutes,
        total_setup_minutes=report.total_setup_minutes,
        total_processing_minutes=report.total_processing_minutes,
        makespan_minutes=report.makespan_minutes,
        machine_utilization_rate=report.machine_utilization_rate,
        per_machine=[
            MachineKpiDto(
                machine_code=m.machine_code,
                operation_count=m.operation_count,
                processing_minutes=m.processing_minutes,
                setup_minutes=m.setup_minutes,
                available_minutes=m.available_minutes,
                utilization_rate=m.utilization_rate,
            )
            for m in report.per_machine
        ],
        unavailable_kpis=list(report.unavailable_kpis),
    )


def _map_delta(md: MetricDelta) -> MetricDeltaDto:
    return MetricDeltaDto(
        baseline=md.baseline,
        optimized=md.optimized,
        delta=md.delta,
        improvement_pct=md.improvement_pct,
    )


def _map_plan(dataset: PlanningDataset, plan: SchedulePlan) -> SchedulePlanDto:
    products = {p.product_code: p for p in dataset.products}
    orders = {o.order_no: o for o in dataset.orders}
    summaries = {s.order_no: s for s in plan.order_summaries}

    op_dtos: list[ScheduledOperationDto] = []
    for op in plan.operations:
        product = products[op.product_code]
        order = orders[op.order_no]
        summary = summaries[op.order_no]
        op_dtos.append(
            ScheduledOperationDto(
                order_no=op.order_no,
                product_code=op.product_code,
                pattern_code=product.pattern_code,
                color_code=product.color_code,
                quantity=order.quantity,
                uom=order.uom,
                priority=order.priority,
                sequence_no=op.sequence_no,
                operation_code=op.operation_code,
                machine_group=op.machine_group,
                machine_code=op.machine_code,
                setup_start_minute=op.setup_start_minute,
                setup_end_minute=op.setup_end_minute,
                start_minute=op.start_minute,
                end_minute=op.end_minute,
                setup_start_utc=op.setup_start_utc,
                start_utc=op.start_utc,
                end_utc=op.end_utc,
                setup_minutes=op.setup_minutes,
                processing_minutes=op.processing_minutes,
                requested_due_at_utc=order.requested_due_at_utc,
                is_late=summary.lateness_minutes > 0,
                lateness_minutes=summary.lateness_minutes,
            )
        )

    summary_dtos = [
        OrderSummaryDto(
            order_no=s.order_no,
            product_code=s.product_code,
            priority=s.priority,
            requested_due_at_utc=s.requested_due_at_utc,
            completed_at_utc=s.completed_at_utc,
            lateness_minutes=s.lateness_minutes,
            weighted_lateness_minutes=s.weighted_lateness_minutes,
        )
        for s in plan.order_summaries
    ]
    return SchedulePlanDto(
        algorithm=plan.algorithm,
        status=plan.status,
        is_draft=True,
        is_demo_data=plan.is_demo_data,
        plan_start_utc=plan.plan_start_utc,
        site_timezone=plan.site_timezone,
        operations=op_dtos,
        order_summaries=summary_dtos,
    )


def get_demo_dataset_summary(data_dir: Path | None = None) -> DemoDatasetSummaryResponse:
    """Load the demo dataset and return summary metadata and warnings."""
    dataset, warnings = _load_valid_demo(data_dir)
    disclaimer = (
        "Demo verisi — gerçek fabrika verisi değildir"
        if dataset.is_demo_data
        else "Doğrulanmış veri"
    )
    return DemoDatasetSummaryResponse(
        is_demo_data=dataset.is_demo_data,
        data_disclaimer=disclaimer,
        site_timezone=DEMO_SITE_TIMEZONE,
        plan_start_utc=DEMO_PLAN_START_UTC,
        product_count=len(dataset.products),
        machine_count=len({c.machine_code for c in dataset.machine_capabilities}),
        order_count=len(dataset.orders),
        machines=_map_machines(dataset),
        downtimes=_map_downtimes(dataset),
        warnings=_map_warnings(warnings),
    )


def run_demo_comparison(
    request: DemoCompareRequest, data_dir: Path | None = None
) -> DemoCompareResponse:
    """Run EDD vs CP-SAT comparison on the demo dataset and map to DTOs."""
    dataset, warnings = _load_valid_demo(data_dir)
    config = ScheduleConfig(
        plan_start_utc=DEMO_PLAN_START_UTC,
        site_timezone=DEMO_SITE_TIMEZONE,
        horizon_days=60,
        include_downtime=request.include_downtime,
    )
    solver_config = CpSatConfig(max_time_seconds=request.max_time_seconds)
    comparison = compare_edd_vs_cpsat(dataset, config, solver_config)

    constraints_applied = [
        "Makine-ürün-operasyon uyumluluğu (örneğin Shaggy yalnız L03-L04)",
        "Aynı makinede çakışmama (tek iş/anda)",
        "Rota önceliği (WEAVE → FINISH) ve minimum bekleme süresi (120 dk)",
        "Vardiya takvimi (Pzt-Cmt 08:00-00:00, Pazar duraklama, saat dilimi Europe/Istanbul)",
        "Sıra bağımlı desen/renk değişim hazırlık süresi matrisi",
        "Sipariş öncelik ağırlıklı gecikme ve makespan amaç fonksiyonu",
    ]
    if request.include_downtime:
        constraints_applied.append("Planlı/plansız duruş pencereleri takvimden düşüldü")
    else:
        constraints_applied.append("Arıza/duruş pencereleri bu karşılaştırmada devre dışı")

    deltas_dto: ComparisonDeltasDto | None = None
    if (
        comparison.weighted_lateness is not None
        and comparison.total_lateness is not None
        and comparison.setup_minutes is not None
        and comparison.makespan_minutes is not None
        and comparison.on_time_delivery_rate is not None
        and comparison.machine_utilization_rate is not None
    ):
        deltas_dto = ComparisonDeltasDto(
            weighted_lateness=_map_delta(comparison.weighted_lateness),
            total_lateness=_map_delta(comparison.total_lateness),
            setup_minutes=_map_delta(comparison.setup_minutes),
            makespan_minutes=_map_delta(comparison.makespan_minutes),
            on_time_delivery_rate=_map_delta(comparison.on_time_delivery_rate),
            machine_utilization_rate=_map_delta(comparison.machine_utilization_rate),
        )

    return DemoCompareResponse(
        is_demo_data=comparison.is_demo_data,
        data_disclaimer=comparison.data_disclaimer,
        plan_start_utc=comparison.plan_start_utc,
        site_timezone=comparison.site_timezone,
        include_downtime=comparison.include_downtime,
        optimized_status=comparison.optimized_status,
        solver_status=comparison.solver_status,
        solution_source=comparison.solution_source,
        solve_time_seconds=round(comparison.solve_time_seconds, 3),
        constraints_applied=constraints_applied,
        warnings=_map_warnings(warnings),
        machines=_map_machines(dataset),
        downtimes=_map_downtimes(dataset),
        baseline_kpi=_map_kpi(comparison.baseline_kpi),
        optimized_kpi=(
            _map_kpi(comparison.optimized_kpi) if comparison.optimized_kpi is not None else None
        ),
        deltas=deltas_dto,
        baseline_plan=_map_plan(dataset, comparison.baseline_plan),
        optimized_plan=(
            _map_plan(dataset, comparison.optimized_plan)
            if comparison.optimized_plan is not None
            else None
        ),
    )


def run_demo_reschedule(
    request: DemoRescheduleRequest, data_dir: Path | None = None
) -> DemoRescheduleResponse:
    """Run the demo breakdown rescheduling scenario using ``downtime.csv``."""
    dataset, warnings = _load_valid_demo(data_dir)
    if not dataset.downtimes:
        raise ValueError("Demo dataset contains no downtime events for rescheduling.")

    config = ScheduleConfig(
        plan_start_utc=DEMO_PLAN_START_UTC,
        site_timezone=DEMO_SITE_TIMEZONE,
        horizon_days=60,
        include_downtime=False,
    )
    base_res = solve_cpsat(
        dataset, config, CpSatConfig(max_time_seconds=min(4.0, request.max_time_seconds))
    )
    base_plan = base_res.plan if base_res.plan is not None else schedule_edd(dataset, config)

    event_time_utc = min(dt.starts_at_utc for dt in dataset.downtimes)
    res_result = reschedule_after_downtime(
        dataset=dataset,
        base_plan=base_plan,
        config=config,
        reschedule_config=RescheduleConfig(
            event_time_utc=event_time_utc,
            max_time_seconds=request.max_time_seconds,
            deviation_weight=request.deviation_weight,
        ),
    )

    disclaimer = (
        "Demo verisi — gerçek fabrika başarısı değildir"
        if dataset.is_demo_data
        else "Doğrulanmış veri"
    )
    return DemoRescheduleResponse(
        is_demo_data=dataset.is_demo_data,
        data_disclaimer=disclaimer,
        plan_start_utc=DEMO_PLAN_START_UTC,
        site_timezone=DEMO_SITE_TIMEZONE,
        event_time_utc=res_result.event_time_utc,
        status=res_result.status,
        solve_time_seconds=round(res_result.solve_time_seconds, 3),
        downtimes_applied=_map_downtimes(dataset),
        machines=_map_machines(dataset),
        warnings=_map_warnings(warnings),
        summary=RescheduleSummaryDto(
            completed_count=res_result.completed_count,
            in_progress_locked_count=res_result.in_progress_locked_count,
            in_progress_paused_count=res_result.in_progress_paused_count,
            reassigned_count=res_result.reassigned_count,
            shifted_count=res_result.shifted_count,
            unchanged_unstarted_count=res_result.unchanged_unstarted_count,
            weighted_lateness_delta=res_result.weighted_lateness_delta,
            total_lateness_delta=res_result.total_lateness_delta,
            makespan_delta=res_result.makespan_delta,
            setup_delta=res_result.setup_delta,
        ),
        original_kpi=_map_kpi(res_result.original_kpi),
        rescheduled_kpi=(
            _map_kpi(res_result.rescheduled_kpi)
            if res_result.rescheduled_kpi is not None
            else None
        ),
        changes=[
            OperationChangeDto(
                order_no=c.order_no,
                sequence_no=c.sequence_no,
                operation_code=c.operation_code,
                status=c.status,
                old_machine_code=c.old_machine_code,
                new_machine_code=c.new_machine_code,
                old_start_utc=c.old_start_utc,
                new_start_utc=c.new_start_utc,
                old_end_utc=c.old_end_utc,
                new_end_utc=c.new_end_utc,
                start_shift_minutes=c.start_shift_minutes,
                end_shift_minutes=c.end_shift_minutes,
            )
            for c in res_result.changes
        ],
        original_plan=_map_plan(dataset, res_result.original_plan),
        rescheduled_plan=(
            _map_plan(dataset, res_result.rescheduled_plan)
            if res_result.rescheduled_plan is not None
            else None
        ),
    )
