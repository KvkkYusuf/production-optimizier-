"""FastAPI routes for read-only OT telemetry ingestion and ERP/MES reconciliation."""

from __future__ import annotations

import uuid
from datetime import UTC
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, status

from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.integration_schemas import (
    InventoryReconciliationRequest,
    MachineEventResponse,
    MachineFreshnessResponse,
    OrderReconciliationRequest,
    ReconciliationDiffResponse,
    ReconciliationReportResponse,
    RejectedTelemetryItemResponse,
    SiteIntegrationHealthResponse,
    TelemetryBatchIngestRequest,
    TelemetryBatchIngestResponse,
)
from carpet_planner.auth.rbac import AuthorizationError
from carpet_planner.integrations.telemetry_reconciliation import (
    ExternalOrderSnapshot,
    ExternalStockSnapshot,
    ReconciliationReport,
    TelemetryRecordInput,
)
from carpet_planner.integrations.telemetry_service import (
    TelemetryValidationError,
    get_site_integration_health,
    get_site_telemetry_freshness,
    ingest_telemetry_batch,
    list_site_machine_events,
    reconcile_site_inventory,
    reconcile_site_orders,
)
from carpet_planner.tenancy.service import NotFoundError

router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])


def _handle_domain_error(exc: Exception) -> NoReturn:
    if isinstance(exc, AuthorizationError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, TelemetryValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    raise exc


def _to_reconcile_response(report: ReconciliationReport) -> ReconciliationReportResponse:
    return ReconciliationReportResponse(
        domain=report.domain,
        external_count=report.external_count,
        app_count=report.app_count,
        matched_count=report.matched_count,
        mismatch_count=report.mismatch_count,
        missing_in_app_count=report.missing_in_app_count,
        missing_in_external_count=report.missing_in_external_count,
        diffs=[
            ReconciliationDiffResponse(
                entity_key=d.entity_key,
                diff_type=d.diff_type,
                field=d.field,
                external_value=d.external_value,
                app_value=d.app_value,
                detail=d.detail,
            )
            for d in report.diffs
        ],
    )


@router.post(
    "/sites/{site_id}/telemetry/batch",
    response_model=TelemetryBatchIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_telemetry_batch(
    site_id: uuid.UUID,
    payload: TelemetryBatchIngestRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> TelemetryBatchIngestResponse:
    """Validate, deduplicate, and ingest read-only OT telemetry events."""
    records = [
        TelemetryRecordInput(
            machine_code=ev.machine_code.strip(),
            event_type=ev.event_type.strip(),
            occurred_at=ev.occurred_at,
            source_type=ev.source_type.strip(),
            quality_code=ev.quality_code.strip(),
            event_value=ev.event_value,
            unit=ev.unit,
            raw_payload=ev.raw_payload,
            gateway_id=ev.gateway_id.strip() if ev.gateway_id is not None else None,
            sequence_no=ev.sequence_no,
        )
        for ev in payload.events
    ]
    try:
        res = ingest_telemetry_batch(db, principal=principal, site_id=site_id, records=records)
    except (AuthorizationError, NotFoundError, TelemetryValidationError) as exc:
        _handle_domain_error(exc)

    return TelemetryBatchIngestResponse(
        site_id=res.site_id,
        received_count=res.received_count,
        accepted_count=res.accepted_count,
        duplicate_count=res.duplicate_count,
        rejected_count=res.rejected_count,
        rejected=[
            RejectedTelemetryItemResponse(
                index=r.index,
                machine_code=r.machine_code,
                reasons=list(r.reasons),
            )
            for r in res.rejected
        ],
    )


@router.get("/sites/{site_id}/telemetry/events", response_model=list[MachineEventResponse])
def get_telemetry_events(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    machine_id: Annotated[uuid.UUID | None, Query()] = None,
    quality_code: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[MachineEventResponse]:
    """List persisted read-only telemetry readings for a site."""
    try:
        rows = list_site_machine_events(
            db,
            principal=principal,
            site_id=site_id,
            machine_id=machine_id,
            quality_code=quality_code,
            limit=limit,
        )
    except (AuthorizationError, NotFoundError, TelemetryValidationError) as exc:
        _handle_domain_error(exc)

    return [
        MachineEventResponse(
            id=ev.id,
            site_id=ev.site_id,
            machine_id=ev.machine_id,
            machine_code=ev.machine_code,
            event_type=ev.event_type,
            event_value=str(ev.event_value) if ev.event_value is not None else None,
            unit=ev.unit,
            occurred_at=ev.occurred_at,
            source_type=ev.source_type,
            quality_code=ev.quality_code,
        )
        for ev in rows
    ]


@router.get(
    "/sites/{site_id}/telemetry/freshness",
    response_model=list[MachineFreshnessResponse],
)
def get_telemetry_freshness(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    stale_after_minutes: Annotated[int, Query(ge=1, le=1440)] = 15,
) -> list[MachineFreshnessResponse]:
    """Check telemetry freshness across all active machines at a site."""
    try:
        rows = get_site_telemetry_freshness(
            db,
            principal=principal,
            site_id=site_id,
            stale_after_minutes=stale_after_minutes,
        )
    except (AuthorizationError, NotFoundError, TelemetryValidationError) as exc:
        _handle_domain_error(exc)

    return [
        MachineFreshnessResponse(
            machine_id=row.machine_id,
            machine_code=row.machine_code,
            machine_name=row.machine_name,
            freshness_status=row.freshness_status,
            last_seen_at=row.last_seen_at,
            age_minutes=row.age_minutes,
            last_quality_code=row.last_quality_code,
            last_event_type=row.last_event_type,
        )
        for row in rows
    ]


@router.get(
    "/sites/{site_id}/health",
    response_model=SiteIntegrationHealthResponse,
)
def get_integration_health(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    stale_after_minutes: Annotated[int, Query(ge=1, le=1440)] = 15,
) -> SiteIntegrationHealthResponse:
    """Return read-only OT protocol metadata and machine telemetry freshness summary."""
    try:
        health = get_site_integration_health(
            db,
            principal=principal,
            site_id=site_id,
            stale_after_minutes=stale_after_minutes,
        )
    except (AuthorizationError, NotFoundError, TelemetryValidationError) as exc:
        _handle_domain_error(exc)

    return SiteIntegrationHealthResponse(
        site_id=health.site_id,
        protocol_mode=health.protocol_mode,
        mqtt_topic_template=health.mqtt_topic_template,
        supported_sources=list(health.supported_sources),
        stale_after_minutes=health.stale_after_minutes,
        total_machines=health.total_machines,
        fresh_count=health.fresh_count,
        stale_count=health.stale_count,
        bad_quality_count=health.bad_quality_count,
        no_telemetry_count=health.no_telemetry_count,
    )


@router.post(
    "/sites/{site_id}/reconcile/orders",
    response_model=ReconciliationReportResponse,
)
def post_reconcile_orders(
    site_id: uuid.UUID,
    payload: OrderReconciliationRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ReconciliationReportResponse:
    """Compare external ERP/MES orders against site orders without mutating DB."""
    snapshots = [
        ExternalOrderSnapshot(
            order_no=item.order_no.strip(),
            product_code=item.product_code.strip(),
            quantity=item.quantity,
            requested_due_at_utc=(
                item.requested_due_at_utc.astimezone(UTC)
                if item.requested_due_at_utc.tzinfo
                else item.requested_due_at_utc.replace(tzinfo=UTC)
            ),
            status=item.status.strip(),
        )
        for item in payload.external_orders
    ]
    try:
        report = reconcile_site_orders(
            db,
            principal=principal,
            site_id=site_id,
            external_orders=snapshots,
            due_tolerance_minutes=payload.due_tolerance_minutes,
        )
    except (AuthorizationError, NotFoundError, TelemetryValidationError) as exc:
        _handle_domain_error(exc)
    return _to_reconcile_response(report)


@router.post(
    "/sites/{site_id}/reconcile/inventory",
    response_model=ReconciliationReportResponse,
)
def post_reconcile_inventory(
    site_id: uuid.UUID,
    payload: InventoryReconciliationRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ReconciliationReportResponse:
    """Compare external ERP stock balances against site inventory without mutating DB."""
    snapshots = [
        ExternalStockSnapshot(
            material_code=item.material_code.strip(),
            on_hand=item.on_hand,
        )
        for item in payload.external_stocks
    ]
    try:
        report = reconcile_site_inventory(
            db,
            principal=principal,
            site_id=site_id,
            external_stocks=snapshots,
            tolerance=payload.tolerance,
        )
    except (AuthorizationError, NotFoundError, TelemetryValidationError) as exc:
        _handle_domain_error(exc)
    return _to_reconcile_response(report)
