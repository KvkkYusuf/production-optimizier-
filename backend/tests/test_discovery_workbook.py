"""Tests for the Phase 1 Excel discovery workbook generator and hardened extractor."""

from __future__ import annotations

import datetime as dt
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import openpyxl
import pytest

from carpet_planner.integrations.demo_csv_loader import _REQUIRED_HEADERS
from carpet_planner.integrations.discovery_workbook import (
    WORKBOOK_SHEET_TO_CSV,
    export_discovery_workbook,
    extract_and_audit_workbook,
    extract_discovery_workbook,
)
from carpet_planner.integrations.tabular_parser import ImportFileSecurityError

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DICT_PATH = REPO_ROOT / "docs" / "discovery" / "data-dictionary.csv"
COMMITTED_WORKBOOK = REPO_ROOT / "data" / "templates" / "factory-discovery-workbook.xlsx"
CLI_SCRIPT = REPO_ROOT / "scripts" / "discovery_workbook.py"


def _populate_verified_workbook(xlsx_path: Path) -> None:
    wb = openpyxl.load_workbook(xlsx_path)
    try:
        wb["products"].append(["P-100", "KLASIK", "BEJ", "m2"])
        wb["machine-capabilities"].append(
            [
                "FAB1",
                "L01",
                "DOKUMA",
                "WEAVE",
                "P-100",
                55.5,
                "m2",
                20.0,
                "Mehmet Kaya (Uretim Muduru)",
                True,
            ]
        )
        wb["product-routing"].append(["P-100", 1.0, "WEAVE", "DOKUMA", 20.0, 0.0, True])
        wb["setup-transitions"].append(["L01", "KLASIK-BEJ", "KLASIK-BEJ", 10.0, True])
        wb["shifts"].append(["L01", "Gunduz", 1.0, dt.time(8, 0), dt.time(16, 0)])
        wb["sample-orders"].append(
            ["ORD-1", "FAB1", "P-100", 250.0, "m2", "2026-12-20T12:00:00+03:00", 1.0]
        )
        wb.save(xlsx_path)
    finally:
        wb.close()


def test_export_blank_workbook_structure_and_zero_rows(tmp_path: Path) -> None:
    out_xlsx = tmp_path / "blank-discovery.xlsx"
    export_discovery_workbook(out_xlsx, data_dictionary_path=DATA_DICT_PATH)
    assert out_xlsx.is_file()

    wb = openpyxl.load_workbook(out_xlsx, read_only=True, data_only=False)
    try:
        expected_sheets = [
            "00_Kullanim_ve_Kapsam",
            "01_Veri_Sozlugu",
            *(sheet for sheet, _ in WORKBOOK_SHEET_TO_CSV),
        ]
        assert wb.sheetnames == expected_sheets
        for sheet_name, csv_name in WORKBOOK_SHEET_TO_CSV:
            ws = wb[sheet_name]
            rows = list(ws.iter_rows(values_only=True))
            assert len(rows) == 1, f"Sheet {sheet_name} must contain only header row"
            assert tuple(rows[0]) == _REQUIRED_HEADERS[csv_name]
    finally:
        wb.close()

    csv_out = tmp_path / "extracted_blank"
    counts, report = extract_and_audit_workbook(out_xlsx, csv_out)
    assert all(count == 0 for count in counts.values())
    assert report.passed is False
    assert report.errors == ()


def test_extract_and_audit_populated_verified_workbook_with_native_excel_types(
    tmp_path: Path,
) -> None:
    xlsx_path = tmp_path / "filled.xlsx"
    export_discovery_workbook(xlsx_path, data_dictionary_path=DATA_DICT_PATH)
    _populate_verified_workbook(xlsx_path)

    csv_out = tmp_path / "extracted_verified"
    counts, report = extract_and_audit_workbook(xlsx_path, csv_out)
    assert counts["products.csv"] == 1
    assert counts["machine-capabilities.csv"] == 1
    assert counts["product-routing.csv"] == 1
    assert counts["setup-transitions.csv"] == 1
    assert counts["shifts.csv"] == 1
    assert counts["sample-orders.csv"] == 1
    assert counts["downtime.csv"] == 0
    assert report.passed is True
    assert all(crit.passed for crit in report.criteria)

    shifts_text = (csv_out / "shifts.csv").read_text(encoding="utf-8")
    assert "08:00" in shifts_text
    assert "16:00" in shifts_text


