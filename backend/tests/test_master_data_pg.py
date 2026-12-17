"""Live PostgreSQL 17 tests for Phase 2 & 3 master data, shifts, routing, and order lines."""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from carpet_planner.api.main import create_app
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import Company, Material, ProductMaterial, Site, User, UserSite

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "MasterData!2026"
CSRF_TEST_SECRET = b"master-data-csrf-secret-at-least-32!!"


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL master data tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@dataclass
class MdWorld:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_b1_id: uuid.UUID
    mat_a_id: uuid.UUID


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
def world(pg_factory: sessionmaker[Session]) -> MdWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE pilot_feedback_entries, pilot_kpi_baselines, reschedule_events, "
                "ml_model_versions, production_actuals, machine_events, audit_logs, "
                "optimization_runs, plan_assignments, production_plans, order_lines, orders, "
                "product_materials, inventory_balances, inventory_transactions, materials, "
                "setup_transitions, product_operations, machine_capabilities, "
                "machine_calendar_events, machine_shifts, shifts, holidays, machines, "
                "machine_groups, operations, products, product_families, sessions, "
                "user_sites, users, sites, companies RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="MD Comp A")
        comp_b = Company(name="MD Comp B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="MD Site A1", timezone="Europe/Istanbul")
        site_b1 = Site(company_id=comp_b.id, name="MD Site B1", timezone="Europe/Istanbul")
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
        operator_a = User(
            company_id=comp_a.id,
            email="operator@a.example",
            password_hash=pw,
            full_name="Operator A",
            role="operator",
        )
        viewer_a = User(
            company_id=comp_a.id,
            email="viewer@a.example",
            password_hash=pw,
            full_name="Viewer A",
            role="viewer",
        )
        planner_b = User(
            company_id=comp_b.id,
            email="planner@b.example",
            password_hash=pw,
            full_name="Planner B",
            role="planner",
        )
        session.add_all([planner_a, operator_a, viewer_a, planner_b])
        session.flush()

        for usr in (planner_a, operator_a, viewer_a):
            session.add(UserSite(company_id=comp_a.id, user_id=usr.id, site_id=site_a1.id))
        session.add(UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id))

        mat_a = Material(
            company_id=comp_a.id,
            code="YARN-ACR",
            name="Akrilik Iplik",
            base_uom="kg",
        )
        session.add(mat_a)
        session.commit()
        return MdWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_b1_id=site_b1.id,
            mat_a_id=mat_a.id,
        )


def _client(pg_factory: sessionmaker[Session]) -> TestClient:
    return TestClient(
        create_app(
            session_factory=pg_factory,
            auth_settings=AuthSettings(cookie_secure=False, csrf_secret=CSRF_TEST_SECRET),
        )
    )


def _login(client: TestClient, email: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD_DEFAULT})
    assert resp.status_code == 200
    return str(resp.json()["csrf_token"])


