"""Live PostgreSQL 17 integration tests for Phase 3 Materials, BOM, and Inventory APIs."""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from carpet_planner.api.main import create_app
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import (
    AuditLog,
    Company,
    Material,
    OrderLine,
    OrderRow,
    Product,
    Site,
    User,
    UserSite,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "InventoryTest!2026"
CSRF_TEST_SECRET = b"inventory-bom-csrf-secret-at-least-32!!"


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL inventory tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@dataclass
class InvWorld:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_b1_id: uuid.UUID
    prod_a1_id: uuid.UUID
    prod_a_nobom_id: uuid.UUID
    mat_b1_id: uuid.UUID


@pytest.fixture(scope="module")
def pg_factory() -> Generator[sessionmaker[Session], None, None]:
    db_url = _require_test_db_url()
    command.upgrade(_alembic_config(db_url), "head")
    engine = create_engine(db_url, pool_pre_ping=True)
    factory = create_session_factory(engine)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def world(pg_factory: sessionmaker[Session]) -> InvWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, inventory_transactions, inventory_balances, "
                "product_materials, materials, order_lines, orders, products, sessions, "
                "user_sites, users, sites, companies RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="Inv Comp A")
        comp_b = Company(name="Inv Comp B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Inv Site A1", timezone="Europe/Istanbul")
        site_b1 = Site(company_id=comp_b.id, name="Inv Site B1", timezone="Europe/Istanbul")
        session.add_all([site_a1, site_b1])
        session.flush()

        pw = hash_password(PASSWORD_DEFAULT)
        planner_a = User(
            company_id=comp_a.id,
            email="planner@a.example",
            password_hash=pw,
            full_name="Planner A",
            role="planner",
        )
        warehouse_a = User(
            company_id=comp_a.id,
            email="warehouse@a.example",
            password_hash=pw,
            full_name="Warehouse A",
            role="warehouse",
        )
        viewer_a = User(
            company_id=comp_a.id,
            email="viewer@a.example",
            password_hash=pw,
            full_name="Viewer A",
            role="viewer",
        )
        warehouse_b = User(
            company_id=comp_b.id,
            email="warehouse@b.example",
            password_hash=pw,
            full_name="Warehouse B",
            role="warehouse",
        )
        session.add_all([planner_a, warehouse_a, viewer_a, warehouse_b])
        session.flush()

        for usr in (planner_a, warehouse_a, viewer_a):
            session.add(UserSite(company_id=comp_a.id, user_id=usr.id, site_id=site_a1.id))
        session.add(UserSite(company_id=comp_b.id, user_id=warehouse_b.id, site_id=site_b1.id))

        prod_a1 = Product(
            company_id=comp_a.id,
            code="CARP-BOM-1",
            name="BOM Carp 1",
            base_uom="m2",
        )
        prod_a_nobom = Product(
            company_id=comp_a.id,
            code="CARP-NOBOM-2",
            name="No BOM Carp",
            base_uom="m2",
        )
        mat_b1 = Material(
            company_id=comp_b.id,
            code="YARN-B-ONLY",
            name="Company B Yarn",
            base_uom="kg",
        )
        session.add_all([prod_a1, prod_a_nobom, mat_b1])
        session.flush()

        due = datetime(2026, 12, 20, 14, 0, tzinfo=UTC)
        ord_1 = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-INV-1",
            customer_name="Cust 1",
            order_date=date(2026, 12, 15),
            requested_due_at=due,
            priority=2,
            status="open",
        )
        ord_2 = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-INV-2",
            customer_name="Cust 2",
            order_date=date(2026, 12, 15),
            requested_due_at=due + timedelta(days=1),
            priority=3,
            status="in_progress",
        )
        session.add_all([ord_1, ord_2])
        session.flush()

        session.add_all(
            [
                OrderLine(
                    order_id=ord_1.id,
                    line_no=1,
                    product_id=prod_a1.id,
                    quantity=Decimal(100),
                    completed_quantity=Decimal(20),  # remaining = 80
                ),
                OrderLine(
                    order_id=ord_2.id,
                    line_no=1,
                    product_id=prod_a_nobom.id,
                    quantity=Decimal(30),
                    completed_quantity=Decimal(0),
                ),
            ]
        )
        session.commit()

        return InvWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_b1_id=site_b1.id,
            prod_a1_id=prod_a1.id,
            prod_a_nobom_id=prod_a_nobom.id,
            mat_b1_id=mat_b1.id,
        )


def _login(pg_factory: sessionmaker[Session], email: str) -> tuple[TestClient, str]:
    settings = AuthSettings(cookie_secure=False, csrf_secret=CSRF_TEST_SECRET)
    client = TestClient(create_app(session_factory=pg_factory, auth_settings=settings))
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD_DEFAULT},
    )
    assert resp.status_code == 200
    return client, str(resp.json()["csrf_token"])


