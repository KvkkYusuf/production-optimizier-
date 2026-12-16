"""Tests for breakdown rescheduling keeping completed and active work controlled."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from carpet_planner.integrations import load_demo_dataset_or_raise
from carpet_planner.optimization import (
    CpSatConfig,
    RescheduleConfig,
    reschedule_after_downtime,
    solve_cpsat,
)
from carpet_planner.planning import (
    DowntimeEvent,
    MachineCapability,
    Order,
    PlanningDataset,
    Product,
    ProductRoutingStep,
    ScheduleConfig,
    ShiftWindow,
    schedule_edd,
    verify_schedule,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DATA_DIR = REPO_ROOT / "data" / "demo"
DEMO_START_UTC = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)


def test_reschedule_freezes_completed_and_moves_unstarted_off_broken_machine() -> None:
    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 30, "test", True),
        MachineCapability("S1", "L02", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 30, "test", True),
    )
    routings = (ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 30, 0, True),)
    shifts = tuple(
        ShiftWindow(m, "A", weekday=d, start_minute=480, end_minute=1440)
        for m in ("L01", "L02")
        for d in range(1, 7)
    )
    due = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    orders = (
        Order("O-1", "S1", "P-A", 90.0, "m2", due, 1),  # 120 min (ends at 120)
        Order("O-2", "S1", "P-A", 90.0, "m2", due, 2),  # 120 min (ends at 120)
        Order("O-3", "S1", "P-A", 90.0, "m2", due, 3),  # 120 min (starts at 120 on L01)
    )
    # L01 breaks down right at minute 120 (07:00Z) for 24 hours; O-3 should move to L02!
    downtime = DowntimeEvent(
        machine_code="L01",
        event_type="breakdown",
        starts_at_utc=datetime(2026, 12, 14, 7, 0, tzinfo=UTC),
        ends_at_utc=datetime(2026, 12, 15, 7, 0, tzinfo=UTC),
        reason="Test breakdown on L01",
    )
    dataset_no_dt = PlanningDataset(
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
    base_plan = schedule_edd(dataset_no_dt, config)

    dataset_dt = replace(dataset_no_dt, downtimes=(downtime,))
    res = reschedule_after_downtime(
        dataset_dt,
        base_plan,
        config,
        RescheduleConfig(event_time_utc=downtime.starts_at_utc, max_time_seconds=5.0),
    )

    assert res.status in {"OPTIMAL", "FEASIBLE"}
    assert res.rescheduled_plan is not None
    assert res.completed_count == 2
    assert res.reassigned_count == 1

    base_ops = {op.order_no: op for op in base_plan.operations}
    new_ops = {op.order_no: op for op in res.rescheduled_plan.operations}
    assert new_ops["O-1"] == base_ops["O-1"]
    assert new_ops["O-2"] == base_ops["O-2"]
    assert new_ops["O-3"].machine_code == "L02"


def test_reschedule_pauses_in_progress_operation_on_broken_machine() -> None:
    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L03", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 30, "test", True),
    )
    routings = (ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 30, 0, True),)
    shifts = tuple(
        ShiftWindow("L03", "A", weekday=d, start_minute=480, end_minute=960)
        for d in range(1, 7)
    )
    # Single 210 m2 job -> 30 setup + 210 proc = 240 working min [0, 240)
    orders = (
        Order("O-1", "S1", "P-A", 210.0, "m2", datetime(2026, 12, 14, 15, 0, tzinfo=UTC), 1),
    )
    # Breakdown cuts [120, 360) while O-1 is in progress at minute 120
    downtime = DowntimeEvent(
        machine_code="L03",
        event_type="breakdown",
        starts_at_utc=datetime(2026, 12, 14, 7, 0, tzinfo=UTC),  # min 120
        ends_at_utc=datetime(2026, 12, 14, 11, 0, tzinfo=UTC),  # min 360
        reason="Mid-job breakdown",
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
    config = ScheduleConfig(plan_start_utc=DEMO_START_UTC, site_timezone="Europe/Istanbul")
    base_plan = schedule_edd(dataset, config)

    res = reschedule_after_downtime(
        dataset,
        base_plan,
        config,
        RescheduleConfig(event_time_utc=downtime.starts_at_utc, max_time_seconds=5.0),
    )

    assert res.status == "OPTIMAL"
    assert res.rescheduled_plan is not None
    assert res.in_progress_paused_count == 1
    assert res.changes[0].status == "in_progress_paused"
    assert res.rescheduled_plan.operations[0].setup_start_minute == 0
    assert res.rescheduled_plan.operations[0].end_minute == 480


def test_reschedule_real_demo_dataset_l03_breakdown_keeps_completed_frozen() -> None:
    dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    config = ScheduleConfig(
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=60,
        include_downtime=False,
    )
    base_res = solve_cpsat(dataset, config, CpSatConfig(max_time_seconds=4.0))
    assert base_res.plan is not None
    base_plan = base_res.plan

    event_utc = dataset.downtimes[0].starts_at_utc
    res = reschedule_after_downtime(
        dataset,
        base_plan,
        config,
        RescheduleConfig(event_time_utc=event_utc, max_time_seconds=5.0),
    )

    assert res.status in {"OPTIMAL", "FEASIBLE"}
    assert res.rescheduled_plan is not None
    assert res.completed_count > 0

    config_dt = ScheduleConfig(
        plan_start_utc=DEMO_START_UTC,
        site_timezone="Europe/Istanbul",
        horizon_days=60,
        include_downtime=True,
    )
    assert verify_schedule(dataset, res.rescheduled_plan, config_dt) == []

    base_map = {(op.order_no, op.sequence_no): op for op in base_plan.operations}
    new_map = {(op.order_no, op.sequence_no): op for op in res.rescheduled_plan.operations}
    for change in res.changes:
        key = (change.order_no, change.sequence_no)
        if change.status in {"completed", "in_progress_locked"}:
            assert new_map[key] == base_map[key]

    # Verify L03 downtime [1560, 3000) is respected
    for op in res.rescheduled_plan.operations:
        if op.machine_code == "L03":
            assert not (1560 <= op.setup_start_minute < 3000)
            assert not (1560 <= op.start_minute < 3000)
            assert not (1560 < op.end_minute < 3000)
