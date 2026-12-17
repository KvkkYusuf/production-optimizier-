"""Phase 1 field-ready Excel discovery workbook generator and hardened CSV extractor."""

from __future__ import annotations

import csv
import io
import math
from datetime import date, datetime, time
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from carpet_planner.integrations.demo_csv_loader import _REQUIRED_HEADERS
from carpet_planner.integrations.factory_data_audit import (
    FactoryDataAuditReport,
    audit_factory_data_dir,
)
from carpet_planner.integrations.tabular_parser import (
    MAX_CELL_LENGTH,
    MAX_ROWS,
    ImportFileSecurityError,
    inspect_xlsx_archive,
    is_formula_injection_candidate,
    neutralize_csv_cell,
)

WORKBOOK_SHEET_TO_CSV: tuple[tuple[str, str], ...] = (
    ("products", "products.csv"),
    ("machine-capabilities", "machine-capabilities.csv"),
    ("product-routing", "product-routing.csv"),
    ("setup-transitions", "setup-transitions.csv"),
    ("shifts", "shifts.csv"),
    ("sample-orders", "sample-orders.csv"),
    ("downtime", "downtime.csv"),
)

_OPTIONAL_CSV_FILES = frozenset({"downtime.csv"})
_GUIDE_SHEET = "00_Kullanim_ve_Kapsam"
_DICTIONARY_SHEET = "01_Veri_Sozlugu"
_HEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="1F2937")
_TITLE_FONT = Font(bold=True, size=13, color="111827")


