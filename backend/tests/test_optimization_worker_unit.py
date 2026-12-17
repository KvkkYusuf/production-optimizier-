"""Unit tests for overnight shift expansion, CP-SAT cancellation, and Dramatiq payload."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, time, timedelta

import pytest
from dramatiq.brokers.stub import StubBroker

from carpet_planner.optimization.cpsat_scheduler import CpSatConfig, solve_cpsat
from carpet_planner.optimization.db_loader import expand_shift_windows
from carpet_planner.planning.models import (
    MachineCapability,
    Order,
    PlanningDataset,
    Product,
    ProductRoutingStep,
    ShiftWindow,
)
from carpet_planner.planning.schedule import ScheduleConfig
from carpet_planner.worker.optimization_worker import reclaim_stale_running_runs
from carpet_planner.worker.queue import DramatiqOptimizationQueue


def test_expand_shift_windows_normal_midnight_and_overnight_wrap() -> None:
    normal = expand_shift_windows(
        machine_code="L01",
        shift_name="Sabah",
        weekday=1,
        start_time=time(8, 0),
        end_time=time(16, 0),
        crosses_midnight=False,
    )
    assert len(normal) == 1
    assert (normal[0].weekday, normal[0].start_minute, normal[0].end_minute) == (1, 480, 960)

    to_midnight = expand_shift_windows(
        machine_code="L01",
        shift_name="Aksam",
        weekday=2,
        start_time=time(16, 0),
        end_time=time(0, 0),
        crosses_midnight=False,
    )
    assert len(to_midnight) == 1
    assert (to_midnight[0].weekday, to_midnight[0].start_minute, to_midnight[0].end_minute) == (
        2,
        960,
        1440,
    )

    overnight = expand_shift_windows(
        machine_code="L01",
        shift_name="Gece",
        weekday=7,
        start_time=time(22, 0),
        end_time=time(6, 0),
        crosses_midnight=True,
    )
    assert len(overnight) == 2
    assert (overnight[0].weekday, overnight[0].start_minute, overnight[0].end_minute) == (
        7,
        1320,
        1440,
    )
    assert (overnight[1].weekday, overnight[1].start_minute, overnight[1].end_minute) == (
        1,
        0,
        360,
    )

    with pytest.raises(ValueError, match="invalid time range"):
        expand_shift_windows(
            machine_code="L01",
            shift_name="Bad",
            weekday=1,
            start_time=time(16, 0),
            end_time=time(8, 0),
            crosses_midnight=False,
        )


def test_cpsat_respects_cooperative_cancel_callback() -> None:
    start = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
    dataset = PlanningDataset(
        products=(Product("P1", "KLASIK", "BEJ", "m2"),),
        machine_capabilities=(
            MachineCapability("S1", "L01", "DOKUMA", "WEAVE", "P1", 50.0, "m2", 15, "test", True),
        ),
        product_routings=(ProductRoutingStep("P1", 1, "WEAVE", "DOKUMA", 15, 0, True),),
        setup_transitions=(),
        shifts=(ShiftWindow("L01", "Day", 1, 480, 960),),
        orders=(Order("O1", "S1", "P1", 100.0, "m2", start + timedelta(days=1), 1),),
        downtimes=(),
        is_demo_data=True,
    )
    res = solve_cpsat(
        dataset,
        ScheduleConfig(plan_start_utc=start, site_timezone="Europe/Istanbul", horizon_days=3),
        CpSatConfig(max_time_seconds=5.0),
        cancel_check=lambda: True,
    )
    assert res.status == "CANCELLED"
    assert res.plan is None


def test_dramatiq_queue_dispatches_only_run_id_over_broker() -> None:
    broker = StubBroker()
    broker.emit_after("process_boot")
    queue = DramatiqOptimizationQueue(broker=broker)

    run_id = uuid.uuid4()
    queue.enqueue_run(run_id)

    raw_msg = broker.queues["default"].get_nowait()
    decoded = json.loads(raw_msg.decode("utf-8"))
    assert decoded["actor_name"] == "run_optimization_actor"
    assert decoded["args"] == [str(run_id)]
    assert decoded["kwargs"] == {}


def test_reclaim_stale_running_runs_validates_threshold_bounds() -> None:
    from sqlalchemy.orm import Session

    with pytest.raises(ValueError, match="stale_after_seconds"):
        reclaim_stale_running_runs(
            Session(),
            company_id=uuid.uuid4(),
            stale_after_seconds=30,
        )
