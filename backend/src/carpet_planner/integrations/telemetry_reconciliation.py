"""Pure-domain OT telemetry validation, machine freshness, and ERP/MES reconciliation."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

ALLOWED_TELEMETRY_QUALITY_CODES = frozenset({"good", "uncertain", "bad", "stale"})
ALLOWED_TELEMETRY_SOURCES = frozenset(
    {
        "gateway_http",
        "edge_gateway",
        "mes_feed",
        "scada_readonly",
        "opc_ua_gateway",
        "mqtt_gateway",
        "manual",
    }
)
ALLOWED_TELEMETRY_EVENT_TYPES = frozenset(
    {
        "status_change",
        "speed_reading",
        "counter_tick",
        "energy_kwh",
        "downtime_signal",
        "heartbeat",
    }
)
REQUIRED_VALUE_EVENT_TYPES = frozenset({"speed_reading", "counter_tick", "energy_kwh"})
MAX_RAW_PAYLOAD_BYTES = 8192
FORBIDDEN_PAYLOAD_KEY_FRAGMENTS = (
    "password",
    "secret",
    "token",
    "api_key",
    "authorization",
    "credential",
)


@dataclass(frozen=True)
class TelemetryRecordInput:
    """Normalized incoming read-only shop-floor telemetry event."""

    machine_code: str
    event_type: str
    occurred_at: datetime
    source_type: str
    quality_code: str
    event_value: Decimal | None = None
    unit: str | None = None
    raw_payload: dict[str, Any] | None = None
    gateway_id: str | None = None
    sequence_no: int | None = None


@dataclass(frozen=True)
class MachineTelemetryFreshness:
    """Telemetry health classification for a site machine."""

    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    freshness_status: Literal["fresh", "stale", "bad_quality", "no_telemetry"]
    last_seen_at: datetime | None
    age_minutes: float | None
    last_quality_code: str | None
    last_event_type: str | None


@dataclass(frozen=True)
class ExternalOrderSnapshot:
    """External ERP/MES order snapshot supplied for read-only reconciliation."""

    order_no: str
    product_code: str
    quantity: Decimal
    requested_due_at_utc: datetime
    status: str


@dataclass(frozen=True)
class AppOrderSnapshot:
    """Application order snapshot aggregated per (order_no, product_code)."""

    order_no: str
    product_code: str
    quantity: Decimal
    requested_due_at_utc: datetime
    status: str


@dataclass(frozen=True)
class ExternalStockSnapshot:
    """External ERP warehouse balance supplied for read-only stock reconciliation."""

    material_code: str
    on_hand: Decimal


@dataclass(frozen=True)
class AppStockSnapshot:
    """Application site stock balance snapshot."""

    material_code: str
    on_hand: Decimal
    reserved: Decimal


@dataclass(frozen=True)
class ReconciliationDiffItem:
    """Single mismatch or missing-entity difference discovered during reconciliation."""

    entity_key: str
    diff_type: str
    field: str | None
    external_value: str | None
    app_value: str | None
    detail: str


@dataclass(frozen=True)
class ReconciliationReport:
    """Summary and itemized diffs from read-only ERP/MES reconciliation."""

    domain: Literal["orders", "inventory"]
    external_count: int
    app_count: int
    matched_count: int
    mismatch_count: int
    missing_in_app_count: int
    missing_in_external_count: int
    diffs: tuple[ReconciliationDiffItem, ...]


@dataclass(frozen=True)
class TelemetryHealthSummary:
    """Aggregated freshness counts for active machines at a site."""

    total_machines: int
    fresh_count: int
    stale_count: int
    bad_quality_count: int
    no_telemetry_count: int


def _find_forbidden_payload_keys(obj: Any) -> list[str]:
    """Recursively detect credential/secret-like key names without exposing values."""
    hits: list[str] = []
    if isinstance(obj, Mapping):
        for key, val in obj.items():
            key_str = str(key)
            key_lower = key_str.lower()
            if any(frag in key_lower for frag in FORBIDDEN_PAYLOAD_KEY_FRAGMENTS):
                hits.append(key_str)
            hits.extend(_find_forbidden_payload_keys(val))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            hits.extend(_find_forbidden_payload_keys(item))
    return hits


def validate_telemetry_record(
    record: TelemetryRecordInput,
    *,
    known_machines: AbstractSet[str],
    now_utc: datetime,
    max_future_skew_minutes: int = 5,
) -> list[str]:
    """Validate timestamp, unit, quality_code, source_type, and known machine membership."""
    reasons: list[str] = []
    if record.machine_code not in known_machines:
        reasons.append(f"Unknown or inactive machine_code '{record.machine_code}'.")
    if record.event_type not in ALLOWED_TELEMETRY_EVENT_TYPES:
        reasons.append(f"Unsupported event_type '{record.event_type}'.")
    if record.source_type not in ALLOWED_TELEMETRY_SOURCES:
        reasons.append(f"Unsupported source_type '{record.source_type}'.")
    if record.quality_code not in ALLOWED_TELEMETRY_QUALITY_CODES:
        reasons.append(f"Unsupported quality_code '{record.quality_code}'.")

    if record.occurred_at.tzinfo is None or record.occurred_at.utcoffset() is None:
        reasons.append("occurred_at must include an explicit timezone offset.")
    else:
        occ_utc = record.occurred_at.astimezone(UTC)
        if occ_utc > now_utc + timedelta(minutes=max_future_skew_minutes):
            reasons.append("occurred_at exceeds allowed future clock skew.")

    if record.event_type in REQUIRED_VALUE_EVENT_TYPES:
        if record.event_value is None:
            reasons.append(
                f"event_value is required for measurement event_type '{record.event_type}'."
            )
        if record.unit is None or not record.unit.strip():
            reasons.append(f"unit is required for measurement event_type '{record.event_type}'.")

    if record.event_value is not None:
        if not record.event_value.is_finite():
            reasons.append("event_value must be finite.")
        if (
            record.unit is None or not record.unit.strip()
        ) and record.event_type not in REQUIRED_VALUE_EVENT_TYPES:
            reasons.append("unit is required whenever event_value is provided.")

    if record.gateway_id is not None:
        stripped_gw = record.gateway_id.strip()
        if not stripped_gw or len(stripped_gw) > 80:
            reasons.append("gateway_id must be between 1 and 80 characters.")

    if record.sequence_no is not None and (
        isinstance(record.sequence_no, bool) or record.sequence_no < 0
    ):
        reasons.append("sequence_no must be a non-negative integer.")

    if record.raw_payload is not None:
        if _find_forbidden_payload_keys(record.raw_payload):
            reasons.append("raw_payload contains forbidden credential/secret keys.")
        try:
            encoded = json.dumps(record.raw_payload, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError):
            reasons.append("raw_payload must be valid JSON without NaN/Infinity values.")
        else:
            if len(encoded) > MAX_RAW_PAYLOAD_BYTES:
                reasons.append(
                    f"raw_payload exceeds maximum allowed size ({MAX_RAW_PAYLOAD_BYTES} bytes)."
                )

    return reasons


def compute_machine_freshness(
    *,
    machines: Sequence[tuple[uuid.UUID, str, str]],
    latest_events: Mapping[uuid.UUID, tuple[datetime, str, str]],
    now_utc: datetime,
    stale_after_minutes: int = 15,
) -> list[MachineTelemetryFreshness]:
    """Classify each site machine as fresh, stale, bad_quality, or no_telemetry."""
    results: list[MachineTelemetryFreshness] = []
    for machine_id, machine_code, machine_name in machines:
        latest = latest_events.get(machine_id)
        if latest is None:
            results.append(
                MachineTelemetryFreshness(
                    machine_id=machine_id,
                    machine_code=machine_code,
                    machine_name=machine_name,
                    freshness_status="no_telemetry",
                    last_seen_at=None,
                    age_minutes=None,
                    last_quality_code=None,
                    last_event_type=None,
                )
            )
            continue

        occurred_at, quality_code, event_type = latest
        occ_utc = occurred_at.astimezone(UTC) if occurred_at.tzinfo else occurred_at.replace(tzinfo=UTC)
        age_minutes = max(0.0, round((now_utc - occ_utc).total_seconds() / 60.0, 2))
        if quality_code in {"bad", "stale"}:
            status_val: Literal["fresh", "stale", "bad_quality", "no_telemetry"] = "bad_quality"
        elif age_minutes > float(stale_after_minutes):
            status_val = "stale"
        else:
            status_val = "fresh"

        results.append(
            MachineTelemetryFreshness(
                machine_id=machine_id,
                machine_code=machine_code,
                machine_name=machine_name,
                freshness_status=status_val,
                last_seen_at=occ_utc,
                age_minutes=age_minutes,
                last_quality_code=quality_code,
                last_event_type=event_type,
            )
        )
    return results


def summarize_machine_freshness(
    rows: Sequence[MachineTelemetryFreshness],
) -> TelemetryHealthSummary:
    """Summarize freshness statuses across site machines."""
    fresh = sum(1 for r in rows if r.freshness_status == "fresh")
    stale = sum(1 for r in rows if r.freshness_status == "stale")
    bad_quality = sum(1 for r in rows if r.freshness_status == "bad_quality")
    no_telemetry = sum(1 for r in rows if r.freshness_status == "no_telemetry")
    return TelemetryHealthSummary(
        total_machines=len(rows),
        fresh_count=fresh,
        stale_count=stale,
        bad_quality_count=bad_quality,
        no_telemetry_count=no_telemetry,
    )


def _normalize_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)


def reconcile_orders(
    external_orders: Sequence[ExternalOrderSnapshot],
    app_orders: Sequence[AppOrderSnapshot],
    *,
    due_tolerance_minutes: int = 60,
) -> ReconciliationReport:
    """Compare external ERP/MES order snapshots against app orders without mutating state."""
    ext_map: dict[str, ExternalOrderSnapshot] = {}
    for ext_item in external_orders:
        key = f"{ext_item.order_no}:{ext_item.product_code}"
        ext_due = _normalize_utc(ext_item.requested_due_at_utc)
        existing_ext = ext_map.get(key)
        if existing_ext is None:
            ext_map[key] = ExternalOrderSnapshot(
                order_no=ext_item.order_no,
                product_code=ext_item.product_code,
                quantity=ext_item.quantity,
                requested_due_at_utc=ext_due,
                status=ext_item.status,
            )
        else:
            ext_map[key] = ExternalOrderSnapshot(
                order_no=existing_ext.order_no,
                product_code=existing_ext.product_code,
                quantity=existing_ext.quantity + ext_item.quantity,
                requested_due_at_utc=min(existing_ext.requested_due_at_utc, ext_due),
                status=existing_ext.status,
            )

    app_map: dict[str, AppOrderSnapshot] = {}
    for app_item in app_orders:
        key = f"{app_item.order_no}:{app_item.product_code}"
        app_due = _normalize_utc(app_item.requested_due_at_utc)
        existing_app = app_map.get(key)
        if existing_app is None:
            app_map[key] = AppOrderSnapshot(
                order_no=app_item.order_no,
                product_code=app_item.product_code,
                quantity=app_item.quantity,
                requested_due_at_utc=app_due,
                status=app_item.status,
            )
        else:
            app_map[key] = AppOrderSnapshot(
                order_no=existing_app.order_no,
                product_code=existing_app.product_code,
                quantity=existing_app.quantity + app_item.quantity,
                requested_due_at_utc=min(existing_app.requested_due_at_utc, app_due),
                status=existing_app.status,
            )

    diffs: list[ReconciliationDiffItem] = []
    matched = 0
    mismatched_entities = 0
    missing_in_app = 0
    missing_in_external = 0
    qty_tol = Decimal("0.01")

    for key in sorted(set(ext_map) | set(app_map)):
        ext = ext_map.get(key)
        app = app_map.get(key)
        if ext is not None and app is None:
            missing_in_app += 1
            diffs.append(
                ReconciliationDiffItem(
                    entity_key=key,
                    diff_type="missing_in_app",
                    field=None,
                    external_value=str(ext.quantity),
                    app_value=None,
                    detail="Order line exists in external ERP feed but not in application.",
                )
            )
            continue
        if app is not None and ext is None:
            missing_in_external += 1
            diffs.append(
                ReconciliationDiffItem(
                    entity_key=key,
                    diff_type="missing_in_external",
                    field=None,
                    external_value=None,
                    app_value=str(app.quantity),
                    detail="Order line exists in application but not in external ERP feed.",
                )
            )
            continue

        assert ext is not None and app is not None
        entity_diffs: list[ReconciliationDiffItem] = []
        if abs(ext.quantity - app.quantity) > qty_tol:
            entity_diffs.append(
                ReconciliationDiffItem(
                    entity_key=key,
                    diff_type="quantity_mismatch",
                    field="quantity",
                    external_value=str(ext.quantity),
                    app_value=str(app.quantity),
                    detail="Order quantity differs beyond tolerance (0.01).",
                )
            )

        due_diff_min = abs(
            (ext.requested_due_at_utc.astimezone(UTC) - app.requested_due_at_utc.astimezone(UTC))
            .total_seconds()
            / 60.0
        )
        if due_diff_min > float(due_tolerance_minutes):
            entity_diffs.append(
                ReconciliationDiffItem(
                    entity_key=key,
                    diff_type="due_date_mismatch",
                    field="requested_due_at",
                    external_value=ext.requested_due_at_utc.astimezone(UTC).isoformat(),
                    app_value=app.requested_due_at_utc.astimezone(UTC).isoformat(),
                    detail=f"Requested due timestamp differs by {due_diff_min:.1f} min.",
                )
            )

        if ext.status.strip().lower() != app.status.strip().lower():
            entity_diffs.append(
                ReconciliationDiffItem(
                    entity_key=key,
                    diff_type="status_mismatch",
                    field="status",
                    external_value=ext.status,
                    app_value=app.status,
                    detail="Order lifecycle status differs between ERP and application.",
                )
            )

        if entity_diffs:
            mismatched_entities += 1
            diffs.extend(entity_diffs)
        else:
            matched += 1

    return ReconciliationReport(
        domain="orders",
        external_count=len(ext_map),
        app_count=len(app_map),
        matched_count=matched,
        mismatch_count=mismatched_entities,
        missing_in_app_count=missing_in_app,
        missing_in_external_count=missing_in_external,
        diffs=tuple(diffs),
    )


def reconcile_inventory(
    external_stocks: Sequence[ExternalStockSnapshot],
    app_stocks: Sequence[AppStockSnapshot],
    *,
    tolerance: Decimal = Decimal("0.01"),
) -> ReconciliationReport:
    """Compare external ERP on-hand material stocks against app site inventory balances."""
    ext_map: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    for item in external_stocks:
        ext_map[item.material_code] += item.on_hand

    app_map: dict[str, AppStockSnapshot] = {item.material_code: item for item in app_stocks}

    diffs: list[ReconciliationDiffItem] = []
    matched = 0
    mismatch_count = 0
    missing_in_app = 0
    missing_in_external = 0

    for code in sorted(set(ext_map) | set(app_map)):
        ext_qty = ext_map.get(code)
        app = app_map.get(code)
        if ext_qty is not None and app is None:
            missing_in_app += 1
            diffs.append(
                ReconciliationDiffItem(
                    entity_key=code,
                    diff_type="missing_in_app",
                    field=None,
                    external_value=str(ext_qty),
                    app_value=None,
                    detail="Material exists in ERP stock feed but not in company catalog.",
                )
            )
            continue
        if app is not None and ext_qty is None:
            missing_in_external += 1
            diffs.append(
                ReconciliationDiffItem(
                    entity_key=code,
                    diff_type="missing_in_external",
                    field=None,
                    external_value=None,
                    app_value=str(app.on_hand),
                    detail="Material exists in site inventory but missing from ERP feed.",
                )
            )
            continue

        assert ext_qty is not None and app is not None
        if abs(ext_qty - app.on_hand) > tolerance:
            mismatch_count += 1
            diffs.append(
                ReconciliationDiffItem(
                    entity_key=code,
                    diff_type="quantity_mismatch",
                    field="on_hand",
                    external_value=str(ext_qty),
                    app_value=str(app.on_hand),
                    detail="On-hand quantity differs beyond tolerance.",
                )
            )
        else:
            matched += 1

    return ReconciliationReport(
        domain="inventory",
        external_count=len(ext_map),
        app_count=len(app_map),
        matched_count=matched,
        mismatch_count=mismatch_count,
        missing_in_app_count=missing_in_app,
        missing_in_external_count=missing_in_external,
        diffs=tuple(diffs),
    )
