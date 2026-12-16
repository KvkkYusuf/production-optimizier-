"""Tests for TR §8 KPI computation and EDD vs CP-SAT schedule comparison."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from carpet_planner.analytics import (
    UNAVAILABLE_KPIS,
    compare_edd_vs_cpsat,
    compare_plans,
    compute_plan_kpis,
)
from carpet_planner.integrations import load_demo_dataset_or_raise
from carpet_planner.optimization import CpSatConfig, CpSatSolveResult
from carpet_planner.planning import (
    MachineCapability,
    Order,
    PlanningDataset,
    Product,
    ProductRoutingStep,
    ScheduleConfig,
    SetupTransition,
    ShiftWindow,
    schedule_edd,
    verify_schedule,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DATA_DIR = REPO_ROOT / "data" / "demo"
DEMO_START_UTC = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)


def test_compute_plan_kpis_matches_tr8_definitions() -> None:
    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 30, "test", True),
    )
    routings = (ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 30, 0, True),)
    shifts = tuple(
        ShiftWindow("L01", "A", weekday=d, start_minute=480, end_minute=960) for d in range(1, 7)
    )
    due = datetime(2026, 12, 14, 7, 0, tzinfo=UTC)  # minute 120
    orders = (
        Order("O-1", "S1", "P-A", 60.0, "m2", due, 1),
        Order("O-2", "S1", "P-A", 60.0, "m2", due, 2),
    )
    dataset = PlanningDataset(
        products=products,
        machine_capabilities=capabilities,
        product_routings=routings,
        setup_transitions=(),
        shifts=shifts,
        orders=orders,
        downtimes=(),
        is_demo_data=False,
    )
    config = ScheduleConfig(plan_start_utc=DEMO_START_UTC, site_timezone="Europe/Istanbul")
    plan = schedule_edd(dataset, config)

    kpi = compute_plan_kpis(dataset, plan, config)
    assert kpi.total_orders == 2
    assert kpi.on_time_orders == 1
    assert kpi.late_orders == 1
    assert kpi.on_time_delivery_rate == 0.5
    assert kpi.total_setup_minutes == 60
    assert kpi.total_processing_minutes == 120
    assert kpi.makespan_minutes == 180
    assert kpi.machine_utilization_rate == round(120 / 180, 6)
    assert len(kpi.per_machine) == 1
    assert kpi.per_machine[0].available_minutes == 180
    assert kpi.unavailable_kpis == UNAVAILABLE_KPIS


def test_compare_edd_vs_cpsat_on_small_fixture_shows_setup_improvement() -> None:
    products = (
        Product("P-A", "PAT", "A", "m2"),
        Product("P-B", "PAT", "B", "m2"),
    )
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 30, "test", True),
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-B", 60.0, "m2", 30, "test", True),
        MachineCapability("S1", "F01", "BITIRME", "FINISH", "P-A", 120.0, "m2", 15, "test", True),
        MachineCapability("S1", "F01", "BITIRME", "FINISH", "P-B", 120.0, "m2", 15, "test", True),
    )
    routings = (
        ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 30, 0, True),
        ProductRoutingStep("P-A", 2, "FINISH", "BITIRME", 15, 0, True),
        ProductRoutingStep("P-B", 1, "WEAVE", "DOKUMA", 30, 0, True),
        ProductRoutingStep("P-B", 2, "FINISH", "BITIRME", 15, 0, True),
    )
    transitions = (
        SetupTransition("L01", "PAT-A", "PAT-A", 0, True),
        SetupTransition("L01", "PAT-A", "PAT-B", 180, True),
        SetupTransition("L01", "PAT-B", "PAT-A", 180, True),
        SetupTransition("L01", "PAT-B", "PAT-B", 0, True),
    )
    shifts = tuple(
        ShiftWindow(m, "A", weekday=d, start_minute=480, end_minute=1440)
        for m in ("L01", "F01")
        for d in range(1, 7)
    )
    # EDD executes O-1 (A) -> O-2 (B) -> O-3 (A) causing two 180-min transitions;
    # all due dates are distant enough so CP-SAT groups (A, A, B) with only one transition.
    orders = (
        Order("O-1", "S1", "P-A", 60.0, "m2", datetime(2026, 12, 18, 10, 0, tzinfo=UTC), 3),
        Order("O-2", "S1", "P-B", 60.0, "m2", datetime(2026, 12, 18, 11, 0, tzinfo=UTC), 3),
        Order("O-3", "S1", "P-A", 60.0, "m2", datetime(2026, 12, 18, 12, 0, tzinfo=UTC), 3),
    )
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
    config = ScheduleConfig(plan_start_utc=DEMO_START_UTC, site_timezone="Europe/Istanbul")

    comparison = compare_edd_vs_cpsat(
        dataset, config, CpSatConfig(max_time_seconds=5.0, use_edd_hint=False)
    )
    assert comparison.is_demo_data is False
    assert comparison.optimized_status == "OPTIMAL"
    assert comparison.setup_minutes is not None
    assert comparison.setup_minutes.delta == -180
    assert comparison.setup_minutes.improvement_pct is not None
    assert comparison.setup_minutes.improvement_pct > 0
    assert comparison.makespan_minutes is not None
    assert comparison.makespan_minutes.delta < 0


def test_compare_edd_vs_cpsat_on_real_demo_dataset() -> None:
    dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    config = ScheduleConfig(
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=60,
        include_downtime=False,
    )

    comparison = compare_edd_vs_cpsat(dataset, config, CpSatConfig(max_time_seconds=6.0))
    assert comparison.is_demo_data is True
    assert "Demo verisi" in comparison.data_disclaimer
    assert comparison.optimized_status in {"OPTIMAL", "FEASIBLE"}
    assert comparison.optimized_plan is not None
    assert verify_schedule(dataset, comparison.baseline_plan, config) == []
    assert verify_schedule(dataset, comparison.optimized_plan, config) == []

    assert comparison.weighted_lateness is not None
    assert comparison.weighted_lateness.delta <= 0
    assert comparison.setup_minutes is not None
    assert comparison.setup_minutes.delta <= 0

    summary = comparison.format_summary()
    assert "Demo verisi" in summary
    assert "EDD" in summary
    assert "CP-SAT" in summary
    assert "oee" in summary


def test_compare_plans_handles_infeasible_cpsat_gracefully() -> None:
    dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    config = ScheduleConfig(plan_start_utc=DEMO_START_UTC, site_timezone="Europe/Istanbul")
    baseline = schedule_edd(dataset, config)
    infeasible = CpSatSolveResult(
        status="INFEASIBLE",
        plan=None,
        solve_time_seconds=0.05,
        objective_value=None,
        best_objective_bound=None,
    )

    comparison = compare_plans(dataset, config, baseline, infeasible)
    assert comparison.optimized_plan is None
    assert comparison.optimized_kpi is None
    assert comparison.weighted_lateness is None
    assert "INFEASIBLE" in comparison.format_summary()
