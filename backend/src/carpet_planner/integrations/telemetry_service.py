"""Database-backed read-only OT telemetry ingestion, freshness, and ERP reconciliation."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import (
    InventoryBalance,
    Machine,
    MachineEvent,
    Material,
    OrderLine,
    OrderRow,
    Product,
    Site,
)
from carpet_planner.integrations.ot_gateway import (
    MQTT_TOPIC_TEMPLATE,
    READ_ONLY_PROTOCOL_MODE,
)
from carpet_planner.integrations.telemetry_reconciliation import (
    ALLOWED_TELEMETRY_QUALITY_CODES,
    ALLOWED_TELEMETRY_SOURCES,
    AppOrderSnapshot,
    AppStockSnapshot,
    ExternalOrderSnapshot,
    ExternalStockSnapshot,
    MachineTelemetryFreshness,
    ReconciliationReport,
    TelemetryRecordInput,
    compute_machine_freshness,
    reconcile_inventory,
    reconcile_orders,
    summarize_machine_freshness,
    validate_telemetry_record,
)
from carpet_planner.optimization.db_reschedule_service import authorize_calendar_event_write
from carpet_planner.tenancy.service import NotFoundError


class TelemetryValidationError(ValueError):
    """Raised when telemetry ingestion query parameters or batch limits are invalid."""


@dataclass(frozen=True)
class RejectedTelemetryItem:
    """Single rejected telemetry event in a buffered ingestion batch."""

    index: int
    machine_code: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class TelemetryBatchResult:
    """Summary of buffered batch telemetry ingestion with replay deduplication."""

    site_id: uuid.UUID
    received_count: int
    accepted_count: int
    duplicate_count: int
    rejected_count: int
    rejected: tuple[RejectedTelemetryItem, ...]


@dataclass(frozen=True)
class MachineEventView:
    """Persisted read-only telemetry event paired with machine code."""

    id: uuid.UUID
    site_id: uuid.UUID
    machine_id: uuid.UUID
    machine_code: str
    event_type: str
    event_value: Decimal | None
    unit: str | None
    occurred_at: datetime
    source_type: str
    quality_code: str


@dataclass(frozen=True)
class SiteIntegrationHealth:
    """Site-level OT protocol contract and telemetry freshness summary."""

    site_id: uuid.UUID
    protocol_mode: str
    mqtt_topic_template: str
    supported_sources: tuple[str, ...]
    stale_after_minutes: int
    total_machines: int
    fresh_count: int
    stale_count: int
    bad_quality_count: int
    no_telemetry_count: int


def ingest_telemetry_batch(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    records: Sequence[TelemetryRecordInput],
    now_utc: datetime | None = None,
) -> TelemetryBatchResult:
    """Validate, deduplicate, and persist a buffered batch of read-only telemetry events."""
    if not records or len(records) > 500:
        raise TelemetryValidationError("Batch size must be between 1 and 500 records.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize_calendar_event_write(principal, company_id=site.company_id, site_id=site.id)

    machines = list(
        db.scalars(
            select(Machine).where(
                Machine.company_id == site.company_id,
                Machine.site_id == site.id,
                Machine.is_active.is_(True),
            )
        )
    )
    machine_by_code = {m.code: m for m in machines}
    known_codes = frozenset(machine_by_code.keys())

    clock_utc = now_utc.astimezone(UTC) if now_utc is not None else datetime.now(UTC)

    rejected: list[RejectedTelemetryItem] = []
    valid_candidates: list[tuple[Machine, TelemetryRecordInput, datetime]] = []
    for idx, rec in enumerate(records):
        reasons = validate_telemetry_record(rec, known_machines=known_codes, now_utc=clock_utc)
        if reasons:
            rejected.append(
                RejectedTelemetryItem(
                    index=idx,
                    machine_code=rec.machine_code,
                    reasons=tuple(reasons),
                )
            )
        else:
            valid_candidates.append(
                (machine_by_code[rec.machine_code], rec, rec.occurred_at.astimezone(UTC))
            )

    accepted_count = 0
    duplicate_count = 0

    if valid_candidates:
        cand_machine_ids = {m.id for m, _, _ in valid_candidates}
        cand_times = [occ_utc for _, _, occ_utc in valid_candidates]
        min_occ = min(cand_times)
        max_occ = max(cand_times)

        existing_rows = db.execute(
            select(
                MachineEvent.machine_id,
                MachineEvent.event_type,
                MachineEvent.occurred_at,
                MachineEvent.source_type,
            ).where(
                MachineEvent.machine_id.in_(cand_machine_ids),
                MachineEvent.occurred_at >= min_occ,
                MachineEvent.occurred_at <= max_occ,
            )
        ).all()
        seen_keys: set[tuple[uuid.UUID, str, datetime, str]] = {
            (
                row[0],
                str(row[1]),
                row[2].astimezone(UTC) if row[2].tzinfo else row[2].replace(tzinfo=UTC),
                str(row[3]),
            )
            for row in existing_rows
        }

        for machine, rec, occ_utc in valid_candidates:
            dedup_key = (machine.id, rec.event_type, occ_utc, rec.source_type)
            if dedup_key in seen_keys:
                duplicate_count += 1
                continue
            seen_keys.add(dedup_key)
            accepted_count += 1
            payload_to_store: dict[str, Any] | None = (
                dict(rec.raw_payload) if rec.raw_payload is not None else None
            )
            if rec.gateway_id is not None and rec.gateway_id.strip():
                payload_to_store = payload_to_store or {}
                payload_to_store.setdefault("gateway_id", rec.gateway_id.strip())
            if rec.sequence_no is not None:
                payload_to_store = payload_to_store or {}
                payload_to_store.setdefault("sequence_no", rec.sequence_no)
            db.add(
                MachineEvent(
                    machine_id=machine.id,
                    event_type=rec.event_type,
                    event_value=rec.event_value,
                    unit=rec.unit.strip() if rec.unit and rec.unit.strip() else None,
                    occurred_at=occ_utc,
                    source_type=rec.source_type,
                    quality_code=rec.quality_code,
                    raw_payload=payload_to_store,
                )
            )

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="machine_event",
        entity_id=site.id,
        action="telemetry_ingest",
        new_values={
            "site_id": site.id,
            "received_count": len(records),
            "accepted_count": accepted_count,
            "duplicate_count": duplicate_count,
            "rejected_count": len(rejected),
        },
    )
    db.commit()

    return TelemetryBatchResult(
        site_id=site.id,
        received_count=len(records),
        accepted_count=accepted_count,
        duplicate_count=duplicate_count,
        rejected_count=len(rejected),
        rejected=tuple(rejected),
    )


def list_site_machine_events(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    machine_id: uuid.UUID | None = None,
    quality_code: str | None = None,
    limit: int = 100,
) -> list[MachineEventView]:
    """List recent telemetry events scoped strictly to an authorized site."""
    if limit < 1 or limit > 500:
        raise TelemetryValidationError("limit must be between 1 and 500.")
    if quality_code is not None and quality_code.strip():
        clean_q = quality_code.strip()
        if clean_q not in ALLOWED_TELEMETRY_QUALITY_CODES:
            raise TelemetryValidationError(f"Unsupported quality_code: {clean_q!r}")
    else:
        clean_q = ""

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.MACHINES_READ, company_id=site.company_id, site_id=site.id)

    stmt = (
        select(MachineEvent, Machine)
        .join(Machine, MachineEvent.machine_id == Machine.id)
        .where(Machine.site_id == site.id)
    )
    if machine_id is not None:
        stmt = stmt.where(MachineEvent.machine_id == machine_id)
    if clean_q:
        stmt = stmt.where(MachineEvent.quality_code == clean_q)
    stmt = stmt.order_by(MachineEvent.occurred_at.desc(), MachineEvent.id.desc()).limit(limit)

    rows = db.execute(stmt).all()
    return [
        MachineEventView(
            id=ev.id,
            site_id=machine.site_id,
            machine_id=ev.machine_id,
            machine_code=machine.code,
            event_type=ev.event_type,
            event_value=ev.event_value,
            unit=ev.unit,
            occurred_at=ev.occurred_at,
            source_type=ev.source_type,
            quality_code=ev.quality_code,
        )
        for ev, machine in rows
    ]


def get_site_telemetry_freshness(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    stale_after_minutes: int = 15,
    now_utc: datetime | None = None,
) -> list[MachineTelemetryFreshness]:
    """Return latest telemetry freshness classification for every active site machine."""
    if stale_after_minutes < 1 or stale_after_minutes > 1440:
        raise TelemetryValidationError("stale_after_minutes must be between 1 and 1440.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.MACHINES_READ, company_id=site.company_id, site_id=site.id)

    machines = list(
        db.scalars(
            select(Machine)
            .where(
                Machine.company_id == site.company_id,
                Machine.site_id == site.id,
                Machine.is_active.is_(True),
            )
            .order_by(Machine.code.asc())
        )
    )
    machine_tuples = [(m.id, m.code, m.name) for m in machines]
    latest_events: dict[uuid.UUID, tuple[datetime, str, str]] = {}

    if machines:
        ranked_subq = (
            select(
                MachineEvent.machine_id.label("machine_id"),
                MachineEvent.occurred_at.label("occurred_at"),
                MachineEvent.quality_code.label("quality_code"),
                MachineEvent.event_type.label("event_type"),
                func.row_number()
                .over(
                    partition_by=MachineEvent.machine_id,
                    order_by=(MachineEvent.occurred_at.desc(), MachineEvent.id.desc()),
                )
                .label("rn"),
            )
            .where(MachineEvent.machine_id.in_([m.id for m in machines]))
            .subquery()
        )
        latest_rows = db.execute(
            select(
                ranked_subq.c.machine_id,
                ranked_subq.c.occurred_at,
                ranked_subq.c.quality_code,
                ranked_subq.c.event_type,
            ).where(ranked_subq.c.rn == 1)
        ).all()
        latest_events = {
            row[0]: (row[1], str(row[2]), str(row[3]))
            for row in latest_rows
        }

    clock_utc = now_utc.astimezone(UTC) if now_utc is not None else datetime.now(UTC)
    return compute_machine_freshness(
        machines=machine_tuples,
        latest_events=latest_events,
        now_utc=clock_utc,
        stale_after_minutes=stale_after_minutes,
    )


def get_site_integration_health(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    stale_after_minutes: int = 15,
    now_utc: datetime | None = None,
) -> SiteIntegrationHealth:
    """Return read-only OT protocol metadata and machine telemetry health counts."""
    rows = get_site_telemetry_freshness(
        db,
        principal=principal,
        site_id=site_id,
        stale_after_minutes=stale_after_minutes,
        now_utc=now_utc,
    )
    summary = summarize_machine_freshness(rows)
    return SiteIntegrationHealth(
        site_id=site_id,
        protocol_mode=READ_ONLY_PROTOCOL_MODE,
        mqtt_topic_template=MQTT_TOPIC_TEMPLATE,
        supported_sources=tuple(sorted(ALLOWED_TELEMETRY_SOURCES)),
        stale_after_minutes=stale_after_minutes,
        total_machines=summary.total_machines,
        fresh_count=summary.fresh_count,
        stale_count=summary.stale_count,
        bad_quality_count=summary.bad_quality_count,
        no_telemetry_count=summary.no_telemetry_count,
    )


def reconcile_site_orders(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    external_orders: Sequence[ExternalOrderSnapshot],
    due_tolerance_minutes: int = 60,
) -> ReconciliationReport:
    """Compare external ERP/MES order feed against site orders without mutating DB."""
    if due_tolerance_minutes < 0 or due_tolerance_minutes > 10080:
        raise TelemetryValidationError("due_tolerance_minutes must be between 0 and 10080.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.ORDERS_READ, company_id=site.company_id, site_id=site.id)

    rows = db.execute(
        select(OrderRow, OrderLine, Product)
        .join(OrderLine, OrderLine.order_id == OrderRow.id)
        .join(Product, OrderLine.product_id == Product.id)
        .where(
            OrderRow.company_id == site.company_id,
            OrderRow.site_id == site.id,
        )
    ).all()

    qty_by_key: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal(0))
    meta_by_key: dict[tuple[str, str], tuple[datetime, str]] = {}
    for order_row, order_line, product in rows:
        key = (order_row.order_no, product.code)
        qty_by_key[key] += order_line.quantity
        meta_by_key[key] = (order_row.requested_due_at, order_row.status)

    app_orders = [
        AppOrderSnapshot(
            order_no=key[0],
            product_code=key[1],
            quantity=qty,
            requested_due_at_utc=meta_by_key[key][0],
            status=meta_by_key[key][1],
        )
        for key, qty in qty_by_key.items()
    ]
    report = reconcile_orders(
        external_orders,
        app_orders,
        due_tolerance_minutes=due_tolerance_minutes,
    )
    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="erp_reconciliation",
        entity_id=site.id,
        action="erp_reconcile_orders",
        new_values={
            "site_id": site.id,
            "external_count": report.external_count,
            "app_count": report.app_count,
            "matched_count": report.matched_count,
            "mismatch_count": report.mismatch_count,
            "missing_in_app_count": report.missing_in_app_count,
            "missing_in_external_count": report.missing_in_external_count,
        },
    )
    db.commit()
    return report


def reconcile_site_inventory(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    external_stocks: Sequence[ExternalStockSnapshot],
    tolerance: Decimal = Decimal("0.01"),
) -> ReconciliationReport:
    """Compare external ERP on-hand stock feed against site inventory without mutating DB."""
    if not tolerance.is_finite() or tolerance < 0:
        raise TelemetryValidationError("tolerance must be >= 0.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_READ, company_id=site.company_id, site_id=site.id)

    materials = list(
        db.scalars(select(Material).where(Material.company_id == site.company_id))
    )
    balances = {
        bal.material_id: bal
        for bal in db.scalars(select(InventoryBalance).where(InventoryBalance.site_id == site.id))
    }

    app_stocks: list[AppStockSnapshot] = []
    for mat in materials:
        bal = balances.get(mat.id)
        app_stocks.append(
            AppStockSnapshot(
                material_code=mat.code,
                on_hand=bal.on_hand if bal is not None else Decimal(0),
                reserved=bal.reserved if bal is not None else Decimal(0),
            )
        )
    report = reconcile_inventory(external_stocks, app_stocks, tolerance=tolerance)
    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="erp_reconciliation",
        entity_id=site.id,
        action="erp_reconcile_inventory",
        new_values={
            "site_id": site.id,
            "external_count": report.external_count,
            "app_count": report.app_count,
            "matched_count": report.matched_count,
            "mismatch_count": report.mismatch_count,
            "missing_in_app_count": report.missing_in_app_count,
            "missing_in_external_count": report.missing_in_external_count,
        },
    )
    db.commit()
    return report
