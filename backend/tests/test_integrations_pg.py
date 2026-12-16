"""Live PostgreSQL 17 tests for Phase 8 telemetry ingestion, freshness, and ERP reconciliation."""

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
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from carpet_planner.api.main import create_app
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import (
    AuditLog,
    Company,
    InventoryBalance,
    Machine,
    MachineEvent,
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
PASSWORD_DEFAULT = "IntegrationPg!2026"
CSRF_TEST_SECRET = b"integrations-pg-csrf-secret-32b!!"


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL integration tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@dataclass
class IntegWorld:
    comp_a_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_b1_id: uuid.UUID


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
def world(pg_factory: sessionmaker[Session]) -> IntegWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, machine_events, inventory_transactions, "
                "inventory_balances, product_materials, materials, order_lines, orders, "
                "machines, products, sessions, user_sites, users, sites, companies "
                "RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="Integ Comp A")
        comp_b = Company(name="Integ Comp B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Integ Site A1", timezone="Europe/Istanbul")
        site_b1 = Site(company_id=comp_b.id, name="Integ Site B1", timezone="Europe/Istanbul")
        session.add_all([site_a1, site_b1])
        session.flush()

        pw = hash_password(PASSWORD_DEFAULT)
        maint_a = User(
            company_id=comp_a.id,
            email="maint@a.example",
            password_hash=pw,
            full_name="Maint A",
            role="maintenance",
        )
        planner_a = User(
            company_id=comp_a.id,
            email="planner@a.example",
            password_hash=pw,
            full_name="Planner A",
            role="planner",
        )
        viewer_a = User(
            company_id=comp_a.id,
            email="viewer@a.example",
            password_hash=pw,
            full_name="Viewer A",
            role="viewer",
        )
        operator_a = User(
            company_id=comp_a.id,
            email="operator@a.example",
            password_hash=pw,
            full_name="Operator A",
            role="operator",
        )
        planner_b = User(
            company_id=comp_b.id,
            email="planner@b.example",
            password_hash=pw,
            full_name="Planner B",
            role="planner",
        )
        session.add_all([maint_a, planner_a, viewer_a, operator_a, planner_b])
        session.flush()

        for usr in (maint_a, planner_a, viewer_a, operator_a):
            session.add(UserSite(company_id=comp_a.id, user_id=usr.id, site_id=site_a1.id))
        session.add(UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id))

        m1 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            code="L01",
            name="Loom 1",
            machine_type="loom",
        )
        m2 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            code="L02",
            name="Loom 2",
            machine_type="loom",
        )
        m3 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            code="L03",
            name="Loom 3",
            machine_type="loom",
        )
        prod = Product(
            company_id=comp_a.id,
            code="CARP-INT-1",
            name="Integration Carpet",
            base_uom="m2",
        )
        mat = Material(
            company_id=comp_a.id,
            code="YARN-INT-1",
            name="Integration Yarn",
            base_uom="kg",
        )
        session.add_all([m1, m2, m3, prod, mat])
        session.flush()

        session.add(
            InventoryBalance(
                site_id=site_a1.id,
                material_id=mat.id,
                on_hand=Decimal(300),
                reserved=Decimal(50),
                row_version=1,
            )
        )

        due = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
        ord_row = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-INT-1",
            customer_name="ERP Customer",
            order_date=date(2026, 12, 16),
            requested_due_at=due,
            priority=2,
            status="open",
        )
        session.add(ord_row)
        session.flush()
        session.add(
            OrderLine(
                order_id=ord_row.id,
                line_no=1,
                product_id=prod.id,
                quantity=Decimal(120),
                completed_quantity=Decimal(0),
            )
        )
        session.commit()

        return IntegWorld(
            comp_a_id=comp_a.id,
            site_a1_id=site_a1.id,
            site_b1_id=site_b1.id,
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


def test_telemetry_batch_dedup_freshness_and_readonly_reconciliation(
    pg_factory: sessionmaker[Session],
    world: IntegWorld,
) -> None:
    maint_client, maint_csrf = _login(pg_factory, "maint@a.example")
    planner_client, planner_csrf = _login(pg_factory, "planner@a.example")

    now = datetime.now(UTC)
    batch_payload = {
        "events": [
            {
                "machine_code": "L01",
                "event_type": "speed_reading",
                "occurred_at": (now - timedelta(minutes=2)).isoformat(),
                "source_type": "gateway_http",
                "quality_code": "good",
                "event_value": "415.0",
                "unit": "rpm",
            },
            {
                "machine_code": "L02",
                "event_type": "heartbeat",
                "occurred_at": (now - timedelta(minutes=40)).isoformat(),
                "source_type": "scada_readonly",
                "quality_code": "good",
            },
            # Invalid event (value without unit, unknown machine) -> buffered dead-letter diagnostic
            {
                "machine_code": "L99",
                "event_type": "energy_kwh",
                "occurred_at": (now - timedelta(minutes=1)).isoformat(),
                "source_type": "gateway_http",
                "quality_code": "good",
                "event_value": "10.0",
            },
        ]
    }

    first = maint_client.post(
        f"/api/v1/integrations/sites/{world.site_a1_id}/telemetry/batch",
        headers={"X-CSRF-Token": maint_csrf},
        json=batch_payload,
    )
    assert first.status_code == 201
    assert first.headers.get("Cache-Control") == "no-store"
    f_body = first.json()
    assert f_body["received_count"] == 3
    assert f_body["accepted_count"] == 2
    assert f_body["duplicate_count"] == 0
    assert f_body["rejected_count"] == 1

    # Replaying identical buffered batch must deduplicate without inserting new rows
    replay = maint_client.post(
        f"/api/v1/integrations/sites/{world.site_a1_id}/telemetry/batch",
        headers={"X-CSRF-Token": maint_csrf},
        json=batch_payload,
    )
    assert replay.status_code == 201
    r_body = replay.json()
    assert r_body["accepted_count"] == 0
    assert r_body["duplicate_count"] == 2
    assert r_body["rejected_count"] == 1

    events_resp = planner_client.get(
        f"/api/v1/integrations/sites/{world.site_a1_id}/telemetry/events"
    )
    assert events_resp.status_code == 200
    assert len(events_resp.json()) == 2

    freshness_resp = planner_client.get(
        f"/api/v1/integrations/sites/{world.site_a1_id}/telemetry/freshness?stale_after_minutes=15"
    )
    assert freshness_resp.status_code == 200
    by_code = {item["machine_code"]: item["freshness_status"] for item in freshness_resp.json()}
    assert by_code == {"L01": "fresh", "L02": "stale", "L03": "no_telemetry"}

    # Read-only ERP Order reconciliation
    due = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    ord_rec = planner_client.post(
        f"/api/v1/integrations/sites/{world.site_a1_id}/reconcile/orders",
        headers={"X-CSRF-Token": planner_csrf},
        json={
            "external_orders": [
                {
                    "order_no": "ORD-INT-1",
                    "product_code": "CARP-INT-1",
                    "quantity": "150",
                    "requested_due_at_utc": due.isoformat(),
                    "status": "open",
                },
                {
                    "order_no": "ORD-ERP-NEW",
                    "product_code": "CARP-INT-1",
                    "quantity": "50",
                    "requested_due_at_utc": due.isoformat(),
                    "status": "open",
                },
            ]
        },
    )
    assert ord_rec.status_code == 200
    ord_data = ord_rec.json()
    assert ord_data["mismatch_count"] == 1
    assert ord_data["missing_in_app_count"] == 1

    # Read-only ERP Inventory reconciliation
    inv_rec = planner_client.post(
        f"/api/v1/integrations/sites/{world.site_a1_id}/reconcile/inventory",
        headers={"X-CSRF-Token": planner_csrf},
        json={
            "external_stocks": [
                {"material_code": "YARN-INT-1", "on_hand": "325"},
            ]
        },
    )
    assert inv_rec.status_code == 200
    inv_data = inv_rec.json()
    assert inv_data["mismatch_count"] == 1
    assert inv_data["diffs"][0]["diff_type"] == "quantity_mismatch"

    # Confirm reconciliation remained strictly read-only and audit logs captured ingestion
    with pg_factory() as session:
        line = session.scalar(select(OrderLine))
        bal = session.scalar(select(InventoryBalance))
        assert line is not None and line.quantity == Decimal(120)
        assert bal is not None and bal.on_hand == Decimal(300)
        assert (
            session.scalar(select(func.count(MachineEvent.id))) == 2
        )
        assert (
            session.scalar(
                select(func.count(AuditLog.id)).where(
                    AuditLog.company_id == world.comp_a_id,
                    AuditLog.action == "telemetry_ingest",
                )
            )
            == 2
        )


def test_integrations_rbac_and_cross_tenant_isolation(
    pg_factory: sessionmaker[Session],
    world: IntegWorld,
) -> None:
    viewer_client, viewer_csrf = _login(pg_factory, "viewer@a.example")
    op_client, op_csrf = _login(pg_factory, "operator@a.example")
    planner_b_client, planner_b_csrf = _login(pg_factory, "planner@b.example")

    now = datetime.now(UTC)
    sample_batch = {
        "events": [
            {
                "machine_code": "L01",
                "event_type": "heartbeat",
                "occurred_at": now.isoformat(),
                "source_type": "gateway_http",
                "quality_code": "good",
            }
        ]
    }

    # Viewer cannot ingest telemetry (403)
    assert (
        viewer_client.post(
            f"/api/v1/integrations/sites/{world.site_a1_id}/telemetry/batch",
            headers={"X-CSRF-Token": viewer_csrf},
            json=sample_batch,
        ).status_code
        == 403
    )

    # Operator lacks ORDERS_READ and INVENTORY_READ (403)
    assert (
        op_client.post(
            f"/api/v1/integrations/sites/{world.site_a1_id}/reconcile/orders",
            headers={"X-CSRF-Token": op_csrf},
            json={"external_orders": []},
        ).status_code
        == 403
    )
    assert (
        op_client.post(
            f"/api/v1/integrations/sites/{world.site_a1_id}/reconcile/inventory",
            headers={"X-CSRF-Token": op_csrf},
            json={"external_stocks": []},
        ).status_code
        == 403
    )

    # Cross-tenant denied across telemetry & reconciliation endpoints (403)
    assert (
        planner_b_client.get(
            f"/api/v1/integrations/sites/{world.site_a1_id}/telemetry/freshness"
        ).status_code
        == 403
    )
    assert (
        planner_b_client.post(
            f"/api/v1/integrations/sites/{world.site_a1_id}/telemetry/batch",
            headers={"X-CSRF-Token": planner_b_csrf},
            json=sample_batch,
        ).status_code
        == 403
    )
    assert (
        planner_b_client.post(
            f"/api/v1/integrations/sites/{world.site_a1_id}/reconcile/orders",
            headers={"X-CSRF-Token": planner_b_csrf},
            json={"external_orders": []},
        ).status_code
        == 403
    )
