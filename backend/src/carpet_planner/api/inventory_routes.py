"""FastAPI routes for Materials, Product BOM, Site Inventory Ledger, and Requirements."""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, status

from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.inventory_schemas import (
    BomItemResponse,
    BomItemUpsertRequest,
    InventoryBalanceResponse,
    InventoryTransactionCreateRequest,
    InventoryTransactionResponse,
    MaterialCreateRequest,
    MaterialRequirementRowResponse,
    MaterialRequirementsResponse,
    MaterialResponse,
)
from carpet_planner.auth.rbac import AuthorizationError
from carpet_planner.inventory.domain import (
    InsufficientInventoryError,
    InventoryValidationError,
)
from carpet_planner.inventory.service import (
    create_material,
    evaluate_site_material_requirements,
    list_materials,
    list_product_bom,
    list_site_inventory,
    list_site_transactions,
    record_inventory_transaction,
    upsert_product_bom_item,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])


def _handle_domain_error(exc: Exception) -> NoReturn:
    if isinstance(exc, AuthorizationError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, ConflictError | InsufficientInventoryError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, InventoryValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    raise exc


@router.get("/materials", response_model=list[MaterialResponse])
def get_materials(
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[MaterialResponse]:
    """List raw materials belonging to the authenticated caller's company."""
    try:
        items = list_materials(db, principal=principal)
    except AuthorizationError as exc:
        _handle_domain_error(exc)
    return [
        MaterialResponse(
            id=m.id,
            company_id=m.company_id,
            code=m.code,
            name=m.name,
            base_uom=m.base_uom,
            is_active=m.is_active,
        )
        for m in items
    ]


@router.post(
    "/materials",
    response_model=MaterialResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_material(
    payload: MaterialCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> MaterialResponse:
    """Create a raw material in the caller's company."""
    try:
        m = create_material(
            db,
            principal=principal,
            code=payload.code,
            name=payload.name,
            base_uom=payload.base_uom,
        )
    except (AuthorizationError, ConflictError, InventoryValidationError) as exc:
        _handle_domain_error(exc)
    return MaterialResponse(
        id=m.id,
        company_id=m.company_id,
        code=m.code,
        name=m.name,
        base_uom=m.base_uom,
        is_active=m.is_active,
    )


@router.get("/products/{product_id}/bom", response_model=list[BomItemResponse])
def get_product_bom(
    product_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[BomItemResponse]:
    """List BOM recipe lines for a company product."""
    try:
        rows = list_product_bom(db, principal=principal, product_id=product_id)
    except (AuthorizationError, NotFoundError) as exc:
        _handle_domain_error(exc)
    return [
        BomItemResponse(
            id=row.id,
            product_id=row.product_id,
            material_id=row.material_id,
            material_code=row.material_code,
            material_name=row.material_name,
            base_uom=row.base_uom,
            quantity_per_base_unit=str(row.quantity_per_base_unit),
            scrap_factor=str(row.scrap_factor),
        )
        for row in rows
    ]


@router.put("/products/{product_id}/bom", response_model=BomItemResponse)
def put_product_bom_item(
    product_id: uuid.UUID,
    payload: BomItemUpsertRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> BomItemResponse:
    """Create or update a material component line on a product's BOM."""
    try:
        row = upsert_product_bom_item(
            db,
            principal=principal,
            product_id=product_id,
            material_id=payload.material_id,
            quantity_per_base_unit=payload.quantity_per_base_unit,
            scrap_factor=payload.scrap_factor,
        )
    except (AuthorizationError, NotFoundError, InventoryValidationError) as exc:
        _handle_domain_error(exc)
    return BomItemResponse(
        id=row.id,
        product_id=row.product_id,
        material_id=row.material_id,
        material_code=row.material_code,
        material_name=row.material_name,
        base_uom=row.base_uom,
        quantity_per_base_unit=str(row.quantity_per_base_unit),
        scrap_factor=str(row.scrap_factor),
    )


@router.get("/sites/{site_id}/balances", response_model=list[InventoryBalanceResponse])
def get_site_balances(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[InventoryBalanceResponse]:
    """Return site inventory balances paired with company material metadata."""
    try:
        rows = list_site_inventory(db, principal=principal, site_id=site_id)
    except (AuthorizationError, NotFoundError) as exc:
        _handle_domain_error(exc)
    return [
        InventoryBalanceResponse(
            balance_id=row.balance_id,
            site_id=row.site_id,
            material_id=row.material_id,
            material_code=row.material_code,
            material_name=row.material_name,
            base_uom=row.base_uom,
            on_hand=str(row.on_hand),
            reserved=str(row.reserved),
            available=str(row.available),
            row_version=row.row_version,
            updated_at=row.updated_at,
        )
        for row in rows
    ]


@router.get("/sites/{site_id}/transactions", response_model=list[InventoryTransactionResponse])
def get_site_transactions(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    material_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[InventoryTransactionResponse]:
    """List recent inventory transactions for a site."""
    try:
        rows = list_site_transactions(
            db,
            principal=principal,
            site_id=site_id,
            material_id=material_id,
            limit=limit,
        )
    except (AuthorizationError, NotFoundError, InventoryValidationError) as exc:
        _handle_domain_error(exc)
    return [
        InventoryTransactionResponse(
            id=tx.id,
            site_id=tx.site_id,
            material_id=tx.material_id,
            material_code=tx.material_code,
            material_name=tx.material_name,
            base_uom=tx.base_uom,
            transaction_type=tx.transaction_type,
            quantity=str(tx.quantity),
            source_type=tx.source_type,
            reference_code=tx.reference_code,
            occurred_at=tx.occurred_at,
            created_by=tx.created_by,
        )
        for tx in rows
    ]


@router.post(
    "/sites/{site_id}/transactions",
    response_model=InventoryTransactionResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_site_transaction(
    site_id: uuid.UUID,
    payload: InventoryTransactionCreateRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> InventoryTransactionResponse:
    """Atomically apply a stock movement at a site and return updated balances."""
    try:
        res = record_inventory_transaction(
            db,
            principal=principal,
            site_id=site_id,
            material_id=payload.material_id,
            transaction_type=payload.transaction_type,
            quantity=payload.quantity,
            reference_code=payload.reference_code,
            expected_row_version=payload.expected_row_version,
        )
    except (
        AuthorizationError,
        NotFoundError,
        ConflictError,
        InsufficientInventoryError,
        InventoryValidationError,
    ) as exc:
        _handle_domain_error(exc)

    tx = res.transaction
    return InventoryTransactionResponse(
        id=tx.id,
        site_id=tx.site_id,
        material_id=tx.material_id,
        material_code=tx.material_code,
        material_name=tx.material_name,
        base_uom=tx.base_uom,
        transaction_type=tx.transaction_type,
        quantity=str(tx.quantity),
        source_type=tx.source_type,
        reference_code=tx.reference_code,
        occurred_at=tx.occurred_at,
        created_by=tx.created_by,
        on_hand=str(res.on_hand),
        reserved=str(res.reserved),
        available=str(res.available),
        balance_row_version=res.balance_row_version,
    )


@router.get("/sites/{site_id}/requirements", response_model=MaterialRequirementsResponse)
def get_site_material_requirements(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> MaterialRequirementsResponse:
    """Evaluate BOM material requirements and shortages for open orders at a site."""
    try:
        report = evaluate_site_material_requirements(db, principal=principal, site_id=site_id)
    except (AuthorizationError, NotFoundError) as exc:
        _handle_domain_error(exc)

    return MaterialRequirementsResponse(
        site_id=report.site_id,
        open_order_count=report.open_order_count,
        total_materials_required=report.total_materials_required,
        shortage_material_count=report.shortage_material_count,
        missing_bom_products=list(report.missing_bom_products),
        rows=[
            MaterialRequirementRowResponse(
                material_id=r.material_id,
                material_code=r.material_code,
                material_name=r.material_name,
                base_uom=r.base_uom,
                required_quantity=str(r.required_quantity),
                on_hand=str(r.on_hand),
                reserved=str(r.reserved),
                available=str(r.available),
                shortage_quantity=str(r.shortage_quantity),
                is_sufficient=r.is_sufficient,
                contributing_orders=list(r.contributing_orders),
            )
            for r in report.rows
        ],
    )
