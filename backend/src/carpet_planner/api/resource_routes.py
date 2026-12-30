"""Tenant- and site-scoped API routes for sites, machines, orders, and audit logs."""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from carpet_planner.api.auth_deps import (
    CsrfProtectedPrincipal,
    CurrentPrincipal,
    DbSession,
    get_current_principal,
    request_db,
    require_csrf,
)
from carpet_planner.api.auth_schemas import (
    AuditLogResponse,
    MachineCreateRequest,
    MachineResponse,
    MachineUpdateRequest,
    OrderCreateRequest,
    OrderResponse,
    OrderUpdateRequest,
    SiteResponse,
)
from carpet_planner.audit.service import list_audit_logs, record_audit_event
from carpet_planner.auth.rbac import AuthorizationError, Principal
from carpet_planner.db.models import AuditLog, Machine, OrderRow, Site
from carpet_planner.tenancy.service import (
    ConflictError,
    NotFoundError,
    create_machine,
    create_order,
    get_machine,
    get_order,
    list_machines,
    list_orders,
    list_sites,
    update_machine,
    update_order,
)

router = APIRouter(prefix="/api/v1", tags=["tenancy"])
_ORDER_PAGE_ADAPTER = TypeAdapter(list[OrderResponse])


def _raise_authz_error(
    db: Session,
    principal: Principal,
    exc: AuthorizationError,
    *,
    entity_type: str,
    target_site_id: uuid.UUID | None = None,
) -> NoReturn:
    if exc.code == "SITE_SCOPE_DENIED":
        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type=entity_type,
            action="access_denied",
            entity_id=target_site_id,
            new_values={"reason": exc.code},
        )
        db.commit()
    raise HTTPException(status_code=403, detail="Forbidden") from exc


def _to_site_response(site: Site) -> SiteResponse:
    return SiteResponse(
        id=site.id,
        company_id=site.company_id,
        name=site.name,
        timezone=site.timezone,
    )


def _to_machine_response(machine: Machine) -> MachineResponse:
    return MachineResponse(
        id=machine.id,
        company_id=machine.company_id,
        site_id=machine.site_id,
        code=machine.code,
        name=machine.name,
        machine_type=machine.machine_type,
        capacity_per_hour=machine.capacity_per_hour,
        capacity_uom=machine.capacity_uom,
        status=machine.status,
        is_active=machine.is_active,
    )


def _to_order_response(order: OrderRow) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        company_id=order.company_id,
        site_id=order.site_id,
        order_no=order.order_no,
        customer_name=order.customer_name,
        order_date=order.order_date,
        requested_due_at=order.requested_due_at,
        priority=order.priority,
        status=order.status,
        row_version=order.row_version,
    )


def _to_audit_log_response(entry: AuditLog) -> AuditLogResponse:
    return AuditLogResponse(
        id=entry.id,
        company_id=entry.company_id,
        user_id=entry.user_id,
        entity_type=entry.entity_type,
        entity_id=entry.entity_id,
        action=entry.action,
        old_values=entry.old_values,
        new_values=entry.new_values,
        created_at=entry.created_at,
    )