def test_security_rejects_formula_macro_and_missing_sheet(tmp_path: Path) -> None:
    # 1. Formula injection
    formula_xlsx = tmp_path / "formula.xlsx"
    export_discovery_workbook(formula_xlsx, data_dictionary_path=DATA_DICT_PATH)
    wb = openpyxl.load_workbook(formula_xlsx)
    try:
        wb["products"].append(["=CMD|' /C calc'!A0", "KLASIK", "BEJ", "m2"])
        wb.save(formula_xlsx)
    finally:
        wb.close()

    with pytest.raises(ImportFileSecurityError) as exc_formula:
        extract_discovery_workbook(formula_xlsx, tmp_path / "out1")
    assert exc_formula.value.code == "FORMULA_INJECTION"

    # 2. Macro archive member (xl/vbaProject.bin)
    macro_xlsx = tmp_path / "macro.xlsx"
    with (
        zipfile.ZipFile(formula_xlsx, "r") as src_zip,
        zipfile.ZipFile(macro_xlsx, "w") as dst_zip,
    ):
        for item in src_zip.infolist():
            dst_zip.writestr(item, src_zip.read(item.filename))
        dst_zip.writestr("xl/vbaProject.bin", b"FAKE_VBA_PAYLOAD")

    with pytest.raises(ImportFileSecurityError) as exc_macro:
        extract_discovery_workbook(macro_xlsx, tmp_path / "out2")
    assert exc_macro.value.code == "MACROS_FORBIDDEN"

    # 3. Missing required sheet
    missing_xlsx = tmp_path / "missing-sheet.xlsx"
    export_discovery_workbook(missing_xlsx, data_dictionary_path=DATA_DICT_PATH)
    wb_missing = openpyxl.load_workbook(missing_xlsx)
    try:
        del wb_missing["products"]
        wb_missing.save(missing_xlsx)
    finally:
        wb_missing.close()

    with pytest.raises(ImportFileSecurityError) as exc_missing:
        extract_discovery_workbook(missing_xlsx, tmp_path / "out3")
    assert exc_missing.value.code == "MISSING_SHEET"


def test_discovery_workbook_cli_export_and_extract_audit(tmp_path: Path) -> None:
    blank_xlsx = tmp_path / "cli-blank.xlsx"
    export_proc = subprocess.run(
        [
            sys.executable,
            str(CLI_SCRIPT),
            "export",
            "--out",
            str(blank_xlsx),
            "--data-dictionary",
            str(DATA_DICT_PATH),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert export_proc.returncode == 0
    assert blank_xlsx.is_file()

    blank_audit = subprocess.run(
        [
            sys.executable,
            str(CLI_SCRIPT),
            "extract-and-audit",
            "--workbook",
            str(blank_xlsx),
            "--out-dir",
            str(tmp_path / "cli_out_blank"),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert blank_audit.returncode == 1
    assert json.loads(blank_audit.stdout)["passed"] is False

    _populate_verified_workbook(blank_xlsx)
    md_out = tmp_path / "report.md"
    ok_audit = subprocess.run(
        [
            sys.executable,
            str(CLI_SCRIPT),
            "extract-and-audit",
            "--workbook",
            str(blank_xlsx),
            "--out-dir",
            str(tmp_path / "cli_out_ok"),
            "--markdown-out",
            str(md_out),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_audit.returncode == 0
    payload = json.loads(ok_audit.stdout)
    assert payload["passed"] is True
    assert payload["extracted_rows"]["products.csv"] == 1
    assert md_out.is_file()
    assert "GEÇTİ (FAZ 1 ONAYA HAZIR)" in md_out.read_text(encoding="utf-8")


def test_committed_template_workbook_is_blank_and_valid() -> None:
    assert COMMITTED_WORKBOOK.is_file()
    raw = COMMITTED_WORKBOOK.read_bytes()
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=False)
    try:
        for sheet_name, csv_name in WORKBOOK_SHEET_TO_CSV:
            assert sheet_name in wb.sheetnames
            rows = list(wb[sheet_name].iter_rows(values_only=True))
            assert len(rows) == 1, f"Committed workbook sheet {sheet_name} must have zero data rows"
            assert tuple(rows[0]) == _REQUIRED_HEADERS[csv_name]
    finally:
        wb.close()
