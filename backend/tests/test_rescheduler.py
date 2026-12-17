"""Tests for breakdown rescheduling keeping completed and active work controlled."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from carpet_planner.integrations import load_demo_dataset_or_raise
from carpet_planner.optimization import (
    CpSatConfig,
    OperationProgress,
    RescheduleConfig,
    RescheduleCostRates,
    compute_reschedule_cost_impact,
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


def test_reschedule_completed_early_progress_and_partial_in_progress_remaining() -> None:
    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 0, "test", True),
        MachineCapability("S1", "L02", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 0, "test", True),
    )
    routings = (ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 0, 0, True),)
    shifts = tuple(
        ShiftWindow(m, "A", weekday=d, start_minute=480, end_minute=1440)
        for m in ("L01", "L02")
        for d in range(1, 7)
    )
    due = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    orders = (
        Order("O-1", "S1", "P-A", 120.0, "m2", due, 1),  # [0, 120) on L01
        Order("O-2", "S1", "P-A", 120.0, "m2", due, 2),  # [0, 120) on L02
        Order("O-3", "S1", "P-A", 60.0, "m2", due, 3),  # [120, 180) on L01
    )
    # Event at min 60 (06:00Z). O-1 already completed early; O-2 is 50% done (60/120).
    # Downtime hits L01 at [90, 210), overlapping O-1's original planned tail [90, 120).
    downtime = DowntimeEvent(
        machine_code="L01",
        event_type="breakdown",
        starts_at_utc=datetime(2026, 12, 14, 6, 30, tzinfo=UTC),
        ends_at_utc=datetime(2026, 12, 14, 8, 30, tzinfo=UTC),
        reason="Early-complete overlap check",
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
        RescheduleConfig(event_time_utc=datetime(2026, 12, 14, 6, 0, tzinfo=UTC)),
        operation_progress={
            ("O-1", 1): OperationProgress(
                status="completed",
                completed_quantity=120.0,
                total_quantity=120.0,
            ),
            ("O-2", 1): OperationProgress(
                status="in_progress",
                completed_quantity=60.0,
                total_quantity=120.0,
            ),
        },
    )

    assert res.status in {"OPTIMAL", "FEASIBLE"}
    assert res.rescheduled_plan is not None
    changes_by_order = {c.order_no: c for c in res.changes}
    assert changes_by_order["O-1"].status == "completed"
    assert changes_by_order["O-1"].remaining_minutes == 0
    assert changes_by_order["O-2"].status == "in_progress_locked"
    assert changes_by_order["O-2"].remaining_minutes == 60
    assert changes_by_order["O-3"].status == "reassigned"
    assert changes_by_order["O-3"].new_machine_code == "L02"


def test_reschedule_adds_urgent_order_and_applies_deviation_penalty_and_cost_impact() -> None:
    products = (Product("P-A", "PAT", "A", "m2"),)
    capabilities = (
        MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 0, "test", True),
        MachineCapability("S1", "L02", "DOKUMA", "WEAVE", "P-A", 60.0, "m2", 0, "test", True),
    )
    routings = (ProductRoutingStep("P-A", 1, "WEAVE", "DOKUMA", 0, 0, True),)
    shifts = tuple(
        ShiftWindow(m, "A", weekday=d, start_minute=480, end_minute=1440)
        for m in ("L01", "L02")
        for d in range(1, 7)
    )
    due = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    base_orders = (
        Order("O-1", "S1", "P-A", 60.0, "m2", due, 2),  # [0, 60)
        Order("O-2", "S1", "P-A", 60.0, "m2", due, 2),  # [0, 60)
        Order("O-3", "S1", "P-A", 60.0, "m2", due, 3),  # [60, 120)
    )
    base_dataset = PlanningDataset(
        products=products,
        machine_capabilities=capabilities,
        product_routings=routings,
        setup_transitions=(),
        shifts=shifts,
        orders=base_orders,
        downtimes=(),
        is_demo_data=False,
    )
    config = ScheduleConfig(plan_start_utc=DEMO_START_UTC, site_timezone="Europe/Istanbul")
    base_plan = schedule_edd(base_dataset, config)

    # Inject a priority-1 urgent order not in base_plan, at minute 60 (O-1 & O-2 finished)
    urgent_order = Order("O-URG", "S1", "P-A", 60.0, "m2", datetime(2026, 12, 14, 9, 0, tzinfo=UTC), 1)
    extended_dataset = replace(base_dataset, orders=(*base_orders, urgent_order))
    event_utc = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)

    res_anchored = reschedule_after_downtime(
        extended_dataset,
        base_plan,
        config,
        RescheduleConfig(
            event_time_utc=event_utc,
            deviation_weight=20,
            cost_rates=RescheduleCostRates(
                lateness_penalty_per_hour=120.0,
                setup_cost_per_hour=60.0,
                reassignment_cost_per_op=200.0,
                currency="TRY",
            ),
        ),
    )
    assert res_anchored.status in {"OPTIMAL", "FEASIBLE"}
    assert res_anchored.rescheduled_plan is not None
    assert res_anchored.added_count == 1
    changes_map = {c.order_no: c for c in res_anchored.changes}
    assert changes_map["O-URG"].status == "added"
    assert changes_map["O-URG"].remaining_minutes == 60
    # With deviation_weight=20, O-3 keeps its original machine and start slot when L02 takes O-URG
    assert changes_map["O-3"].status == "unchanged"
    assert res_anchored.cost_impact is not None
    assert res_anchored.cost_impact.currency == "TRY"
    assert res_anchored.cost_impact.added_operations_count == 1
    assert res_anchored.cost_impact.total_estimated_cost_delta == 0.0

    # Without rates, monetary fields remain None and honest basis note is provided
    assert res_anchored.original_kpi is not None and res_anchored.rescheduled_kpi is not None
    no_rate_impact = compute_reschedule_cost_impact(
        original_kpi=res_anchored.original_kpi,
        rescheduled_kpi=res_anchored.rescheduled_kpi,
        reassigned_count=1,
        shifted_count=2,
        added_count=1,
        cost_rates=None,
    )
    assert no_rate_impact.total_estimated_cost_delta is None
    assert no_rate_impact.lateness_cost_delta is None
    assert no_rate_impact.reassignment_cost is None
    assert "girilmediği" in no_rate_impact.cost_basis_note
