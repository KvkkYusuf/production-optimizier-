"""Hardened CSV and XLSX tabular parser with archive, signature, size, and formula guards."""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Literal

import openpyxl

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_XLSX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
MAX_XLSX_ARCHIVE_MEMBERS = 100
MAX_ROWS = 5_000
MAX_COLUMNS = 50
MAX_CELL_LENGTH = 500

ALLOWED_CSV_MIMES = frozenset(
    {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"}
)
ALLOWED_XLSX_MIMES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
    }
)
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"


class ImportFileSecurityError(ValueError):
    """Raised when an uploaded CSV/XLSX violates format, archive, or resource-cap security rules."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class ParsedTable:
    """Normalized tabular representation extracted from a validated CSV or XLSX upload."""

    file_format: Literal["csv", "xlsx"]
    headers: tuple[str, ...]
    rows: tuple[tuple[int, dict[str, str]], ...]


def neutralize_csv_cell(value: str) -> str:
    """Prefix leading formula trigger characters with an apostrophe for safe CSV export."""
    if value.startswith(FORMULA_PREFIXES):
        return f"'{value}"
    return value


def is_formula_injection_candidate(value: str) -> bool:
    """Return True if a cell begins with a spreadsheet formula-evaluation prefix."""
    if not value:
        return False
    return value.startswith(FORMULA_PREFIXES) or value.lstrip(" ").startswith(FORMULA_PREFIXES)


def _normalize_headers(raw_headers: list[str], *, max_columns: int) -> tuple[str, ...]:
    if len(raw_headers) > max_columns:
        raise ImportFileSecurityError(
            "TOO_MANY_COLUMNS",
            f"Column count exceeds limit of {max_columns}.",
        )
    if not raw_headers:
        raise ImportFileSecurityError("MALFORMED_HEADERS", "Header row is empty.")

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_headers:
        if len(raw) > MAX_CELL_LENGTH:
            raise ImportFileSecurityError(
                "CELL_TOO_LONG",
                f"Header cell exceeds maximum length of {MAX_CELL_LENGTH} characters.",
            )
        header = raw.strip()
        if not header or is_formula_injection_candidate(raw):
            raise ImportFileSecurityError(
                "MALFORMED_HEADERS",
                "Header row contains blank or unsafe column names.",
            )
        if header in seen:
            raise ImportFileSecurityError(
                "MALFORMED_HEADERS",
                f"Duplicate header column '{header}'.",
            )
        seen.add(header)
        cleaned.append(header)
    return tuple(cleaned)


def _clean_cell_text(raw: str, *, max_cell_length: int) -> str:
    if len(raw) > max_cell_length:
        raise ImportFileSecurityError(
            "CELL_TOO_LONG",
            f"Cell value exceeds maximum length of {max_cell_length} characters.",
        )
    # Preserve leading tab/CR so downstream formula-injection detection catches them.
    if raw.startswith(("\t", "\r")):
        return raw.rstrip(" \n")
    return raw.strip(" \n")


def _parse_csv_bytes(
    content: bytes,
    *,
    max_rows: int,
    max_columns: int,
    max_cell_length: int,
) -> ParsedTable:
    if b"\x00" in content or content.startswith(_ZIP_MAGIC):
        raise ImportFileSecurityError(
            "INVALID_SIGNATURE",
            "CSV file contains binary or archive bytes.",
        )
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFileSecurityError(
            "MALFORMED_FILE",
            "CSV file must be valid UTF-8 text.",
        ) from exc

    reader = csv.reader(io.StringIO(decoded, newline=""))
    try:
        raw_rows = list(reader)
    except csv.Error as exc:
        raise ImportFileSecurityError("MALFORMED_FILE", "Malformed CSV structure.") from exc

    if not raw_rows:
        raise ImportFileSecurityError("MALFORMED_HEADERS", "CSV file has no header row.")

    headers = _normalize_headers(raw_rows[0], max_columns=max_columns)
    parsed_rows: list[tuple[int, dict[str, str]]] = []
    for row_number, raw_row in enumerate(raw_rows[1:], start=2):
        if len(raw_row) > max_columns:
            raise ImportFileSecurityError(
                "TOO_MANY_COLUMNS",
                f"Row {row_number} exceeds column limit of {max_columns}.",
            )
        if all(cell.strip() == "" for cell in raw_row):
            continue
        if len(parsed_rows) >= max_rows:
            raise ImportFileSecurityError(
                "TOO_MANY_ROWS",
                f"Row count exceeds limit of {max_rows}.",
            )
        if len(raw_row) > len(headers) and any(c.strip() != "" for c in raw_row[len(headers) :]):
            raise ImportFileSecurityError(
                "MALFORMED_FILE",
                f"Row {row_number} contains values beyond declared headers.",
            )
        padded = list(raw_row[: len(headers)]) + [""] * max(0, len(headers) - len(raw_row))
        row_map = {
            header: _clean_cell_text(cell, max_cell_length=max_cell_length)
            for header, cell in zip(headers, padded, strict=True)
        }
        parsed_rows.append((row_number, row_map))

    return ParsedTable(file_format="csv", headers=headers, rows=tuple(parsed_rows))


def _inspect_xlsx_zip(content: bytes) -> None:
    if not content.startswith(_ZIP_MAGIC):
        raise ImportFileSecurityError(
            "INVALID_SIGNATURE",
            "XLSX file does not match OOXML ZIP signature.",
        )
    try:
        with zipfile.ZipFile(io.BytesIO(content), "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_XLSX_ARCHIVE_MEMBERS:
                raise ImportFileSecurityError(
                    "ARCHIVE_BOMB",
                    f"XLSX archive exceeds member limit of {MAX_XLSX_ARCHIVE_MEMBERS}.",
                )
            total_uncompressed = 0
            lower_names: set[str] = set()
            for info in infos:
                if info.flag_bits & 0x1:
                    raise ImportFileSecurityError(
                        "FILE_ENCRYPTED",
                        "Encrypted XLSX archives are not supported.",
                    )
                if "\\" in info.filename or info.filename.startswith("/"):
                    raise ImportFileSecurityError(
                        "UNSAFE_ARCHIVE_PATH",
                        "XLSX archive contains unsafe entry path.",
                    )
                if ".." in PurePosixPath(info.filename).parts:
                    raise ImportFileSecurityError(
                        "UNSAFE_ARCHIVE_PATH",
                        "XLSX archive contains path traversal entry.",
                    )
                lower_name = info.filename.lower()
                lower_names.add(lower_name)
                if "vbaproject.bin" in lower_name:
                    raise ImportFileSecurityError(
                        "MACROS_FORBIDDEN",
                        "Macro-enabled workbooks are forbidden.",
                    )
                if "xl/externallinks/" in lower_name:
                    raise ImportFileSecurityError(
                        "EXTERNAL_LINKS_FORBIDDEN",
                        "Workbooks containing external links are forbidden.",
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
                    raise ImportFileSecurityError(
                        "ARCHIVE_BOMB",
                        "XLSX uncompressed size exceeds safety limit.",
                    )

            if "[content_types].xml" not in lower_names or "xl/workbook.xml" not in lower_names:
                raise ImportFileSecurityError(
                    "INVALID_SIGNATURE",
                    "ZIP archive is missing required XLSX workbook entries.",
                )
    except zipfile.BadZipFile as exc:
        raise ImportFileSecurityError("INVALID_SIGNATURE", "Invalid XLSX ZIP archive.") from exc


def inspect_xlsx_archive(content: bytes) -> None:
    """Validate raw XLSX upload size, ZIP signature, macro absence, and archive limits."""
    if len(content) > MAX_UPLOAD_BYTES:
        raise ImportFileSecurityError(
            "FILE_TOO_LARGE",
            f"Workbook exceeds maximum allowed size of {MAX_UPLOAD_BYTES} bytes.",
        )
    _inspect_xlsx_zip(content)


def _stringify_xlsx_cell(val: object, *, max_cell_length: int) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        text = "true" if val else "false"
    elif isinstance(val, datetime | date):
        text = val.isoformat()
    elif isinstance(val, str):
        text = val
    else:
        text = str(val)
    return _clean_cell_text(text, max_cell_length=max_cell_length)


def _parse_xlsx_bytes(
    content: bytes,
    *,
    max_rows: int,
    max_columns: int,
    max_cell_length: int,
) -> ParsedTable:
    _inspect_xlsx_zip(content)

    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=False)
    except ImportFileSecurityError:
        raise
    except Exception as exc:
        raise ImportFileSecurityError("MALFORMED_FILE", "Unable to read XLSX workbook.") from exc

    try:
        ws = wb.active
        if ws is None:
            raise ImportFileSecurityError("MALFORMED_HEADERS", "XLSX workbook has no active sheet.")

        row_iter = ws.iter_rows(values_only=True)
        try:
            first_row = next(row_iter)
        except StopIteration as exc:
            raise ImportFileSecurityError("MALFORMED_HEADERS", "XLSX worksheet is empty.") from exc

        # Trim trailing empty header cells common in Excel exports
        raw_header_list = [
            _stringify_xlsx_cell(cell, max_cell_length=max_cell_length) for cell in first_row
        ]
        while raw_header_list and raw_header_list[-1] == "":
            raw_header_list.pop()

        headers = _normalize_headers(raw_header_list, max_columns=max_columns)
        parsed_rows: list[tuple[int, dict[str, str]]] = []
        for row_number, raw_row in enumerate(row_iter, start=2):
            if len(raw_row) > max_columns and any(
                c is not None and str(c).strip() != "" for c in raw_row[max_columns:]
            ):
                raise ImportFileSecurityError(
                    "TOO_MANY_COLUMNS",
                    f"Row {row_number} exceeds column limit of {max_columns}.",
                )
            cells = [
                _stringify_xlsx_cell(cell, max_cell_length=max_cell_length)
                for cell in raw_row[: len(headers)]
            ]
            while len(cells) < len(headers):
                cells.append("")

            extra_cells = raw_row[len(headers) :]
            if any(c is not None and str(c).strip() != "" for c in extra_cells):
                raise ImportFileSecurityError(
                    "MALFORMED_FILE",
                    f"Row {row_number} contains values beyond declared headers.",
                )

            if all(cell.strip() == "" for cell in cells):
                continue
            if len(parsed_rows) >= max_rows:
                raise ImportFileSecurityError(
                    "TOO_MANY_ROWS",
                    f"Row count exceeds limit of {max_rows}.",
                )
            row_map = dict(zip(headers, cells, strict=True))
            parsed_rows.append((row_number, row_map))

        return ParsedTable(file_format="xlsx", headers=headers, rows=tuple(parsed_rows))
    finally:
        wb.close()


def parse_uploaded_tabular_file(
    *,
    filename: str,
    content_type: str | None,
    content: bytes,
    max_bytes: int = MAX_UPLOAD_BYTES,
    max_rows: int = MAX_ROWS,
    max_columns: int = MAX_COLUMNS,
    max_cell_length: int = MAX_CELL_LENGTH,
) -> ParsedTable:
    """Validate file extension, MIME, signature, archive safety, size, and parse CSV or XLSX."""
    if not content:
        raise ImportFileSecurityError("EMPTY_FILE", "Uploaded file is empty.")
    if len(content) > max_bytes:
        raise ImportFileSecurityError(
            "FILE_TOO_LARGE",
            f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes.",
        )

    safe_name = Path(filename).name
    ext = Path(safe_name).suffix.lower()
    if ext not in {".csv", ".xlsx"}:
        raise ImportFileSecurityError(
            "UNSUPPORTED_EXTENSION",
            "Only .csv and .xlsx files are supported.",
        )

    mime = content_type.split(";", 1)[0].strip().lower() if content_type else ""
    if mime:
        allowed_mimes = ALLOWED_CSV_MIMES if ext == ".csv" else ALLOWED_XLSX_MIMES
        if mime not in allowed_mimes:
            raise ImportFileSecurityError(
                "UNSUPPORTED_MIME",
                f"MIME type '{mime}' is not allowed for {ext} uploads.",
            )

    if content.startswith(_OLE2_MAGIC):
        raise ImportFileSecurityError(
            "FILE_ENCRYPTED",
            "Encrypted or legacy binary Office files are not supported.",
        )

    if ext == ".csv":
        return _parse_csv_bytes(
            content,
            max_rows=max_rows,
            max_columns=max_columns,
            max_cell_length=max_cell_length,
        )
    return _parse_xlsx_bytes(
        content,
        max_rows=max_rows,
        max_columns=max_columns,
        max_cell_length=max_cell_length,
    )
