"""Pure-domain planning dataset dataclasses and validation issue reporting."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True)
class ValidationIssue:
    """Single validation error or warning tied to a file, row, and field."""

    severity: Literal["error", "warning"]
    file_name: str
    row_number: int | None
    field: str | None
    code: str
    message: str

    def format_line(self) -> str:
        """Render a concise single-line representation of the issue."""
        location = self.file_name
        if self.row_number is not None:
            location = f"{location}:row {self.row_number}"
        if self.field:
            location = f"{location} ({self.field})"
        return f"[{self.severity.upper()}] {location} [{self.code}]: {self.message}"


@dataclass(frozen=True)
class Product:
    """Carpet product definition."""

    product_code: str
    pattern_code: str
    color_code: str
    uom: str

    @property
    def pattern_color_key(self) -> str:
        """Composite pattern-color key used by setup transition matrices."""
        return f"{self.pattern_code}-{self.color_code}"


@dataclass(frozen=True)
class MachineCapability:
    """Machine-operation-product compatibility and production rate."""

    site_code: str
    machine_code: str
    machine_group: str
    operation_code: str
    product_code: str
    rate_per_hour: float
    rate_uom: str
    setup_minutes: int
    data_owner: str
    verified: bool


@dataclass(frozen=True)
class ProductRoutingStep:
    """Ordered operation step in a product's manufacturing route."""

    product_code: str
    sequence_no: int
    operation_code: str
    machine_group: str
    fixed_setup_minutes: int
    min_wait_minutes: int
    verified: bool


@dataclass(frozen=True)
class SetupTransition:
    """Sequence-dependent setup time between pattern-color pairs on a machine."""

    machine_code: str
    from_pattern_color: str
    to_pattern_color: str
    minutes: int
    verified: bool


@dataclass(frozen=True)
class ShiftWindow:
    """Daily shift window for a machine expressed in minutes from 00:00."""

    machine_code: str
    shift_name: str
    weekday: int
    start_minute: int
    end_minute: int


@dataclass(frozen=True)
class Order:
    """Customer or internal production order."""

    order_no: str
    site_code: str
    product_code: str
    quantity: float
    uom: str
    requested_due_at_utc: datetime
    priority: int


@dataclass(frozen=True)
class DowntimeEvent:
    """Planned or unplanned machine unavailability window."""

    machine_code: str
    event_type: str
    starts_at_utc: datetime
    ends_at_utc: datetime
    reason: str


@dataclass(frozen=True)
class OperationDurationOverride:
    """Optional ML-predicted processing duration override for a specific candidate assignment."""

    order_no: str
    sequence_no: int
    machine_code: str
    processing_minutes: int


@dataclass(frozen=True)
class PlanningDataset:
    """Validated snapshot of all planning inputs independent of storage source."""

    products: tuple[Product, ...]
    machine_capabilities: tuple[MachineCapability, ...]
    product_routings: tuple[ProductRoutingStep, ...]
    setup_transitions: tuple[SetupTransition, ...]
    shifts: tuple[ShiftWindow, ...]
    orders: tuple[Order, ...]
    downtimes: tuple[DowntimeEvent, ...]
    is_demo_data: bool
    duration_overrides: tuple[OperationDurationOverride, ...] = ()


@dataclass(frozen=True)
class DatasetLoadResult:
    """Outcome of loading and validating a planning dataset."""

    dataset: PlanningDataset | None
    errors: tuple[ValidationIssue, ...]
    warnings: tuple[ValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        """True only when no validation errors occurred and a dataset was produced."""
        return len(self.errors) == 0 and self.dataset is not None

    def format_report(self) -> str:
        """Return a human-readable multiline report of all errors and warnings."""
        lines: list[str] = []
        if self.errors:
            lines.append(f"Errors ({len(self.errors)}):")
            lines.extend(f"  - {issue.format_line()}" for issue in self.errors)
        if self.warnings:
            lines.append(f"Warnings ({len(self.warnings)}):")
            lines.extend(f"  - {issue.format_line()}" for issue in self.warnings)
        if not lines:
            lines.append("Dataset loaded cleanly with no errors or warnings.")
        return "\n".join(lines)
