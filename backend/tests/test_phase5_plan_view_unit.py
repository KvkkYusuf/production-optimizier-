"""Unit tests for Phase 5 CSV neutralization, schedule CSV rendering, and CP-SAT modes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from carpet_planner.optimization import CpSatConfig, solve_cpsat
from carpet_planner.planning import (
    MachineCapability,
    Order,
    PlanningDataset,
    Product,
    ProductRoutingStep,
    ScheduleConfig,
    SetupTransition,
    ShiftWindow,
    verify_schedule,
)
from carpet_planner.planning.schedule_view import (
    EnrichedAssignmentItem,
    PlanKpiSummary,
    PlanScheduleView,
    render_plan_schedule_csv,
    sanitize_csv_cell,
)


def test_sanitize_csv_cell_neutralizes_formula_prefixes() -> None:
    assert sanitize_csv_cell(None) == ""
    assert sanitize_csv_cell("=CMD('calc')") == "'=CMD('calc')"
    assert sanitize_csv_cell("+1+1") == "'+1+1"
    assert sanitize_csv_cell("-2*3") == "'-2*3"
    assert sanitize_csv_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert sanitize_csv_cell("  =HYPERLINK()") == "'  =HYPERLINK()"
    assert sanitize_csv_cell("\t=1") == "'\t=1"
    assert sanitize_csv_cell("Anadolu Halı A.Ş.") == "Anadolu Halı A.Ş."


def test_render_plan_schedule_csv_includes_bom_headers_and_sanitized_cells() -> None:
    plan_id = uuid.uuid4()
    plan_ns = SimpleNamespace(id=plan_id, plan_name="Haftalık =Plan", version_no=3)
    item = EnrichedAssignmentItem(
        id=uuid.uuid4(),
        plan_id=plan_id,
        order_id=uuid.uuid4(),
        order_no="SIP-101",
        customer_name="=EVIL()",
        order_priority=2,
        requested_due_at=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        order_line_id=uuid.uuid4(),
        line_no=1,
        product_id=uuid.uuid4(),
        product_code="HALI-01",
        product_name="Royal Halı",
        product_operation_id=uuid.uuid4(),
        sequence_no=1,
        operation_code="WEAVE",
        operation_name="Dokuma",
        machine_id=uuid.uuid4(),
        machine_code="L01",
        machine_name="Dokuma Tezgah 1",
        machine_type="DOKUMA",
        machine_group_code="DOKUMA",
        assigned_quantity=Decimal("120.0000"),
        starts_at=datetime(2026, 12, 14, 6, 0, tzinfo=UTC),
        ends_at=datetime(2026, 12, 14, 8, 0, tzinfo=UTC),
        duration_minutes=120,
        setup_minutes=15,
        tardiness_minutes=0,
        is_late=False,
        status="planned",
    )
    view = PlanScheduleView(
        plan=plan_ns,  # type: ignore[arg-type]
        site_timezone="Europe/Istanbul",
        created_by_name="Ahmet Planlamacı",
        approved_by_name=None,
        kpis=PlanKpiSummary(
            assignment_count=1,
            order_count=1,
            machine_count=1,
            late_orders_count=0,
            total_tardiness_minutes=0,
            total_setup_minutes=15,
            total_processing_minutes=105,
            makespan_minutes=120,
        ),
        machines=[],
        assignments=[item],
        constraints_applied=[],
        assumptions_and_warnings=[],
    )

    csv_text = render_plan_schedule_csv(view)
    assert csv_text.startswith("\ufeff")
    lines = csv_text.lstrip("\ufeff").splitlines()
    assert lines[0].startswith("Plan,Surum,Makine Kodu,Makine Adi,Siparis No,Musteri")
    assert "'=EVIL()" in lines[1]
    assert "Haftalık =Plan" in lines[1]
    assert "SIP-101" in lines[1]


def test_cpsat_objective_modes_validation_and_solve() -> None:
    with pytest.raises(ValueError, match="objective_mode"):
        CpSatConfig(objective_mode="invalid_mode")

    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 15, "test", True),
    )
    routings = (ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 15, 0, True),)
    transitions = (SetupTransition("L01", "PAT-A", "PAT-A", 0, True),)
    shifts = tuple(
        ShiftWindow("L01", "A", weekday=d, start_minute=480, end_minute=1440) for d in range(1, 7)
    )
    due = datetime(2026, 12, 16, 15, 0, tzinfo=UTC)
    orders = (Order("O-1", "S1", "P-A", 60.0, "m2", due, 3),)
    dataset = PlanningDataset(
        products=products,
        machine_capabilities=capabilities,
        product_routings=routings,
        setup_transitions=transitions,
        shifts=shifts,
        orders=orders,
        downtimes=(),
        is_demo_data=False,
    )
    sched_cfg = ScheduleConfig(
        plan_start_utc=datetime(2026, 12, 14, 5, 0, tzinfo=UTC),
        site_timezone="Europe/Istanbul",
        horizon_days=7,
    )

    for mode in ("tardiness_first", "balanced", "makespan_first"):
        result = solve_cpsat(
            dataset,
            sched_cfg,
            CpSatConfig(max_time_seconds=5.0, objective_mode=mode),
        )
        assert result.status in {"OPTIMAL", "FEASIBLE"}
        assert result.plan is not None
        assert verify_schedule(dataset, result.plan, sched_cfg) == []
