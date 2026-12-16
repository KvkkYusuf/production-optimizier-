"""Tests for MachineCalendar, EDD scheduler, and independent schedule verification."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from carpet_planner.calendars import MachineCalendar
from carpet_planner.integrations import load_demo_dataset_or_raise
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
DEMO_START_UTC = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)  # 2026-12-14 08:00 Europe/Istanbul


def test_machine_calendar_merges_shifts_skips_sunday_and_subtracts_downtime() -> None:
    shifts = [
        ShiftWindow("L03", "A", weekday=d, start_minute=480, end_minute=960) for d in range(1, 7)
    ] + [
        ShiftWindow("L03", "B", weekday=d, start_minute=960, end_minute=1440) for d in range(1, 7)
    ]
    cal = MachineCalendar.from_shifts(
        machine_code="L03",
        shifts=shifts,
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=10,
    )
    # Day 1 Mon 08:00-00:00 -> [0, 960), Day 2 Tue -> [1440, 2400)
    assert cal.intervals[0].start_minute == 0
    assert cal.intervals[0].end_minute == 960
    assert cal.intervals[1].start_minute == 1440

    # 120 min starting at Mon 23:00 (minute 900) pauses at 00:00 (60 min) and resumes Tue 08:00
    assert cal.advance_working_minutes(900, 120) == 1500

    # Sunday (2026-12-20, offset 6 days = [8640, 10080) local) has no working minutes
    sunday_start = 6 * 1440 - 180 + 480  # 2026-12-20 08:00 Istanbul relative to 2026-12-14 08:00
    assert cal.working_minutes_between(sunday_start, sunday_start + 960) == 0

    downtime = DowntimeEvent(
        machine_code="L03",
        event_type="breakdown",
        starts_at_utc=datetime(2026, 12, 15, 7, 0, tzinfo=UTC),  # Tue 10:00 Istanbul (min 1560)
        ends_at_utc=datetime(2026, 12, 16, 7, 0, tzinfo=UTC),  # Wed 10:00 Istanbul (min 3000)
        reason="Test breakdown",
    )
    cal_dt = MachineCalendar.from_shifts(
        machine_code="L03",
        shifts=shifts,
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=10,
        downtimes=[downtime],
    )
    assert cal_dt.working_minutes_between(1560, 3000) == 0
    # Tue 08:00-10:00 [1440, 1560) remains, next working minute at 1560 jumps to Wed 10:00 (3000)
    assert cal_dt.working_minutes_between(1440, 1560) == 120
    assert cal_dt.next_working_minute(1560) == 3000


def test_edd_schedules_real_demo_dataset_without_conflicts() -> None:
    dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    config = ScheduleConfig(
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=60,
        include_downtime=False,
    )

    plan = schedule_edd(dataset, config)
    assert verify_schedule(dataset, plan, config) == []
    assert plan.algorithm == "EDD"
    assert plan.status == "FEASIBLE"
    assert plan.is_demo_data is True
    assert len(plan.operations) == 52
    assert len(plan.order_summaries) == 26
    assert plan.metrics.total_orders == 26

    for op in plan.operations:
        if op.operation_code == "WEAVE" and op.product_code.startswith("DEMO-SHAGGY-"):
            assert op.machine_code in {"L03", "L04"}

    plan_repeat = schedule_edd(dataset, config)
    assert plan == plan_repeat


def test_edd_respects_due_date_priority_transition_setup_and_wait() -> None:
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
        ProductRoutingStep("P-A", 2, "FINISH", "BITIRME", 15, 120, True),
        ProductRoutingStep("P-B", 1, "WEAVE", "DOKUMA", 30, 0, True),
        ProductRoutingStep("P-B", 2, "FINISH", "BITIRME", 15, 120, True),
    )
    transitions = (
        SetupTransition("L01", "PAT-A", "PAT-A", 0, True),
        SetupTransition("L01", "PAT-A", "PAT-B", 180, True),
        SetupTransition("L01", "PAT-B", "PAT-A", 180, True),
        SetupTransition("L01", "PAT-B", "PAT-B", 0, True),
    )
    shifts = tuple(
        ShiftWindow(m, "A", weekday=d, start_minute=480, end_minute=960)
        for m in ("L01", "F01")
        for d in range(1, 7)
    )
    orders = (
        Order("O-1", "S1", "P-A", 120.0, "m2", datetime(2026, 12, 14, 11, 0, tzinfo=UTC), 1),
        Order("O-2", "S1", "P-B", 120.0, "m2", datetime(2026, 12, 14, 8, 0, tzinfo=UTC), 2),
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

    plan = schedule_edd(dataset, config)
    assert verify_schedule(dataset, plan, config) == []
    assert plan.is_demo_data is False

    op_map = {(op.order_no, op.sequence_no): op for op in plan.operations}
    # O-2 due earlier -> weaves first with capability setup 30
    assert op_map[("O-2", 1)].setup_start_minute == 0
    assert op_map[("O-2", 1)].setup_minutes == 30
    assert op_map[("O-2", 1)].start_minute == 30
    assert op_map[("O-2", 1)].end_minute == 150

    # O-1 follows O-2 on L01 -> 180-min transition setup
    assert op_map[("O-1", 1)].setup_start_minute == 150
    assert op_map[("O-1", 1)].setup_minutes == 180
    assert op_map[("O-1", 1)].start_minute == 330
    assert op_map[("O-1", 1)].end_minute == 450

    # O-2 finishes after 120-min wait: ready at 150 + 120 = 270
    assert op_map[("O-2", 2)].setup_start_minute == 270
    assert op_map[("O-2", 2)].end_minute == 345

    # O-1 finishes after 120-min wait: ready at 450 + 120 = 570 -> next shift at 1440
    assert op_map[("O-1", 2)].setup_start_minute == 1440
    assert op_map[("O-1", 2)].end_minute == 1515

    summaries = {s.order_no: s for s in plan.order_summaries}
    assert summaries["O-2"].lateness_minutes == 165
    assert summaries["O-2"].weighted_lateness_minutes == 660
    assert summaries["O-1"].lateness_minutes == 1155
    assert summaries["O-1"].weighted_lateness_minutes == 5775


def test_edd_respects_downtime_when_enabled() -> None:
    dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    config = ScheduleConfig(
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=60,
        include_downtime=True,
    )
    plan = schedule_edd(dataset, config)
    assert verify_schedule(dataset, plan, config) == []

    # L03 breakdown is [1560, 3000) in plan-relative minutes
    for op in plan.operations:
        if op.machine_code == "L03":
            assert not (1560 <= op.setup_start_minute < 3000)
            assert not (1560 <= op.start_minute < 3000)
            assert not (1560 < op.end_minute < 3000)


def test_verify_schedule_detects_overlap_and_precedence_violations() -> None:
    dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    config = ScheduleConfig(plan_start_utc=DEMO_START_UTC, site_timezone="Europe/Istanbul")
    plan = schedule_edd(dataset, config)

    ops = list(plan.operations)
    # Create an overlap on L01 by shifting a second L01 op earlier, and break precedence on FINISH
    l01_indices = [idx for idx, op in enumerate(ops) if op.machine_code == "L01"]
    first_l01 = ops[l01_indices[0]]
    second_l01 = ops[l01_indices[1]]
    ops[l01_indices[1]] = replace(
        second_l01,
        setup_start_minute=first_l01.end_minute - 10,
        setup_end_minute=first_l01.end_minute + 20,
    )

    finish_idx = next(
        idx for idx, op in enumerate(ops) if op.order_no == first_l01.order_no and op.sequence_no == 2
    )
    ops[finish_idx] = replace(ops[finish_idx], setup_start_minute=first_l01.end_minute + 10)

    tampered = replace(plan, operations=tuple(ops))
    violations = verify_schedule(dataset, tampered, config)
    assert any("Overlap on L01" in msg for msg in violations)
    assert any(f"Precedence violation for {first_l01.order_no}" in msg for msg in violations)
