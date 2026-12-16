"""Pydantic schemas for materials, product BOM recipes, and site inventory APIs."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class MaterialCreateRequest(BaseModel):
    """Create a raw material catalog item within the caller's company."""

    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    base_uom: str = Field(min_length=1, max_length=20)


class MaterialResponse(BaseModel):
    """Material catalog item response."""

    id: uuid.UUID
    company_id: uuid.UUID
    code: str
    name: str
    base_uom: str
    is_active: bool


class BomItemUpsertRequest(BaseModel):
    """Create or update a material consumption line on a product's BOM."""

    material_id: uuid.UUID
    quantity_per_base_unit: Decimal = Field(gt=0)
    scrap_factor: Decimal = Field(default=Decimal(0), ge=0)


class BomItemResponse(BaseModel):
    """Product-material BOM entry response."""

    id: uuid.UUID
    product_id: uuid.UUID
    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    quantity_per_base_unit: str
    scrap_factor: str


class InventoryBalanceResponse(BaseModel):
    """Site material balance snapshot."""

    balance_id: uuid.UUID | None
    site_id: uuid.UUID
    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    on_hand: str
    reserved: str
    available: str
    row_version: int
    updated_at: datetime | None


class InventoryTransactionCreateRequest(BaseModel):
    """Atomic site stock movement request."""

    material_id: uuid.UUID
    transaction_type: Literal["receipt", "issue", "adjustment", "reservation", "release"]
    quantity: Decimal
    reference_code: str | None = Field(default=None, max_length=100)
    expected_row_version: int | None = Field(default=None, ge=0)


class InventoryTransactionResponse(BaseModel):
    """Persisted inventory movement plus resulting site balance snapshot."""

    id: uuid.UUID
    site_id: uuid.UUID
    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    transaction_type: str
    quantity: str
    source_type: str
    reference_code: str | None
    occurred_at: datetime
    created_by: uuid.UUID | None
    on_hand: str | None = None
    reserved: str | None = None
    available: str | None = None
    balance_row_version: int | None = None


class MaterialRequirementRowResponse(BaseModel):
    """Single material shortage/sufficiency breakdown across open orders."""

    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    required_quantity: str
    on_hand: str
    reserved: str
    available: str
    shortage_quantity: str
    is_sufficient: bool
    contributing_orders: list[str]


class MaterialRequirementsResponse(BaseModel):
    """Open-order BOM explosion and shortage report for a site."""

    site_id: uuid.UUID
    open_order_count: int
    total_materials_required: int
    shortage_material_count: int
    missing_bom_products: list[str]
    rows: list[MaterialRequirementRowResponse]
