"""Pure-domain Plan-vs-Actual variance and measured KPI engine (Phase 6 / S5.3)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class PlannedOperationRecord:
    """Normalized planned operation row from an active or selected production plan."""

    assignment_id: uuid.UUID
    order_no: str
    product_code: str
    operation_code: str
    sequence_no: int
    machine_code: str
    assigned_quantity: float
    planned_start_utc: datetime
    planned_end_utc: datetime
    setup_minutes: int
    status: str
    requested_due_at_utc: datetime


@dataclass(frozen=True)
class ActualExecutionRecord:
    """Normalized production actual record captured on the shop floor."""

    actual_id: uuid.UUID
    plan_assignment_id: uuid.UUID | None
    machine_code: str
    operation_code: str
    started_at_utc: datetime | None
    ended_at_utc: datetime | None
    good_quantity: float
    scrap_quantity: float
    energy_kwh: float | None
    downtime_minutes: int
    downtime_reason: str | None
    source_type: str


@dataclass(frozen=True)
class MeasuredKpiValue:
    """Measured KPI with explicit numerator, denominator, basis, or unavailability reason."""

    value: float | None
    numerator: float | None
    denominator: float | None
    unit: str
    basis: str
    unavailable_reason: str | None


@dataclass(frozen=True)
class OperationVarianceRow:
    """Per-operation comparison between planned schedule and shop-floor actuals."""

    assignment_id: uuid.UUID
    order_no: str
    product_code: str
    operation_code: str
    sequence_no: int
    machine_code: str
    assignment_status: str
    planned_start_utc: datetime
    planned_end_utc: datetime
    actual_start_utc: datetime | None
    actual_end_utc: datetime | None
    start_delay_minutes: int | None
    end_delay_minutes: int | None
    planned_duration_minutes: int
    actual_duration_minutes: int | None
    planned_quantity: float
    good_quantity: float
    scrap_quantity: float
    downtime_minutes: int
    energy_kwh: float | None
    adherent: bool | None
    has_actual: bool


@dataclass(frozen=True)
class ExecutionDataQuality:
    """Completeness and telemetry diagnostics accompanying a Plan-vs-Actual report."""

    planned_operations_count: int
    operations_with_actuals_count: int
    completed_operations_count: int
    missing_actuals_count: int
    energy_measured_count: int
    total_downtime_minutes: int
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class PlanVsActualReport:
    """Full Plan-vs-Actual execution variance and measured KPI summary."""

    plan_id: uuid.UUID
    plan_name: str
    period_start_utc: datetime | None
    period_end_utc: datetime | None
    adherence_tolerance_minutes: int
    schedule_adherence: MeasuredKpiValue
    on_time_delivery: MeasuredKpiValue
    scrap_rate: MeasuredKpiValue
    machine_utilization: MeasuredKpiValue
    energy_per_good_unit: MeasuredKpiValue
    planned_makespan_minutes: int | None
    actual_makespan_minutes: int | None
    total_good_quantity: float
    total_scrap_quantity: float
    total_downtime_minutes: int
    data_quality: ExecutionDataQuality
    operations: tuple[OperationVarianceRow, ...]


def _utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def compute_plan_vs_actual_report(
    plan_id: uuid.UUID,
    plan_name: str,
    planned_ops: Sequence[PlannedOperationRecord],
    actuals: Sequence[ActualExecutionRecord],
    *,
    adherence_tolerance_minutes: int = 15,
) -> PlanVsActualReport:
    """Compute honest Plan-vs-Actual variance rows and KPIs without fabricating metrics."""
    if adherence_tolerance_minutes < 0:
        raise ValueError("adherence_tolerance_minutes must be non-negative.")

    by_assignment: dict[uuid.UUID, list[ActualExecutionRecord]] = defaultdict(list)
    unlinked_actuals = 0
    for act in actuals:
        if act.plan_assignment_id is None:
            unlinked_actuals += 1
        else:
            by_assignment[act.plan_assignment_id].append(act)

    warnings: list[str] = []
    if unlinked_actuals > 0:
        warnings.append(
            f"{unlinked_actuals} actual record(s) are not linked to a plan_assignment_id "
            "and were excluded from per-operation matching."
        )

    ordered_planned = sorted(
        planned_ops,
        key=lambda op: (_utc(op.planned_start_utc), op.order_no, op.sequence_no),
    )

    variance_rows: list[OperationVarianceRow] = []
    ops_with_actuals = 0
    completed_ops_count = 0
    energy_measured_ops = 0
    adherent_count = 0
    adherence_measured_count = 0

    total_good = 0.0
    total_scrap = 0.0
    total_downtime = 0

    util_numerator_min = 0.0
    util_denominator_min = 0.0

    output_actuals_total = 0
    output_actuals_with_energy = 0
    measured_energy_sum = 0.0

    all_actual_starts: list[datetime] = []
    all_recorded_ends: list[datetime] = []
    all_completed_ends: list[datetime] = []
    all_planned_starts: list[datetime] = []
    all_planned_ends: list[datetime] = []

    ops_by_order: dict[str, list[tuple[PlannedOperationRecord, datetime | None]]] = defaultdict(list)

    for op in ordered_planned:
        p_start = _utc(op.planned_start_utc)
        p_end = _utc(op.planned_end_utc)
        all_planned_starts.append(p_start)
        all_planned_ends.append(p_end)
        planned_dur = max(0, round((p_end - p_start).total_seconds() / 60.0))

        linked = by_assignment.get(op.assignment_id, [])
        has_actual = len(linked) > 0
        if has_actual:
            ops_with_actuals += 1

        starts = [_utc(a.started_at_utc) for a in linked if a.started_at_utc is not None]
        ends = [_utc(a.ended_at_utc) for a in linked if a.ended_at_utc is not None]
        actual_start = min(starts) if starts else None
        raw_actual_end = max(ends) if ends else None
        actual_end = raw_actual_end if op.status == "completed" else None

        if actual_start is not None:
            all_actual_starts.append(actual_start)
        if raw_actual_end is not None:
            all_recorded_ends.append(raw_actual_end)
        if actual_end is not None:
            all_completed_ends.append(actual_end)
            completed_ops_count += 1

        start_delay = (
            round((actual_start - p_start).total_seconds() / 60.0)
            if actual_start is not None
            else None
        )
        end_delay = (
            round((actual_end - p_end).total_seconds() / 60.0)
            if actual_end is not None
            else None
        )
        actual_dur = (
            max(0, round((actual_end - actual_start).total_seconds() / 60.0))
            if actual_start is not None and actual_end is not None
            else None
        )

        adherent: bool | None = None
        if start_delay is not None and end_delay is not None:
            adherent = (
                start_delay <= adherence_tolerance_minutes
                and end_delay <= adherence_tolerance_minutes
            )
            adherence_measured_count += 1
            if adherent:
                adherent_count += 1

        op_good = sum(a.good_quantity for a in linked)
        op_scrap = sum(a.scrap_quantity for a in linked)
        op_downtime = sum(a.downtime_minutes for a in linked)
        total_good += op_good
        total_scrap += op_scrap
        total_downtime += op_downtime

        # Track utilization across actual intervals that have valid timestamps.
        for act in linked:
            if act.started_at_utc is not None and act.ended_at_utc is not None:
                a_s = _utc(act.started_at_utc)
                a_e = _utc(act.ended_at_utc)
                if a_e > a_s:
                    elapsed_min = (a_e - a_s).total_seconds() / 60.0
                    productive_min = max(0.0, elapsed_min - float(act.downtime_minutes))
                    util_numerator_min += productive_min
                    util_denominator_min += elapsed_min
            if act.good_quantity > 0:
                output_actuals_total += 1
                if act.energy_kwh is not None:
                    output_actuals_with_energy += 1
                    measured_energy_sum += act.energy_kwh

        relevant_for_op_energy = [
            a for a in linked if a.good_quantity > 0 or a.ended_at_utc is not None
        ]
        op_energy: float | None = None
        if relevant_for_op_energy and all(a.energy_kwh is not None for a in relevant_for_op_energy):
            op_energy = round(sum(a.energy_kwh or 0.0 for a in relevant_for_op_energy), 4)
            energy_measured_ops += 1

        ops_by_order[op.order_no].append((op, actual_end))
        variance_rows.append(
            OperationVarianceRow(
                assignment_id=op.assignment_id,
                order_no=op.order_no,
                product_code=op.product_code,
                operation_code=op.operation_code,
                sequence_no=op.sequence_no,
                machine_code=op.machine_code,
                assignment_status=op.status,
                planned_start_utc=p_start,
                planned_end_utc=p_end,
                actual_start_utc=actual_start,
                actual_end_utc=actual_end,
                start_delay_minutes=start_delay,
                end_delay_minutes=end_delay,
                planned_duration_minutes=planned_dur,
                actual_duration_minutes=actual_dur,
                planned_quantity=round(op.assigned_quantity, 4),
                good_quantity=round(op_good, 4),
                scrap_quantity=round(op_scrap, 4),
                downtime_minutes=op_downtime,
                energy_kwh=op_energy,
                adherent=adherent,
                has_actual=has_actual,
            )
        )

    missing_actuals = len(ordered_planned) - ops_with_actuals
    if len(ordered_planned) == 0:
        warnings.append("Selected plan has zero planned operations.")
    elif missing_actuals > 0:
        warnings.append(
            f"{missing_actuals} of {len(ordered_planned)} planned operation(s) have no recorded actuals yet."
        )

    # 1. Schedule Adherence
    if adherence_measured_count > 0:
        schedule_adherence = MeasuredKpiValue(
            value=round(adherent_count / adherence_measured_count, 4),
            numerator=float(adherent_count),
            denominator=float(adherence_measured_count),
            unit="ratio",
            basis=(
                f"operations starting and ending within +{adherence_tolerance_minutes} min of plan"
            ),
            unavailable_reason=None,
        )
    else:
        schedule_adherence = MeasuredKpiValue(
            value=None,
            numerator=None,
            denominator=0.0,
            unit="ratio",
            basis=(
                f"operations starting and ending within +{adherence_tolerance_minutes} min of plan"
            ),
            unavailable_reason="No operations have both actual start and end timestamps.",
        )

    # 2. On-Time Delivery (across orders whose planned ops all have actual_end_utc)
    completed_orders = 0
    on_time_orders = 0
    for order_entries in ops_by_order.values():
        if all(end_dt is not None for _, end_dt in order_entries):
            completed_orders += 1
            order_due = _utc(order_entries[0][0].requested_due_at_utc)
            max_end = max(end_dt for _, end_dt in order_entries if end_dt is not None)
            if max_end <= order_due:
                on_time_orders += 1

    if completed_orders > 0:
        on_time_delivery = MeasuredKpiValue(
            value=round(on_time_orders / completed_orders, 4),
            numerator=float(on_time_orders),
            denominator=float(completed_orders),
            unit="ratio",
            basis="completed planned orders finishing on or before requested_due_at",
            unavailable_reason=None,
        )
    else:
        on_time_delivery = MeasuredKpiValue(
            value=None,
            numerator=None,
            denominator=0.0,
            unit="ratio",
            basis="completed planned orders finishing on or before requested_due_at",
            unavailable_reason="No planned orders are fully completed with actual end timestamps.",
        )

    # 3. Scrap Rate
    total_produced = total_good + total_scrap
    if total_produced > 0:
        scrap_rate = MeasuredKpiValue(
            value=round(total_scrap / total_produced, 4),
            numerator=round(total_scrap, 4),
            denominator=round(total_produced, 4),
            unit="ratio",
            basis="scrap_quantity / (good_quantity + scrap_quantity)",
            unavailable_reason=None,
        )
    else:
        scrap_rate = MeasuredKpiValue(
            value=None,
            numerator=None,
            denominator=0.0,
            unit="ratio",
            basis="scrap_quantity / (good_quantity + scrap_quantity)",
            unavailable_reason="No measured production quantity recorded (good + scrap = 0).",
        )

    # 4. Machine Utilization
    if util_denominator_min > 0:
        machine_utilization = MeasuredKpiValue(
            value=round(util_numerator_min / util_denominator_min, 4),
            numerator=round(util_numerator_min, 2),
            denominator=round(util_denominator_min, 2),
            unit="ratio",
            basis="(elapsed run minutes - recorded downtime minutes) / elapsed run minutes",
            unavailable_reason=None,
        )
    else:
        machine_utilization = MeasuredKpiValue(
            value=None,
            numerator=None,
            denominator=0.0,
            unit="ratio",
            basis="(elapsed run minutes - recorded downtime minutes) / elapsed run minutes",
            unavailable_reason="No measured machine run intervals recorded.",
        )

    # 5. Energy per Good Unit
    if total_good <= 0:
        energy_per_good_unit = MeasuredKpiValue(
            value=None,
            numerator=None,
            denominator=0.0,
            unit="kWh/unit",
            basis="measured energy_kwh / good_quantity",
            unavailable_reason="No good quantity recorded.",
        )
    elif output_actuals_with_energy < output_actuals_total:
        warnings.append(
            "Energy telemetry is incomplete across output actual records; "
            "energy_per_good_unit is omitted instead of estimating."
        )
        energy_per_good_unit = MeasuredKpiValue(
            value=None,
            numerator=None,
            denominator=round(total_good, 4),
            unit="kWh/unit",
            basis="measured energy_kwh / good_quantity",
            unavailable_reason="Energy meter readings missing for one or more actual records.",
        )
    else:
        energy_per_good_unit = MeasuredKpiValue(
            value=round(measured_energy_sum / total_good, 4),
            numerator=round(measured_energy_sum, 4),
            denominator=round(total_good, 4),
            unit="kWh/unit",
            basis="measured energy_kwh / good_quantity",
            unavailable_reason=None,
        )

    period_candidates = [*all_planned_starts, *all_planned_ends, *all_actual_starts, *all_recorded_ends]
    period_start = min(period_candidates) if period_candidates else None
    period_end = max(period_candidates) if period_candidates else None
    planned_makespan = (
        round((max(all_planned_ends) - min(all_planned_starts)).total_seconds() / 60.0)
        if all_planned_starts and all_planned_ends
        else None
    )
    actual_makespan = (
        round((max(all_completed_ends) - min(all_actual_starts)).total_seconds() / 60.0)
        if all_actual_starts and all_completed_ends
        else None
    )

    return PlanVsActualReport(
        plan_id=plan_id,
        plan_name=plan_name,
        period_start_utc=period_start,
        period_end_utc=period_end,
        adherence_tolerance_minutes=adherence_tolerance_minutes,
        schedule_adherence=schedule_adherence,
        on_time_delivery=on_time_delivery,
        scrap_rate=scrap_rate,
        machine_utilization=machine_utilization,
        energy_per_good_unit=energy_per_good_unit,
        planned_makespan_minutes=planned_makespan,
        actual_makespan_minutes=actual_makespan,
        total_good_quantity=round(total_good, 4),
        total_scrap_quantity=round(total_scrap, 4),
        total_downtime_minutes=total_downtime,
        data_quality=ExecutionDataQuality(
            planned_operations_count=len(ordered_planned),
            operations_with_actuals_count=ops_with_actuals,
            completed_operations_count=completed_ops_count,
            missing_actuals_count=missing_actuals,
            energy_measured_count=energy_measured_ops,
            total_downtime_minutes=total_downtime,
            warnings=tuple(warnings),
        ),
        operations=tuple(variance_rows),
    )
