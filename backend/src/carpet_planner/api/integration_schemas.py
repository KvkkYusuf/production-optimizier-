"""Pydantic schemas for read-only OT telemetry ingestion and ERP/MES reconciliation."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field


class TelemetryEventInputSchema(BaseModel):
    """Single read-only machine telemetry event in an ingestion batch."""

    machine_code: str = Field(min_length=1, max_length=80)
    event_type: str = Field(min_length=1, max_length=40)
    occurred_at: datetime
    source_type: str = Field(default="gateway_http", min_length=1, max_length=30)
    quality_code: str = Field(default="good", min_length=1, max_length=30)
    event_value: Decimal | None = None
    unit: str | None = Field(default=None, max_length=30)
    raw_payload: dict[str, Any] | None = None
    gateway_id: str | None = Field(default=None, min_length=1, max_length=80)
    sequence_no: int | None = Field(default=None, ge=0)


class TelemetryBatchIngestRequest(BaseModel):
    """Buffered batch of read-only OT telemetry readings (1..500 records)."""

    events: list[TelemetryEventInputSchema] = Field(min_length=1, max_length=500)


class RejectedTelemetryItemResponse(BaseModel):
    """Diagnostics for a single telemetry record rejected from a batch."""

    index: int
    machine_code: str
    reasons: list[str]


class TelemetryBatchIngestResponse(BaseModel):
    """Summary of buffered telemetry ingestion with replay deduplication."""

    site_id: uuid.UUID
    received_count: int
    accepted_count: int
    duplicate_count: int
    rejected_count: int
    rejected: list[RejectedTelemetryItemResponse]


class MachineEventResponse(BaseModel):
    """Persisted read-only machine telemetry reading."""

    id: uuid.UUID
    site_id: uuid.UUID
    machine_id: uuid.UUID
    machine_code: str
    event_type: str
    event_value: str | None
    unit: str | None
    occurred_at: datetime
    source_type: str
    quality_code: str


class MachineFreshnessResponse(BaseModel):
    """Telemetry freshness status for one active machine at a site."""

    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    freshness_status: Literal["fresh", "stale", "bad_quality", "no_telemetry"]
    last_seen_at: datetime | None
    age_minutes: float | None
    last_quality_code: str | None
    last_event_type: str | None


class SiteIntegrationHealthResponse(BaseModel):
    """Read-only OT integration contract metadata and freshness health summary."""

    site_id: uuid.UUID
    protocol_mode: str
    mqtt_topic_template: str
    supported_sources: list[str]
    stale_after_minutes: int
    total_machines: int
    fresh_count: int
    stale_count: int
    bad_quality_count: int
    no_telemetry_count: int


class ExternalOrderItemRequest(BaseModel):
    """External ERP/MES order item supplied for read-only comparison."""

    order_no: str = Field(min_length=1, max_length=100)
    product_code: str = Field(min_length=1, max_length=80)
    quantity: Decimal = Field(gt=0)
    requested_due_at_utc: datetime
    status: str = Field(min_length=1, max_length=30)


class OrderReconciliationRequest(BaseModel):
    """Read-only ERP/MES order reconciliation request."""

    external_orders: list[ExternalOrderItemRequest] = Field(max_length=1000)
    due_tolerance_minutes: int = Field(default=60, ge=0, le=10080)


class ExternalStockItemRequest(BaseModel):
    """External ERP on-hand material stock item supplied for comparison."""

    material_code: str = Field(min_length=1, max_length=80)
    on_hand: Decimal = Field(ge=0)


class InventoryReconciliationRequest(BaseModel):
    """Read-only ERP inventory stock reconciliation request."""

    external_stocks: list[ExternalStockItemRequest] = Field(max_length=1000)
    tolerance: Decimal = Field(default=Decimal("0.01"), ge=0)


class ReconciliationDiffResponse(BaseModel):
    """Single mismatch or missing record discovered by reconciliation."""

    entity_key: str
    diff_type: str
    field: str | None
    external_value: str | None
    app_value: str | None
    detail: str


class ReconciliationReportResponse(BaseModel):
    """Read-only ERP/MES reconciliation report."""

    domain: Literal["orders", "inventory"]
    external_count: int
    app_count: int
    matched_count: int
    mismatch_count: int
    missing_in_app_count: int
    missing_in_external_count: int
    diffs: list[ReconciliationDiffResponse]
