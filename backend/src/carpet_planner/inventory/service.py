"""Database-backed Materials, BOM, and Atomic Site Inventory Ledger service (Phase 3)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import (
    InventoryBalance,
    InventoryTransaction,
    Material,
    OrderLine,
    OrderRow,
    Product,
    ProductMaterial,
    Site,
)
from carpet_planner.inventory.domain import (
    BomRecipeItem,
    InventoryValidationError,
    MaterialRequirementsReport,
    OpenOrderDemand,
    SiteMaterialStock,
    apply_inventory_transaction,
    compute_material_requirements,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError


@dataclass(frozen=True)
class BomItemView:
    """Joined product-material BOM entry."""

    id: uuid.UUID
    product_id: uuid.UUID
    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    quantity_per_base_unit: Decimal
    scrap_factor: Decimal


@dataclass(frozen=True)
class InventoryBalanceView:
    """Site material balance paired with material catalog metadata."""

    balance_id: uuid.UUID | None
    site_id: uuid.UUID
    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    on_hand: Decimal
    reserved: Decimal
    available: Decimal
    row_version: int
    updated_at: datetime | None


@dataclass(frozen=True)
class InventoryTransactionView:
    """Persisted inventory movement ledger record."""

    id: uuid.UUID
    site_id: uuid.UUID
    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    transaction_type: str
    quantity: Decimal
    source_type: str
    reference_code: str | None
    occurred_at: datetime
    created_by: uuid.UUID | None


@dataclass(frozen=True)
class InventoryTransactionResult:
    """Result of committing a stock transaction including updated balance snapshot."""

    transaction: InventoryTransactionView
    on_hand: Decimal
    reserved: Decimal
    available: Decimal
    balance_row_version: int


def list_materials(db: Session, *, principal: Principal) -> list[Material]:
    """List company-scoped materials."""
    authorize(principal, Permission.INVENTORY_READ, company_id=principal.company_id)
    stmt = (
        select(Material)
        .where(Material.company_id == principal.company_id)
        .order_by(Material.code.asc())
    )
    return list(db.scalars(stmt))


def create_material(
    db: Session,
    *,
    principal: Principal,
    code: str,
    name: str,
    base_uom: str,
) -> Material:
    """Create a new raw material in the principal's company."""
    authorize(principal, Permission.INVENTORY_WRITE, company_id=principal.company_id)
    clean_code = code.strip()
    clean_name = name.strip()
    clean_uom = base_uom.strip()
    if not clean_code or not clean_name or not clean_uom:
        raise InventoryValidationError("code, name, and base_uom must be non-empty.")

    material = Material(
        company_id=principal.company_id,
        code=clean_code,
        name=clean_name,
        base_uom=clean_uom,
        is_active=True,
    )
    db.add(material)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="material",
        entity_id=material.id,
        action="create",
        new_values={"code": clean_code, "name": clean_name, "base_uom": clean_uom},
    )
    db.commit()
    return material


def list_product_bom(
    db: Session,
    *,
    principal: Principal,
    product_id: uuid.UUID,
) -> list[BomItemView]:
    """List BOM material lines for a company product."""
    product = db.get(Product, product_id)
    if product is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_READ, company_id=product.company_id)

    rows = db.execute(
        select(ProductMaterial, Material)
        .join(Material, ProductMaterial.material_id == Material.id)
        .where(ProductMaterial.product_id == product.id)
        .order_by(Material.code.asc())
    ).all()
    return [
        BomItemView(
            id=pm.id,
            product_id=pm.product_id,
            material_id=pm.material_id,
            material_code=mat.code,
            material_name=mat.name,
            base_uom=mat.base_uom,
            quantity_per_base_unit=pm.quantity_per_base_unit,
            scrap_factor=pm.scrap_factor,
        )
        for pm, mat in rows
    ]