def _format_workbook_cell(val: object) -> str:
    """Convert an openpyxl cell value into a normalized string while preserving formula markers."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, time):
        if val.second == 0 and val.microsecond == 0:
            return f"{val.hour:02d}:{val.minute:02d}"
        return val.isoformat(timespec="seconds")
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if not math.isfinite(val):
            return str(val)
        if val.is_integer():
            return str(int(val))
        return str(val)
    if isinstance(val, str):
        if val.startswith(("\t", "\r")):
            return val.rstrip(" \n")
        return val.strip(" \n")
    return str(val).strip(" \n")


def _add_column_validations(ws: openpyxl.worksheet.worksheet.Worksheet, headers: tuple[str, ...]) -> None:
    """Attach Excel drop-down and numeric range validations on data rows 2..500."""
    for idx, col_name in enumerate(headers, start=1):
        col_letter = get_column_letter(idx)
        cell_range = f"{col_letter}2:{col_letter}500"
        dv: DataValidation | None = None

        if col_name in {"uom", "rate_uom"}:
            dv = DataValidation(type="list", formula1='"m2,adet,m,kg"', allow_blank=True)
            dv.errorTitle = "Geçersiz Birim"
            dv.error = "Yalnızca m2, adet, m veya kg seçilebilir."
        elif col_name == "verified":
            dv = DataValidation(type="list", formula1='"true,false"', allow_blank=True)
            dv.errorTitle = "Geçersiz Onay Değeri"
            dv.error = "Yalnızca true veya false seçilebilir."
        elif col_name == "event_type":
            dv = DataValidation(
                type="list",
                formula1='"breakdown,maintenance,planned_maintenance"',
                allow_blank=True,
            )
            dv.errorTitle = "Geçersiz Duruş Tipi"
            dv.error = "breakdown, maintenance veya planned_maintenance seçilmelidir."
        elif col_name == "weekday":
            dv = DataValidation(
                type="whole",
                operator="between",
                formula1="1",
                formula2="7",
                allow_blank=True,
            )
            dv.errorTitle = "Geçersiz Hafta Günü"
            dv.error = "1 (Pazartesi) ile 7 (Pazar) arasında bir tam sayı girin."
        elif col_name == "priority":
            dv = DataValidation(
                type="whole",
                operator="between",
                formula1="1",
                formula2="5",
                allow_blank=True,
            )
            dv.errorTitle = "Geçersiz Öncelik"
            dv.error = "1 (en yüksek) ile 5 (en düşük) arasında bir tam sayı girin."

        if dv is not None:
            dv.showErrorMessage = True
            ws.add_data_validation(dv)
            dv.add(cell_range)


def export_discovery_workbook(
    output_path: Path,
    *,
    data_dictionary_path: Path,
) -> Path:
    """Generate a blank, macro-free Phase 1 discovery workbook aligned with CSV templates."""
    if not data_dictionary_path.is_file():
        raise FileNotFoundError(f"Data dictionary CSV not found: {data_dictionary_path}")

    wb = openpyxl.Workbook()
    try:
        guide_ws = wb.active
        assert guide_ws is not None
        guide_ws.title = _GUIDE_SHEET

        guide_rows: list[tuple[str, str]] = [
            ("Faz 1 — Fabrika Keşif ve Veri Toplama Çalışma Kitabı (S5.2)", ""),
            ("Amaç", "Pilot fabrika yetkililerinden gerçek üretim verilerini hatasız toplamak (sentetik veri içermez)."),
            ("Kural 1 — Başlık Satırı", "Sekmelerin 1. satırındaki İngilizce kolon adlarını değiştirmeyin veya silmeyin."),
            ("Kural 2 — Birim Tutarlılığı", "uom ve rate_uom alanlarında yalnızca m2, adet, m veya kg kullanın; ürün/hız/sipariş birimleri birebir aynı olmalıdır."),
            ("Kural 3 — Gerçek Veri Sahibi", "machine-capabilities sekmesindeki data_owner alanına gerçek fabrika sorumlusu adı/ünvanı yazın (demo, test, tbd, unknown, boş kabul edilmez)."),
            ("Kural 4 — Fabrika Onayı (verified)", "Yalnızca fabrika yetkilisi tarafından doğrulanan satırlar için true yazın; aksi halde false bırakın."),
            ("Kural 5 — Tarih ve Saatler", "requested_due_at, starts_at, ends_at alanlarında saat dilimli ISO-8601 (ör. 2026-12-20T17:00:00+03:00 veya ...Z) kullanın."),
            ("Kural 6 — Vardiya Saatleri", "shifts sekmesinde start_time ve end_time 24 saat HH:MM formatında olmalıdır (gece yarısı bitiş için 00:00)."),
            ("Kural 7 — Güvenlik", "Çalışma kitabına makro, dış bağlantı veya =/+/-/@ ile başlayan formül metni eklemeyin."),
            (
                "Doğrulama Komutu",
                ".venv\\Scripts\\python.exe scripts/discovery_workbook.py extract-and-audit --workbook <doldurulmus_dosya.xlsx> --out-dir data/real/<tesis> --markdown-out docs/discovery/data-quality-report.md",
            ),
        ]
        for row_idx, (label, detail) in enumerate(guide_rows, start=1):
            c1 = guide_ws.cell(row=row_idx, column=1, value=label)
            guide_ws.cell(row=row_idx, column=2, value=detail)
            if row_idx == 1:
                c1.font = _TITLE_FONT
            else:
                c1.font = Font(bold=True)
            guide_ws.cell(row=row_idx, column=2).alignment = Alignment(wrap_text=True)

        guide_ws.column_dimensions["A"].width = 30
        guide_ws.column_dimensions["B"].width = 110

        dict_ws = wb.create_sheet(title=_DICTIONARY_SHEET)
        with data_dictionary_path.open("r", encoding="utf-8-sig", newline="") as handle:
            dict_rows = list(csv.reader(handle))

        for r_idx, row_vals in enumerate(dict_rows, start=1):
            for c_idx, val in enumerate(row_vals, start=1):
                cell = dict_ws.cell(row=r_idx, column=c_idx, value=val)
                if r_idx == 1:
                    cell.font = _HEADER_FONT
                    cell.fill = _HEADER_FILL
        dict_ws.freeze_panes = "A2"
        if dict_rows:
            for c_idx, col_name in enumerate(dict_rows[0], start=1):
                col_letter = get_column_letter(c_idx)
                dict_ws.column_dimensions[col_letter].width = max(len(col_name) + 6, 18)

        for sheet_name, csv_name in WORKBOOK_SHEET_TO_CSV:
            headers = _REQUIRED_HEADERS[csv_name]
            ws = wb.create_sheet(title=sheet_name)
            for c_idx, col_name in enumerate(headers, start=1):
                cell = ws.cell(row=1, column=c_idx, value=col_name)
                cell.font = _HEADER_FONT
                cell.fill = _HEADER_FILL
                col_letter = get_column_letter(c_idx)
                ws.column_dimensions[col_letter].width = max(len(col_name) + 6, 16)
            ws.freeze_panes = "A2"
            _add_column_validations(ws, headers)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(output_path)
    finally:
        wb.close()

    return output_path


def _write_csv_file(path: Path, headers: tuple[str, ...], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow([neutralize_csv_cell(col) for col in headers])
        for row in rows:
            writer.writerow([neutralize_csv_cell(val) for val in row])


def _extract_sheet_rows(
    ws: openpyxl.worksheet.worksheet.Worksheet,
    *,
    sheet_name: str,
    expected_headers: tuple[str, ...],
) -> list[list[str]]:
    row_iter = ws.iter_rows(values_only=True)
    try:
        first_row = next(row_iter)
    except StopIteration as exc:
        raise ImportFileSecurityError(
            "MALFORMED_HEADERS",
            f"Sheet '{sheet_name}' has no header row.",
        ) from exc

    raw_headers = [_format_workbook_cell(val) for val in first_row]
    while raw_headers and raw_headers[-1] == "":
        raw_headers.pop()

    if not raw_headers:
        raise ImportFileSecurityError(
            "MALFORMED_HEADERS",
            f"Sheet '{sheet_name}' header row is empty.",
        )

    header_index: dict[str, int] = {}
    for idx, hdr in enumerate(raw_headers):
        if len(hdr) > MAX_CELL_LENGTH:
            raise ImportFileSecurityError(
                "CELL_TOO_LONG",
                f"Header cell in sheet '{sheet_name}' exceeds {MAX_CELL_LENGTH} characters.",
            )
        if not hdr or is_formula_injection_candidate(hdr):
            raise ImportFileSecurityError(
                "MALFORMED_HEADERS",
                f"Sheet '{sheet_name}' contains blank or unsafe header names.",
            )
        if hdr in header_index:
            raise ImportFileSecurityError(
                "MALFORMED_HEADERS",
                f"Sheet '{sheet_name}' contains duplicate header '{hdr}'.",
            )
        header_index[hdr] = idx

    missing_cols = [col for col in expected_headers if col not in header_index]
    if missing_cols:
        raise ImportFileSecurityError(
            "MALFORMED_HEADERS",
            f"Sheet '{sheet_name}' is missing required column(s): {', '.join(missing_cols)}.",
        )

    extracted: list[list[str]] = []
    for row_number, raw_row in enumerate(row_iter, start=2):
        formatted_cells: list[str] = []
        for raw_val in raw_row:
            text = _format_workbook_cell(raw_val)
            if len(text) > MAX_CELL_LENGTH:
                raise ImportFileSecurityError(
                    "CELL_TOO_LONG",
                    f"Cell at '{sheet_name}' row {row_number} exceeds {MAX_CELL_LENGTH} characters.",
                )
            if text and is_formula_injection_candidate(text):
                raise ImportFileSecurityError(
                    "FORMULA_INJECTION",
                    f"Cell at '{sheet_name}' row {row_number} contains forbidden formula prefix.",
                )
            formatted_cells.append(text)

        projected = [
            formatted_cells[header_index[col]] if header_index[col] < len(formatted_cells) else ""
            for col in expected_headers
        ]
        if all(cell == "" for cell in projected) and all(cell == "" for cell in formatted_cells):
            continue

        if len(extracted) >= MAX_ROWS:
            raise ImportFileSecurityError(
                "TOO_MANY_ROWS",
                f"Sheet '{sheet_name}' exceeds maximum row limit of {MAX_ROWS}.",
            )
        extracted.append(projected)

    return extracted


def extract_discovery_workbook(workbook_path: Path, output_dir: Path) -> dict[str, int]:
    """Safely inspect an XLSX discovery workbook and extract its sheets to UTF-8 CSV files."""
    if not workbook_path.is_file():
        raise FileNotFoundError(f"Workbook not found: {workbook_path}")

    content = workbook_path.read_bytes()
    inspect_xlsx_archive(content)

    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=False)
    except ImportFileSecurityError:
        raise
    except Exception as exc:
        raise ImportFileSecurityError("MALFORMED_FILE", "Unable to read XLSX workbook.") from exc

    counts: dict[str, int] = {}
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        for sheet_name, csv_name in WORKBOOK_SHEET_TO_CSV:
            expected_headers = _REQUIRED_HEADERS[csv_name]
            if sheet_name not in wb.sheetnames:
                if csv_name in _OPTIONAL_CSV_FILES:
                    _write_csv_file(output_dir / csv_name, expected_headers, [])
                    counts[csv_name] = 0
                    continue
                raise ImportFileSecurityError(
                    "MISSING_SHEET",
                    f"Required sheet '{sheet_name}' is missing from workbook.",
                )

            ws = wb[sheet_name]
            rows = _extract_sheet_rows(
                ws,
                sheet_name=sheet_name,
                expected_headers=expected_headers,
            )
            _write_csv_file(output_dir / csv_name, expected_headers, rows)
            counts[csv_name] = len(rows)
    finally:
        wb.close()

    return counts


def extract_and_audit_workbook(
    workbook_path: Path,
    output_dir: Path,
    *,
    require_verified: bool = True,
) -> tuple[dict[str, int], FactoryDataAuditReport]:
    """Extract an XLSX discovery workbook to CSV and run the Phase 1 quality/verification gate."""
    counts = extract_discovery_workbook(workbook_path, output_dir)
    report = audit_factory_data_dir(output_dir, require_verified=require_verified)
    return counts, report
