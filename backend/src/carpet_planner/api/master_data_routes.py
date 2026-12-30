"""FastAPI routes for Master Data, Shift Calendar, Product Routing, and Order Lines."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.master_data_schemas import (
    HolidayCreateRequest,
    HolidayResponse,
    MachineCapabilityCreateRequest,
    MachineCapabilityResponse,
    MachineShiftCreateRequest,
    MachineShiftResponse,
    OperationCreateRequest,
    OperationResponse,
    OperationUpdateRequest,
    OrderBomMaterialResponse,
    OrderChangeHistoryItemResponse,
    OrderLineCreateRequest,
    OrderLineOverviewResponse,
    OrderLineResponse,
    OrderLineUpdateRequest,
    OrderOverviewResponse,
    OrderRoutingStepResponse,
    ProductCreateRequest,
    ProductFamilyCreateRequest,
    ProductFamilyResponse,
    ProductFamilyUpdateRequest,
    ProductOperationCreateRequest,
    ProductOperationResponse,
    ProductResponse,
    ProductUpdateRequest,
    ShiftCreateRequest,
    ShiftResponse,
)
from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import AuthorizationError, Principal
from carpet_planner.master_data.service import (
    assign_machine_shift,
    create_machine_capability,
    create_operation,
    create_order_line,
    create_product,
    create_product_family,
    create_product_operation,
    create_site_holiday,
    create_site_shift,
    delete_machine_capability,
    delete_machine_shift,
    delete_product_operation,
    delete_site_holiday,
    get_site_orders_overview,
    list_operations,
    list_product_families,
    list_product_operations,
    list_products,
    list_site_capabilities,
    list_site_holidays,
    list_site_machine_shifts,
    list_site_shifts,
    update_operation,
    update_order_line,
    update_product,
    update_product_family,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError

router = APIRouter(prefix="/api/v1/master-data", tags=["master-data"])


def _raise_md_authz_error(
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


@router.get("/product-families", response_model=list[ProductFamilyResponse])
def get_product_families(
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[ProductFamilyResponse]:
    try:
        rows = list_product_families(db, principal)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product_family")
    return [
        ProductFamilyResponse(
            id=r.id,
            company_id=r.company_id,
            name=r.name,
            description=r.description,
        )
        for r in rows
    ]


@router.post(
    "/product-families",
    response_model=ProductFamilyResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_product_family(
    payload: ProductFamilyCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ProductFamilyResponse:
    try:
        row = create_product_family(
            db, principal, name=payload.name, description=payload.description
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product_family")
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Product family already exists") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ProductFamilyResponse(
        id=row.id,
        company_id=row.company_id,
        name=row.name,
        description=row.description,
    )


@router.patch("/product-families/{family_id}", response_model=ProductFamilyResponse)
def patch_product_family(
    family_id: uuid.UUID,
    payload: ProductFamilyUpdateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ProductFamilyResponse:
    try:
        row = update_product_family(
            db,
            principal,
            family_id=family_id,
            updates=payload.model_dump(exclude_unset=True),
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product_family")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Resource conflict") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ProductFamilyResponse(
        id=row.id,
        company_id=row.company_id,
        name=row.name,
        description=row.description,
    )


@router.get("/products", response_model=list[ProductResponse])
def get_products(principal: CurrentPrincipal, db: DbSession) -> list[ProductResponse]:
    try:
        rows = list_products(db, principal)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product")
    return [
        ProductResponse(
            id=r.id,
            company_id=r.company_id,
            family_id=r.family_id,
            code=r.code,
            name=r.name,
            base_uom=r.base_uom,
            width_mm=r.width_mm,
            length_mm=r.length_mm,
            pattern_code=r.pattern_code,
            color_code=r.color_code,
            is_active=r.is_active,
        )
        for r in rows
    ]


@router.post("/products", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
def post_product(
    payload: ProductCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ProductResponse:
    try:
        row = create_product(
            db,
            principal,
            code=payload.code,
            name=payload.name,
            base_uom=payload.base_uom,
            family_id=payload.family_id,
            width_mm=payload.width_mm,
            length_mm=payload.length_mm,
            pattern_code=payload.pattern_code,
            color_code=payload.color_code,
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Product family not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Product code already exists") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ProductResponse(
        id=row.id,
        company_id=row.company_id,
        family_id=row.family_id,
        code=row.code,
        name=row.name,
        base_uom=row.base_uom,
        width_mm=row.width_mm,
        length_mm=row.length_mm,
        pattern_code=row.pattern_code,
        color_code=row.color_code,
        is_active=row.is_active,
    )


@router.patch("/products/{product_id}", response_model=ProductResponse)
def patch_product(
    product_id: uuid.UUID,
    payload: ProductUpdateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ProductResponse:
    try:
        row = update_product(
            db,
            principal,
            product_id=product_id,
            updates=payload.model_dump(exclude_unset=True),
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Resource conflict") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ProductResponse(
        id=row.id,
        company_id=row.company_id,
        family_id=row.family_id,
        code=row.code,
        name=row.name,
        base_uom=row.base_uom,
        width_mm=row.width_mm,
        length_mm=row.length_mm,
        pattern_code=row.pattern_code,
        color_code=row.color_code,
        is_active=row.is_active,
    )


@router.get("/operations", response_model=list[OperationResponse])
def get_operations(principal: CurrentPrincipal, db: DbSession) -> list[OperationResponse]:
    try:
        rows = list_operations(db, principal)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="operation")
    return [
        OperationResponse(
            id=r.id,
            company_id=r.company_id,
            code=r.code,
            name=r.name,
            description=r.description,
        )
        for r in rows
    ]


@router.post("/operations", response_model=OperationResponse, status_code=status.HTTP_201_CREATED)
def post_operation(
    payload: OperationCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> OperationResponse:
    try:
        row = create_operation(
            db, principal, code=payload.code, name=payload.name, description=payload.description
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="operation")
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Operation code already exists") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return OperationResponse(
        id=row.id,
        company_id=row.company_id,
        code=row.code,
        name=row.name,
        description=row.description,
    )


@router.patch("/operations/{operation_id}", response_model=OperationResponse)
def patch_operation(
    operation_id: uuid.UUID,
    payload: OperationUpdateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> OperationResponse:
    try:
        row = update_operation(
            db,
            principal,
            operation_id=operation_id,
            updates=payload.model_dump(exclude_unset=True),
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="operation")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return OperationResponse(
        id=row.id,
        company_id=row.company_id,
        code=row.code,
        name=row.name,
        description=row.description,
    )


@router.get("/sites/{site_id}/capabilities", response_model=list[MachineCapabilityResponse])
def get_site_capabilities(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[MachineCapabilityResponse]:
    try:
        views = list_site_capabilities(db, principal, site_id=site_id)
    except AuthorizationError as exc:
        _raise_md_authz_error(
            db, principal, exc, entity_type="machine_capability", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return [
        MachineCapabilityResponse(
            id=v.capability.id,
            machine_id=v.capability.machine_id,
            machine_code=v.machine_code,
            machine_name=v.machine_name,
            product_id=v.capability.product_id,
            product_code=v.product_code,
            product_name=v.product_name,
            operation_id=v.capability.operation_id,
            operation_code=v.operation_code,
            operation_name=v.operation_name,
            rate_per_hour=v.capability.rate_per_hour,
            rate_uom=v.capability.rate_uom,
            setup_time_minutes=v.capability.setup_time_minutes,
            efficiency_factor=v.capability.efficiency_factor,
            valid_from=v.capability.valid_from,
            valid_to=v.capability.valid_to,
        )
        for v in views
    ]


@router.post(
    "/sites/{site_id}/capabilities",
    response_model=MachineCapabilityResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_site_capability(
    site_id: uuid.UUID,
    payload: MachineCapabilityCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> MachineCapabilityResponse:
    try:
        v = create_machine_capability(
            db,
            principal,
            site_id=site_id,
            machine_id=payload.machine_id,
            product_id=payload.product_id,
            operation_id=payload.operation_id,
            rate_per_hour=payload.rate_per_hour,
            rate_uom=payload.rate_uom,
            setup_time_minutes=payload.setup_time_minutes,
            efficiency_factor=payload.efficiency_factor,
            valid_from=payload.valid_from,
            valid_to=payload.valid_to,
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(
            db, principal, exc, entity_type="machine_capability", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Capability already exists") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return MachineCapabilityResponse(
        id=v.capability.id,
        machine_id=v.capability.machine_id,
        machine_code=v.machine_code,
        machine_name=v.machine_name,
        product_id=v.capability.product_id,
        product_code=v.product_code,
        product_name=v.product_name,
        operation_id=v.capability.operation_id,
        operation_code=v.operation_code,
        operation_name=v.operation_name,
        rate_per_hour=v.capability.rate_per_hour,
        rate_uom=v.capability.rate_uom,
        setup_time_minutes=v.capability.setup_time_minutes,
        efficiency_factor=v.capability.efficiency_factor,
        valid_from=v.capability.valid_from,
        valid_to=v.capability.valid_to,
    )


@router.delete(
    "/sites/{site_id}/capabilities/{capability_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_site_capability_route(
    site_id: uuid.UUID,
    capability_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> None:
    try:
        delete_machine_capability(db, principal, site_id=site_id, capability_id=capability_id)
    except AuthorizationError as exc:
        _raise_md_authz_error(
            db, principal, exc, entity_type="machine_capability", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc


@router.get("/sites/{site_id}/shifts", response_model=list[ShiftResponse])
def get_site_shifts(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[ShiftResponse]:
    try:
        rows = list_site_shifts(db, principal, site_id=site_id)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="shift", target_site_id=site_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return [
        ShiftResponse(
            id=r.id,
            site_id=r.site_id,
            name=r.name,
            start_time=r.start_time,
            end_time=r.end_time,
            crosses_midnight=r.crosses_midnight,
        )
        for r in rows
    ]


@router.post(
    "/sites/{site_id}/shifts",
    response_model=ShiftResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_site_shift(
    site_id: uuid.UUID,
    payload: ShiftCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ShiftResponse:
    try:
        r = create_site_shift(
            db,
            principal,
            site_id=site_id,
            name=payload.name,
            start_time=payload.start_time,
            end_time=payload.end_time,
            crosses_midnight=payload.crosses_midnight,
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="shift", target_site_id=site_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Shift name already exists") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ShiftResponse(
        id=r.id,
        site_id=r.site_id,
        name=r.name,
        start_time=r.start_time,
        end_time=r.end_time,
        crosses_midnight=r.crosses_midnight,
    )


@router.get("/sites/{site_id}/machine-shifts", response_model=list[MachineShiftResponse])
def get_site_machine_shifts(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[MachineShiftResponse]:
    try:
        views = list_site_machine_shifts(db, principal, site_id=site_id)
    except AuthorizationError as exc:
        _raise_md_authz_error(
            db, principal, exc, entity_type="machine_shift", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return [
        MachineShiftResponse(
            machine_id=v.machine_id,
            machine_code=v.machine_code,
            shift_id=v.shift_id,
            shift_name=v.shift_name,
            weekday=v.weekday,
            start_time=v.start_time,
            end_time=v.end_time,
            crosses_midnight=v.crosses_midnight,
        )
        for v in views
    ]


@router.post(
    "/sites/{site_id}/machine-shifts",
    response_model=MachineShiftResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_site_machine_shift(
    site_id: uuid.UUID,
    payload: MachineShiftCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> MachineShiftResponse:
    try:
        v = assign_machine_shift(
            db,
            principal,
            site_id=site_id,
            machine_id=payload.machine_id,
            shift_id=payload.shift_id,
            weekday=payload.weekday,
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(
            db, principal, exc, entity_type="machine_shift", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Machine shift already assigned") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return MachineShiftResponse(
        machine_id=v.machine_id,
        machine_code=v.machine_code,
        shift_id=v.shift_id,
        shift_name=v.shift_name,
        weekday=v.weekday,
        start_time=v.start_time,
        end_time=v.end_time,
        crosses_midnight=v.crosses_midnight,
    )


@router.delete("/sites/{site_id}/machine-shifts", status_code=status.HTTP_204_NO_CONTENT)
def delete_site_machine_shift_route(
    site_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
    machine_id: uuid.UUID,
    shift_id: uuid.UUID,
    weekday: Annotated[int, Query(ge=1, le=7)],
) -> None:
    try:
        delete_machine_shift(
            db,
            principal,
            site_id=site_id,
            machine_id=machine_id,
            shift_id=shift_id,
            weekday=weekday,
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(
            db, principal, exc, entity_type="machine_shift", target_site_id=site_id
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc


@router.get("/sites/{site_id}/holidays", response_model=list[HolidayResponse])
def get_site_holidays(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[HolidayResponse]:
    try:
        rows = list_site_holidays(db, principal, site_id=site_id)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="holiday", target_site_id=site_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return [HolidayResponse(site_id=r.site_id, day=r.day) for r in rows]


@router.post(
    "/sites/{site_id}/holidays",
    response_model=HolidayResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_site_holiday(
    site_id: uuid.UUID,
    payload: HolidayCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> HolidayResponse:
    try:
        r = create_site_holiday(db, principal, site_id=site_id, day=payload.day)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="holiday", target_site_id=site_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Holiday already exists") from exc
    return HolidayResponse(site_id=r.site_id, day=r.day)


@router.delete("/sites/{site_id}/holidays/{day}", status_code=status.HTTP_204_NO_CONTENT)
def delete_site_holiday_route(
    site_id: uuid.UUID,
    day: date,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> None:
    try:
        delete_site_holiday(db, principal, site_id=site_id, day=day)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="holiday", target_site_id=site_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc


@router.get("/products/{product_id}/operations", response_model=list[ProductOperationResponse])
def get_product_operations_route(
    product_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[ProductOperationResponse]:
    try:
        views = list_product_operations(db, principal, product_id=product_id)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product_operation")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    return [
        ProductOperationResponse(
            id=v.row.id,
            product_id=v.row.product_id,
            operation_id=v.row.operation_id,
            operation_code=v.operation_code,
            operation_name=v.operation_name,
            sequence_no=v.row.sequence_no,
            machine_group_code=v.row.machine_group_code,
            standard_rate_per_hour=v.row.standard_rate_per_hour,
            rate_uom=v.row.rate_uom,
            fixed_setup_minutes=v.row.fixed_setup_minutes,
            min_wait_minutes=v.row.min_wait_minutes,
        )
        for v in views
    ]


@router.post(
    "/products/{product_id}/operations",
    response_model=ProductOperationResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_product_operation_route(
    product_id: uuid.UUID,
    payload: ProductOperationCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ProductOperationResponse:
    try:
        v = create_product_operation(
            db,
            principal,
            product_id=product_id,
            operation_id=payload.operation_id,
            sequence_no=payload.sequence_no,
            machine_group_code=payload.machine_group_code,
            standard_rate_per_hour=payload.standard_rate_per_hour,
            rate_uom=payload.rate_uom,
            fixed_setup_minutes=payload.fixed_setup_minutes,
            min_wait_minutes=payload.min_wait_minutes,
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product_operation")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Sequence already exists for product") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ProductOperationResponse(
        id=v.row.id,
        product_id=v.row.product_id,
        operation_id=v.row.operation_id,
        operation_code=v.operation_code,
        operation_name=v.operation_name,
        sequence_no=v.row.sequence_no,
        machine_group_code=v.row.machine_group_code,
        standard_rate_per_hour=v.row.standard_rate_per_hour,
        rate_uom=v.row.rate_uom,
        fixed_setup_minutes=v.row.fixed_setup_minutes,
        min_wait_minutes=v.row.min_wait_minutes,
    )


@router.delete(
    "/products/{product_id}/operations/{product_operation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_product_operation_route(
    product_id: uuid.UUID,
    product_operation_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> None:
    try:
        delete_product_operation(
            db, principal, product_id=product_id, product_operation_id=product_operation_id
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="product_operation")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc


@router.get("/sites/{site_id}/orders-overview", response_model=list[OrderOverviewResponse])
def get_orders_overview_route(
    site_id: uuid.UUID,
    response: Response,
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> list[OrderOverviewResponse]:
    try:
        views = get_site_orders_overview(db, principal, site_id=site_id, limit=limit + 1, offset=offset)
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="order", target_site_id=site_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc

    if len(views) > limit:
        response.headers["X-Next-Offset"] = str(offset + limit)
    views = views[:limit]
    return [
        OrderOverviewResponse(
            id=o.order.id,
            site_id=o.order.site_id,
            order_no=o.order.order_no,
            customer_name=o.order.customer_name,
            order_date=o.order.order_date,
            requested_due_at=o.order.requested_due_at,
            priority=o.order.priority,
            status=o.order.status,
            row_version=o.order.row_version,
            lines=[
                OrderLineOverviewResponse(
                    id=line_v.line.id,
                    line_no=line_v.line.line_no,
                    product_id=line_v.line.product_id,
                    product_code=line_v.product_code,
                    product_name=line_v.product_name,
                    base_uom=line_v.base_uom,
                    quantity=line_v.line.quantity,
                    completed_quantity=line_v.line.completed_quantity,
                    remaining_quantity=line_v.remaining_quantity,
                    special_instructions=line_v.line.special_instructions,
                    routing_steps=[
                        OrderRoutingStepResponse(
                            sequence_no=s.sequence_no,
                            operation_code=s.operation_code,
                            operation_name=s.operation_name,
                            machine_group_code=s.machine_group_code,
                            fixed_setup_minutes=s.fixed_setup_minutes,
                            min_wait_minutes=s.min_wait_minutes,
                            compatible_machine_codes=list(s.compatible_machine_codes),
                        )
                        for s in line_v.routing_steps
                    ],
                    compatible_machines=list(line_v.compatible_machines),
                    bom_materials=[
                        OrderBomMaterialResponse(
                            material_code=m.material_code,
                            material_name=m.material_name,
                            base_uom=m.base_uom,
                            quantity_per_base_unit=m.quantity_per_base_unit,
                            scrap_factor=m.scrap_factor,
                        )
                        for m in line_v.bom_materials
                    ],
                    compatibility_warnings=list(line_v.compatibility_warnings),
                )
                for line_v in o.lines
            ],
            change_history=[
                OrderChangeHistoryItemResponse(
                    id=h.id,
                    action=h.action,
                    user_id=h.user_id,
                    old_values=h.old_values,
                    new_values=h.new_values,
                    created_at=h.created_at,
                )
                for h in o.change_history
            ],
        )
        for o in views
    ]


@router.post(
    "/orders/{order_id}/lines",
    response_model=OrderLineResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_order_line(
    order_id: uuid.UUID,
    payload: OrderLineCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> OrderLineResponse:
    try:
        line = create_order_line(
            db,
            principal,
            order_id=order_id,
            line_no=payload.line_no,
            product_id=payload.product_id,
            quantity=payload.quantity,
            completed_quantity=payload.completed_quantity,
            unit_price=payload.unit_price,
            special_instructions=payload.special_instructions,
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="order")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Order line number already exists") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return OrderLineResponse(
        id=line.id,
        order_id=line.order_id,
        line_no=line.line_no,
        product_id=line.product_id,
        quantity=line.quantity,
        completed_quantity=line.completed_quantity,
        unit_price=line.unit_price,
        special_instructions=line.special_instructions,
    )


@router.patch("/order-lines/{line_id}", response_model=OrderLineResponse)
def patch_order_line(
    line_id: uuid.UUID,
    payload: OrderLineUpdateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> OrderLineResponse:
    try:
        fields = payload.model_fields_set
        line = update_order_line(
            db,
            principal,
            order_line_id=line_id,
            quantity=payload.quantity,
            completed_quantity=payload.completed_quantity,
            special_instructions=payload.special_instructions,
            clear_special_instructions=(
                "special_instructions" in fields and payload.special_instructions is None
            ),
        )
    except AuthorizationError as exc:
        _raise_md_authz_error(db, principal, exc, entity_type="order")
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resource not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return OrderLineResponse(
        id=line.id,
        order_id=line.order_id,
        line_no=line.line_no,
        product_id=line.product_id,
        quantity=line.quantity,
        completed_quantity=line.completed_quantity,
        unit_price=line.unit_price,
        special_instructions=line.special_instructions,
    )