def upsert_product_bom_item(
    db: Session,
    *,
    principal: Principal,
    product_id: uuid.UUID,
    material_id: uuid.UUID,
    quantity_per_base_unit: Decimal,
    scrap_factor: Decimal = Decimal(0),
) -> BomItemView:
    """Create or update a material component line on a product's BOM."""
    if not quantity_per_base_unit.is_finite() or quantity_per_base_unit <= 0:
        raise InventoryValidationError("quantity_per_base_unit must be strictly positive.")
    if not scrap_factor.is_finite() or scrap_factor < 0:
        raise InventoryValidationError("scrap_factor must be >= 0.")

    product = db.get(Product, product_id)
    if product is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_WRITE, company_id=product.company_id)

    material = db.get(Material, material_id)
    if material is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_WRITE, company_id=material.company_id)

    existing = db.scalar(
        select(ProductMaterial).where(
            ProductMaterial.product_id == product.id,
            ProductMaterial.material_id == material.id,
        )
    )
    if existing is None:
        pm = ProductMaterial(
            product_id=product.id,
            material_id=material.id,
            quantity_per_base_unit=quantity_per_base_unit,
            scrap_factor=scrap_factor,
        )
        db.add(pm)
        db.flush()
        action = "bom_create"
    else:
        pm = existing
        pm.quantity_per_base_unit = quantity_per_base_unit
        pm.scrap_factor = scrap_factor
        action = "bom_update"

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="product_material",
        entity_id=pm.id,
        action=action,
        new_values={
            "product_id": product.id,
            "material_id": material.id,
            "quantity_per_base_unit": quantity_per_base_unit,
            "scrap_factor": scrap_factor,
        },
    )
    db.commit()

    return BomItemView(
        id=pm.id,
        product_id=pm.product_id,
        material_id=pm.material_id,
        material_code=material.code,
        material_name=material.name,
        base_uom=material.base_uom,
        quantity_per_base_unit=pm.quantity_per_base_unit,
        scrap_factor=pm.scrap_factor,
    )


def list_site_inventory(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
) -> list[InventoryBalanceView]:
    """List current on-hand, reserved, and available stock for all company materials at a site."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_READ, company_id=site.company_id, site_id=site.id)

    materials = list(
        db.scalars(
            select(Material)
            .where(Material.company_id == site.company_id)
            .order_by(Material.code.asc())
        )
    )
    balances = {
        bal.material_id: bal
        for bal in db.scalars(select(InventoryBalance).where(InventoryBalance.site_id == site.id))
    }

    views: list[InventoryBalanceView] = []
    for mat in materials:
        bal = balances.get(mat.id)
        if bal is None:
            views.append(
                InventoryBalanceView(
                    balance_id=None,
                    site_id=site.id,
                    material_id=mat.id,
                    material_code=mat.code,
                    material_name=mat.name,
                    base_uom=mat.base_uom,
                    on_hand=Decimal(0),
                    reserved=Decimal(0),
                    available=Decimal(0),
                    row_version=0,
                    updated_at=None,
                )
            )
        else:
            views.append(
                InventoryBalanceView(
                    balance_id=bal.id,
                    site_id=site.id,
                    material_id=mat.id,
                    material_code=mat.code,
                    material_name=mat.name,
                    base_uom=mat.base_uom,
                    on_hand=bal.on_hand,
                    reserved=bal.reserved,
                    available=max(Decimal(0), bal.on_hand - bal.reserved),
                    row_version=bal.row_version,
                    updated_at=bal.updated_at,
                )
            )
    return views


def list_site_transactions(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    material_id: uuid.UUID | None = None,
    limit: int = 50,
) -> list[InventoryTransactionView]:
    """List recent inventory movement transactions for a site."""
    if limit < 1 or limit > 200:
        raise InventoryValidationError("limit must be between 1 and 200.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_READ, company_id=site.company_id, site_id=site.id)

    stmt = (
        select(InventoryTransaction, Material)
        .join(Material, InventoryTransaction.material_id == Material.id)
        .where(InventoryTransaction.site_id == site.id)
    )
    if material_id is not None:
        stmt = stmt.where(InventoryTransaction.material_id == material_id)
    stmt = stmt.order_by(
        InventoryTransaction.occurred_at.desc(), InventoryTransaction.id.desc()
    ).limit(limit)

    rows = db.execute(stmt).all()
    return [
        InventoryTransactionView(
            id=tx.id,
            site_id=tx.site_id,
            material_id=tx.material_id,
            material_code=mat.code,
            material_name=mat.name,
            base_uom=mat.base_uom,
            transaction_type=tx.transaction_type,
            quantity=tx.quantity,
            source_type=tx.source_type,
            reference_code=tx.reference_code,
            occurred_at=tx.occurred_at,
            created_by=tx.created_by,
        )
        for tx, mat in rows
    ]


def record_inventory_transaction(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    material_id: uuid.UUID,
    transaction_type: str,
    quantity: Decimal,
    reference_code: str | None = None,
    expected_row_version: int | None = None,
) -> InventoryTransactionResult:
    """Atomically apply an inventory transaction, update balance row_version, and audit."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_WRITE, company_id=site.company_id, site_id=site.id)

    material = db.get(Material, material_id)
    if material is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_WRITE, company_id=material.company_id)

    balance = db.scalar(
        select(InventoryBalance)
        .where(
            InventoryBalance.site_id == site.id,
            InventoryBalance.material_id == material.id,
        )
        .with_for_update()
    )

    if expected_row_version is not None:
        current_version = balance.row_version if balance is not None else 0
        if current_version != expected_row_version:
            raise ConflictError()

    current_on_hand = balance.on_hand if balance is not None else Decimal(0)
    current_reserved = balance.reserved if balance is not None else Decimal(0)
    new_on_hand, new_reserved = apply_inventory_transaction(
        on_hand=current_on_hand,
        reserved=current_reserved,
        transaction_type=transaction_type,
        quantity=quantity,
    )

    now_utc = datetime.now(UTC)
    if balance is None:
        balance = InventoryBalance(
            site_id=site.id,
            material_id=material.id,
            on_hand=new_on_hand,
            reserved=new_reserved,
            row_version=1,
            updated_at=now_utc,
        )
        db.add(balance)
        db.flush()
    else:
        balance.on_hand = new_on_hand
        balance.reserved = new_reserved
        balance.row_version += 1
        balance.updated_at = now_utc

    clean_ref = reference_code.strip()[:100] if reference_code and reference_code.strip() else None
    tx = InventoryTransaction(
        site_id=site.id,
        material_id=material.id,
        transaction_type=transaction_type,
        quantity=quantity,
        source_type="manual",
        reference_code=clean_ref,
        occurred_at=now_utc,
        created_by=principal.user_id,
    )
    db.add(tx)
    db.flush()

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="inventory_balance",
        entity_id=balance.id,
        action=f"inventory_{transaction_type}",
        old_values={"on_hand": current_on_hand, "reserved": current_reserved},
        new_values={
            "material_id": material.id,
            "quantity": quantity,
            "on_hand": new_on_hand,
            "reserved": new_reserved,
            "reference_code": clean_ref,
            "transaction_id": tx.id,
        },
    )
    db.commit()

    return InventoryTransactionResult(
        transaction=InventoryTransactionView(
            id=tx.id,
            site_id=tx.site_id,
            material_id=tx.material_id,
            material_code=material.code,
            material_name=material.name,
            base_uom=material.base_uom,
            transaction_type=tx.transaction_type,
            quantity=tx.quantity,
            source_type=tx.source_type,
            reference_code=tx.reference_code,
            occurred_at=tx.occurred_at,
            created_by=tx.created_by,
        ),
        on_hand=balance.on_hand,
        reserved=balance.reserved,
        available=max(Decimal(0), balance.on_hand - balance.reserved),
        balance_row_version=balance.row_version,
    )


