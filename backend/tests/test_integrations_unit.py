"""Unit tests for Phase 8 telemetry validation, freshness, and ERP/MES reconciliation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from carpet_planner.integrations.telemetry_reconciliation import (
    AppOrderSnapshot,
    AppStockSnapshot,
    ExternalOrderSnapshot,
    ExternalStockSnapshot,
    TelemetryRecordInput,
    compute_machine_freshness,
    reconcile_inventory,
    reconcile_orders,
    validate_telemetry_record,
)


def test_validate_telemetry_record_enforces_timestamp_unit_and_codes() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    known = {"L01", "L02"}

    valid = TelemetryRecordInput(
        machine_code="L01",
        event_type="speed_reading",
        occurred_at=now - timedelta(minutes=1),
        source_type="gateway_http",
        quality_code="good",
        event_value=Decimal("420.5"),
        unit="rpm",
    )
    assert validate_telemetry_record(valid, known_machines=known, now_utc=now) == []

    # Value without unit + unknown machine + future clock skew + bad quality code
    invalid = TelemetryRecordInput(
        machine_code="UNKNOWN-M",
        event_type="bad_event",
        occurred_at=now + timedelta(minutes=20),
        source_type="unknown_feed",
        quality_code="corrupt",
        event_value=Decimal(100),
        unit=None,
    )
    reasons = validate_telemetry_record(invalid, known_machines=known, now_utc=now)
    assert len(reasons) == 6

    # Naive datetime rejected
    naive = TelemetryRecordInput(
        machine_code="L01",
        event_type="heartbeat",
        occurred_at=datetime(2026, 12, 16, 11, 59),
        source_type="gateway_http",
        quality_code="good",
    )
    naive_reasons = validate_telemetry_record(naive, known_machines=known, now_utc=now)
    assert any("timezone" in r.lower() for r in naive_reasons)


def test_compute_machine_freshness_statuses() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    m1, m2, m3, m4 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    machines = [
        (m1, "L01", "Loom 1"),
        (m2, "L02", "Loom 2"),
        (m3, "L03", "Loom 3"),
        (m4, "L04", "Loom 4"),
    ]
    latest = {
        m1: (now - timedelta(minutes=3), "good", "heartbeat"),
        m2: (now - timedelta(minutes=25), "good", "speed_reading"),
        m3: (now - timedelta(minutes=2), "bad", "status_change"),
    }

    res = compute_machine_freshness(
        machines=machines,
        latest_events=latest,
        now_utc=now,
        stale_after_minutes=15,
    )
    by_code = {r.machine_code: r for r in res}
    assert by_code["L01"].freshness_status == "fresh"
    assert by_code["L02"].freshness_status == "stale"
    assert by_code["L03"].freshness_status == "bad_quality"
    assert by_code["L04"].freshness_status == "no_telemetry"


def test_reconcile_orders_and_inventory_detects_mismatches_and_missing_rows() -> None:
    due = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)

    ext_orders = [
        ExternalOrderSnapshot("ORD-1", "P1", Decimal(100), due, "open"),
        ExternalOrderSnapshot("ORD-2", "P2", Decimal(80), due + timedelta(hours=3), "open"),
        ExternalOrderSnapshot("ORD-ERP-ONLY", "P3", Decimal(40), due, "open"),
    ]
    app_orders = [
        AppOrderSnapshot("ORD-1", "P1", Decimal(100), due, "open"),
        AppOrderSnapshot("ORD-2", "P2", Decimal(75), due, "in_progress"),
        AppOrderSnapshot("ORD-APP-ONLY", "P4", Decimal(20), due, "open"),
    ]
    ord_report = reconcile_orders(ext_orders, app_orders, due_tolerance_minutes=60)
    assert ord_report.matched_count == 1
    assert ord_report.mismatch_count == 1
    assert ord_report.missing_in_app_count == 1
    assert ord_report.missing_in_external_count == 1
    assert len(ord_report.diffs) == 5  # 3 field mismatches on ORD-2 + 2 missing rows

    ext_stocks = [
        ExternalStockSnapshot("YARN-1", Decimal(200)),
        ExternalStockSnapshot("YARN-2", Decimal(50)),
        ExternalStockSnapshot("DYE-NEW", Decimal(15)),
    ]
    app_stocks = [
        AppStockSnapshot("YARN-1", Decimal(200), Decimal(20)),
        AppStockSnapshot("YARN-2", Decimal(40), Decimal(0)),
        AppStockSnapshot("LATEX-OLD", Decimal(10), Decimal(0)),
    ]
    inv_report = reconcile_inventory(ext_stocks, app_stocks)
    assert inv_report.matched_count == 1
    assert inv_report.mismatch_count == 1
    assert inv_report.missing_in_app_count == 1
    assert inv_report.missing_in_external_count == 1
