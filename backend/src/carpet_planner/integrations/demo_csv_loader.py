"""Load and thoroughly validate the local demo CSV dataset."""

from __future__ import annotations

import csv
import math
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from carpet_planner.planning.models import (
    DatasetLoadResult,
    DowntimeEvent,
    MachineCapability,
    Order,
    PlanningDataset,
    Product,
    ProductRoutingStep,
    SetupTransition,
    ShiftWindow,
    ValidationIssue,
)

_TIME_RE = re.compile(r"^(\d{2}):(\d{2})$")
_VALID_EVENT_TYPES = frozenset({"breakdown", "maintenance", "planned_maintenance"})

_REQUIRED_HEADERS: dict[str, tuple[str, ...]] = {
    "products.csv": ("product_code", "pattern_code", "color_code", "uom"),
    "machine-capabilities.csv": (
        "site_code",
        "machine_code",
        "machine_group",
        "operation_code",
        "product_code",
        "rate_per_hour",
        "rate_uom",
        "setup_minutes",
        "data_owner",
        "verified",
    ),
    "product-routing.csv": (
        "product_code",
        "sequence_no",
        "operation_code",
        "machine_group",
        "fixed_setup_minutes",
        "min_wait_minutes",
        "verified",
    ),
    "setup-transitions.csv": (
        "machine_code",
        "from_pattern_color",
        "to_pattern_color",
        "minutes",
        "verified",
    ),
    "shifts.csv": ("machine_code", "shift_name", "weekday", "start_time", "end_time"),
    "sample-orders.csv": (
        "order_no",
        "site_code",
        "product_code",
        "quantity",
        "uom",
        "requested_due_at",
        "priority",
    ),
    "downtime.csv": ("machine_code", "event_type", "starts_at", "ends_at", "reason"),
}


class DemoDatasetValidationError(ValueError):
    """Raised when demo CSV loading fails validation."""

    def __init__(self, errors: tuple[ValidationIssue, ...]) -> None:
        self.errors = errors
        lines = "\n".join(f"  - {issue.format_line()}" for issue in errors)
        super().__init__(f"Demo dataset validation failed with {len(errors)} error(s):\n{lines}")


@dataclass(frozen=True)
class _RowRecord[T]:
    row_number: int
    item: T


class _IssueCollector:
    """Mutable collector for validation errors and warnings during a single load pass."""

    def __init__(self) -> None:
        self.errors: list[ValidationIssue] = []
        self.warnings: list[ValidationIssue] = []
        self.unreadable_files: set[str] = set()

    def add_error(
        self,
        file_name: str,
        row_number: int | None,
        field: str | None,
        code: str,
        message: str,
    ) -> None:
        self.errors.append(
            ValidationIssue(
                severity="error",
                file_name=file_name,
                row_number=row_number,
                field=field,
                code=code,
                message=message,
            )
        )

    def add_warning(
        self,
        file_name: str,
        row_number: int | None,
        field: str | None,
        code: str,
        message: str,
    ) -> None:
        self.warnings.append(
            ValidationIssue(
                severity="warning",
                file_name=file_name,
                row_number=row_number,
                field=field,
                code=code,
                message=message,
            )
        )


def _read_csv_rows(
    data_dir: Path,
    file_name: str,
    collector: _IssueCollector,
    *,
    optional: bool = False,
) -> list[tuple[int, dict[str, str]]]:
    """Read raw CSV rows while validating file existence, headers, and row shape."""
    file_path = data_dir / file_name
    if not file_path.is_file():
        collector.unreadable_files.add(file_name)
        if optional:
            collector.add_warning(
                file_name,
                None,
                None,
                "OPTIONAL_FILE_MISSING",
                f"Optional file '{file_name}' is absent; assuming empty list.",
            )
        else:
            collector.add_error(
                file_name,
                None,
                None,
                "MISSING_FILE",
                f"Required CSV file '{file_name}' was not found.",
            )
        return []

    required_headers = _REQUIRED_HEADERS[file_name]
    with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            collector.unreadable_files.add(file_name)
            collector.add_error(
                file_name,
                1,
                None,
                "EMPTY_FILE",
                f"CSV file '{file_name}' has no header row.",
            )
            return []

        header_set = set(reader.fieldnames)
        missing_headers = [col for col in required_headers if col not in header_set]
        if missing_headers:
            collector.unreadable_files.add(file_name)
            collector.add_error(
                file_name,
                1,
                ",".join(missing_headers),
                "MISSING_COLUMNS",
                f"Missing required column(s): {', '.join(missing_headers)}.",
            )
            return []

        rows: list[tuple[int, dict[str, str]]] = []
        for row_number, raw_row in enumerate(reader, start=2):
            if None in raw_row:
                collector.add_error(
                    file_name,
                    row_number,
                    None,
                    "EXTRA_COLUMNS",
                    "Row has more columns than the CSV header.",
                )
                continue

            if all((value or "").strip() == "" for value in raw_row.values()):
                collector.add_error(
                    file_name,
                    row_number,
                    None,
                    "EMPTY_ROW",
                    "Blank CSV row is not allowed.",
                )
                continue

            missing_values = [col for col in required_headers if raw_row.get(col) is None]
            if missing_values:
                for col in missing_values:
                    collector.add_error(
                        file_name,
                        row_number,
                        col,
                        "MISSING_COLUMN_VALUE",
                        f"Column '{col}' is missing on this row.",
                    )
                continue

            rows.append((row_number, {k: v for k, v in raw_row.items() if k is not None}))
        return rows