def test_master_data_crud_routing_orders_overview_and_isolation_pg(
    pg_factory: sessionmaker[Session],
    world: MdWorld,
) -> None:
    with _client(pg_factory) as pa:
        csrf_a = _login(pa, "planner@a.example")
        headers_a = {"X-CSRF-Token": csrf_a}

        # 1. Product family + product + operations CRUD
        fam = pa.post(
            "/api/v1/master-data/product-families",
            json={"name": "Akrilik Klasik", "description": "Ana seri"},
            headers=headers_a,
        )
        assert fam.status_code == 201
        fam_id = fam.json()["id"]
        assert (
            pa.post(
                "/api/v1/master-data/product-families",
                json={"name": "Akrilik Klasik"},
                headers=headers_a,
            ).status_code
            == 409
        )

        prod = pa.post(
            "/api/v1/master-data/products",
            json={
                "code": "H-KLASIK",
                "name": "Klasik Bej",
                "base_uom": "m2",
                "family_id": fam_id,
                "pattern_code": "KLASIK",
                "color_code": "BEJ",
            },
            headers=headers_a,
        )
        assert prod.status_code == 201
        prod_id = prod.json()["id"]

        op_weave = pa.post(
            "/api/v1/master-data/operations",
            json={"code": "WEAVE", "name": "Dokuma"},
            headers=headers_a,
        )
        op_finish = pa.post(
            "/api/v1/master-data/operations",
            json={"code": "FINISH", "name": "Apre"},
            headers=headers_a,
        )
        assert op_weave.status_code == 201 and op_finish.status_code == 201
        weave_id = op_weave.json()["id"]
        finish_id = op_finish.json()["id"]

        # Link BOM material to product
        with pg_factory() as session:
            session.add(
                ProductMaterial(
                    product_id=uuid.UUID(prod_id),
                    material_id=world.mat_a_id,
                    quantity_per_base_unit=Decimal("1.500000"),
                    scrap_factor=Decimal("0.02000"),
                )
            )
            session.commit()

        # 2. Machine + capability + shift + holiday CRUD
        mach = pa.post(
            "/api/v1/machines",
            json={
                "site_id": str(world.site_a1_id),
                "code": "L01",
                "name": "Loom 1",
                "machine_type": "loom",
            },
            headers=headers_a,
        )
        assert mach.status_code == 201
        mach_id = mach.json()["id"]

        # Invalid rate_per_hour <= 0 -> 422
        assert (
            pa.post(
                f"/api/v1/master-data/sites/{world.site_a1_id}/capabilities",
                json={
                    "machine_id": mach_id,
                    "operation_id": weave_id,
                    "rate_per_hour": 0,
                    "rate_uom": "m2",
                },
                headers=headers_a,
            ).status_code
            == 422
        )

        cap = pa.post(
            f"/api/v1/master-data/sites/{world.site_a1_id}/capabilities",
            json={
                "machine_id": mach_id,
                "product_id": prod_id,
                "operation_id": weave_id,
                "rate_per_hour": 45,
                "rate_uom": "m2",
                "setup_time_minutes": 15,
            },
            headers=headers_a,
        )
        assert cap.status_code == 201

        # Invalid shift range -> 422; valid shift -> 201; machine shift + holiday -> 201
        assert (
            pa.post(
                f"/api/v1/master-data/sites/{world.site_a1_id}/shifts",
                json={
                    "name": "BadShift",
                    "start_time": "16:00:00",
                    "end_time": "08:00:00",
                    "crosses_midnight": False,
                },
                headers=headers_a,
            ).status_code
            == 422
        )
        shift = pa.post(
            f"/api/v1/master-data/sites/{world.site_a1_id}/shifts",
            json={
                "name": "Sabah",
                "start_time": "08:00:00",
                "end_time": "16:00:00",
                "crosses_midnight": False,
            },
            headers=headers_a,
        )
        assert shift.status_code == 201
        shift_id = shift.json()["id"]

        ms = pa.post(
            f"/api/v1/master-data/sites/{world.site_a1_id}/machine-shifts",
            json={"machine_id": mach_id, "shift_id": shift_id, "weekday": 1},
            headers=headers_a,
        )
        assert ms.status_code == 201
        hol = pa.post(
            f"/api/v1/master-data/sites/{world.site_a1_id}/holidays",
            json={"day": "2026-12-25"},
            headers=headers_a,
        )
        assert hol.status_code == 201

        # 3. Product routing (WEAVE has L01 capability; FINISH intentionally has none to test warning)
        rt1 = pa.post(
            f"/api/v1/master-data/products/{prod_id}/operations",
            json={"operation_id": weave_id, "sequence_no": 10, "fixed_setup_minutes": 15},
            headers=headers_a,
        )
        rt2 = pa.post(
            f"/api/v1/master-data/products/{prod_id}/operations",
            json={"operation_id": finish_id, "sequence_no": 20, "fixed_setup_minutes": 10},
            headers=headers_a,
        )
        assert rt1.status_code == 201 and rt2.status_code == 201

        # 4. Order + Order Line CRUD & validation boundaries
        due_iso = (datetime.now(UTC) + timedelta(days=5)).isoformat()
        ord_resp = pa.post(
            "/api/v1/orders",
            json={
                "site_id": str(world.site_a1_id),
                "order_no": "ORD-MD-1",
                "customer_name": "Anadolu Hali",
                "order_date": "2026-12-17",
                "requested_due_at": due_iso,
                "priority": 2,
            },
            headers=headers_a,
        )
        assert ord_resp.status_code == 201
        ord_id = ord_resp.json()["id"]

        # quantity <= 0 -> 422; completed_quantity > quantity -> 422
        assert (
            pa.post(
                f"/api/v1/master-data/orders/{ord_id}/lines",
                json={"line_no": 1, "product_id": prod_id, "quantity": 0},
                headers=headers_a,
            ).status_code
            == 422
        )
        assert (
            pa.post(
                f"/api/v1/master-data/orders/{ord_id}/lines",
                json={
                    "line_no": 1,
                    "product_id": prod_id,
                    "quantity": 50,
                    "completed_quantity": 60,
                },
                headers=headers_a,
            ).status_code
            == 422
        )

        line_resp = pa.post(
            f"/api/v1/master-data/orders/{ord_id}/lines",
            json={
                "line_no": 1,
                "product_id": prod_id,
                "quantity": 120,
                "completed_quantity": 20,
            },
            headers=headers_a,
        )
        assert line_resp.status_code == 201
        line_id = line_resp.json()["id"]

        upd_line = pa.patch(
            f"/api/v1/master-data/order-lines/{line_id}",
            json={"completed_quantity": 30},
            headers=headers_a,
        )
        assert upd_line.status_code == 200
        assert Decimal(upd_line.json()["completed_quantity"]) == Decimal("30.0000")

        # 5. Orders overview exposes remaining qty, compatible machines, BOM, warning & change history
        ov = pa.get(f"/api/v1/master-data/sites/{world.site_a1_id}/orders-overview")
        assert ov.status_code == 200
        items = ov.json()
        assert len(items) == 1
        assert Decimal(items[0]["lines"][0]["remaining_quantity"]) == Decimal("90.0000")
        assert items[0]["lines"][0]["compatible_machines"] == ["L01"]
        assert items[0]["lines"][0]["bom_materials"][0]["material_code"] == "YARN-ACR"
        assert any("FINISH" in w for w in items[0]["lines"][0]["compatibility_warnings"])
        actions = {h["action"] for h in items[0]["change_history"]}
        assert {"create", "add_line", "update_line"}.issubset(actions)

    # 6. RBAC & Cross-Tenant Isolation
    for denied_email in ("viewer@a.example", "operator@a.example"):
        with _client(pg_factory) as dc:
            d_csrf = _login(dc, denied_email)
            assert (
                dc.post(
                    "/api/v1/master-data/product-families",
                    json={"name": "Denied"},
                    headers={"X-CSRF-Token": d_csrf},
                ).status_code
                == 403
            )
            assert (
                dc.post(
                    f"/api/v1/master-data/orders/{ord_id}/lines",
                    json={"line_no": 2, "product_id": prod_id, "quantity": 10},
                    headers={"X-CSRF-Token": d_csrf},
                ).status_code
                == 403
            )

    with _client(pg_factory) as pb:
        csrf_b = _login(pb, "planner@b.example")
        headers_b = {"X-CSRF-Token": csrf_b}
        # Company B cannot access Company A site endpoints -> 403
        assert (
            pb.get(f"/api/v1/master-data/sites/{world.site_a1_id}/orders-overview").status_code
            == 403
        )
        assert (
            pb.get(f"/api/v1/master-data/sites/{world.site_a1_id}/capabilities").status_code == 403
        )
        # Company B cannot attach routing/lines to Company A products/orders -> 404
        assert (
            pb.post(
                f"/api/v1/master-data/products/{prod_id}/operations",
                json={"operation_id": weave_id, "sequence_no": 30},
                headers=headers_b,
            ).status_code
            == 404
        )
        assert (
            pb.post(
                f"/api/v1/master-data/orders/{ord_id}/lines",
                json={"line_no": 9, "product_id": prod_id, "quantity": 10},
                headers=headers_b,
            ).status_code
            == 404
        )
