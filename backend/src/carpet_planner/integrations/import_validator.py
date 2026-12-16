"""Pure entity validators and CSV template rendering for tabular imports."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from carpet_planner.integrations.tabular_parser import (
    ParsedTable,
    is_formula_injection_candidate,
    neutralize_csv_cell,
)

_ALLOWED_UOMS = frozenset({"m2", "adet", "m", "kg"})
_ALLOWED_MACHINE_STATUSES = frozenset({"available", "running", "maintenance", "down", "inactive"})


class ImportEntityType(StrEnum):
    """Supported entities for pilot spreadsheet/CSV imports."""

    PRODUCTS = "products"
    MACHINES = "machines"
    ORDERS = "orders"


TEMPLATE_COLUMNS: Mapping[ImportEntityType, tuple[str, ...]] = {
    ImportEntityType.PRODUCTS: (
        "product_code",
        "name",
        "base_uom",
        "pattern_code",
        "color_code",
        "width_mm",
        "length_mm",
    ),
    ImportEntityType.MACHINES: (
        "machine_code",
        "name",
        "machine_type",
        "capacity_per_hour",
        "capacity_uom",
        "status",
    ),
    ImportEntityType.ORDERS: (
        "order_no",
        "customer_name",
        "product_code",
        "quantity",
        "uom",
        "order_date",
        "requested_due_at",
        "priority",
    ),
}

_REQUIRED_COLUMNS: Mapping[ImportEntityType, tuple[str, ...]] = {
    ImportEntityType.PRODUCTS: ("product_code", "name", "base_uom"),
    ImportEntityType.MACHINES: ("machine_code", "name", "machine_type"),
    ImportEntityType.ORDERS: (
        "order_no",
        "customer_name",
        "product_code",
        "quantity",
        "uom",
        "order_date",
        "requested_due_at",
        "priority",
    ),
}


@dataclass(frozen=True)
class ImportRowError:
    """Structured row-level validation failure suitable for UI table display."""

    row_number: int | None
    field: str | None
    code: str
    message: str


@dataclass(frozen=True)
class ValidatedProductRow:
    """Validated product import row."""

    row_number: int
    code: str
    name: str
    base_uom: str
    pattern_code: str | None
    color_code: str | None
    width_mm: Decimal | None
    length_mm: Decimal | None


@dataclass(frozen=True)
class ValidatedMachineRow:
    """Validated machine import row."""

    row_number: int
    code: str
    name: str
    machine_type: str
    capacity_per_hour: Decimal | None
    capacity_uom: str | None
    status: str


@dataclass(frozen=True)
class ValidatedOrderLineRow:
    """Validated production order line import row."""

    row_number: int
    order_no: str
    customer_name: str
    product_code: str
    quantity: Decimal
    uom: str
    order_date: date
    requested_due_at: datetime
    priority: int


@dataclass(frozen=True)
class ValidationOutcome[T]:
    """Validation summary, preview sample, and structured row errors for an uploaded table."""

    total_rows: int
    valid_rows: int
    error_rows: int
    items: tuple[T, ...]
    preview_rows: tuple[dict[str, Any], ...]
    errors: tuple[ImportRowError, ...]


def render_csv_template(entity_type: ImportEntityType) -> str:
    """Render a UTF-8 CSV header template with formula-injection neutralization."""
    columns = TEMPLATE_COLUMNS[entity_type]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([neutralize_csv_cell(col) for col in columns])
    return buf.getvalue()


def _check_required_headers(
    table: ParsedTable,
    entity_type: ImportEntityType,
) -> list[ImportRowError]:
    required = _REQUIRED_COLUMNS[entity_type]
    present = set(table.headers)
    errors: list[ImportRowError] = []
    for col in required:
        if col not in present:
            errors.append(
                ImportRowError(
                    row_number=1,
                    field=col,
                    code="MISSING_HEADER",
                    message=f"Required column '{col}' is missing.",
                )
            )
    return errors


def _scan_formula_cells(row_number: int, row: Mapping[str, str]) -> list[ImportRowError]:
    errors: list[ImportRowError] = []
    for field_name, val in row.items():
        if val and is_formula_injection_candidate(val):
            errors.append(
                ImportRowError(
                    row_number=row_number,
                    field=field_name,
                    code="FORMULA_INJECTION",
                    message=f"Cell '{field_name}' contains forbidden formula prefix.",
                )
            )
    return errors


def _parse_positive_decimal(
    raw: str,
    *,
    row_number: int,
    field: str,
    errors: list[ImportRowError],
) -> Decimal | None:
    try:
        val = Decimal(raw)
    except InvalidOperation:
        errors.append(
            ImportRowError(
                row_number=row_number,
                field=field,
                code="INVALID_DECIMAL",
                message=f"'{field}' must be a valid decimal number.",
            )
        )
        return None
    if not val.is_finite() or val <= 0:
        errors.append(
            ImportRowError(
                row_number=row_number,
                field=field,
                code="MUST_BE_POSITIVE",
                message=f"'{field}' must be greater than zero.",
            )
        )
        return None
    return val


def _check_max_len(
    raw: str,
    *,
    max_len: int,
    row_number: int,
    field: str,
    errors: list[ImportRowError],
) -> bool:
    if len(raw) > max_len:
        errors.append(
            ImportRowError(
                row_number=row_number,
                field=field,
                code="VALUE_TOO_LONG",
                message=f"'{field}' exceeds maximum length of {max_len} characters.",
            )
        )
        return False
    return True


def validate_products_table(
    table: ParsedTable,
    *,
    existing_product_codes: AbstractSet[str],
) -> ValidationOutcome[ValidatedProductRow]:
    """Validate parsed product rows against schema constraints and existing company codes."""
    header_errors = _check_required_headers(table, ImportEntityType.PRODUCTS)
    if header_errors:
        return ValidationOutcome(
            total_rows=len(table.rows),
            valid_rows=0,
            error_rows=1,
            items=(),
            preview_rows=(),
            errors=tuple(header_errors),
        )

    all_errors: list[ImportRowError] = []
    valid_items: list[ValidatedProductRow] = []
    preview_rows: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    errored_row_nums: set[int] = set()

    for row_number, row in table.rows:
        row_errors = _scan_formula_cells(row_number, row)

        code = row.get("product_code", "").strip()
        name = row.get("name", "").strip()
        base_uom = row.get("base_uom", "").strip()
        pattern_code = row.get("pattern_code", "").strip() or None
        color_code = row.get("color_code", "").strip() or None
        width_raw = row.get("width_mm", "").strip()
        length_raw = row.get("length_mm", "").strip()

        if not code:
            row_errors.append(
                ImportRowError(row_number, "product_code", "REQUIRED", "'product_code' is required.")
            )
        else:
            _check_max_len(code, max_len=80, row_number=row_number, field="product_code", errors=row_errors)
            if code in seen_codes:
                row_errors.append(
                    ImportRowError(
                        row_number,
                        "product_code",
                        "DUPLICATE_IN_FILE",
                        f"Duplicate product_code '{code}' in file.",
                    )
                )
            elif code in existing_product_codes:
                row_errors.append(
                    ImportRowError(
                        row_number,
                        "product_code",
                        "DUPLICATE_IN_DB",
                        f"Product '{code}' already exists for this company.",
                    )
                )
            seen_codes.add(code)

        if not name:
            row_errors.append(ImportRowError(row_number, "name", "REQUIRED", "'name' is required."))
        else:
            _check_max_len(name, max_len=200, row_number=row_number, field="name", errors=row_errors)

        if base_uom not in _ALLOWED_UOMS:
            row_errors.append(
                ImportRowError(
                    row_number,
                    "base_uom",
                    "INVALID_UOM",
                    f"'base_uom' must be one of {sorted(_ALLOWED_UOMS)}.",
                )
            )

        if pattern_code is not None:
            _check_max_len(
                pattern_code, max_len=80, row_number=row_number, field="pattern_code", errors=row_errors
            )
        if color_code is not None:
            _check_max_len(
                color_code, max_len=80, row_number=row_number, field="color_code", errors=row_errors
            )

        width_mm = (
            _parse_positive_decimal(width_raw, row_number=row_number, field="width_mm", errors=row_errors)
            if width_raw
            else None
        )
        length_mm = (
            _parse_positive_decimal(length_raw, row_number=row_number, field="length_mm", errors=row_errors)
            if length_raw
            else None
        )

        if row_errors:
            errored_row_nums.add(row_number)
            all_errors.extend(row_errors)
            continue

        item = ValidatedProductRow(
            row_number=row_number,
            code=code,
            name=name,
            base_uom=base_uom,
            pattern_code=pattern_code,
            color_code=color_code,
            width_mm=width_mm,
            length_mm=length_mm,
        )
        valid_items.append(item)
        preview_rows.append(
            {
                "row_number": row_number,
                "product_code": item.code,
                "name": item.name,
                "base_uom": item.base_uom,
                "pattern_code": item.pattern_code,
                "color_code": item.color_code,
                "width_mm": str(item.width_mm) if item.width_mm is not None else None,
                "length_mm": str(item.length_mm) if item.length_mm is not None else None,
            }
        )

    return ValidationOutcome(
        total_rows=len(table.rows),
        valid_rows=len(valid_items),
        error_rows=len(errored_row_nums),
        items=tuple(valid_items),
        preview_rows=tuple(preview_rows),
        errors=tuple(all_errors),
    )


def validate_machines_table(
    table: ParsedTable,
    *,
    existing_machine_codes: AbstractSet[str],
) -> ValidationOutcome[ValidatedMachineRow]:
    """Validate parsed machine rows against schema constraints and existing site machine codes."""
    header_errors = _check_required_headers(table, ImportEntityType.MACHINES)
    if header_errors:
        return ValidationOutcome(
            total_rows=len(table.rows),
            valid_rows=0,
            error_rows=1,
            items=(),
            preview_rows=(),
            errors=tuple(header_errors),
        )

    all_errors: list[ImportRowError] = []
    valid_items: list[ValidatedMachineRow] = []
    preview_rows: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    errored_row_nums: set[int] = set()

    for row_number, row in table.rows:
        row_errors = _scan_formula_cells(row_number, row)

        code = row.get("machine_code", "").strip()
        name = row.get("name", "").strip()
        machine_type = row.get("machine_type", "").strip()
        cap_raw = row.get("capacity_per_hour", "").strip()
        cap_uom = row.get("capacity_uom", "").strip() or None
        status_val = row.get("status", "").strip() or "available"

        if not code:
            row_errors.append(
                ImportRowError(row_number, "machine_code", "REQUIRED", "'machine_code' is required.")
            )
        else:
            _check_max_len(code, max_len=80, row_number=row_number, field="machine_code", errors=row_errors)
            if code in seen_codes:
                row_errors.append(
                    ImportRowError(
                        row_number,
                        "machine_code",
                        "DUPLICATE_IN_FILE",
                        f"Duplicate machine_code '{code}' in file.",
                    )
                )
            elif code in existing_machine_codes:
                row_errors.append(
                    ImportRowError(
                        row_number,
                        "machine_code",
                        "DUPLICATE_IN_DB",
                        f"Machine '{code}' already exists in this site.",
                    )
                )
            seen_codes.add(code)

        if not name:
            row_errors.append(ImportRowError(row_number, "name", "REQUIRED", "'name' is required."))
        else:
            _check_max_len(name, max_len=150, row_number=row_number, field="name", errors=row_errors)

        if not machine_type:
            row_errors.append(
                ImportRowError(row_number, "machine_type", "REQUIRED", "'machine_type' is required.")
            )
        else:
            _check_max_len(
                machine_type, max_len=100, row_number=row_number, field="machine_type", errors=row_errors
            )

        cap_val = (
            _parse_positive_decimal(
                cap_raw, row_number=row_number, field="capacity_per_hour", errors=row_errors
            )
            if cap_raw
            else None
        )
        if cap_val is not None and cap_uom is None:
            row_errors.append(
                ImportRowError(
                    row_number,
                    "capacity_uom",
                    "REQUIRED",
                    "'capacity_uom' is required when 'capacity_per_hour' is set.",
                )
            )
        if cap_uom is not None:
            _check_max_len(
                cap_uom, max_len=20, row_number=row_number, field="capacity_uom", errors=row_errors
            )

        if status_val not in _ALLOWED_MACHINE_STATUSES:
            row_errors.append(
                ImportRowError(
                    row_number,
                    "status",
                    "INVALID_STATUS",
                    f"'status' must be one of {sorted(_ALLOWED_MACHINE_STATUSES)}.",
                )
            )

        if row_errors:
            errored_row_nums.add(row_number)
            all_errors.extend(row_errors)
            continue

        item = ValidatedMachineRow(
            row_number=row_number,
            code=code,
            name=name,
            machine_type=machine_type,
            capacity_per_hour=cap_val,
            capacity_uom=cap_uom,
            status=status_val,
        )
        valid_items.append(item)
        preview_rows.append(
            {
                "row_number": row_number,
                "machine_code": item.code,
                "name": item.name,
                "machine_type": item.machine_type,
                "capacity_per_hour": (
                    str(item.capacity_per_hour) if item.capacity_per_hour is not None else None
                ),
                "capacity_uom": item.capacity_uom,
                "status": item.status,
            }
        )

    return ValidationOutcome(
        total_rows=len(table.rows),
        valid_rows=len(valid_items),
        error_rows=len(errored_row_nums),
        items=tuple(valid_items),
        preview_rows=tuple(preview_rows),
        errors=tuple(all_errors),
    )


def _parse_iso_date(
    raw: str,
    *,
    row_number: int,
    field: str,
    errors: list[ImportRowError],
) -> date | None:
    if not raw:
        errors.append(ImportRowError(row_number, field, "REQUIRED", f"'{field}' is required."))
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        errors.append(
            ImportRowError(row_number, field, "INVALID_DATE", f"'{field}' must be YYYY-MM-DD.")
        )
        return None


def _parse_aware_utc_datetime(
    raw: str,
    *,
    row_number: int,
    field: str,
    errors: list[ImportRowError],
) -> datetime | None:
    if not raw:
        errors.append(ImportRowError(row_number, field, "REQUIRED", f"'{field}' is required."))
        return None
    normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        errors.append(
            ImportRowError(
                row_number,
                field,
                "INVALID_DATETIME",
                f"'{field}' must be an ISO-8601 datetime.",
            )
        )
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        errors.append(
            ImportRowError(
                row_number,
                field,
                "TIMEZONE_REQUIRED",
                f"'{field}' must include an explicit timezone offset or 'Z'.",
            )
        )
        return None
    return dt.astimezone(UTC)


def validate_orders_table(
    table: ParsedTable,
    *,
    existing_order_nos: AbstractSet[str],
    company_products_by_code: Mapping[str, str],
) -> ValidationOutcome[ValidatedOrderLineRow]:
    """Validate order lines against DB product/UOM state and multi-line order consistency."""
    header_errors = _check_required_headers(table, ImportEntityType.ORDERS)
    if header_errors:
        return ValidationOutcome(
            total_rows=len(table.rows),
            valid_rows=0,
            error_rows=1,
            items=(),
            preview_rows=(),
            errors=tuple(header_errors),
        )

    all_errors: list[ImportRowError] = []
    valid_items: list[ValidatedOrderLineRow] = []
    preview_rows: list[dict[str, Any]] = []
    seen_order_headers: dict[str, tuple[str, date, datetime, int]] = {}
    errored_row_nums: set[int] = set()

    for row_number, row in table.rows:
        row_errors = _scan_formula_cells(row_number, row)

        order_no = row.get("order_no", "").strip()
        customer_name = row.get("customer_name", "").strip()
        product_code = row.get("product_code", "").strip()
        qty_raw = row.get("quantity", "").strip()
        uom = row.get("uom", "").strip()
        order_date_raw = row.get("order_date", "").strip()
        due_raw = row.get("requested_due_at", "").strip()
        priority_raw = row.get("priority", "").strip()

        if not order_no:
            row_errors.append(
                ImportRowError(row_number, "order_no", "REQUIRED", "'order_no' is required.")
            )
        else:
            _check_max_len(
                order_no, max_len=100, row_number=row_number, field="order_no", errors=row_errors
            )
            if order_no in existing_order_nos:
                row_errors.append(
                    ImportRowError(
                        row_number,
                        "order_no",
                        "DUPLICATE_IN_DB",
                        f"Order '{order_no}' already exists in this site.",
                    )
                )

        if not customer_name:
            row_errors.append(
                ImportRowError(
                    row_number, "customer_name", "REQUIRED", "'customer_name' is required."
                )
            )
        else:
            _check_max_len(
                customer_name,
                max_len=200,
                row_number=row_number,
                field="customer_name",
                errors=row_errors,
            )

        if not product_code:
            row_errors.append(
                ImportRowError(row_number, "product_code", "REQUIRED", "'product_code' is required.")
            )
        elif product_code not in company_products_by_code:
            row_errors.append(
                ImportRowError(
                    row_number,
                    "product_code",
                    "UNKNOWN_PRODUCT",
                    f"Product '{product_code}' does not exist in this company.",
                )
            )

        qty_val = (
            _parse_positive_decimal(
                qty_raw, row_number=row_number, field="quantity", errors=row_errors
            )
            if qty_raw
            else None
        )
        if not qty_raw:
            row_errors.append(
                ImportRowError(row_number, "quantity", "REQUIRED", "'quantity' is required.")
            )

        if not uom:
            row_errors.append(ImportRowError(row_number, "uom", "REQUIRED", "'uom' is required."))
        elif product_code in company_products_by_code and uom != company_products_by_code[product_code]:
            row_errors.append(
                ImportRowError(
                    row_number,
                    "uom",
                    "UOM_MISMATCH",
                    f"Expected UOM '{company_products_by_code[product_code]}' for '{product_code}'.",
                )
            )

        parsed_order_date = _parse_iso_date(
            order_date_raw, row_number=row_number, field="order_date", errors=row_errors
        )
        parsed_due_at = _parse_aware_utc_datetime(
            due_raw, row_number=row_number, field="requested_due_at", errors=row_errors
        )

        parsed_priority: int | None = None
        if not priority_raw:
            row_errors.append(
                ImportRowError(row_number, "priority", "REQUIRED", "'priority' is required.")
            )
        else:
            try:
                parsed_priority = int(priority_raw)
                if not 1 <= parsed_priority <= 5:
                    raise ValueError("out of range")
            except ValueError:
                parsed_priority = None
                row_errors.append(
                    ImportRowError(
                        row_number,
                        "priority",
                        "INVALID_PRIORITY",
                        "'priority' must be an integer between 1 and 5.",
                    )
                )

        if (
            order_no
            and customer_name
            and parsed_order_date is not None
            and parsed_due_at is not None
            and parsed_priority is not None
        ):
            header_sig = (customer_name, parsed_order_date, parsed_due_at, parsed_priority)
            existing_sig = seen_order_headers.get(order_no)
            if existing_sig is None:
                seen_order_headers[order_no] = header_sig
            elif existing_sig != header_sig:
                row_errors.append(
                    ImportRowError(
                        row_number,
                        "order_no",
                        "INCONSISTENT_ORDER_HEADER",
                        f"Multi-line rows for '{order_no}' have mismatched customer/dates/priority.",
                    )
                )

        if (
            row_errors
            or qty_val is None
            or parsed_order_date is None
            or parsed_due_at is None
            or parsed_priority is None
        ):
            errored_row_nums.add(row_number)
            all_errors.extend(row_errors)
            continue

        item = ValidatedOrderLineRow(
            row_number=row_number,
            order_no=order_no,
            customer_name=customer_name,
            product_code=product_code,
            quantity=qty_val,
            uom=uom,
            order_date=parsed_order_date,
            requested_due_at=parsed_due_at,
            priority=parsed_priority,
        )
        valid_items.append(item)
        preview_rows.append(
            {
                "row_number": row_number,
                "order_no": item.order_no,
                "customer_name": item.customer_name,
                "product_code": item.product_code,
                "quantity": str(item.quantity),
                "uom": item.uom,
                "order_date": item.order_date.isoformat(),
                "requested_due_at": item.requested_due_at.isoformat(),
                "priority": item.priority,
            }
        )

    return ValidationOutcome(
        total_rows=len(table.rows),
        valid_rows=len(valid_items),
        error_rows=len(errored_row_nums),
        items=tuple(valid_items),
        preview_rows=tuple(preview_rows),
        errors=tuple(all_errors),
    )
