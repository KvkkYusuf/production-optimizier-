"""Tests for OR-Tools CP-SAT scheduler across small fixtures and demo dataset."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from carpet_planner.integrations import load_demo_dataset_or_raise
from carpet_planner.optimization import CpSatConfig, solve_cpsat
from carpet_planner.planning import (
    DowntimeEvent,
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


def test_cpsat_groups_same_pattern_to_minimize_setup_and_makespan() -> None:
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
    distant_due = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)
    orders = (
        Order("O-1", "S1", "P-A", 60.0, "m2", distant_due, 3),
        Order("O-2", "S1", "P-B", 60.0, "m2", distant_due, 3),
        Order("O-3", "S1", "P-A", 60.0, "m2", distant_due, 3),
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

    result = solve_cpsat(dataset, config, CpSatConfig(max_time_seconds=5.0, use_edd_hint=False))
    assert result.status == "OPTIMAL"
    assert result.plan is not None
    assert verify_schedule(dataset, result.plan, config) == []
    # Optimal grouping: (A, A, B) or (B, A, A) -> loom setup 30 + 0 + 180 = 210, finish 3 * 15 = 45
    assert result.plan.metrics.total_setup_minutes == 255


def test_cpsat_prioritizes_urgent_order_to_minimize_weighted_lateness() -> None:
    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 30, "test", True),
        MachineCapability("S1", "F01", "BITIRME", "FINISH", "P-A", 120.0, "m2", 15, "test", True),
    )
    routings = (
        ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 30, 0, True),
        ProductRoutingStep("P-A", 2, "FINISH", "BITIRME", 15, 0, True),
    )
    transitions = (SetupTransition("L01", "PAT-A", "PAT-A", 0, True),)
    shifts = tuple(
        ShiftWindow(m, "A", weekday=d, start_minute=480, end_minute=1440)
        for m in ("L01", "F01")
        for d in range(1, 7)
    )
    tight_due = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
    orders = (
        Order("O-LOW", "S1", "P-A", 120.0, "m2", tight_due, 5),
        Order("O-URGENT", "S1", "P-A", 120.0, "m2", tight_due, 1),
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

    result = solve_cpsat(dataset, config, CpSatConfig(max_time_seconds=5.0, use_edd_hint=False))
    assert result.status == "OPTIMAL"
    assert result.plan is not None
    assert verify_schedule(dataset, result.plan, config) == []

    summaries = {s.order_no: s for s in result.plan.order_summaries}
    assert summaries["O-URGENT"].completed_at_utc < summaries["O-LOW"].completed_at_utc


def test_cpsat_assigns_eligible_machines_pauses_across_shifts_and_waits() -> None:
    products = (
        Product("P-KLASIK", "KLASIK", "BEJ", "m2"),
        Product("P-SHAGGY", "SHAGGY", "KREM", "m2"),
    )
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-KLASIK", 60.0, "m2", 30, "test", True),
        MachineCapability("S1", "L03", "DOKUMA", "WEAVE", "P-KLASIK", 60.0, "m2", 30, "test", True),
        MachineCapability("S1", "L03", "DOKUMA", "WEAVE", "P-SHAGGY", 60.0, "m2", 30, "test", True),
        MachineCapability(
            "S1", "F01", "BITIRME", "FINISH", "P-KLASIK", 120.0, "m2", 15, "test", True
        ),
        MachineCapability(
            "S1", "F01", "BITIRME", "FINISH", "P-SHAGGY", 120.0, "m2", 15, "test", True
        ),
    )
    routings = (
        ProductRoutingStep("P-KLASIK", 1, "WEAVE", "DOKUMA", 30, 0, True),
        ProductRoutingStep("P-KLASIK", 2, "FINISH", "BITIRME", 15, 120, True),
        ProductRoutingStep("P-SHAGGY", 1, "WEAVE", "DOKUMA", 30, 0, True),
        ProductRoutingStep("P-SHAGGY", 2, "FINISH", "BITIRME", 15, 120, True),
    )
    transitions = (
        SetupTransition("L01", "KLASIK-BEJ", "KLASIK-BEJ", 0, True),
        SetupTransition("L03", "KLASIK-BEJ", "KLASIK-BEJ", 0, True),
        SetupTransition("L03", "KLASIK-BEJ", "SHAGGY-KREM", 180, True),
        SetupTransition("L03", "SHAGGY-KREM", "KLASIK-BEJ", 180, True),
        SetupTransition("L03", "SHAGGY-KREM", "SHAGGY-KREM", 0, True),
    )
    shifts = tuple(
        ShiftWindow(m, "A", weekday=d, start_minute=480, end_minute=960)
        for m in ("L01", "L03", "F01")
        for d in range(1, 7)
    )
    due = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)
    orders = (
        # 690 m2 -> 690 min proc + 30 min setup = 720 working min (12h -> spans overnight 8h shift)
        Order("O-SHAGGY", "S1", "P-SHAGGY", 690.0, "m2", due, 1),
        Order("O-KLASIK", "S1", "P-KLASIK", 210.0, "m2", due, 2),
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

    result = solve_cpsat(dataset, config, CpSatConfig(max_time_seconds=5.0))
    assert result.status == "OPTIMAL"
    assert result.plan is not None
    assert verify_schedule(dataset, result.plan, config) == []

    op_map = {(op.order_no, op.sequence_no): op for op in result.plan.operations}
    shaggy_weave = op_map[("O-SHAGGY", 1)]
    shaggy_finish = op_map[("O-SHAGGY", 2)]
    assert shaggy_weave.machine_code == "L03"
    # Elapsed wall-clock time exceeds working time because of overnight pause
    assert (shaggy_weave.end_minute - shaggy_weave.setup_start_minute) > (
        shaggy_weave.setup_minutes + shaggy_weave.processing_minutes
    )
    assert shaggy_finish.setup_start_minute >= shaggy_weave.end_minute + 120


def test_cpsat_respects_downtime_when_enabled() -> None:
    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 30, "test", True),
    )
    routings = (ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 30, 0, True),)
    shifts = (ShiftWindow("L01", "A", weekday=1, start_minute=480, end_minute=960),)
    downtime = DowntimeEvent(
        machine_code="L01",
        event_type="breakdown",
        starts_at_utc=datetime(2026, 12, 14, 7, 0, tzinfo=UTC),  # 10:00 Istanbul (min 120)
        ends_at_utc=datetime(2026, 12, 14, 11, 0, tzinfo=UTC),  # 14:00 Istanbul (min 360)
        reason="Planned test outage",
    )
    orders = (
        Order("O-1", "S1", "P-A", 210.0, "m2", datetime(2026, 12, 14, 15, 0, tzinfo=UTC), 1),
    )
    dataset = PlanningDataset(
        products=products,
        machine_capabilities=capabilities,
        product_routings=routings,
        setup_transitions=(),
        shifts=shifts,
        orders=orders,
        downtimes=(downtime,),
        is_demo_data=False,
    )
    config = ScheduleConfig(
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=2,
        include_downtime=True,
    )

    result = solve_cpsat(dataset, config, CpSatConfig(max_time_seconds=5.0, use_edd_hint=False))
    assert result.status == "OPTIMAL"
    assert result.plan is not None
    assert verify_schedule(dataset, result.plan, config) == []
    assert result.plan.operations[0].setup_start_minute == 0
    assert result.plan.operations[0].end_minute == 480


def test_cpsat_returns_infeasible_when_horizon_capacity_insufficient() -> None:
    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 30, "test", True),
    )
    routings = (ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 30, 0, True),)
    shifts = (ShiftWindow("L01", "A", weekday=1, start_minute=480, end_minute=960),)
    orders = (
        # 720 min proc + 30 min setup > 480 min single-day horizon
        Order("O-1", "S1", "P-A", 720.0, "m2", datetime(2026, 12, 14, 15, 0, tzinfo=UTC), 1),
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
    config = ScheduleConfig(
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=1,
    )

    result = solve_cpsat(dataset, config, CpSatConfig(max_time_seconds=5.0))
    assert result.status == "INFEASIBLE"
    assert result.plan is None


def test_cpsat_solves_full_demo_dataset_without_conflicts_and_beats_edd() -> None:
    dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    config = ScheduleConfig(
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=60,
        include_downtime=False,
    )
    edd_plan = schedule_edd(dataset, config)
    result = solve_cpsat(dataset, config, CpSatConfig(max_time_seconds=5.0))

    assert result.status in {"OPTIMAL", "FEASIBLE"}
    assert result.plan is not None
    if result.solution_source == "edd_fallback":
        assert result.plan.algorithm == "EDD"
        assert result.status == "FEASIBLE"
        assert result.objective_value is None and result.best_objective_bound is None
    else:
        assert result.plan.algorithm == "CP-SAT"
    assert result.plan.is_demo_data is True
    assert verify_schedule(dataset, result.plan, config) == []
    assert (
        result.plan.metrics.weighted_lateness_minutes
        <= edd_plan.metrics.weighted_lateness_minutes
    )


def test_unknown_solver_preserves_verified_edd_and_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    from ortools.sat.python import cp_model

    dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    config = ScheduleConfig(plan_start_utc=DEMO_START_UTC, site_timezone="Europe/Istanbul")
    seen_seeds: list[int] = []

    def no_solution(self: cp_model.CpSolver, *args: object, **kwargs: object) -> int:
        seen_seeds.append(self.parameters.random_seed)
        return cp_model.UNKNOWN

    monkeypatch.setattr(cp_model.CpSolver, "solve", no_solution)
    result = solve_cpsat(dataset, config, CpSatConfig(max_time_seconds=8.0, random_seed=123))
    assert seen_seeds and all(seed == 123 for seed in seen_seeds)
    assert result.solver_status == "UNKNOWN"
    assert result.solution_source == "edd_fallback"
    assert result.status == "FEASIBLE"
    assert result.plan is not None and result.plan.algorithm == "EDD"
    assert result.objective_value is None and result.best_objective_bound is None
    assert verify_schedule(dataset, result.plan, config) == []
    assert result.plan.metrics == schedule_edd(dataset, config).metrics