def evaluate_site_material_requirements(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    order_ids: Sequence[uuid.UUID] | None = None,
) -> MaterialRequirementsReport:
    """Compute BOM material requirements and shortages for open/in-progress orders at a site."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.INVENTORY_READ, company_id=site.company_id, site_id=site.id)

    order_stmt = (
        select(OrderRow, OrderLine, Product)
        .join(OrderLine, OrderLine.order_id == OrderRow.id)
        .join(Product, OrderLine.product_id == Product.id)
        .where(
            OrderRow.site_id == site.id,
            OrderRow.status.in_(("open", "in_progress")),
        )
    )
    if order_ids:
        order_stmt = order_stmt.where(OrderRow.id.in_(list(order_ids)))

    demand_rows = db.execute(order_stmt).all()
    demands: list[OpenOrderDemand] = []
    demanded_product_ids: set[uuid.UUID] = set()
    for order_row, order_line, product in demand_rows:
        remaining = order_line.quantity - order_line.completed_quantity
        if remaining > 0:
            demands.append(
                OpenOrderDemand(
                    order_no=order_row.order_no,
                    product_code=product.code,
                    remaining_quantity=remaining,
                )
            )
            demanded_product_ids.add(product.id)

    bom_items: list[BomRecipeItem] = []
    if demanded_product_ids:
        bom_rows = db.execute(
            select(ProductMaterial, Product, Material)
            .join(Product, ProductMaterial.product_id == Product.id)
            .join(Material, ProductMaterial.material_id == Material.id)
            .where(ProductMaterial.product_id.in_(demanded_product_ids))
        ).all()
        bom_items = [
            BomRecipeItem(
                product_code=prod.code,
                material_id=mat.id,
                material_code=mat.code,
                material_name=mat.name,
                base_uom=mat.base_uom,
                quantity_per_base_unit=pm.quantity_per_base_unit,
                scrap_factor=pm.scrap_factor,
            )
            for pm, prod, mat in bom_rows
        ]

    stock_rows = db.execute(
        select(InventoryBalance, Material)
        .join(Material, InventoryBalance.material_id == Material.id)
        .where(InventoryBalance.site_id == site.id)
    ).all()
    stocks = [
        SiteMaterialStock(
            material_id=mat.id,
            material_code=mat.code,
            on_hand=bal.on_hand,
            reserved=bal.reserved,
        )
        for bal, mat in stock_rows
    ]

    return compute_material_requirements(site.id, demands, bom_items, stocks)
