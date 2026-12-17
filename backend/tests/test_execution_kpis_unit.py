"""Unit tests for Phase 6 / S5.3 Plan-vs-Actual variance and measured KPI engine."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from carpet_planner.analytics.execution_kpis import (
    ActualExecutionRecord,
    PlannedOperationRecord,
    compute_plan_vs_actual_report,
)
from carpet_planner.api.execution_schemas import PauseAssignmentRequest


def test_compute_plan_vs_actual_report_handles_empty_actuals_honestly() -> None:
    base = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
    plan_id = uuid.uuid4()
    planned = [
        PlannedOperationRecord(
            assignment_id=uuid.uuid4(),
            order_no="ORD-001",
            product_code="CARP-A",
            operation_code="WEAVE",
            sequence_no=1,
            machine_code="L01",
            assigned_quantity=100.0,
            planned_start_utc=base,
            planned_end_utc=base + timedelta(minutes=120),
            setup_minutes=15,
            status="planned",
            requested_due_at_utc=base + timedelta(hours=8),
        )
    ]

    report = compute_plan_vs_actual_report(plan_id, "Pilot v1", planned, [])
    assert report.schedule_adherence.value is None
    assert report.schedule_adherence.unavailable_reason is not None
    assert report.on_time_delivery.value is None
    assert report.scrap_rate.value is None
    assert report.machine_utilization.value is None
    assert report.energy_per_good_unit.value is None
    assert report.data_quality.missing_actuals_count == 1
    assert any("no recorded actuals" in w.lower() for w in report.data_quality.warnings)


def test_compute_plan_vs_actual_report_measures_kpis_and_blocks_partial_energy() -> None:
    base = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
    plan_id = uuid.uuid4()
    a1 = uuid.uuid4()
    a2 = uuid.uuid4()
    a3 = uuid.uuid4()

    planned = [
        # ORD-001 op 1 (adherent: +10 min start, +10 min end)
        PlannedOperationRecord(
            assignment_id=a1,
            order_no="ORD-001",
            product_code="CARP-A",
            operation_code="WEAVE",
            sequence_no=1,
            machine_code="L01",
            assigned_quantity=100.0,
            planned_start_utc=base,
            planned_end_utc=base + timedelta(minutes=100),
            setup_minutes=10,
            status="completed",
            requested_due_at_utc=base + timedelta(minutes=220),
        ),
        # ORD-001 op 2 (late beyond tolerance +30 min end, and misses order due)
        PlannedOperationRecord(
            assignment_id=a2,
            order_no="ORD-001",
            product_code="CARP-A",
            operation_code="FINISHING",
            sequence_no=2,
            machine_code="F01",
            assigned_quantity=100.0,
            planned_start_utc=base + timedelta(minutes=110),
            planned_end_utc=base + timedelta(minutes=210),
            setup_minutes=0,
            status="completed",
            requested_due_at_utc=base + timedelta(minutes=220),
        ),
        # ORD-002 op 1 (unfinished: only started, no end -> excluded from OTD denominator)
        PlannedOperationRecord(
            assignment_id=a3,
            order_no="ORD-002",
            product_code="CARP-B",
            operation_code="WEAVE",
            sequence_no=1,
            machine_code="L02",
            assigned_quantity=50.0,
            planned_start_utc=base,
            planned_end_utc=base + timedelta(minutes=60),
            setup_minutes=10,
            status="started",
            requested_due_at_utc=base + timedelta(hours=4),
        ),
    ]

    actuals = [
        ActualExecutionRecord(
            actual_id=uuid.uuid4(),
            plan_assignment_id=a1,
            machine_code="L01",
            operation_code="WEAVE",
            started_at_utc=base + timedelta(minutes=10),
            ended_at_utc=base + timedelta(minutes=110),
            good_quantity=95.0,
            scrap_quantity=5.0,
            energy_kwh=250.0,
            downtime_minutes=10,
            downtime_reason="Yarn break",
            source_type="manual",
        ),
        ActualExecutionRecord(
            actual_id=uuid.uuid4(),
            plan_assignment_id=a2,
            machine_code="F01",
            operation_code="FINISHING",
            started_at_utc=base + timedelta(minutes=120),
            ended_at_utc=base + timedelta(minutes=240),
            good_quantity=90.0,
            scrap_quantity=10.0,
            energy_kwh=None,  # Missing meter on second op!
            downtime_minutes=20,
            downtime_reason="Roll change",
            source_type="manual",
        ),
        ActualExecutionRecord(
            actual_id=uuid.uuid4(),
            plan_assignment_id=a3,
            machine_code="L02",
            operation_code="WEAVE",
            started_at_utc=base + timedelta(minutes=5),
            ended_at_utc=None,
            good_quantity=0.0,
            scrap_quantity=0.0,
            energy_kwh=None,
            downtime_minutes=0,
            downtime_reason=None,
            source_type="manual",
        ),
    ]

    report = compute_plan_vs_actual_report(
        plan_id,
        "Pilot v1",
        planned,
        actuals,
        adherence_tolerance_minutes=15,
    )

    # Adherence: a1 is adherent (True), a2 is not (False), a3 unmeasured -> 1/2 = 0.5
    assert report.schedule_adherence.value == pytest.approx(0.5)
    assert report.schedule_adherence.numerator == 1.0
    assert report.schedule_adherence.denominator == 2.0

    # OTD: only ORD-001 completed, finished at +240 > +220 due -> 0/1 = 0.0
    assert report.on_time_delivery.value == pytest.approx(0.0)
    assert report.on_time_delivery.numerator == 0.0
    assert report.on_time_delivery.denominator == 1.0

    # Scrap rate: (5 + 10) / (95 + 5 + 90 + 10) = 15 / 200 = 0.075
    assert report.scrap_rate.value == pytest.approx(0.075)

    # Utilization: a1 elapsed 100 - 10 = 90; a2 elapsed 120 - 20 = 100 -> 190 / 220 = 0.8636
    assert report.machine_utilization.value == pytest.approx(190.0 / 220.0, abs=1e-4)

    # Energy per unit MUST be None when any output actual lacks energy_kwh
    assert report.energy_per_good_unit.value is None
    assert "missing" in (report.energy_per_good_unit.unavailable_reason or "").lower()

    # Now supply energy on a2 -> energy_per_good_unit should compute honestly.
    actuals_complete = [
        actuals[0],
        ActualExecutionRecord(
            actual_id=actuals[1].actual_id,
            plan_assignment_id=a2,
            machine_code="F01",
            operation_code="FINISHING",
            started_at_utc=actuals[1].started_at_utc,
            ended_at_utc=actuals[1].ended_at_utc,
            good_quantity=90.0,
            scrap_quantity=10.0,
            energy_kwh=120.0,
            downtime_minutes=20,
            downtime_reason="Roll change",
            source_type="manual",
        ),
        actuals[2],
    ]
    complete_report = compute_plan_vs_actual_report(plan_id, "Pilot v1", planned, actuals_complete)
    assert complete_report.energy_per_good_unit.value == pytest.approx(370.0 / 185.0, abs=1e-4)


def test_paused_operation_counts_utilization_without_fake_completion() -> None:
    base = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
    plan_id = uuid.uuid4()
    a1 = uuid.uuid4()

    planned = [
        PlannedOperationRecord(
            assignment_id=a1,
            order_no="ORD-PAUSE-1",
            product_code="CARP-P",
            operation_code="WEAVE",
            sequence_no=1,
            machine_code="L01",
            assigned_quantity=100.0,
            planned_start_utc=base,
            planned_end_utc=base + timedelta(minutes=120),
            setup_minutes=10,
            status="released",
            requested_due_at_utc=base + timedelta(hours=6),
        )
    ]
    actuals = [
        ActualExecutionRecord(
            actual_id=uuid.uuid4(),
            plan_assignment_id=a1,
            machine_code="L01",
            operation_code="WEAVE",
            started_at_utc=base,
            ended_at_utc=base + timedelta(minutes=60),
            good_quantity=30.0,
            scrap_quantity=2.0,
            energy_kwh=40.0,
            downtime_minutes=10,
            downtime_reason="Yarn break",
            source_type="manual",
        )
    ]

    report = compute_plan_vs_actual_report(plan_id, "Pilot v1", planned, actuals)
    assert report.data_quality.completed_operations_count == 0
    assert report.schedule_adherence.value is None
    assert report.on_time_delivery.value is None
    assert report.actual_makespan_minutes is None
    assert report.operations[0].actual_end_utc is None
    assert report.operations[0].adherent is None
    assert report.machine_utilization.value == pytest.approx(50.0 / 60.0, abs=1e-4)
    assert report.scrap_rate.value == pytest.approx(2.0 / 32.0, abs=1e-4)
    assert report.total_downtime_minutes == 10
    assert report.energy_per_good_unit.value == pytest.approx(40.0 / 30.0, abs=1e-4)
    assert report.period_end_utc == base + timedelta(minutes=120)


def test_pause_assignment_request_validation() -> None:
    valid = PauseAssignmentRequest(
        downtime_minutes=10,
        downtime_reason="Yarn break",
        good_quantity=Decimal("12.5"),
    )
    assert valid.downtime_minutes == 10

    with pytest.raises(ValidationError):
        PauseAssignmentRequest(downtime_minutes=-1)
    with pytest.raises(ValidationError):
        PauseAssignmentRequest(good_quantity=Decimal("-0.1"))
    with pytest.raises(ValidationError):
        PauseAssignmentRequest(scrap_quantity=Decimal(-1))
    with pytest.raises(ValidationError):
        PauseAssignmentRequest(energy_kwh=Decimal(-5))
