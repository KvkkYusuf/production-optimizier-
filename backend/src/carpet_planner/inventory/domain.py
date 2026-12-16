"""Pure-domain inventory ledger transitions and BOM material shortage engine."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

ALLOWED_TRANSACTION_TYPES = frozenset({"receipt", "issue", "adjustment", "reservation", "release"})
_QTY_QUANT = Decimal("0.0001")


class InventoryValidationError(ValueError):
    """Raised when an inventory movement or BOM definition violates domain rules."""


class InsufficientInventoryError(ValueError):
    """Raised when an issue, adjustment, reservation, or release exceeds allowed stock."""


def apply_inventory_transaction(
    *,
    on_hand: Decimal,
    reserved: Decimal,
    transaction_type: str,
    quantity: Decimal,
) -> tuple[Decimal, Decimal]:
    """Apply a single stock movement cleanly while preserving balance invariants."""
    if on_hand < 0 or reserved < 0 or reserved > on_hand:
        raise InventoryValidationError("Existing inventory balance violates invariants.")
    if not quantity.is_finite():
        raise InventoryValidationError("quantity must be finite.")
    if transaction_type not in ALLOWED_TRANSACTION_TYPES:
        raise InventoryValidationError(f"Unsupported transaction_type: {transaction_type!r}")

    available = on_hand - reserved
    if transaction_type == "receipt":
        if quantity <= 0:
            raise InventoryValidationError("Receipt quantity must be strictly positive.")
        return on_hand + quantity, reserved

    if transaction_type == "issue":
        if quantity <= 0:
            raise InventoryValidationError("Issue quantity must be strictly positive.")
        if quantity > available:
            raise InsufficientInventoryError(
                f"Cannot issue {quantity}: only {available} available (on_hand={on_hand}, reserved={reserved})."
            )
        return on_hand - quantity, reserved

    if transaction_type == "adjustment":
        if quantity == 0:
            raise InventoryValidationError("Adjustment quantity cannot be zero.")
        new_on_hand = on_hand + quantity
        if new_on_hand < 0 or new_on_hand < reserved:
            raise InsufficientInventoryError(
                f"Adjustment {quantity} would reduce on_hand ({on_hand}) below reserved ({reserved})."
            )
        return new_on_hand, reserved

    if transaction_type == "reservation":
        if quantity <= 0:
            raise InventoryValidationError("Reservation quantity must be strictly positive.")
        if quantity > available:
            raise InsufficientInventoryError(
                f"Cannot reserve {quantity}: only {available} available."
            )
        return on_hand, reserved + quantity

    # release
    if quantity <= 0:
        raise InventoryValidationError("Release quantity must be strictly positive.")
    if quantity > reserved:
        raise InsufficientInventoryError(
            f"Cannot release {quantity}: only {reserved} currently reserved."
        )
    return on_hand, reserved - quantity


@dataclass(frozen=True)
class OpenOrderDemand:
    """Remaining open order line demand requiring BOM materials."""

    order_no: str
    product_code: str
    remaining_quantity: Decimal


@dataclass(frozen=True)
class BomRecipeItem:
    """Single material component line inside a product's bill of materials."""

    product_code: str
    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    quantity_per_base_unit: Decimal
    scrap_factor: Decimal


@dataclass(frozen=True)
class SiteMaterialStock:
    """Current on-hand and reserved quantity of a material at a site."""

    material_id: uuid.UUID
    material_code: str
    on_hand: Decimal
    reserved: Decimal


@dataclass(frozen=True)
class MaterialRequirementRow:
    """Aggregated material requirement vs. site stock availability."""

    material_id: uuid.UUID
    material_code: str
    material_name: str
    base_uom: str
    required_quantity: Decimal
    on_hand: Decimal
    reserved: Decimal
    available: Decimal
    shortage_quantity: Decimal
    is_sufficient: bool
    contributing_orders: tuple[str, ...]


@dataclass(frozen=True)
class MaterialRequirementsReport:
    """Site-wide BOM explosion and shortage report across open orders."""

    site_id: uuid.UUID
    open_order_count: int
    total_materials_required: int
    shortage_material_count: int
    missing_bom_products: tuple[str, ...]
    rows: tuple[MaterialRequirementRow, ...]


def compute_material_requirements(
    site_id: uuid.UUID,
    demands: Sequence[OpenOrderDemand],
    bom_items: Sequence[BomRecipeItem],
    stocks: Sequence[SiteMaterialStock],
) -> MaterialRequirementsReport:
    """Explode open order demands through product BOMs and flag shortages cleanly."""
    bom_by_product: dict[str, list[BomRecipeItem]] = defaultdict(list)
    for item in bom_items:
        bom_by_product[item.product_code].append(item)

    stock_by_material: dict[uuid.UUID, SiteMaterialStock] = {
        s.material_id: s for s in stocks
    }

    active_demands = [d for d in demands if d.remaining_quantity > 0]
    distinct_orders = {d.order_no for d in active_demands}
    missing_bom: set[str] = set()

    required_by_material: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal(0))
    material_meta: dict[uuid.UUID, BomRecipeItem] = {}
    orders_by_material: dict[uuid.UUID, set[str]] = defaultdict(set)

    for demand in active_demands:
        recipe = bom_by_product.get(demand.product_code)
        if not recipe:
            missing_bom.add(demand.product_code)
            continue
        for comp in recipe:
            line_req = (
                demand.remaining_quantity
                * comp.quantity_per_base_unit
                * (Decimal(1) + comp.scrap_factor)
            ).quantize(_QTY_QUANT, rounding=ROUND_HALF_UP)
            required_by_material[comp.material_id] += line_req
            material_meta[comp.material_id] = comp
            orders_by_material[comp.material_id].add(demand.order_no)

    rows: list[MaterialRequirementRow] = []
    shortage_count = 0
    for mat_id, req_qty in required_by_material.items():
        meta = material_meta[mat_id]
        stock = stock_by_material.get(mat_id)
        on_hand = stock.on_hand if stock is not None else Decimal(0)
        reserved = stock.reserved if stock is not None else Decimal(0)
        available = max(Decimal(0), on_hand - reserved)
        shortage = max(Decimal(0), req_qty - available)
        sufficient = shortage == 0
        if not sufficient:
            shortage_count += 1
        rows.append(
            MaterialRequirementRow(
                material_id=mat_id,
                material_code=meta.material_code,
                material_name=meta.material_name,
                base_uom=meta.base_uom,
                required_quantity=req_qty.quantize(_QTY_QUANT, rounding=ROUND_HALF_UP),
                on_hand=on_hand.quantize(_QTY_QUANT, rounding=ROUND_HALF_UP),
                reserved=reserved.quantize(_QTY_QUANT, rounding=ROUND_HALF_UP),
                available=available.quantize(_QTY_QUANT, rounding=ROUND_HALF_UP),
                shortage_quantity=shortage.quantize(_QTY_QUANT, rounding=ROUND_HALF_UP),
                is_sufficient=sufficient,
                contributing_orders=tuple(sorted(orders_by_material[mat_id])),
            )
        )

    rows.sort(key=lambda r: (r.is_sufficient, r.material_code))

    return MaterialRequirementsReport(
        site_id=site_id,
        open_order_count=len(distinct_orders),
        total_materials_required=len(rows),
        shortage_material_count=shortage_count,
        missing_bom_products=tuple(sorted(missing_bom)),
        rows=tuple(rows),
    )
