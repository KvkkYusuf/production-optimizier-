"""Tests for demo CSV loading and row/cross-file validation."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from carpet_planner.integrations import (
    DemoDatasetValidationError,
    load_demo_dataset,
    load_demo_dataset_or_raise,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DATA_DIR = REPO_ROOT / "data" / "demo"


def _copy_demo_dir(tmp_path: Path) -> Path:
    target = tmp_path / "demo"
    shutil.copytree(DEMO_DATA_DIR, target)
    return target


def test_real_demo_dataset_loads_cleanly() -> None:
    result = load_demo_dataset(DEMO_DATA_DIR)
    assert result.is_valid
    assert result.errors == ()
    assert result.dataset is not None

    dataset = result.dataset
    assert dataset.is_demo_data is True
    assert len(dataset.products) == 6
    assert len(dataset.machine_capabilities) == 32
    assert len(dataset.product_routings) == 12
    assert len(dataset.setup_transitions) == 104
    assert len(dataset.shifts) == 72
    assert len(dataset.orders) == 26
    assert len(dataset.downtimes) == 1

    shift_b = next(
        s for s in dataset.shifts if s.machine_code == "L01" and s.weekday == 1 and s.shift_name == "B"
    )
    assert shift_b.start_minute == 960
    assert shift_b.end_minute == 1440

    order_1 = next(o for o in dataset.orders if o.order_no == "D-001")
    assert order_1.requested_due_at_utc == datetime(2026, 12, 15, 15, 0, tzinfo=UTC)
    assert order_1.requested_due_at_utc.tzinfo == UTC

    assert dataset.downtimes[0].reason == "Demo arıza senaryosu"

    unverified_warnings = [w for w in result.warnings if w.code == "UNVERIFIED_DATA"]
    assert len(unverified_warnings) == 3

    direct_dataset = load_demo_dataset_or_raise(DEMO_DATA_DIR)
    assert direct_dataset == dataset


def test_reports_multiple_machine_capability_row_errors(tmp_path: Path) -> None:
    demo_dir = _copy_demo_dir(tmp_path)
    cap_path = demo_dir / "machine-capabilities.csv"
    lines = cap_path.read_text(encoding="utf-8").splitlines()
    # Row 2: blank setup_minutes (index 7)
    row2 = lines[1].split(",")
    row2[7] = ""
    lines[1] = ",".join(row2)
    # Row 4: negative rate_per_hour (index 5)
    row4 = lines[3].split(",")
    row4[5] = "-10"
    lines[3] = ",".join(row4)
    cap_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = load_demo_dataset(demo_dir)
    assert not result.is_valid
    assert result.dataset is None

    errors = {(e.file_name, e.row_number, e.field, e.code) for e in result.errors}
    assert ("machine-capabilities.csv", 2, "setup_minutes", "REQUIRED_FIELD") in errors
    assert ("machine-capabilities.csv", 4, "rate_per_hour", "OUT_OF_RANGE") in errors


def test_reports_order_row_errors_and_duplicates(tmp_path: Path) -> None:
    demo_dir = _copy_demo_dir(tmp_path)
    orders_path = demo_dir / "sample-orders.csv"
    lines = orders_path.read_text(encoding="utf-8").splitlines()
    # Row 2: priority=9
    row2 = lines[1].split(",")
    row2[6] = "9"
    lines[1] = ",".join(row2)
    # Row 3: naive requested_due_at without timezone
    row3 = lines[2].split(",")
    row3[5] = "2026-12-21T18:00:00"
    lines[2] = ",".join(row3)
    # Row 4: quantity=0
    row4 = lines[3].split(",")
    row4[3] = "0"
    lines[3] = ",".join(row4)
    # Row 6: duplicate order_no D-004 (Row 5 is valid D-004)
    row6 = lines[5].split(",")
    row6[0] = "D-004"
    lines[5] = ",".join(row6)
    orders_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = load_demo_dataset(demo_dir)
    assert not result.is_valid

    errors = {(e.file_name, e.row_number, e.field, e.code) for e in result.errors}
    assert ("sample-orders.csv", 2, "priority", "OUT_OF_RANGE") in errors
    assert ("sample-orders.csv", 3, "requested_due_at", "MISSING_TIMEZONE") in errors
    assert ("sample-orders.csv", 4, "quantity", "OUT_OF_RANGE") in errors
    assert ("sample-orders.csv", 6, "order_no", "DUPLICATE_KEY") in errors


def test_reports_invalid_boolean_in_product_routing(tmp_path: Path) -> None:
    demo_dir = _copy_demo_dir(tmp_path)
    routing_path = demo_dir / "product-routing.csv"
    lines = routing_path.read_text(encoding="utf-8").splitlines()
    row3 = lines[2].split(",")
    row3[6] = "yes"
    lines[2] = ",".join(row3)
    routing_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = load_demo_dataset(demo_dir)
    assert not result.is_valid
    assert any(
        e.file_name == "product-routing.csv"
        and e.row_number == 3
        and e.field == "verified"
        and e.code == "INVALID_BOOLEAN"
        for e in result.errors
    )


def test_reports_overlapping_and_invalid_shift_ranges(tmp_path: Path) -> None:
    demo_dir = _copy_demo_dir(tmp_path)
    shifts_path = demo_dir / "shifts.csv"
    lines = shifts_path.read_text(encoding="utf-8").splitlines()
    # Row 3 (L01, B, weekday 1): overlaps 08:00-16:00 -> 15:00-23:00
    row3 = lines[2].split(",")
    row3[3] = "15:00"
    row3[4] = "23:00"
    lines[2] = ",".join(row3)
    # Row 5 (L01, B, weekday 2): invalid range 16:00-08:00
    row5 = lines[4].split(",")
    row5[3] = "16:00"
    row5[4] = "08:00"
    lines[4] = ",".join(row5)
    shifts_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = load_demo_dataset(demo_dir)
    assert not result.is_valid

    errors = {(e.file_name, e.row_number, e.field, e.code) for e in result.errors}
    assert ("shifts.csv", 3, "start_time", "OVERLAPPING_SHIFT") in errors
    assert ("shifts.csv", 5, "end_time", "INVALID_SHIFT_RANGE") in errors


def test_reports_invalid_downtime_range_and_event_type(tmp_path: Path) -> None:
    demo_dir = _copy_demo_dir(tmp_path)
    downtime_path = demo_dir / "downtime.csv"
    downtime_path.write_text(
        "machine_code,event_type,starts_at,ends_at,reason\n"
        "L03,coffee_break,2026-12-16T10:00:00+03:00,2026-12-15T10:00:00+03:00,Invalid\n",
        encoding="utf-8",
    )

    result = load_demo_dataset(demo_dir)
    assert not result.is_valid

    errors = {(e.file_name, e.row_number, e.field, e.code) for e in result.errors}
    assert ("downtime.csv", 2, "event_type", "INVALID_EVENT_TYPE") in errors
    assert ("downtime.csv", 2, "ends_at", "INVALID_TIME_RANGE") in errors


def test_reports_cross_file_referential_errors(tmp_path: Path) -> None:
    demo_dir = _copy_demo_dir(tmp_path)
    orders_path = demo_dir / "sample-orders.csv"
    lines = orders_path.read_text(encoding="utf-8").splitlines()
    # Row 2: unknown product
    row2 = lines[1].split(",")
    row2[2] = "DEMO-YOK-URUN"
    lines[1] = ",".join(row2)
    # Row 3: uom mismatch
    row3 = lines[2].split(",")
    row3[4] = "adet"
    lines[2] = ",".join(row3)
    orders_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Remove one L01 setup transition row
    trans_path = demo_dir / "setup-transitions.csv"
    trans_lines = trans_path.read_text(encoding="utf-8").splitlines()
    trans_lines.pop(2)
    trans_path.write_text("\n".join(trans_lines) + "\n", encoding="utf-8")

    result = load_demo_dataset(demo_dir)
    assert not result.is_valid

    errors = {(e.file_name, e.row_number, e.field, e.code) for e in result.errors}
    assert ("sample-orders.csv", 2, "product_code", "UNKNOWN_PRODUCT") in errors
    assert ("sample-orders.csv", 3, "uom", "UOM_MISMATCH") in errors
    assert any(
        e.file_name == "setup-transitions.csv" and e.code == "MISSING_SETUP_TRANSITION"
        for e in result.errors
    )

    report = result.format_report()
    assert "sample-orders.csv:row 2" in report
    assert "sample-orders.csv:row 3" in report

    with pytest.raises(DemoDatasetValidationError) as exc_info:
        load_demo_dataset_or_raise(demo_dir)
    assert len(exc_info.value.errors) == len(result.errors)
    assert "sample-orders.csv:row 2" in str(exc_info.value)


def test_handles_missing_required_file_directory_and_optional_downtime(tmp_path: Path) -> None:
    missing_dir_result = load_demo_dataset(tmp_path / "does-not-exist")
    assert not missing_dir_result.is_valid
    assert missing_dir_result.errors[0].code == "MISSING_DIRECTORY"

    demo_dir_no_downtime = _copy_demo_dir(tmp_path / "case1")
    (demo_dir_no_downtime / "downtime.csv").unlink()
    ok_result = load_demo_dataset(demo_dir_no_downtime)
    assert ok_result.is_valid
    assert ok_result.dataset is not None
    assert ok_result.dataset.downtimes == ()
    assert any(w.code == "OPTIONAL_FILE_MISSING" for w in ok_result.warnings)

    demo_dir_missing_products = _copy_demo_dir(tmp_path / "case2")
    (demo_dir_missing_products / "products.csv").unlink()
    err_result = load_demo_dataset(demo_dir_missing_products)
    assert not err_result.is_valid
    assert any(
        e.file_name == "products.csv" and e.code == "MISSING_FILE" for e in err_result.errors
    )
