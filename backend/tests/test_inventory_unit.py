"""Unit tests for Phase 3 domain inventory transitions and BOM shortage computation."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from carpet_planner.inventory.domain import (
    BomRecipeItem,
    InsufficientInventoryError,
    InventoryValidationError,
    OpenOrderDemand,
    SiteMaterialStock,
    apply_inventory_transaction,
    compute_material_requirements,
)


def test_apply_inventory_transaction_transitions_and_guards() -> None:
    # Receipt -> +100
    on_hand, reserved = apply_inventory_transaction(
        on_hand=Decimal(0),
        reserved=Decimal(0),
        transaction_type="receipt",
        quantity=Decimal(100),
    )
    assert on_hand == Decimal(100)
    assert reserved == Decimal(0)

    # Reservation -> 40 reserved (available 60)
    on_hand, reserved = apply_inventory_transaction(
        on_hand=on_hand,
        reserved=reserved,
        transaction_type="reservation",
        quantity=Decimal(40),
    )
    assert on_hand == Decimal(100)
    assert reserved == Decimal(40)

    # Over-issue (> available 60) -> InsufficientInventoryError
    with pytest.raises(InsufficientInventoryError):
        apply_inventory_transaction(
            on_hand=on_hand,
            reserved=reserved,
            transaction_type="issue",
            quantity=Decimal(70),
        )

    # Issue <= available -> succeeds
    on_hand, reserved = apply_inventory_transaction(
        on_hand=on_hand,
        reserved=reserved,
        transaction_type="issue",
        quantity=Decimal(50),
    )
    assert on_hand == Decimal(50)
    assert reserved == Decimal(40)

    # Negative adjustment pushing on_hand below reserved -> InsufficientInventoryError
    with pytest.raises(InsufficientInventoryError):
        apply_inventory_transaction(
            on_hand=on_hand,
            reserved=reserved,
            transaction_type="adjustment",
            quantity=Decimal(-20),
        )

    # Negative adjustment keeping on_hand >= reserved -> succeeds
    on_hand, reserved = apply_inventory_transaction(
        on_hand=on_hand,
        reserved=reserved,
        transaction_type="adjustment",
        quantity=Decimal(-5),
    )
    assert on_hand == Decimal(45)

    # Over-release -> InsufficientInventoryError
    with pytest.raises(InsufficientInventoryError):
        apply_inventory_transaction(
            on_hand=on_hand,
            reserved=reserved,
            transaction_type="release",
            quantity=Decimal(50),
        )

    # Valid release
    on_hand, reserved = apply_inventory_transaction(
        on_hand=on_hand,
        reserved=reserved,
        transaction_type="release",
        quantity=Decimal(15),
    )
    assert reserved == Decimal(25)

    # Zero/invalid quantities rejected
    with pytest.raises(InventoryValidationError):
        apply_inventory_transaction(
            on_hand=on_hand,
            reserved=reserved,
            transaction_type="receipt",
            quantity=Decimal(0),
        )
    with pytest.raises(InventoryValidationError):
        apply_inventory_transaction(
            on_hand=on_hand,
            reserved=reserved,
            transaction_type="adjustment",
            quantity=Decimal(0),
        )
    with pytest.raises(InventoryValidationError):
        apply_inventory_transaction(
            on_hand=on_hand,
            reserved=reserved,
            transaction_type="unknown",
            quantity=Decimal(1),
        )


def test_compute_material_requirements_with_scrap_and_missing_boms() -> None:
    site_id = uuid.uuid4()
    mat_yarn = uuid.uuid4()
    mat_latex = uuid.uuid4()

    demands = [
        OpenOrderDemand(order_no="ORD-1", product_code="CARP-A", remaining_quantity=Decimal(100)),
        OpenOrderDemand(order_no="ORD-2", product_code="CARP-B", remaining_quantity=Decimal(50)),
        OpenOrderDemand(order_no="ORD-3", product_code="CARP-NO-BOM", remaining_quantity=Decimal(25)),
        OpenOrderDemand(order_no="ORD-DONE", product_code="CARP-A", remaining_quantity=Decimal(0)),
    ]

    boms = [
        # CARP-A needs 2.0 * (1 + 0.05) = 2.1 kg yarn per m2 -> 210 kg
        BomRecipeItem(
            product_code="CARP-A",
            material_id=mat_yarn,
            material_code="YARN-PP",
            material_name="Polypropylene Yarn",
            base_uom="kg",
            quantity_per_base_unit=Decimal("2.0"),
            scrap_factor=Decimal("0.05"),
        ),
        # CARP-B needs 1.0 * 1.0 = 1.0 kg yarn per m2 -> 50 kg (total yarn = 260 kg)
        BomRecipeItem(
            product_code="CARP-B",
            material_id=mat_yarn,
            material_code="YARN-PP",
            material_name="Polypropylene Yarn",
            base_uom="kg",
            quantity_per_base_unit=Decimal("1.0"),
            scrap_factor=Decimal(0),
        ),
        # CARP-A needs 0.5 kg latex per m2 -> 50 kg
        BomRecipeItem(
            product_code="CARP-A",
            material_id=mat_latex,
            material_code="LATEX-01",
            material_name="Backing Latex",
            base_uom="kg",
            quantity_per_base_unit=Decimal("0.5"),
            scrap_factor=Decimal(0),
        ),
    ]

    stocks = [
        SiteMaterialStock(
            material_id=mat_yarn,
            material_code="YARN-PP",
            on_hand=Decimal(200),
            reserved=Decimal(20),  # available = 180 -> shortage = 80
        ),
        SiteMaterialStock(
            material_id=mat_latex,
            material_code="LATEX-01",
            on_hand=Decimal(100),
            reserved=Decimal(10),  # available = 90 -> sufficient
        ),
    ]

    report = compute_material_requirements(site_id, demands, boms, stocks)
    assert report.open_order_count == 3
    assert report.total_materials_required == 2
    assert report.shortage_material_count == 1
    assert report.missing_bom_products == ("CARP-NO-BOM",)

    # Sorted with shortages first
    yarn_row, latex_row = report.rows
    assert yarn_row.material_code == "YARN-PP"
    assert yarn_row.required_quantity == Decimal("260.0000")
    assert yarn_row.available == Decimal("180.0000")
    assert yarn_row.shortage_quantity == Decimal("80.0000")
    assert yarn_row.is_sufficient is False
    assert yarn_row.contributing_orders == ("ORD-1", "ORD-2")

    assert latex_row.material_code == "LATEX-01"
    assert latex_row.required_quantity == Decimal("50.0000")
    assert latex_row.shortage_quantity == Decimal("0.0000")
    assert latex_row.is_sufficient is True
