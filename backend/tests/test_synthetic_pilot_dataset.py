"""Verification tests for the labeled synthetic 3-stage carpet-mill dataset."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from carpet_planner.analytics.comparison import compare_edd_vs_cpsat
from carpet_planner.integrations.demo_csv_loader import load_demo_dataset
from carpet_planner.integrations.discovery_workbook import extract_and_audit_workbook
from carpet_planner.integrations.factory_data_audit import audit_factory_data_dir
from carpet_planner.integrations.import_validator import (
    validate_machines_table,
    validate_orders_table,
    validate_products_table,
)
from carpet_planner.integrations.tabular_parser import parse_uploaded_tabular_file
from carpet_planner.optimization.cpsat_scheduler import CpSatConfig
from carpet_planner.planning.schedule import ScheduleConfig

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic_pilot"


def test_synthetic_pilot_csv_loads_cleanly_and_is_flagged_synthetic() -> None:
    result = load_demo_dataset(SYNTHETIC_DIR)
    assert result.errors == ()
    assert result.dataset is not None
    dataset = result.dataset
    assert dataset.is_demo_data is True
    assert len(dataset.products) == 12
    assert len({cap.machine_code for cap in dataset.machine_capabilities}) == 10
    assert len(dataset.product_routings) == 36
    assert len(dataset.orders) == 30
    assert len(dataset.downtimes) == 3
    assert any(w.code == "UNVERIFIED_DATA" for w in result.warnings)


def test_synthetic_pilot_honestly_fails_phase1_verification_gate() -> None:
    report = audit_factory_data_dir(SYNTHETIC_DIR, require_verified=True)
    assert report.passed is False
    assert report.errors == ()
    assert report.missing_data_owners > 0
    crit = {c.code: c for c in report.criteria}
    assert crit["CONSISTENT_UNITS"].passed is True
    assert crit["VERIFIED_PRODUCT_ROUTE"].passed is False
    assert crit["VERIFIED_MACHINE_CAPABILITIES"].passed is False
    assert crit["NO_VALIDATION_ERRORS_AND_VERIFIED"].passed is False


def test_synthetic_excel_workbook_extracts_cleanly_to_identical_counts(
    tmp_path: Path,
) -> None:
    workbook_path = SYNTHETIC_DIR / "synthetic-factory-discovery-workbook.xlsx"
    assert workbook_path.is_file()
    counts, report = extract_and_audit_workbook(workbook_path, tmp_path / "extracted")
    assert counts["products.csv"] == 12
    assert counts["machine-capabilities.csv"] == 102
    assert counts["product-routing.csv"] == 36
    assert counts["setup-transitions.csv"] == 522
    assert counts["shifts.csv"] == 156
    assert counts["sample-orders.csv"] == 30
    assert counts["downtime.csv"] == 3
    assert report.errors == ()
    assert report.passed is False


def test_synthetic_import_wizard_csvs_validate_zero_errors() -> None:
    import_dir = SYNTHETIC_DIR / "import_wizard"
    prod_table = parse_uploaded_tabular_file(
        filename="products-import.csv",
        content_type="text/csv",
        content=(import_dir / "products-import.csv").read_bytes(),
    )
    prod_outcome = validate_products_table(prod_table, existing_product_codes=set())
    assert prod_outcome.error_rows == 0
    assert prod_outcome.valid_rows == 12

    mach_table = parse_uploaded_tabular_file(
        filename="machines-import.csv",
        content_type="text/csv",
        content=(import_dir / "machines-import.csv").read_bytes(),
    )
    mach_outcome = validate_machines_table(mach_table, existing_machine_codes=set())
    assert mach_outcome.error_rows == 0
    assert mach_outcome.valid_rows == 10

    ord_table = parse_uploaded_tabular_file(
        filename="orders-import.csv",
        content_type="text/csv",
        content=(import_dir / "orders-import.csv").read_bytes(),
    )
    ord_outcome = validate_orders_table(
        ord_table,
        existing_order_nos=set(),
        company_products_by_code={p.code: p.base_uom for p in prod_outcome.items},
    )
    assert ord_outcome.error_rows == 0
    assert ord_outcome.valid_rows == 30


def test_synthetic_pilot_edd_and_cpsat_comparison_passes_verification() -> None:
    result = load_demo_dataset(SYNTHETIC_DIR)
    assert result.dataset is not None
    config = ScheduleConfig(
        plan_start_utc=datetime(2026, 12, 21, 5, 0, tzinfo=UTC),
        site_timezone="Europe/Istanbul",
        include_downtime=True,
    )
    comparison = compare_edd_vs_cpsat(
        result.dataset,
        config,
        CpSatConfig(max_time_seconds=4.0),
    )
    assert comparison.is_demo_data is True
    assert len(comparison.baseline_plan.operations) == 90
    assert comparison.optimized_status in {"OPTIMAL", "FEASIBLE"}
    assert comparison.optimized_plan is not None
    assert len(comparison.optimized_plan.operations) == 90
    assert comparison.weighted_lateness is not None
    assert comparison.weighted_lateness.delta <= 0
    if comparison.solution_source == "edd_fallback":
        assert comparison.optimized_plan.algorithm == "EDD"
        assert comparison.optimized_status == "FEASIBLE"
