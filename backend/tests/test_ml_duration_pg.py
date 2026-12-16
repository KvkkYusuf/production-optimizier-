"""Live PostgreSQL 17 tests for Phase 7 ML readiness gate and guarded duration inference."""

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
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from carpet_planner.api.main import create_app
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import (
    Company,
    Machine,
    MachineCapabilityRow,
    Operation,
    OrderLine,
    OrderRow,
    Product,
    ProductionActual,
    Site,
    User,
    UserSite,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "MlDurationPg!2026"
CSRF_TEST_SECRET = b"ml-duration-pg-csrf-secret-32b!!"


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL ML tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@dataclass
class MlWorld:
    site_small_id: uuid.UUID
    site_rich_id: uuid.UUID
    mach_small_id: uuid.UUID
    mach_rich_l01_id: uuid.UUID
    prod_id: uuid.UUID
    op_weave_id: uuid.UUID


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
def world(pg_factory: sessionmaker[Session]) -> MlWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, production_actuals, plan_assignments, "
                "production_plans, machine_capabilities, order_lines, orders, machines, "
                "operations, products, sessions, user_sites, users, sites, companies "
                "RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="ML Comp A")
        comp_b = Company(name="ML Comp B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_small = Site(company_id=comp_a.id, name="ML Small Site", timezone="Europe/Istanbul")
        site_rich = Site(company_id=comp_a.id, name="ML Rich Site", timezone="Europe/Istanbul")
        site_b = Site(company_id=comp_b.id, name="ML Comp B Site", timezone="Europe/Istanbul")
        session.add_all([site_small, site_rich, site_b])
        session.flush()

        pw = hash_password(PASSWORD_DEFAULT)
        planner_a = User(
            company_id=comp_a.id,
            email="planner@a.example",
            password_hash=pw,
            full_name="Planner A",
            role="planner",
        )
        planner_b = User(
            company_id=comp_b.id,
            email="planner@b.example",
            password_hash=pw,
            full_name="Planner B",
            role="planner",
        )
        session.add_all([planner_a, planner_b])
        session.flush()

        session.add_all(
            [
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_small.id),
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_rich.id),
                UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b.id),
            ]
        )

        op_weave = Operation(company_id=comp_a.id, code="WEAVE", name="Dokuma")
        prod = Product(company_id=comp_a.id, code="CARP-ML", name="ML Carpet", base_uom="m2")
        m_small = Machine(
            company_id=comp_a.id,
            site_id=site_small.id,
            code="S01",
            name="Small Loom",
            machine_type="loom",
        )
        m_rich_1 = Machine(
            company_id=comp_a.id,
            site_id=site_rich.id,
            code="L01",
            name="Rich Loom 1",
            machine_type="loom",
        )
        m_rich_2 = Machine(
            company_id=comp_a.id,
            site_id=site_rich.id,
            code="L02",
            name="Rich Loom 2",
            machine_type="loom",
        )
        session.add_all([op_weave, prod, m_small, m_rich_1, m_rich_2])
        session.flush()

        for mach in (m_small, m_rich_1, m_rich_2):
            session.add(
                MachineCapabilityRow(
                    machine_id=mach.id,
                    product_id=prod.id,
                    operation_id=op_weave.id,
                    rate_per_hour=Decimal(60),
                    rate_uom="m2",
                    setup_time_minutes=0,
                )
            )

        base = datetime(2026, 11, 1, 6, 0, tzinfo=UTC)
        ord_small = OrderRow(
            company_id=comp_a.id,
            site_id=site_small.id,
            order_no="ORD-ML-SMALL",
            customer_name="Small Cust",
            order_date=date(2026, 11, 1),
            requested_due_at=base + timedelta(days=2),
            priority=2,
            status="completed",
        )
        ord_rich = OrderRow(
            company_id=comp_a.id,
            site_id=site_rich.id,
            order_no="ORD-ML-RICH",
            customer_name="Rich Cust",
            order_date=date(2026, 11, 1),
            requested_due_at=base + timedelta(days=30),
            priority=2,
            status="completed",
        )
        session.add_all([ord_small, ord_rich])
        session.flush()

        line_small = OrderLine(
            order_id=ord_small.id,
            line_no=1,
            product_id=prod.id,
            quantity=Decimal(500),
            completed_quantity=Decimal(300),
        )
        line_rich = OrderLine(
            order_id=ord_rich.id,
            line_no=1,
            product_id=prod.id,
            quantity=Decimal(5000),
            completed_quantity=Decimal(3500),
        )
        session.add_all([line_small, line_rich])
        session.flush()

        # Small site: only 3 actuals -> below readiness gate -> fallback to standard rates
        for i in range(3):
            s_ts = base + timedelta(hours=i * 3)
            session.add(
                ProductionActual(
                    order_line_id=line_small.id,
                    machine_id=m_small.id,
                    operation_id=op_weave.id,
                    started_at=s_ts,
                    ended_at=s_ts + timedelta(minutes=100),
                    good_quantity=Decimal(100),
                    scrap_quantity=Decimal(0),
                    downtime_minutes=0,
                    source_type="manual",
                )
            )

        # Rich site: 35 chronological actuals; L01 consistently +30% slower, L02 nominal
        for i in range(35):
            is_l01 = i % 2 == 0
            qty = 80.0 + float((i % 5) * 15)
            dur_min = qty * (1.30 if is_l01 else 1.0)
            s_ts = base + timedelta(hours=i * 5)
            session.add(
                ProductionActual(
                    order_line_id=line_rich.id,
                    machine_id=m_rich_1.id if is_l01 else m_rich_2.id,
                    operation_id=op_weave.id,
                    started_at=s_ts,
                    ended_at=s_ts + timedelta(minutes=dur_min),
                    good_quantity=Decimal(str(qty)),
                    scrap_quantity=Decimal(0),
                    downtime_minutes=0,
                    source_type="manual",
                )
            )

        session.commit()
        return MlWorld(
            site_small_id=site_small.id,
            site_rich_id=site_rich.id,
            mach_small_id=m_small.id,
            mach_rich_l01_id=m_rich_1.id,
            prod_id=prod.id,
            op_weave_id=op_weave.id,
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


def test_ml_readiness_fallback_promotion_and_tenant_isolation(
    pg_factory: sessionmaker[Session],
    world: MlWorld,
) -> None:
    planner_a, csrf_a = _login(pg_factory, "planner@a.example")
    planner_b, csrf_b = _login(pg_factory, "planner@b.example")

    # 1. Small site (3 actuals) -> blocked by readiness gate -> falls back cleanly
    small_eval = planner_a.get(
        f"/api/v1/ml/sites/{world.site_small_id}/duration-readiness?min_samples=30"
    )
    assert small_eval.status_code == 200
    assert small_eval.headers.get("Cache-Control") == "no-store"
    s_data = small_eval.json()
    assert s_data["ready"] is False
    assert s_data["recommended_mode"] == "standard_rates"

    small_pred = planner_a.post(
        f"/api/v1/ml/sites/{world.site_small_id}/predict-duration",
        headers={"X-CSRF-Token": csrf_a},
        json={
            "machine_id": str(world.mach_small_id),
            "product_id": str(world.prod_id),
            "operation_id": str(world.op_weave_id),
            "quantity": "100",
            "planned_start_utc": datetime(2026, 12, 16, 9, 0, tzinfo=UTC).isoformat(),
            "setup_minutes": 0,
            "min_samples": 30,
        },
    )
    assert small_pred.status_code == 200
    assert small_pred.json()["source"] == "standard_rate_fallback"
    assert small_pred.json()["point_minutes"] == 100.0

    # 2. Rich site (35 actuals with systematic L01 slowdown) -> promoted ML wins over baseline
    rich_eval = planner_a.get(
        f"/api/v1/ml/sites/{world.site_rich_id}/duration-readiness?min_samples=30"
    )
    assert rich_eval.status_code == 200
    r_data = rich_eval.json()
    assert r_data["ready"] is True
    assert r_data["model_beats_baseline"] is True
    assert r_data["recommended_mode"] == "ml_duration_model"
    assert r_data["ml_test_metrics"]["mae_minutes"] < r_data["baseline_test_metrics"]["mae_minutes"]

    rich_pred = planner_a.post(
        f"/api/v1/ml/sites/{world.site_rich_id}/predict-duration",
        headers={"X-CSRF-Token": csrf_a},
        json={
            "machine_id": str(world.mach_rich_l01_id),
            "product_id": str(world.prod_id),
            "operation_id": str(world.op_weave_id),
            "quantity": "100",
            "planned_start_utc": datetime(2026, 12, 16, 9, 0, tzinfo=UTC).isoformat(),
            "setup_minutes": 0,
            "min_samples": 30,
        },
    )
    assert rich_pred.status_code == 200
    p_data = rich_pred.json()
    assert p_data["source"] == "ml_ridge_v1"
    assert p_data["standard_baseline_minutes"] == 100.0
    assert p_data["point_minutes"] > 115.0
    assert p_data["lower_minutes"] <= p_data["point_minutes"] <= p_data["upper_minutes"]

    # 2b. Prediction options lookup returns site machines, products, operations & capabilities
    opts_resp = planner_a.get(f"/api/v1/ml/sites/{world.site_rich_id}/prediction-options")
    assert opts_resp.status_code == 200
    assert opts_resp.headers.get("Cache-Control") == "no-store"
    opts_data = opts_resp.json()
    assert {m["code"] for m in opts_data["machines"]} == {"L01", "L02"}
    assert [p["code"] for p in opts_data["products"]] == ["CARP-ML"]
    assert [op["code"] for op in opts_data["operations"]] == ["WEAVE"]
    assert len(opts_data["capabilities"]) == 2

    # 3. Cross-tenant caller denied (403)
    assert (
        planner_b.get(f"/api/v1/ml/sites/{world.site_rich_id}/duration-readiness").status_code
        == 403
    )
    assert (
        planner_b.get(f"/api/v1/ml/sites/{world.site_rich_id}/prediction-options").status_code
        == 403
    )
    assert (
        planner_b.post(
            f"/api/v1/ml/sites/{world.site_rich_id}/predict-duration",
            headers={"X-CSRF-Token": csrf_b},
            json={
                "machine_id": str(world.mach_rich_l01_id),
                "product_id": str(world.prod_id),
                "operation_id": str(world.op_weave_id),
                "quantity": "100",
                "planned_start_utc": datetime(2026, 12, 16, 9, 0, tzinfo=UTC).isoformat(),
            },
        ).status_code
        == 403
    )