def test_materials_bom_ledger_shortages_and_optimistic_locking(
    pg_factory: sessionmaker[Session],
    world: InvWorld,
) -> None:
    planner_client, planner_csrf = _login(pg_factory, "planner@a.example")
    wh_client, wh_csrf = _login(pg_factory, "warehouse@a.example")

    # 1. Planner creates material & BOM (remaining 80 * 2.0 * (1 + 0.1) = 176 kg yarn required)
    mat_resp = planner_client.post(
        "/api/v1/inventory/materials",
        headers={"X-CSRF-Token": planner_csrf},
        json={"code": "YARN-WOOL-1", "name": "Wool Yarn", "base_uom": "kg"},
    )
    assert mat_resp.status_code == 201
    mat_id = mat_resp.json()["id"]

    bom_resp = planner_client.put(
        f"/api/v1/inventory/products/{world.prod_a1_id}/bom",
        headers={"X-CSRF-Token": planner_csrf},
        json={"material_id": mat_id, "quantity_per_base_unit": "2.0", "scrap_factor": "0.10"},
    )
    assert bom_resp.status_code == 200
    assert bom_resp.json()["material_code"] == "YARN-WOOL-1"

    # 2. Warehouse records receipt +150, reservation +50 (available 100), over-issue 120 -> 409
    rec_resp = wh_client.post(
        f"/api/v1/inventory/sites/{world.site_a1_id}/transactions",
        headers={"X-CSRF-Token": wh_csrf},
        json={
            "material_id": mat_id,
            "transaction_type": "receipt",
            "quantity": "150",
            "reference_code": "IRS-01",
            "expected_row_version": 0,
        },
    )
    assert rec_resp.status_code == 201
    assert Decimal(rec_resp.json()["on_hand"]) == Decimal(150)
    assert rec_resp.json()["balance_row_version"] == 1

    # Stale expected_row_version -> 409 Conflict
    stale_resp = wh_client.post(
        f"/api/v1/inventory/sites/{world.site_a1_id}/transactions",
        headers={"X-CSRF-Token": wh_csrf},
        json={
            "material_id": mat_id,
            "transaction_type": "receipt",
            "quantity": "10",
            "expected_row_version": 0,
        },
    )
    assert stale_resp.status_code == 409

    res_resp = wh_client.post(
        f"/api/v1/inventory/sites/{world.site_a1_id}/transactions",
        headers={"X-CSRF-Token": wh_csrf},
        json={
            "material_id": mat_id,
            "transaction_type": "reservation",
            "quantity": "50",
            "expected_row_version": 1,
        },
    )
    assert res_resp.status_code == 201
    assert Decimal(res_resp.json()["available"]) == Decimal(100)

    over_issue = wh_client.post(
        f"/api/v1/inventory/sites/{world.site_a1_id}/transactions",
        headers={"X-CSRF-Token": wh_csrf},
        json={
            "material_id": mat_id,
            "transaction_type": "issue",
            "quantity": "120",
        },
    )
    assert over_issue.status_code == 409

    # 3. Verify open-order BOM requirements & shortages
    req_resp = wh_client.get(f"/api/v1/inventory/sites/{world.site_a1_id}/requirements")
    assert req_resp.status_code == 200
    assert req_resp.headers.get("Cache-Control") == "no-store"
    req_data = req_resp.json()
    assert req_data["missing_bom_products"] == ["CARP-NOBOM-2"]
    assert req_data["shortage_material_count"] == 1
    row = req_data["rows"][0]
    assert Decimal(row["required_quantity"]) == Decimal(176)
    assert Decimal(row["available"]) == Decimal(100)
    assert Decimal(row["shortage_quantity"]) == Decimal(76)

    with pg_factory() as session:
        audits = session.scalars(
            select(AuditLog).where(
                AuditLog.company_id == world.comp_a_id,
                AuditLog.entity_type == "inventory_balance",
            )
        ).all()
        assert len(audits) == 2


def test_inventory_rbac_and_cross_tenant_isolation(
    pg_factory: sessionmaker[Session],
    world: InvWorld,
) -> None:
    viewer_client, viewer_csrf = _login(pg_factory, "viewer@a.example")
    wh_b_client, wh_b_csrf = _login(pg_factory, "warehouse@b.example")

    # Viewer can read balances, cannot create material or post transactions (403)
    assert viewer_client.get(f"/api/v1/inventory/sites/{world.site_a1_id}/balances").status_code == 200
    assert (
        viewer_client.post(
            "/api/v1/inventory/materials",
            headers={"X-CSRF-Token": viewer_csrf},
            json={"code": "X", "name": "X", "base_uom": "kg"},
        ).status_code
        == 403
    )

    # Company B warehouse cannot read Company A site balances/requirements or link B material to A product
    assert wh_b_client.get(f"/api/v1/inventory/sites/{world.site_a1_id}/balances").status_code == 403
    assert (
        wh_b_client.get(f"/api/v1/inventory/sites/{world.site_a1_id}/requirements").status_code
        == 403
    )
    assert (
        wh_b_client.put(
            f"/api/v1/inventory/products/{world.prod_a1_id}/bom",
            headers={"X-CSRF-Token": wh_b_csrf},
            json={"material_id": str(world.mat_b1_id), "quantity_per_base_unit": "1.0"},
        ).status_code
        == 403
    )