def _parse_required_str(
    raw: dict[str, str],
    file_name: str,
    row_number: int,
    field: str,
    collector: _IssueCollector,
) -> str | None:
    value = raw[field].strip()
    if not value:
        collector.add_error(
            file_name,
            row_number,
            field,
            "REQUIRED_FIELD",
            f"Field '{field}' must not be empty.",
        )
        return None
    return value


def _parse_int(
    raw: dict[str, str],
    file_name: str,
    row_number: int,
    field: str,
    collector: _IssueCollector,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int | None:
    text = raw[field].strip()
    if not text:
        collector.add_error(
            file_name,
            row_number,
            field,
            "REQUIRED_FIELD",
            f"Integer field '{field}' must not be empty.",
        )
        return None
    try:
        value = int(text)
    except ValueError:
        collector.add_error(
            file_name,
            row_number,
            field,
            "INVALID_INTEGER",
            f"Invalid integer value '{text}' for '{field}'.",
        )
        return None

    if min_value is not None and value < min_value:
        collector.add_error(
            file_name,
            row_number,
            field,
            "OUT_OF_RANGE",
            f"Field '{field}' must be >= {min_value}, got {value}.",
        )
        return None
    if max_value is not None and value > max_value:
        collector.add_error(
            file_name,
            row_number,
            field,
            "OUT_OF_RANGE",
            f"Field '{field}' must be <= {max_value}, got {value}.",
        )
        return None
    return value


def _parse_positive_float(
    raw: dict[str, str],
    file_name: str,
    row_number: int,
    field: str,
    collector: _IssueCollector,
) -> float | None:
    text = raw[field].strip()
    if not text:
        collector.add_error(
            file_name,
            row_number,
            field,
            "REQUIRED_FIELD",
            f"Numeric field '{field}' must not be empty.",
        )
        return None
    try:
        value = float(text)
    except ValueError:
        collector.add_error(
            file_name,
            row_number,
            field,
            "INVALID_NUMBER",
            f"Invalid number '{text}' for '{field}'.",
        )
        return None

    if not math.isfinite(value) or value <= 0.0:
        collector.add_error(
            file_name,
            row_number,
            field,
            "OUT_OF_RANGE",
            f"Field '{field}' must be a finite number > 0, got '{text}'.",
        )
        return None
    return value


def _parse_bool(
    raw: dict[str, str],
    file_name: str,
    row_number: int,
    field: str,
    collector: _IssueCollector,
) -> bool | None:
    text = raw[field].strip().lower()
    if not text:
        collector.add_error(
            file_name,
            row_number,
            field,
            "REQUIRED_FIELD",
            f"Boolean field '{field}' must not be empty.",
        )
        return None
    if text == "true":
        return True
    if text == "false":
        return False
    collector.add_error(
        file_name,
        row_number,
        field,
        "INVALID_BOOLEAN",
        f"Field '{field}' must be 'true' or 'false', got '{raw[field].strip()}'.",
    )
    return None


def _parse_datetime_utc(
    raw: dict[str, str],
    file_name: str,
    row_number: int,
    field: str,
    collector: _IssueCollector,
) -> datetime | None:
    text = raw[field].strip()
    if not text:
        collector.add_error(
            file_name,
            row_number,
            field,
            "REQUIRED_FIELD",
            f"Datetime field '{field}' must not be empty.",
        )
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        collector.add_error(
            file_name,
            row_number,
            field,
            "INVALID_DATETIME",
            f"Invalid ISO-8601 datetime '{text}' for '{field}'.",
        )
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        collector.add_error(
            file_name,
            row_number,
            field,
            "MISSING_TIMEZONE",
            f"Datetime '{text}' for '{field}' must include a timezone offset.",
        )
        return None
    return dt.astimezone(UTC)


def _parse_shift_time(
    raw: dict[str, str],
    file_name: str,
    row_number: int,
    field: str,
    collector: _IssueCollector,
    *,
    allow_end_of_day: bool,
) -> int | None:
    text = raw[field].strip()
    if not text:
        collector.add_error(
            file_name,
            row_number,
            field,
            "REQUIRED_FIELD",
            f"Time field '{field}' must not be empty.",
        )
        return None
    match = _TIME_RE.match(text)
    if match is None:
        collector.add_error(
            file_name,
            row_number,
            field,
            "INVALID_TIME",
            f"Time '{text}' for '{field}' must match HH:MM.",
        )
        return None

    hh, mm = int(match.group(1)), int(match.group(2))
    if allow_end_of_day and hh == 24 and mm == 0:
        return 1440
    if hh < 0 or hh > 23 or mm < 0 or mm > 59:
        collector.add_error(
            file_name,
            row_number,
            field,
            "INVALID_TIME",
            f"Time '{text}' for '{field}' is out of 24-hour clock bounds.",
        )
        return None
    return hh * 60 + mm


def _parse_rows[T](
    data_dir: Path,
    file_name: str,
    collector: _IssueCollector,
    parser: Callable[[int, dict[str, str], _IssueCollector], T | None],
    *,
    optional: bool = False,
) -> list[_RowRecord[T]]:
    raw_rows = _read_csv_rows(data_dir, file_name, collector, optional=optional)
    records: list[_RowRecord[T]] = []
    for row_number, raw in raw_rows:
        item = parser(row_number, raw, collector)
        if item is not None:
            records.append(_RowRecord(row_number=row_number, item=item))
    return records


def _parse_product_row(
    row_number: int, raw: dict[str, str], collector: _IssueCollector
) -> Product | None:
    file_name = "products.csv"
    product_code = _parse_required_str(raw, file_name, row_number, "product_code", collector)
    pattern_code = _parse_required_str(raw, file_name, row_number, "pattern_code", collector)
    color_code = _parse_required_str(raw, file_name, row_number, "color_code", collector)
    uom = _parse_required_str(raw, file_name, row_number, "uom", collector)
    if product_code is None or pattern_code is None or color_code is None or uom is None:
        return None
    return Product(
        product_code=product_code,
        pattern_code=pattern_code,
        color_code=color_code,
        uom=uom,
    )


def _parse_capability_row(
    row_number: int, raw: dict[str, str], collector: _IssueCollector
) -> MachineCapability | None:
    file_name = "machine-capabilities.csv"
    site_code = _parse_required_str(raw, file_name, row_number, "site_code", collector)
    machine_code = _parse_required_str(raw, file_name, row_number, "machine_code", collector)
    machine_group = _parse_required_str(raw, file_name, row_number, "machine_group", collector)
    operation_code = _parse_required_str(raw, file_name, row_number, "operation_code", collector)
    product_code = _parse_required_str(raw, file_name, row_number, "product_code", collector)
    rate_per_hour = _parse_positive_float(raw, file_name, row_number, "rate_per_hour", collector)
    rate_uom = _parse_required_str(raw, file_name, row_number, "rate_uom", collector)
    setup_minutes = _parse_int(
        raw, file_name, row_number, "setup_minutes", collector, min_value=0
    )
    data_owner = _parse_required_str(raw, file_name, row_number, "data_owner", collector)
    verified = _parse_bool(raw, file_name, row_number, "verified", collector)
    if (
        site_code is None
        or machine_code is None
        or machine_group is None
        or operation_code is None
        or product_code is None
        or rate_per_hour is None
        or rate_uom is None
        or setup_minutes is None
        or data_owner is None
        or verified is None
    ):
        return None
    return MachineCapability(
        site_code=site_code,
        machine_code=machine_code,
        machine_group=machine_group,
        operation_code=operation_code,
        product_code=product_code,
        rate_per_hour=rate_per_hour,
        rate_uom=rate_uom,
        setup_minutes=setup_minutes,
        data_owner=data_owner,
        verified=verified,
    )


def _parse_routing_row(
    row_number: int, raw: dict[str, str], collector: _IssueCollector
) -> ProductRoutingStep | None:
    file_name = "product-routing.csv"
    product_code = _parse_required_str(raw, file_name, row_number, "product_code", collector)
    sequence_no = _parse_int(raw, file_name, row_number, "sequence_no", collector, min_value=1)
    operation_code = _parse_required_str(raw, file_name, row_number, "operation_code", collector)
    machine_group = _parse_required_str(raw, file_name, row_number, "machine_group", collector)
    fixed_setup_minutes = _parse_int(
        raw, file_name, row_number, "fixed_setup_minutes", collector, min_value=0
    )
    min_wait_minutes = _parse_int(
        raw, file_name, row_number, "min_wait_minutes", collector, min_value=0
    )
    verified = _parse_bool(raw, file_name, row_number, "verified", collector)
    if (
        product_code is None
        or sequence_no is None
        or operation_code is None
        or machine_group is None
        or fixed_setup_minutes is None
        or min_wait_minutes is None
        or verified is None
    ):
        return None
    return ProductRoutingStep(
        product_code=product_code,
        sequence_no=sequence_no,
        operation_code=operation_code,
        machine_group=machine_group,
        fixed_setup_minutes=fixed_setup_minutes,
        min_wait_minutes=min_wait_minutes,
        verified=verified,
    )


def _parse_transition_row(
    row_number: int, raw: dict[str, str], collector: _IssueCollector
) -> SetupTransition | None:
    file_name = "setup-transitions.csv"
    machine_code = _parse_required_str(raw, file_name, row_number, "machine_code", collector)
    from_key = _parse_required_str(raw, file_name, row_number, "from_pattern_color", collector)
    to_key = _parse_required_str(raw, file_name, row_number, "to_pattern_color", collector)
    minutes = _parse_int(raw, file_name, row_number, "minutes", collector, min_value=0)
    verified = _parse_bool(raw, file_name, row_number, "verified", collector)
    if (
        machine_code is None
        or from_key is None
        or to_key is None
        or minutes is None
        or verified is None
    ):
        return None
    return SetupTransition(
        machine_code=machine_code,
        from_pattern_color=from_key,
        to_pattern_color=to_key,
        minutes=minutes,
        verified=verified,
    )


def _parse_shift_row(
    row_number: int, raw: dict[str, str], collector: _IssueCollector
) -> ShiftWindow | None:
    file_name = "shifts.csv"
    machine_code = _parse_required_str(raw, file_name, row_number, "machine_code", collector)
    shift_name = _parse_required_str(raw, file_name, row_number, "shift_name", collector)
    weekday = _parse_int(
        raw, file_name, row_number, "weekday", collector, min_value=1, max_value=7
    )
    start_minute = _parse_shift_time(
        raw, file_name, row_number, "start_time", collector, allow_end_of_day=False
    )
    end_minute = _parse_shift_time(
        raw, file_name, row_number, "end_time", collector, allow_end_of_day=True
    )
    if (
        machine_code is None
        or shift_name is None
        or weekday is None
        or start_minute is None
        or end_minute is None
    ):
        return None

    if end_minute == 0 and start_minute > 0:
        end_minute = 1440

    if end_minute <= start_minute:
        collector.add_error(
            file_name,
            row_number,
            "end_time",
            "INVALID_SHIFT_RANGE",
            f"Shift end_time ({raw['end_time'].strip()}) must be after "
            f"start_time ({raw['start_time'].strip()}).",
        )
        return None

    return ShiftWindow(
        machine_code=machine_code,
        shift_name=shift_name,
        weekday=weekday,
        start_minute=start_minute,
        end_minute=end_minute,
    )


def _parse_order_row(
    row_number: int, raw: dict[str, str], collector: _IssueCollector
) -> Order | None:
    file_name = "sample-orders.csv"
    order_no = _parse_required_str(raw, file_name, row_number, "order_no", collector)
    site_code = _parse_required_str(raw, file_name, row_number, "site_code", collector)
    product_code = _parse_required_str(raw, file_name, row_number, "product_code", collector)
    quantity = _parse_positive_float(raw, file_name, row_number, "quantity", collector)
    uom = _parse_required_str(raw, file_name, row_number, "uom", collector)
    due_at_utc = _parse_datetime_utc(raw, file_name, row_number, "requested_due_at", collector)
    priority = _parse_int(
        raw, file_name, row_number, "priority", collector, min_value=1, max_value=5
    )
    if (
        order_no is None
        or site_code is None
        or product_code is None
        or quantity is None
        or uom is None
        or due_at_utc is None
        or priority is None
    ):
        return None
    return Order(
        order_no=order_no,
        site_code=site_code,
        product_code=product_code,
        quantity=quantity,
        uom=uom,
        requested_due_at_utc=due_at_utc,
        priority=priority,
    )


def _parse_downtime_row(
    row_number: int, raw: dict[str, str], collector: _IssueCollector
) -> DowntimeEvent | None:
    file_name = "downtime.csv"
    machine_code = _parse_required_str(raw, file_name, row_number, "machine_code", collector)
    event_type = _parse_required_str(raw, file_name, row_number, "event_type", collector)
    starts_at_utc = _parse_datetime_utc(raw, file_name, row_number, "starts_at", collector)
    ends_at_utc = _parse_datetime_utc(raw, file_name, row_number, "ends_at", collector)
    reason = _parse_required_str(raw, file_name, row_number, "reason", collector)

    valid = True
    if event_type is not None and event_type not in _VALID_EVENT_TYPES:
        collector.add_error(
            file_name,
            row_number,
            "event_type",
            "INVALID_EVENT_TYPE",
            f"Unsupported event_type '{event_type}'.",
        )
        valid = False
    if starts_at_utc is not None and ends_at_utc is not None and ends_at_utc <= starts_at_utc:
        collector.add_error(
            file_name,
            row_number,
            "ends_at",
            "INVALID_TIME_RANGE",
            "Downtime ends_at must be strictly after starts_at.",
        )
        valid = False

    if (
        not valid
        or machine_code is None
        or event_type is None
        or starts_at_utc is None
        or ends_at_utc is None
        or reason is None
    ):
        return None
    return DowntimeEvent(
        machine_code=machine_code,
        event_type=event_type,
        starts_at_utc=starts_at_utc,
        ends_at_utc=ends_at_utc,
        reason=reason,
    )


def _check_uniqueness(
    products: list[_RowRecord[Product]],
    capabilities: list[_RowRecord[MachineCapability]],
    routings: list[_RowRecord[ProductRoutingStep]],
    transitions: list[_RowRecord[SetupTransition]],
    shifts: list[_RowRecord[ShiftWindow]],
    orders: list[_RowRecord[Order]],
    collector: _IssueCollector,
) -> None:
    seen_products: set[str] = set()
    for prod_rec in products:
        if prod_rec.item.product_code in seen_products:
            collector.add_error(
                "products.csv",
                prod_rec.row_number,
                "product_code",
                "DUPLICATE_KEY",
                f"Duplicate product_code '{prod_rec.item.product_code}'.",
            )
        seen_products.add(prod_rec.item.product_code)

    seen_caps: set[tuple[str, str, str, str]] = set()
    for cap_rec in capabilities:
        cap = cap_rec.item
        key = (cap.site_code, cap.machine_code, cap.operation_code, cap.product_code)
        if key in seen_caps:
            collector.add_error(
                "machine-capabilities.csv",
                cap_rec.row_number,
                "product_code",
                "DUPLICATE_KEY",
                f"Duplicate capability key {key}.",
            )
        seen_caps.add(key)

    seen_seq: set[tuple[str, int]] = set()
    seen_op: set[tuple[str, str]] = set()
    routings_by_product: dict[str, list[_RowRecord[ProductRoutingStep]]] = defaultdict(list)
    for step_rec in routings:
        step = step_rec.item
        if (step.product_code, step.sequence_no) in seen_seq:
            collector.add_error(
                "product-routing.csv",
                step_rec.row_number,
                "sequence_no",
                "DUPLICATE_KEY",
                f"Duplicate sequence_no {step.sequence_no} for product '{step.product_code}'.",
            )
        seen_seq.add((step.product_code, step.sequence_no))

        if (step.product_code, step.operation_code) in seen_op:
            collector.add_error(
                "product-routing.csv",
                step_rec.row_number,
                "operation_code",
                "DUPLICATE_KEY",
                f"Duplicate operation_code '{step.operation_code}' for '{step.product_code}'.",
            )
        seen_op.add((step.product_code, step.operation_code))
        routings_by_product[step.product_code].append(step_rec)

    for product_code, step_records in routings_by_product.items():
        ordered = sorted(step_records, key=lambda r: r.item.sequence_no)
        for expected_seq, seq_rec in enumerate(ordered, start=1):
            if seq_rec.item.sequence_no != expected_seq:
                collector.add_error(
                    "product-routing.csv",
                    seq_rec.row_number,
                    "sequence_no",
                    "NON_CONTIGUOUS_SEQUENCE",
                    f"Routing sequence for '{product_code}' must be contiguous 1..N "
                    f"(expected {expected_seq}, got {seq_rec.item.sequence_no}).",
                )
                break

    seen_transitions: set[tuple[str, str, str]] = set()
    for trans_rec in transitions:
        t = trans_rec.item
        key_t = (t.machine_code, t.from_pattern_color, t.to_pattern_color)
        if key_t in seen_transitions:
            collector.add_error(
                "setup-transitions.csv",
                trans_rec.row_number,
                "to_pattern_color",
                "DUPLICATE_KEY",
                f"Duplicate setup transition {key_t}.",
            )
        seen_transitions.add(key_t)

    seen_shifts: set[tuple[str, int, str]] = set()
    shifts_by_day: dict[tuple[str, int], list[_RowRecord[ShiftWindow]]] = defaultdict(list)
    for shift_rec in shifts:
        s = shift_rec.item
        key_s = (s.machine_code, s.weekday, s.shift_name)
        if key_s in seen_shifts:
            collector.add_error(
                "shifts.csv",
                shift_rec.row_number,
                "shift_name",
                "DUPLICATE_KEY",
                f"Duplicate shift '{s.shift_name}' for {s.machine_code} weekday {s.weekday}.",
            )
        seen_shifts.add(key_s)
        shifts_by_day[(s.machine_code, s.weekday)].append(shift_rec)

    for (machine_code, weekday), day_records in shifts_by_day.items():
        ordered_shifts = sorted(day_records, key=lambda r: (r.item.start_minute, r.item.end_minute))
        for idx in range(1, len(ordered_shifts)):
            prev_rec = ordered_shifts[idx - 1]
            curr_rec = ordered_shifts[idx]
            if curr_rec.item.start_minute < prev_rec.item.end_minute:
                collector.add_error(
                    "shifts.csv",
                    curr_rec.row_number,
                    "start_time",
                    "OVERLAPPING_SHIFT",
                    f"Shift '{curr_rec.item.shift_name}' overlaps '{prev_rec.item.shift_name}' "
                    f"on {machine_code} weekday {weekday}.",
                )

    seen_orders: set[str] = set()
    for order_rec in orders:
        if order_rec.item.order_no in seen_orders:
            collector.add_error(
                "sample-orders.csv",
                order_rec.row_number,
                "order_no",
                "DUPLICATE_KEY",
                f"Duplicate order_no '{order_rec.item.order_no}'.",
            )
        seen_orders.add(order_rec.item.order_no)


def _check_cross_file_integrity(
    products: list[_RowRecord[Product]],
    capabilities: list[_RowRecord[MachineCapability]],
    routings: list[_RowRecord[ProductRoutingStep]],
    transitions: list[_RowRecord[SetupTransition]],
    shifts: list[_RowRecord[ShiftWindow]],
    orders: list[_RowRecord[Order]],
    downtimes: list[_RowRecord[DowntimeEvent]],
    collector: _IssueCollector,
) -> None:
    products_ok = "products.csv" not in collector.unreadable_files
    caps_ok = "machine-capabilities.csv" not in collector.unreadable_files
    routing_ok = "product-routing.csv" not in collector.unreadable_files
    transitions_ok = "setup-transitions.csv" not in collector.unreadable_files
    shifts_ok = "shifts.csv" not in collector.unreadable_files

    product_map = {rec.item.product_code: rec.item for rec in products}
    pattern_colors = {rec.item.pattern_color_key for rec in products}

    cap_machines = {rec.item.machine_code for rec in capabilities}
    cap_sites = {rec.item.site_code for rec in capabilities}
    cap_triples = {
        (rec.item.product_code, rec.item.operation_code, rec.item.machine_group)
        for rec in capabilities
    }
    site_cap_triples = {
        (rec.item.site_code, rec.item.product_code, rec.item.operation_code, rec.item.machine_group)
        for rec in capabilities
    }
    routings_by_product: dict[str, list[ProductRoutingStep]] = defaultdict(list)
    for step_rec in routings:
        routings_by_product[step_rec.item.product_code].append(step_rec.item)

    if products_ok and caps_ok:
        for cap_rec in capabilities:
            cap = cap_rec.item
            product = product_map.get(cap.product_code)
            if product is None:
                collector.add_error(
                    "machine-capabilities.csv",
                    cap_rec.row_number,
                    "product_code",
                    "UNKNOWN_PRODUCT",
                    f"Unknown product_code '{cap.product_code}'.",
                )
            elif cap.rate_uom != product.uom:
                collector.add_error(
                    "machine-capabilities.csv",
                    cap_rec.row_number,
                    "rate_uom",
                    "UOM_MISMATCH",
                    f"rate_uom '{cap.rate_uom}' does not match product uom '{product.uom}'.",
                )

    if routing_ok:
        for step_rec in routings:
            step = step_rec.item
            if products_ok and step.product_code not in product_map:
                collector.add_error(
                    "product-routing.csv",
                    step_rec.row_number,
                    "product_code",
                    "UNKNOWN_PRODUCT",
                    f"Unknown product_code '{step.product_code}'.",
                )
            if caps_ok and (step.product_code, step.operation_code, step.machine_group) not in cap_triples:
                collector.add_error(
                    "product-routing.csv",
                    step_rec.row_number,
                    "machine_group",
                    "NO_CAPABLE_MACHINE",
                    f"No machine capability matches ({step.product_code}, "
                    f"{step.operation_code}, {step.machine_group}).",
                )

    if transitions_ok:
        transition_keys: set[tuple[str, str, str]] = set()
        transition_machines: set[str] = set()
        for trans_rec in transitions:
            t = trans_rec.item
            transition_keys.add((t.machine_code, t.from_pattern_color, t.to_pattern_color))
            transition_machines.add(t.machine_code)
            if caps_ok and t.machine_code not in cap_machines:
                collector.add_error(
                    "setup-transitions.csv",
                    trans_rec.row_number,
                    "machine_code",
                    "UNKNOWN_MACHINE",
                    f"Unknown machine_code '{t.machine_code}'.",
                )
            if products_ok:
                if t.from_pattern_color not in pattern_colors:
                    collector.add_error(
                        "setup-transitions.csv",
                        trans_rec.row_number,
                        "from_pattern_color",
                        "UNKNOWN_PATTERN_COLOR",
                        f"Unknown pattern-color '{t.from_pattern_color}'.",
                    )
                if t.to_pattern_color not in pattern_colors:
                    collector.add_error(
                        "setup-transitions.csv",
                        trans_rec.row_number,
                        "to_pattern_color",
                        "UNKNOWN_PATTERN_COLOR",
                        f"Unknown pattern-color '{t.to_pattern_color}'.",
                    )

        if products_ok and caps_ok:
            weave_keys_by_machine: dict[str, set[str]] = defaultdict(set)
            for cap_rec in capabilities:
                cap = cap_rec.item
                if cap.operation_code == "WEAVE" and cap.product_code in product_map:
                    weave_keys_by_machine[cap.machine_code].add(
                        product_map[cap.product_code].pattern_color_key
                    )
            for machine_code in sorted(transition_machines):
                keys = sorted(weave_keys_by_machine.get(machine_code, ()))
                for from_key in keys:
                    for to_key in keys:
                        if (machine_code, from_key, to_key) not in transition_keys:
                            collector.add_error(
                                "setup-transitions.csv",
                                None,
                                "minutes",
                                "MISSING_SETUP_TRANSITION",
                                f"Missing setup transition for machine '{machine_code}': "
                                f"{from_key} -> {to_key}.",
                            )

    if shifts_ok and caps_ok:
        shift_machines = {shift_rec.item.machine_code for shift_rec in shifts}
        for shift_rec in shifts:
            if shift_rec.item.machine_code not in cap_machines:
                collector.add_error(
                    "shifts.csv",
                    shift_rec.row_number,
                    "machine_code",
                    "UNKNOWN_MACHINE",
                    f"Unknown machine_code '{shift_rec.item.machine_code}'.",
                )
        for machine_code in sorted(cap_machines - shift_machines):
            collector.add_error(
                "shifts.csv",
                None,
                "machine_code",
                "MISSING_MACHINE_SHIFTS",
                f"Machine '{machine_code}' has no shift schedule rows.",
            )

    for order_rec in orders:
        order = order_rec.item
        if products_ok:
            product = product_map.get(order.product_code)
            if product is None:
                collector.add_error(
                    "sample-orders.csv",
                    order_rec.row_number,
                    "product_code",
                    "UNKNOWN_PRODUCT",
                    f"Unknown product_code '{order.product_code}'.",
                )
            elif order.uom != product.uom:
                collector.add_error(
                    "sample-orders.csv",
                    order_rec.row_number,
                    "uom",
                    "UOM_MISMATCH",
                    f"Order uom '{order.uom}' does not match product uom '{product.uom}'.",
                )

        if caps_ok and order.site_code not in cap_sites:
            collector.add_error(
                "sample-orders.csv",
                order_rec.row_number,
                "site_code",
                "UNKNOWN_SITE",
                f"Unknown site_code '{order.site_code}'.",
            )

        if routing_ok:
            steps = routings_by_product.get(order.product_code, [])
            if not steps:
                collector.add_error(
                    "sample-orders.csv",
                    order_rec.row_number,
                    "product_code",
                    "MISSING_ROUTING",
                    f"Product '{order.product_code}' has no routing steps.",
                )
            elif caps_ok and order.site_code in cap_sites:
                for step in steps:
                    triple = (
                        order.site_code,
                        order.product_code,
                        step.operation_code,
                        step.machine_group,
                    )
                    if triple not in site_cap_triples:
                        collector.add_error(
                            "sample-orders.csv",
                            order_rec.row_number,
                            "product_code",
                            "NO_CAPABLE_MACHINE_IN_SITE",
                            f"No capable machine in site '{order.site_code}' for "
                            f"{order.product_code} ({step.operation_code}/{step.machine_group}).",
                        )

    if caps_ok:
        for dt_rec in downtimes:
            if dt_rec.item.machine_code not in cap_machines:
                collector.add_error(
                    "downtime.csv",
                    dt_rec.row_number,
                    "machine_code",
                    "UNKNOWN_MACHINE",
                    f"Unknown machine_code '{dt_rec.item.machine_code}'.",
                )


def _collect_verification_warnings(
    capabilities: list[_RowRecord[MachineCapability]],
    routings: list[_RowRecord[ProductRoutingStep]],
    transitions: list[_RowRecord[SetupTransition]],
    collector: _IssueCollector,
) -> bool:
    unverified_caps = sum(1 for rec in capabilities if not rec.item.verified)
    if unverified_caps:
        collector.add_warning(
            "machine-capabilities.csv",
            None,
            "verified",
            "UNVERIFIED_DATA",
            f"{unverified_caps} of {len(capabilities)} rows are unverified (verified=false).",
        )

    unverified_routes = sum(1 for rec in routings if not rec.item.verified)
    if unverified_routes:
        collector.add_warning(
            "product-routing.csv",
            None,
            "verified",
            "UNVERIFIED_DATA",
            f"{unverified_routes} of {len(routings)} rows are unverified (verified=false).",
        )

    unverified_transitions = sum(1 for rec in transitions if not rec.item.verified)
    if unverified_transitions:
        collector.add_warning(
            "setup-transitions.csv",
            None,
            "verified",
            "UNVERIFIED_DATA",
            f"{unverified_transitions} of {len(transitions)} rows are unverified (verified=false).",
        )

    return bool(
        unverified_caps
        or unverified_routes
        or unverified_transitions
        or any(
            rec.item.data_owner.lower() == "demo" or rec.item.site_code.upper() == "DEMO"
            for rec in capabilities
        )
    )


def load_demo_dataset(data_dir: Path | str) -> DatasetLoadResult:
    """Load and validate all demo CSV files from ``data_dir`` without raising on data errors."""
    root = Path(data_dir)
    collector = _IssueCollector()

    if not root.is_dir():
        collector.add_error(
            str(root),
            None,
            None,
            "MISSING_DIRECTORY",
            f"Demo data directory '{root}' does not exist.",
        )
        return DatasetLoadResult(
            dataset=None,
            errors=tuple(collector.errors),
            warnings=tuple(collector.warnings),
        )

    products = _parse_rows(root, "products.csv", collector, _parse_product_row)
    capabilities = _parse_rows(root, "machine-capabilities.csv", collector, _parse_capability_row)
    routings = _parse_rows(root, "product-routing.csv", collector, _parse_routing_row)
    transitions = _parse_rows(root, "setup-transitions.csv", collector, _parse_transition_row)
    shifts = _parse_rows(root, "shifts.csv", collector, _parse_shift_row)
    orders = _parse_rows(root, "sample-orders.csv", collector, _parse_order_row)
    downtimes = _parse_rows(
        root, "downtime.csv", collector, _parse_downtime_row, optional=True
    )

    _check_uniqueness(products, capabilities, routings, transitions, shifts, orders, collector)
    _check_cross_file_integrity(
        products,
        capabilities,
        routings,
        transitions,
        shifts,
        orders,
        downtimes,
        collector,
    )
    is_demo_data = _collect_verification_warnings(capabilities, routings, transitions, collector)

    if collector.errors:
        return DatasetLoadResult(
            dataset=None,
            errors=tuple(collector.errors),
            warnings=tuple(collector.warnings),
        )

    dataset = PlanningDataset(
        products=tuple(rec.item for rec in products),
        machine_capabilities=tuple(rec.item for rec in capabilities),
        product_routings=tuple(rec.item for rec in routings),
        setup_transitions=tuple(rec.item for rec in transitions),
        shifts=tuple(rec.item for rec in shifts),
        orders=tuple(rec.item for rec in orders),
        downtimes=tuple(rec.item for rec in downtimes),
        is_demo_data=is_demo_data,
    )
    return DatasetLoadResult(
        dataset=dataset,
        errors=(),
        warnings=tuple(collector.warnings),
    )


def load_demo_dataset_or_raise(data_dir: Path | str) -> PlanningDataset:
    """Load the demo CSV dataset or raise ``DemoDatasetValidationError`` with all errors."""
    result = load_demo_dataset(data_dir)
    if not result.is_valid or result.dataset is None:
        raise DemoDatasetValidationError(result.errors)
    return result.dataset
