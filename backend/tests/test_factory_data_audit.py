"""Tests for the Phase 1 factory discovery data-quality and verification auditor."""

from __future__ import annotations

import csv
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from carpet_planner.integrations.demo_csv_loader import _REQUIRED_HEADERS
from carpet_planner.integrations.factory_data_audit import (
    _TRACKED_FILES,
    audit_factory_data_dir,
    render_markdown_report,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO_ROOT / "data" / "demo"
TEMPLATES_DIR = REPO_ROOT / "data" / "templates"


def _write_valid_verified_factory_dir(root: Path) -> None:
    (root / "products.csv").write_text(
        "product_code,pattern_code,color_code,uom\n"
        "P-100,KLASIK,BEJ,m2\n",
        encoding="utf-8",
    )
    (root / "machine-capabilities.csv").write_text(
        "site_code,machine_code,machine_group,operation_code,product_code,rate_per_hour,"
        "rate_uom,setup_minutes,data_owner,verified\n"
        "FAB1,L01,DOKUMA,WEAVE,P-100,55.0,m2,20,Mehmet Kaya (Uretim Muduru),true\n",
        encoding="utf-8",
    )
    (root / "product-routing.csv").write_text(
        "product_code,sequence_no,operation_code,machine_group,fixed_setup_minutes,"
        "min_wait_minutes,verified\n"
        "P-100,1,WEAVE,DOKUMA,20,0,true\n",
        encoding="utf-8",
    )
    (root / "setup-transitions.csv").write_text(
        "machine_code,from_pattern_color,to_pattern_color,minutes,verified\n"
        "L01,KLASIK-BEJ,KLASIK-BEJ,10,true\n",
        encoding="utf-8",
    )
    (root / "shifts.csv").write_text(
        "machine_code,shift_name,weekday,start_time,end_time\n"
        "L01,Gunduz,1,08:00,16:00\n",
        encoding="utf-8",
    )
    (root / "sample-orders.csv").write_text(
        "order_no,site_code,product_code,quantity,uom,requested_due_at,priority\n"
        "ORD-1,FAB1,P-100,250,m2,2026-12-20T12:00:00Z,1\n",
        encoding="utf-8",
    )


def test_empty_templates_and_demo_data_fail_phase1_verification() -> None:
    templates_report = audit_factory_data_dir(TEMPLATES_DIR)
    assert templates_report.passed is False
    assert templates_report.errors == ()
    assert all(not c.passed for c in templates_report.criteria)

    demo_report = audit_factory_data_dir(DEMO_DIR)
    assert demo_report.passed is False
    assert demo_report.errors == ()
    assert demo_report.unverified_counts["machine-capabilities.csv"] > 0
    assert demo_report.missing_data_owners > 0
    crit_by_code = {c.code: c for c in demo_report.criteria}
    assert crit_by_code["VERIFIED_PRODUCT_ROUTE"].passed is False
    assert crit_by_code["VERIFIED_MACHINE_CAPABILITIES"].passed is False
    assert crit_by_code["CONSISTENT_UNITS"].passed is True
    assert crit_by_code["NO_VALIDATION_ERRORS_AND_VERIFIED"].passed is False


def test_verified_factory_fixture_passes_and_mutations_fail(tmp_path: Path) -> None:
    _write_valid_verified_factory_dir(tmp_path)
    passed_report = audit_factory_data_dir(tmp_path)
    assert passed_report.passed is True
    assert all(c.passed for c in passed_report.criteria)
    md = render_markdown_report(passed_report)
    assert "GEÇTİ (FAZ 1 ONAYA HAZIR)" in md

    # Mutation 1: verified=false flips Phase 1 gate to False
    (tmp_path / "machine-capabilities.csv").write_text(
        "site_code,machine_code,machine_group,operation_code,product_code,rate_per_hour,"
        "rate_uom,setup_minutes,data_owner,verified\n"
        "FAB1,L01,DOKUMA,WEAVE,P-100,55.0,m2,20,Mehmet Kaya,false\n",
        encoding="utf-8",
    )
    unverified_rep = audit_factory_data_dir(tmp_path)
    assert unverified_rep.passed is False
    assert {c.code: c.passed for c in unverified_rep.criteria}["VERIFIED_MACHINE_CAPABILITIES"] is False

    # Mutation 2: synthetic data_owner="demo" even with verified=true is rejected
    (tmp_path / "machine-capabilities.csv").write_text(
        "site_code,machine_code,machine_group,operation_code,product_code,rate_per_hour,"
        "rate_uom,setup_minutes,data_owner,verified\n"
        "FAB1,L01,DOKUMA,WEAVE,P-100,55.0,m2,20,demo,true\n",
        encoding="utf-8",
    )
    demo_owner_rep = audit_factory_data_dir(tmp_path)
    assert demo_owner_rep.passed is False
    assert demo_owner_rep.missing_data_owners == 1

    # Mutation 3: rate_uom mismatch fails CONSISTENT_UNITS
    (tmp_path / "machine-capabilities.csv").write_text(
        "site_code,machine_code,machine_group,operation_code,product_code,rate_per_hour,"
        "rate_uom,setup_minutes,data_owner,verified\n"
        "FAB1,L01,DOKUMA,WEAVE,P-100,55.0,adet,20,Mehmet Kaya,true\n",
        encoding="utf-8",
    )
    uom_rep = audit_factory_data_dir(tmp_path)
    assert uom_rep.passed is False
    assert {c.code: c.passed for c in uom_rep.criteria}["CONSISTENT_UNITS"] is False


def test_audit_cli_exit_codes(tmp_path: Path) -> None:
    script = REPO_ROOT / "scripts" / "audit_factory_data.py"
    demo_proc = subprocess.run(
        [sys.executable, str(script), "--data-dir", str(DEMO_DIR), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert demo_proc.returncode == 1
    assert '"passed": false' in demo_proc.stdout

    _write_valid_verified_factory_dir(tmp_path)
    ok_proc = subprocess.run(
        [sys.executable, str(script), "--data-dir", str(tmp_path), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_proc.returncode == 0
    assert '"passed": true' in ok_proc.stdout


def test_templates_match_data_dictionary_and_required_headers() -> None:
    dict_path = REPO_ROOT / "docs" / "discovery" / "data-dictionary.csv"
    dict_columns: dict[str, list[str]] = defaultdict(list)
    with dict_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            dict_columns[row["csv_file"]].append(row["column_name"])

    for fname in _TRACKED_FILES:
        template_path = TEMPLATES_DIR / fname
        assert template_path.is_file(), f"Missing template file: {fname}"
        with template_path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        assert len(rows) == 1, f"Template {fname} must contain only header row"
        assert rows[0] == list(_REQUIRED_HEADERS[fname])
        assert rows[0] == dict_columns[fname]


def test_allow_unverified_never_claims_factory_approval() -> None:
    report = audit_factory_data_dir(DEMO_DIR, require_verified=False)
    assert report.passed is False
    crit_by_code = {c.code: c for c in report.criteria}
    assert crit_by_code["VERIFIED_PRODUCT_ROUTE"].passed is True
    assert "verified=false" in crit_by_code["VERIFIED_PRODUCT_ROUTE"].detail
    assert crit_by_code["VERIFIED_MACHINE_CAPABILITIES"].passed is False
    assert crit_by_code["NO_VALIDATION_ERRORS_AND_VERIFIED"].passed is True
    assert "--allow-unverified" in crit_by_code["NO_VALIDATION_ERRORS_AND_VERIFIED"].detail
    md = render_markdown_report(report)
    assert "fabrika onaylı (verified=true)" not in md
    assert "REDDEDİLDİ / EKSİK" in md
