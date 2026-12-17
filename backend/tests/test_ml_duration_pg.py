"""Live PostgreSQL 17 tests for Phase 7 ML readiness gate and guarded duration inference."""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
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
    Machine,
    MachineCapabilityRow,
    MachineShift,
    Operation,
    OrderLine,
    OrderRow,
    Product,
    ProductionActual,
    ProductOperation,
    Shift,
    Site,
    User,
    UserSite,
)
from carpet_planner.worker.optimization_worker import execute_optimization_run
from carpet_planner.worker.queue import RecordingOptimizationQueue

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
    site_nominal_id: uuid.UUID
    mach_small_id: uuid.UUID
    mach_rich_l01_id: uuid.UUID
    mach_rich_l02_id: uuid.UUID
    prod_id: uuid.UUID
    op_weave_id: uuid.UUID
    line_rich_id: uuid.UUID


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
                "TRUNCATE TABLE audit_logs, ml_model_versions, production_actuals, "
                "optimization_runs, plan_assignments, production_plans, machine_shifts, shifts, "
                "product_operations, machine_capabilities, order_lines, orders, machines, "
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
        site_nominal = Site(
            company_id=comp_a.id, name="ML Nominal Site", timezone="Europe/Istanbul"
        )
        site_b = Site(company_id=comp_b.id, name="ML Comp B Site", timezone="Europe/Istanbul")
        session.add_all([site_small, site_rich, site_nominal, site_b])
        session.flush()

        pw = hash_password(PASSWORD_DEFAULT)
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
        planner_b = User(
            company_id=comp_b.id,
            email="planner@b.example",
            password_hash=pw,
            full_name="Planner B",
            role="planner",
        )
        session.add_all([planner_a, viewer_a, planner_b])
        session.flush()

        session.add_all(
            [
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_small.id),
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_rich.id),
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_nominal.id),
                UserSite(company_id=comp_a.id, user_id=viewer_a.id, site_id=site_rich.id),
                UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b.id),
            ]
        )

        op_weave = Operation(company_id=comp_a.id, code="WEAVE", name="Dokuma")
        prod = Product(
            company_id=comp_a.id,
            code="CARP-ML",
            name="ML Carpet",
            base_uom="m2",
            pattern_code="KLASIK",
            color_code="BEJ",
            width_mm=Decimal("3000.00"),
        )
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
        m_nom_1 = Machine(
            company_id=comp_a.id,
            site_id=site_nominal.id,
            code="N01",
            name="Nominal Loom 1",
            machine_type="loom",
        )
        m_nom_2 = Machine(
            company_id=comp_a.id,
            site_id=site_nominal.id,
            code="N02",
            name="Nominal Loom 2",
            machine_type="loom",
        )
        session.add_all([op_weave, prod, m_small, m_rich_1, m_rich_2, m_nom_1, m_nom_2])
        session.flush()

        session.add(
            ProductOperation(
                product_id=prod.id,
                operation_id=op_weave.id,
                sequence_no=1,
                fixed_setup_minutes=0,
                min_wait_minutes=0,
            )
        )

        for mach in (m_small, m_rich_1, m_rich_2, m_nom_1, m_nom_2):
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

        shift_small = Shift(
            site_id=site_small.id,
            name="Gunduz",
            start_time=time(8, 0),
            end_time=time(18, 0),
            crosses_midnight=False,
        )
        shift_rich_day = Shift(
            site_id=site_rich.id,
            name="Gunduz",
            start_time=time(8, 0),
            end_time=time(18, 0),
            crosses_midnight=False,
        )
        session.add_all([shift_small, shift_rich_day])
        session.flush()
        for wd in range(1, 8):
            session.add(MachineShift(machine_id=m_small.id, shift_id=shift_small.id, weekday=wd))
            session.add(MachineShift(machine_id=m_rich_1.id, shift_id=shift_rich_day.id, weekday=wd))
            session.add(MachineShift(machine_id=m_rich_2.id, shift_id=shift_rich_day.id, weekday=wd))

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
        ord_nom = OrderRow(
            company_id=comp_a.id,
            site_id=site_nominal.id,
            order_no="ORD-ML-NOM",
            customer_name="Nom Cust",
            order_date=date(2026, 11, 1),
            requested_due_at=base + timedelta(days=30),
            priority=2,
            status="completed",
        )
        # Open orders for CP-SAT scheduling tests
        plan_anchor = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
        ord_open_small = OrderRow(
            company_id=comp_a.id,
            site_id=site_small.id,
            order_no="ORD-OPEN-SMALL",
            customer_name="Open Small",
            order_date=date(2026, 12, 14),
            requested_due_at=plan_anchor + timedelta(hours=10),
            priority=1,
            status="open",
        )
        ord_open_rich_1 = OrderRow(
            company_id=comp_a.id,
            site_id=site_rich.id,
            order_no="ORD-OPEN-RICH-1",
            customer_name="Open Rich 1",
            order_date=date(2026, 12, 14),
            requested_due_at=plan_anchor + timedelta(hours=8),
            priority=1,
            status="open",
        )
        ord_open_rich_2 = OrderRow(
            company_id=comp_a.id,
            site_id=site_rich.id,
            order_no="ORD-OPEN-RICH-2",
            customer_name="Open Rich 2",
            order_date=date(2026, 12, 14),
            requested_due_at=plan_anchor + timedelta(hours=8),
            priority=1,
            status="open",
        )
        session.add_all(
            [ord_small, ord_rich, ord_nom, ord_open_small, ord_open_rich_1, ord_open_rich_2]
        )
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
        line_nom = OrderLine(
            order_id=ord_nom.id,
            line_no=1,
            product_id=prod.id,
            quantity=Decimal(5000),
            completed_quantity=Decimal(3500),
        )
        line_open_small = OrderLine(
            order_id=ord_open_small.id,
            line_no=1,
            product_id=prod.id,
            quantity=Decimal(100),
            completed_quantity=Decimal(0),
        )
        line_open_rich_1 = OrderLine(
            order_id=ord_open_rich_1.id,
            line_no=1,
            product_id=prod.id,
            quantity=Decimal(100),
            completed_quantity=Decimal(0),
        )
        line_open_rich_2 = OrderLine(
            order_id=ord_open_rich_2.id,
            line_no=1,
            product_id=prod.id,
            quantity=Decimal(100),
            completed_quantity=Decimal(0),
        )
        session.add_all(
            [
                line_small,
                line_rich,
                line_nom,
                line_open_small,
                line_open_rich_1,
                line_open_rich_2,
            ]
        )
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

        # Nominal site: 35 exact nominal actuals -> ML rejected
        for i in range(35):
            is_n01 = i % 2 == 0
            qty = 80.0 + float((i % 5) * 15)
            s_ts = base + timedelta(hours=i * 5)
            session.add(
                ProductionActual(
                    order_line_id=line_nom.id,
                    machine_id=m_nom_1.id if is_n01 else m_nom_2.id,
                    operation_id=op_weave.id,
                    started_at=s_ts,
                    ended_at=s_ts + timedelta(minutes=qty),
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
            site_nominal_id=site_nominal.id,
            mach_small_id=m_small.id,
            mach_rich_l01_id=m_rich_1.id,
            mach_rich_l02_id=m_rich_2.id,
            prod_id=prod.id,
            op_weave_id=op_weave.id,
            line_rich_id=line_rich.id,
        )


def _login(
    pg_factory: sessionmaker[Session],
    email: str,
    *,
    queue: RecordingOptimizationQueue | None = None,
) -> tuple[TestClient, str]:
    settings = AuthSettings(cookie_secure=False, csrf_secret=CSRF_TEST_SECRET)
    client = TestClient(
        create_app(
            session_factory=pg_factory,
            auth_settings=settings,
            optimization_queue=queue or RecordingOptimizationQueue(),
        )
    )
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


def test_ml_model_registry_lifecycle_rbac_drift_and_cpsat_integration(
    pg_factory: sessionmaker[Session],
    world: MlWorld,
) -> None:
    queue = RecordingOptimizationQueue()
    planner_a, csrf_a = _login(pg_factory, "planner@a.example", queue=queue)
    viewer_a, csrf_v = _login(pg_factory, "viewer@a.example", queue=queue)
    planner_b, csrf_b = _login(pg_factory, "planner@b.example", queue=queue)

    # 1. Small site train blocked (422) — never registers model on insufficient data
    small_train = planner_a.post(
        f"/api/v1/ml/sites/{world.site_small_id}/models/train",
        headers={"X-CSRF-Token": csrf_a},
        json={"min_samples": 30},
    )
    assert small_train.status_code == 422
    assert (
        planner_a.get(f"/api/v1/ml/sites/{world.site_small_id}/models").json() == []
    )

    # 2. Nominal site train registers a rejected model (cannot be promoted -> 409)
    nom_train = planner_a.post(
        f"/api/v1/ml/sites/{world.site_nominal_id}/models/train",
        headers={"X-CSRF-Token": csrf_a},
        json={"min_samples": 30},
    )
    assert nom_train.status_code == 201
    nom_model = nom_train.json()
    assert nom_model["status"] == "rejected"
    assert nom_model["model_beats_baseline"] is False

    nom_promote = planner_a.post(
        f"/api/v1/ml/sites/{world.site_nominal_id}/models/{nom_model['id']}/promote",
        headers={"X-CSRF-Token": csrf_a},
    )
    assert nom_promote.status_code == 409

    # 3. Rich site: train v1 -> candidate, promote -> active; train & promote v2 -> archives v1
    t1 = planner_a.post(
        f"/api/v1/ml/sites/{world.site_rich_id}/models/train",
        headers={"X-CSRF-Token": csrf_a},
        json={"min_samples": 30},
    )
    assert t1.status_code == 201
    m1 = t1.json()
    assert m1["version_no"] == 1
    assert m1["version_tag"] == "ridge-v1"
    assert m1["status"] == "candidate"
    assert m1["model_beats_baseline"] is True
    assert any(f.startswith("pattern:") for f in m1["feature_names"])

    p1 = planner_a.post(
        f"/api/v1/ml/sites/{world.site_rich_id}/models/{m1['id']}/promote",
        headers={"X-CSRF-Token": csrf_a},
    )
    assert p1.status_code == 200
    assert p1.json()["status"] == "active"

    # RBAC & Cross-tenant isolation checks on registry endpoints
    assert (
        viewer_a.post(
            f"/api/v1/ml/sites/{world.site_rich_id}/models/train",
            headers={"X-CSRF-Token": csrf_v},
            json={"min_samples": 30},
        ).status_code
        == 403
    )
    assert (
        viewer_a.post(
            f"/api/v1/ml/sites/{world.site_rich_id}/models/{m1['id']}/promote",
            headers={"X-CSRF-Token": csrf_v},
        ).status_code
        == 403
    )
    assert (
        viewer_a.post(
            f"/api/v1/ml/sites/{world.site_rich_id}/models/{m1['id']}/archive",
            headers={"X-CSRF-Token": csrf_v},
        ).status_code
        == 403
    )
    assert planner_b.get(f"/api/v1/ml/sites/{world.site_rich_id}/models").status_code == 403
    assert (
        planner_b.post(
            f"/api/v1/ml/sites/{world.site_rich_id}/models/train",
            headers={"X-CSRF-Token": csrf_b},
            json={"min_samples": 30},
        ).status_code
        == 403
    )

    t2 = planner_a.post(
        f"/api/v1/ml/sites/{world.site_rich_id}/models/train",
        headers={"X-CSRF-Token": csrf_a},
        json={"min_samples": 30},
    )
    assert t2.status_code == 201
    m2 = t2.json()
    assert m2["version_no"] == 2
    assert m2["version_tag"] == "ridge-v2"

    p2 = planner_a.post(
        f"/api/v1/ml/sites/{world.site_rich_id}/models/{m2['id']}/promote",
        headers={"X-CSRF-Token": csrf_a},
    )
    assert p2.status_code == 200
    assert p2.json()["status"] == "active"

    listed = planner_a.get(f"/api/v1/ml/sites/{world.site_rich_id}/models").json()
    status_by_ver = {row["version_tag"]: row["status"] for row in listed}
    assert status_by_ver == {"ridge-v2": "active", "ridge-v1": "archived"}

    # Audit trail check
    with pg_factory() as session:
        actions = list(
            session.scalars(
                select(AuditLog.action)
                .where(AuditLog.entity_type == "ml_model_version")
                .order_by(AuditLog.id.asc())
            )
        )
        assert "train" in actions
        assert "promote" in actions

    # predict-duration uses active registered model tag
    pred_active = planner_a.post(
        f"/api/v1/ml/sites/{world.site_rich_id}/predict-duration",
        headers={"X-CSRF-Token": csrf_a},
        json={
            "machine_id": str(world.mach_rich_l01_id),
            "product_id": str(world.prod_id),
            "operation_id": str(world.op_weave_id),
            "quantity": "100",
            "planned_start_utc": datetime(2026, 12, 16, 9, 0, tzinfo=UTC).isoformat(),
        },
    )
    assert pred_active.status_code == 200
    assert pred_active.json()["model_version"] == "ridge-v2"
    assert pred_active.json()["source"] == "ml_ridge_v1"

    # 4. ML -> CP-SAT Optimization Integration on rich site (active ridge-v2)
    horizon_start = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
    horizon_end = datetime(2026, 12, 18, 5, 0, tzinfo=UTC)
    enq_rich = planner_a.post(
        "/api/v1/optimization-runs",
        headers={"X-CSRF-Token": csrf_a},
        json={
            "site_id": str(world.site_rich_id),
            "plan_name": "ML Plan Rich",
            "horizon_start": horizon_start.isoformat(),
            "horizon_end": horizon_end.isoformat(),
            "duration_source": "ml_if_available",
            "max_time_seconds": 10.0,
        },
    )
    assert enq_rich.status_code == 202
    rich_run = enq_rich.json()
    assert rich_run["model_version"] == "ridge-v2"
    assert rich_run["input_snapshot"]["ml_duration"]["effective_mode"] == "ml_duration_model"

    worker_status = execute_optimization_run(pg_factory, uuid.UUID(rich_run["id"]))
    assert worker_status in {"optimal", "feasible"}

    rich_run_done = planner_a.get(f"/api/v1/optimization-runs/{rich_run['id']}").json()
    plan_id = rich_run_done["plan_id"]
    assert plan_id is not None

    sched_resp = planner_a.get(f"/api/v1/plans/{plan_id}/schedule")
    assert sched_resp.status_code == 200
    sched = sched_resp.json()
    ml_sum = sched["ml_prediction_summary"]
    assert ml_sum is not None
    assert ml_sum["effective_mode"] == "ml_duration_model"
    assert ml_sum["model_version_tag"] == "ridge-v2"
    assert ml_sum["uncertainty_half_width_minutes"] > 0

    l01_ops = [a for a in sched["assignments"] if a["machine_code"] == "L01"]
    assert len(l01_ops) >= 1
    assert l01_ops[0]["standard_duration_minutes"] == 100
    assert l01_ops[0]["predicted_duration_minutes"] > 115
    assert l01_ops[0]["duration_minutes"] == l01_ops[0]["predicted_duration_minutes"]
    assert l01_ops[0]["uncertainty_half_width_minutes"] == ml_sum["uncertainty_half_width_minutes"]

    # 5. Small site optimization with ml_if_available -> clean fallback to standard_rates
    enq_small = planner_a.post(
        "/api/v1/optimization-runs",
        headers={"X-CSRF-Token": csrf_a},
        json={
            "site_id": str(world.site_small_id),
            "plan_name": "ML Fallback Plan Small",
            "horizon_start": horizon_start.isoformat(),
            "horizon_end": horizon_end.isoformat(),
            "duration_source": "ml_if_available",
            "max_time_seconds": 10.0,
        },
    )
    assert enq_small.status_code == 202
    small_run = enq_small.json()
    assert small_run["input_snapshot"]["ml_duration"]["effective_mode"] == "standard_rates"
    assert small_run["input_snapshot"]["ml_duration"]["fallback_reason"] is not None
    assert execute_optimization_run(pg_factory, uuid.UUID(small_run["id"])) in {
        "optimal",
        "feasible",
    }
    small_plan_id = planner_a.get(f"/api/v1/optimization-runs/{small_run['id']}").json()["plan_id"]
    small_sched = planner_a.get(f"/api/v1/plans/{small_plan_id}/schedule").json()
    assert small_sched["ml_prediction_summary"]["effective_mode"] == "standard_rates"
    assert small_sched["ml_prediction_summary"]["fallback_reason"] is not None

    # 6. Post-training drift triggers when 3+ much slower actuals arrive after trained_at
    with pg_factory() as session:
        now_ts = datetime.now(UTC)
        for i in range(4):
            s_ts = now_ts + timedelta(minutes=10 + i * 300)
            session.add(
                ProductionActual(
                    order_line_id=world.line_rich_id,
                    machine_id=world.mach_rich_l01_id,
                    operation_id=world.op_weave_id,
                    started_at=s_ts,
                    ended_at=s_ts + timedelta(minutes=260),
                    good_quantity=Decimal(100),
                    scrap_quantity=Decimal(0),
                    downtime_minutes=0,
                    source_type="manual",
                )
            )
        session.commit()

    ev_drift = planner_a.get(
        f"/api/v1/ml/sites/{world.site_rich_id}/duration-readiness?min_samples=30"
    ).json()
    assert ev_drift["active_model_version"] == "ridge-v2"
    assert ev_drift["drift"]["evaluation_window"] == "post_training"
    assert ev_drift["drift"]["status"] == "drift_detected"

    # 7. Archiving active model disables active inference cleanly
    arch_resp = planner_a.post(
        f"/api/v1/ml/sites/{world.site_rich_id}/models/{m2['id']}/archive",
        headers={"X-CSRF-Token": csrf_a},
    )
    assert arch_resp.status_code == 200
    assert arch_resp.json()["status"] == "archived"

    ev_after_arch = planner_a.get(
        f"/api/v1/ml/sites/{world.site_rich_id}/duration-readiness?min_samples=30"
    ).json()
    assert ev_after_arch["active_model_version"] is None