@router.get("/sites", response_model=list[SiteResponse])
def get_sites(
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[SiteResponse]:
    """List authorized factory sites for the authenticated user."""
    try:
        sites = list_sites(db, principal)
    except AuthorizationError as exc:
        _raise_authz_error(db, principal, exc, entity_type="site")
    return [_to_site_response(site) for site in sites]


@router.get("/machines", response_model=list[MachineResponse])
def get_machines(
    response: Response,
    principal: CurrentPrincipal,
    db: DbSession,
    site_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> list[MachineResponse]:
    """List machines scoped to the caller's company and authorized sites."""
    try:
        machines = list_machines(db, principal, site_id=site_id, limit=limit + 1, offset=offset)
    except AuthorizationError as exc:
        _raise_authz_error(db, principal, exc, entity_type="machine", target_site_id=site_id)
    if len(machines) > limit:
        response.headers["X-Next-Offset"] = str(offset + limit)
    machines = machines[:limit]
    return [_to_machine_response(m) for m in machines]


@router.post("/machines", response_model=MachineResponse, status_code=status.HTTP_201_CREATED)
def post_machine(
    payload: MachineCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> MachineResponse:
    """Create a machine inside an authorized site."""
    try:
        machine = create_machine(
            db,
            principal,
            site_id=payload.site_id,
            code=payload.code,
            name=payload.name,
            machine_type=payload.machine_type,
            capacity_per_hour=payload.capacity_per_hour,
            capacity_uom=payload.capacity_uom,
        )
    except AuthorizationError as exc:
        _raise_authz_error(
            db,
            principal,
            exc,
            entity_type="machine",
            target_site_id=payload.site_id,
        )
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Resource conflict") from exc
    return _to_machine_response(machine)


@router.get("/machines/{machine_id}", response_model=MachineResponse)
def get_machine_detail(
    machine_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> MachineResponse:
    """Retrieve a single machine if it belongs to the caller's tenant and sites."""
    try:
        machine = get_machine(db, principal, machine_id=machine_id)
    except AuthorizationError as exc:
        _raise_authz_error(db, principal, exc, entity_type="machine")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return _to_machine_response(machine)


@router.patch("/machines/{machine_id}", response_model=MachineResponse)
def patch_machine(
    machine_id: uuid.UUID,
    payload: MachineUpdateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> MachineResponse:
    """Update allowlisted machine fields inside the caller's scope."""
    try:
        machine = update_machine(
            db,
            principal,
            machine_id=machine_id,
            updates=payload.model_dump(exclude_unset=True),
        )
    except AuthorizationError as exc:
        _raise_authz_error(db, principal, exc, entity_type="machine")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Resource conflict") from exc
    return _to_machine_response(machine)


@router.get("/orders", response_model=list[OrderResponse])
def get_orders(
    request: Request,
    site_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
    schedulable: bool = False,
) -> Response:
    """Authenticate, query and materialize an authorized page in a single worker."""
    with request_db(request) as db:
        principal = get_current_principal(request, db)
        try:
            orders = list_orders(
                db, principal, site_id=site_id, limit=limit + 1, offset=offset, schedulable=schedulable,
            )
        except AuthorizationError as exc:
            _raise_authz_error(db, principal, exc, entity_type="order", target_site_id=site_id)
        headers = {"X-Next-Offset": str(offset + limit)} if len(orders) > limit else {}
        page = _ORDER_PAGE_ADAPTER.validate_python(orders[:limit])
    # Explicit validated DTOs; serialize once, off the event loop and outside the DB checkout.
    return Response(_ORDER_PAGE_ADAPTER.dump_json(page), media_type="application/json", headers=headers)


@router.post("/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def post_order(
    payload: OrderCreateRequest,
    request: Request,
) -> OrderResponse:
    """Authenticate and create an audited order in a single worker/transaction."""
    with request_db(request) as db:
        principal = require_csrf(request, get_current_principal(request, db))
        try:
            order = create_order(
                db,
                principal,
                site_id=payload.site_id,
                order_no=payload.order_no,
                customer_name=payload.customer_name,
                order_date=payload.order_date,
                requested_due_at=payload.requested_due_at,
                priority=payload.priority,
            )
        except AuthorizationError as exc:
            _raise_authz_error(
                db, principal, exc, entity_type="order", target_site_id=payload.site_id,
            )
        except ConflictError as exc:
            raise HTTPException(status_code=409, detail="Resource conflict") from exc
        return _to_order_response(order)


@router.get("/orders/{order_id}", response_model=OrderResponse)
def get_order_detail(
    order_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> OrderResponse:
    """Retrieve a single order if it belongs to the caller's tenant and sites."""
    try:
        order = get_order(db, principal, order_id=order_id)
    except AuthorizationError as exc:
        _raise_authz_error(db, principal, exc, entity_type="order")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return _to_order_response(order)


@router.patch("/orders/{order_id}", response_model=OrderResponse)
def patch_order(
    order_id: uuid.UUID,
    payload: OrderUpdateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> OrderResponse:
    """Update allowlisted order fields inside the caller's scope."""
    try:
        order = update_order(
            db,
            principal,
            order_id=order_id,
            updates=payload.model_dump(exclude_unset=True),
        )
    except AuthorizationError as exc:
        _raise_authz_error(db, principal, exc, entity_type="order")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Resource conflict") from exc
    return _to_order_response(order)


@router.get("/audit-logs", response_model=list[AuditLogResponse])
def get_audit_logs(
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditLogResponse]:
    """List append-only audit logs scoped strictly to the caller's company."""
    try:
        entries = list_audit_logs(db, principal=principal, limit=limit, offset=offset)
    except AuthorizationError as exc:
        _raise_authz_error(db, principal, exc, entity_type="audit_log")
    return [_to_audit_log_response(entry) for entry in entries]
