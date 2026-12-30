"""Live PostgreSQL 17 tests for /health/ready, /api/v1/ops/metrics, and pilot bootstrap CLI."""

from __future__ import annotations

import importlib.util
import os
import sys
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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
from carpet_planner.auth.rbac import Role
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import (
    AuditLog,
    Company,
    OptimizationRun,
    Site,
    User,
    UserSite,
)
from carpet_planner.worker.queue import RecordingOptimizationQueue

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "OpsHardening!2026"
CSRF_TEST_SECRET = b"ops-metrics-csrf-secret-at-least-32!!"


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL ops tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _load_bootstrap_module() -> object:
    path = REPO_ROOT / "scripts" / "bootstrap_pilot_site.py"
    spec = importlib.util.spec_from_file_location("bootstrap_pilot_site_pg", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bootstrap_pilot_site_pg"] = mod
    spec.loader.exec_module(mod)
    return mod


@dataclass
class OpsWorld:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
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
def world(pg_factory: sessionmaker[Session]) -> OpsWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE pilot_feedback_entries, pilot_kpi_baselines, reschedule_events, "
                "ml_model_versions, production_actuals, machine_events, audit_logs, "
                "optimization_runs, plan_assignments, production_plans, order_lines, orders, "
                "setup_transitions, product_operations, machine_capabilities, "
                "machine_calendar_events, machine_shifts, shifts, holidays, machines, "
                "machine_groups, operations, products, sessions, user_sites, users, sites, "
                "companies RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="Ops Comp A")
        comp_b = Company(name="Ops Comp B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Ops Site A1", timezone="Europe/Istanbul")
        site_a2 = Site(company_id=comp_a.id, name="Ops Site A2", timezone="Europe/Istanbul")
        site_b1 = Site(company_id=comp_b.id, name="Ops Site B1", timezone="Europe/Istanbul")
        session.add_all([site_a1, site_a2, site_b1])
        session.flush()

        pw = hash_password(PASSWORD_DEFAULT)
        admin_a = User(
            company_id=comp_a.id,
            email="admin@a.example",
            password_hash=pw,
            full_name="Admin A",
            role="admin",
        )
        pm_a = User(
            company_id=comp_a.id,
            email="pm@a.example",
            password_hash=pw,
            full_name="PM A",
            role="production_manager",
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
        admin_b = User(
            company_id=comp_b.id,
            email="admin@b.example",
            password_hash=pw,
            full_name="Admin B",
            role="admin",
        )
        session.add_all([admin_a, pm_a, planner_a, viewer_a, admin_b])
        session.flush()

        for usr in (admin_a, pm_a, planner_a, viewer_a):
            session.add(UserSite(company_id=comp_a.id, user_id=usr.id, site_id=site_a1.id))
        session.add(UserSite(company_id=comp_b.id, user_id=admin_b.id, site_id=site_b1.id))

        now_utc = datetime.now(UTC)
        session.add_all(
            [
                OptimizationRun(
                    site_id=site_a1.id,
                    requested_by=planner_a.id,
                    solver_name="ortools_cpsat",
                    input_snapshot={},
                    parameters={},
                    status="optimal",
                    runtime_seconds=Decimal("1.250"),
                    completed_at=now_utc,
                ),
                OptimizationRun(
                    site_id=site_a2.id,
                    requested_by=planner_a.id,
                    solver_name="ortools_cpsat",
                    input_snapshot={},
                    parameters={},
                    status="feasible",
                    runtime_seconds=Decimal("3.750"),
                    completed_at=now_utc - timedelta(minutes=2),
                ),
                OptimizationRun(
                    site_id=site_b1.id,
                    requested_by=admin_b.id,
                    solver_name="ortools_cpsat",
                    input_snapshot={},
                    parameters={},
                    status="failed",
                    runtime_seconds=Decimal("9.999"),
                    completed_at=now_utc,
                ),
            ]
        )
        session.commit()
        return OpsWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_b1_id=site_b1.id,
        )


def _make_client(pg_factory: sessionmaker[Session]) -> TestClient:
    settings = AuthSettings(cookie_secure=False, csrf_secret=CSRF_TEST_SECRET)
    return TestClient(create_app(session_factory=pg_factory, auth_settings=settings, optimization_queue=RecordingOptimizationQueue()))


def test_readiness_and_company_scoped_ops_metrics_rbac(
    pg_factory: sessionmaker[Session],
    world: OpsWorld,
) -> None:
    admin_client = _make_client(pg_factory)
    ready = admin_client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {
        "status": "ready",
        "mode": "pilot",
        "database": "ok",
        "redis": "not_checked",
        "version": "0.1.0",
    }

    # Log in Company B admin to create an active session that Company A must NOT count.
    client_b = _make_client(pg_factory)
    assert (
        client_b.post(
            "/api/v1/auth/login",
            json={"email": "admin@b.example", "password": PASSWORD_DEFAULT},
        ).status_code
        == 200
    )

    assert (
        admin_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@a.example", "password": PASSWORD_DEFAULT},
        ).status_code
        == 200
    )
    metrics_resp = admin_client.get("/api/v1/ops/metrics")
    assert metrics_resp.status_code == 200
    assert metrics_resp.headers.get("Cache-Control") == "no-store"
    body = metrics_resp.json()
    assert body["company_id"] == str(world.comp_a_id)
    assert body["active_site_count"] == 2
    assert body["active_session_count"] == 1
    assert body["optimization_runs"]["total_runs"] == 2
    assert body["optimization_runs"]["by_status"] == {"optimal": 1, "feasible": 1}
    assert body["optimization_runs"]["completed_runtime_p50_seconds"] == 2.5

    # Production manager is also granted AUDIT_READ.
    pm_client = _make_client(pg_factory)
    assert (
        pm_client.post(
            "/api/v1/auth/login",
            json={"email": "pm@a.example", "password": PASSWORD_DEFAULT},
        ).status_code
        == 200
    )
    assert pm_client.get("/api/v1/ops/metrics").status_code == 200

    # Planner and viewer lack AUDIT_READ -> 403 Forbidden.
    for denied_email in ("planner@a.example", "viewer@a.example"):
        denied_client = _make_client(pg_factory)
        assert (
            denied_client.post(
                "/api/v1/auth/login",
                json={"email": denied_email, "password": PASSWORD_DEFAULT},
            ).status_code
            == 200
        )
        assert denied_client.get("/api/v1/ops/metrics").status_code == 403


def test_bootstrap_pilot_entities_idempotent_and_dry_run(
    pg_factory: sessionmaker[Session],
    world: OpsWorld,
) -> None:
    _ = world
    bootstrap = _load_bootstrap_module()
    specs = [
        bootstrap.BootstrapUserSpec(  # type: ignore[attr-defined]
            email="pilot-admin@newmill.example",
            full_name="New Mill Admin",
            role=Role.ADMIN,
        ),
        bootstrap.BootstrapUserSpec(  # type: ignore[attr-defined]
            email="pilot-pm@newmill.example",
            full_name="New Mill PM",
            role=Role.PRODUCTION_MANAGER,
        ),
        bootstrap.BootstrapUserSpec(  # type: ignore[attr-defined]
            email="pilot-planner@newmill.example",
            full_name="New Mill Planner",
            role=Role.PLANNER,
        ),
    ]

    with pg_factory() as db:
        dry = bootstrap.bootstrap_pilot_entities(  # type: ignore[attr-defined]
            db,
            company_name="DryRun Mill",
            site_name="DryRun Site",
            timezone="Europe/Istanbul",
            users=specs,
            initial_password="BootstrapPilot!2026",
            dry_run=True,
        )
        assert dry.dry_run is True
        assert dry.created_company is True
        assert dry.created_site is True
        assert len(dry.created_users) == 3

    with pg_factory() as db:
        assert db.scalar(select(Company).where(Company.name == "DryRun Mill")) is None

        first = bootstrap.bootstrap_pilot_entities(  # type: ignore[attr-defined]
            db,
            company_name="Yeni Hali Pilot A.S.",
            site_name="Gaziantep Merkez",
            timezone="Europe/Istanbul",
            users=specs,
            initial_password="BootstrapPilot!2026",
            dry_run=False,
        )
        assert first.created_company is True
        assert first.created_site is True
        assert len(first.created_users) == 3
        assert first.existing_users == ()

    with pg_factory() as db:
        second = bootstrap.bootstrap_pilot_entities(  # type: ignore[attr-defined]
            db,
            company_name="Yeni Hali Pilot A.S.",
            site_name="Gaziantep Merkez",
            timezone="Europe/Istanbul",
            users=specs,
            initial_password="BootstrapPilot!2026",
            dry_run=False,
        )
        assert second.company_id == first.company_id
        assert second.site_id == first.site_id
        assert second.created_company is False
        assert second.created_site is False
        assert second.created_users == ()
        assert len(second.existing_users) == 3

        membership_count = db.scalar(
            select(func.count(UserSite.user_id)).where(UserSite.site_id == first.site_id)
        )
        assert membership_count == 3
        audit_row = db.scalar(
            select(AuditLog).where(
                AuditLog.company_id == first.company_id,
                AuditLog.action == "pilot_bootstrap",
            )
        )
        assert audit_row is not None
        assert "password" not in str(audit_row.new_values).lower()


def test_ops_alerts_reclaim_pilot_feedback_and_kpi_evaluation_pg(
    pg_factory: sessionmaker[Session],
    world: OpsWorld,
) -> None:
    now_utc = datetime.now(UTC)
    with pg_factory() as session:
        planner_a = session.scalar(select(User).where(User.email == "planner@a.example"))
        admin_b = session.scalar(select(User).where(User.email == "admin@b.example"))
        assert planner_a is not None and admin_b is not None

        operator_a = User(
            company_id=world.comp_a_id,
            email="operator@a.example",
            password_hash=hash_password(PASSWORD_DEFAULT),
            full_name="Operator A",
            role="operator",
        )
        session.add(operator_a)
        session.flush()
        session.add(
            UserSite(company_id=world.comp_a_id, user_id=operator_a.id, site_id=world.site_a1_id)
        )

        # Create one stale running run in Company A and one in Company B (to test isolation).
        stale_a = OptimizationRun(
            site_id=world.site_a1_id,
            requested_by=planner_a.id,
            solver_name="ortools_cpsat",
            input_snapshot={},
            parameters={
                "attempt_count": 1,
                "max_attempts": 3,
                "last_attempt_at": (now_utc - timedelta(minutes=30)).isoformat(),
            },
            created_at=now_utc - timedelta(minutes=31),
            status="running",
        )
        stale_b = OptimizationRun(
            site_id=world.site_b1_id,
            requested_by=admin_b.id,
            solver_name="ortools_cpsat",
            input_snapshot={},
            parameters={
                "attempt_count": 1,
                "max_attempts": 3,
                "last_attempt_at": (now_utc - timedelta(minutes=30)).isoformat(),
            },
            created_at=now_utc - timedelta(minutes=31),
            status="running",
        )
        session.add_all([stale_a, stale_b])
        session.commit()
        stale_a_id = stale_a.id
        stale_b_id = stale_b.id

    admin_client = _make_client(pg_factory)
    admin_login = admin_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@a.example", "password": PASSWORD_DEFAULT},
    )
    assert admin_login.status_code == 200
    admin_csrf = admin_login.json()["csrf_token"]

    metrics = admin_client.get("/api/v1/ops/metrics")
    assert metrics.status_code == 200
    m_body = metrics.json()
    assert m_body["stale_running_runs_count"] == 1
    assert any(a["code"] == "STALE_OPTIMIZATION_RUNS" for a in m_body["alerts"])
    assert "checks" in m_body["security_posture"]

    # Planner cannot reclaim stale runs -> 403
    planner_client = _make_client(pg_factory)
    p_login = planner_client.post(
        "/api/v1/auth/login",
        json={"email": "planner@a.example", "password": PASSWORD_DEFAULT},
    )
    assert p_login.status_code == 200
    p_csrf = p_login.json()["csrf_token"]
    assert (
        planner_client.post(
            "/api/v1/ops/reclaim-stale-runs",
            headers={"X-CSRF-Token": p_csrf},
        ).status_code
        == 403
    )

    # Admin reclaims Company A stale run; Company B stale run remains untouched.
    reclaim_resp = admin_client.post(
        "/api/v1/ops/reclaim-stale-runs",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert reclaim_resp.status_code == 200
    assert reclaim_resp.json()["reclaimed_count"] == 1
    assert reclaim_resp.json()["runs"][0]["run_id"] == str(stale_a_id)
    assert reclaim_resp.json()["runs"][0]["new_status"] == "queued"
    assert reclaim_resp.json()["runs"][0]["dispatch_status"] == "sent"

    with pg_factory() as session:
        refreshed_b = session.get(OptimizationRun, stale_b_id)
        assert refreshed_b is not None and refreshed_b.status == "running"

    # Pilot feedback & UAT: operator + production_manager succeed; viewer & cross-tenant fail; secrets rejected.
    op_client = _make_client(pg_factory)
    op_login = op_client.post(
        "/api/v1/auth/login",
        json={"email": "operator@a.example", "password": PASSWORD_DEFAULT},
    )
    assert op_login.status_code == 200
    op_csrf = op_login.json()["csrf_token"]
    fb_op = op_client.post(
        "/api/v1/ops/pilot/feedback",
        json={
            "site_id": str(world.site_a1_id),
            "category": "operator_feedback",
            "workflow_area": "Saha Gerçekleşme",
            "outcome": "approved",
            "rating": 5,
            "summary": "Vardiya iş listesi net ve anlaşılır.",
        },
        headers={"X-CSRF-Token": op_csrf},
    )
    assert fb_op.status_code == 201

    pm_client = _make_client(pg_factory)
    pm_login = pm_client.post(
        "/api/v1/auth/login",
        json={"email": "pm@a.example", "password": PASSWORD_DEFAULT},
    )
    assert pm_login.status_code == 200
    pm_csrf = pm_login.json()["csrf_token"]

    assert (
        pm_client.post(
            "/api/v1/ops/pilot/feedback",
            json={
                "site_id": str(world.site_a1_id),
                "category": "uat_check",
                "workflow_area": "Gantt",
                "outcome": "approved",
                "summary": "Secret leak test",
                "details": {"api_key": "should-be-blocked"},
            },
            headers={"X-CSRF-Token": pm_csrf},
        ).status_code
        == 422
    )
    assert (
        pm_client.post(
            "/api/v1/ops/pilot/feedback",
            json={
                "site_id": str(world.site_b1_id),
                "category": "uat_check",
                "workflow_area": "Gantt",
                "outcome": "approved",
                "summary": "Cross tenant attempt",
            },
            headers={"X-CSRF-Token": pm_csrf},
        ).status_code
        == 403
    )

    fb_pm = pm_client.post(
        "/api/v1/ops/pilot/feedback",
        json={
            "site_id": str(world.site_a1_id),
            "category": "uat_check",
            "workflow_area": "Plan Onayı",
            "outcome": "approved",
            "rating": 5,
            "summary": "Öneri modu ve görev ayrımı doğrulandı.",
        },
        headers={"X-CSRF-Token": pm_csrf},
    )
    assert fb_pm.status_code == 201

    viewer_client = _make_client(pg_factory)
    v_login = viewer_client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@a.example", "password": PASSWORD_DEFAULT},
    )
    assert v_login.status_code == 200
    v_csrf = v_login.json()["csrf_token"]
    assert (
        viewer_client.post(
            "/api/v1/ops/pilot/feedback",
            json={
                "site_id": str(world.site_a1_id),
                "category": "uat_check",
                "workflow_area": "Gantt",
                "outcome": "note",
                "summary": "Viewer cannot write",
            },
            headers={"X-CSRF-Token": v_csrf},
        ).status_code
        == 403
    )

    # KPI baseline + pilot snapshots -> deltas & real factory evaluation flag
    assert (
        op_client.post(
            "/api/v1/ops/pilot/kpi-snapshots",
            json={
                "site_id": str(world.site_a1_id),
                "label": "Op forbidden",
                "period_type": "baseline",
                "data_source": "measured_factory",
                "period_start": (now_utc - timedelta(days=14)).isoformat(),
                "period_end": (now_utc - timedelta(days=7)).isoformat(),
                "measurement_method": "Manual",
            },
            headers={"X-CSRF-Token": op_csrf},
        ).status_code
        == 403
    )

    snap_base = pm_client.post(
        "/api/v1/ops/pilot/kpi-snapshots",
        json={
            "site_id": str(world.site_a1_id),
            "label": "Baz Dönem (2 Hafta)",
            "period_type": "baseline",
            "data_source": "measured_factory",
            "period_start": (now_utc - timedelta(days=14)).isoformat(),
            "period_end": (now_utc - timedelta(days=7)).isoformat(),
            "measurement_method": "ERP + vardiya formu",
            "on_time_delivery_ratio": 0.75,
            "machine_utilization_ratio": 0.70,
            "makespan_minutes": 1500,
            "overtime_minutes": 240,
            "schedule_adherence_ratio": 0.72,
            "scrap_rate_ratio": 0.04,
            "energy_per_unit_kwh": 1.6,
        },
        headers={"X-CSRF-Token": pm_csrf},
    )
    assert snap_base.status_code == 201

    snap_pilot = pm_client.post(
        "/api/v1/ops/pilot/kpi-snapshots",
        json={
            "site_id": str(world.site_a1_id),
            "label": "Pilot Dönem",
            "period_type": "pilot",
            "data_source": "measured_factory",
            "period_start": (now_utc - timedelta(days=7)).isoformat(),
            "period_end": now_utc.isoformat(),
            "measurement_method": "Plan-vs-Actual KPI raporu",
            "on_time_delivery_ratio": 0.90,
            "machine_utilization_ratio": 0.82,
            "makespan_minutes": 1320,
            "overtime_minutes": 120,
            "schedule_adherence_ratio": 0.88,
            "scrap_rate_ratio": 0.025,
            "energy_per_unit_kwh": 1.42,
        },
        headers={"X-CSRF-Token": pm_csrf},
    )
    assert snap_pilot.status_code == 201

    eval_resp = pm_client.get(f"/api/v1/ops/pilot/kpi-evaluation?site_id={world.site_a1_id}")
    assert eval_resp.status_code == 200
    e_body = eval_resp.json()
    assert e_body["is_real_factory_evaluated"] is True
    assert e_body["deltas"]["on_time_delivery_delta"] == 0.15
    assert e_body["deltas"]["makespan_minutes_delta"] == -180

    gov_resp = pm_client.get(f"/api/v1/ops/pilot/governance?site_id={world.site_a1_id}")
    assert gov_resp.status_code == 200
    g_body = gov_resp.json()
    assert g_body["advisory_mode_enforced"] is True
    assert g_body["feedback_count"] == 2
    assert g_body["uat_approved_count"] == 1
    assert g_body["has_measured_baseline"] is True
    assert g_body["has_measured_pilot"] is True
    assert g_body["exit_blockers"] == []

    # Cross-tenant governance / KPI evaluation denied -> 403
    assert (
        pm_client.get(f"/api/v1/ops/pilot/governance?site_id={world.site_b1_id}").status_code == 403
    )
    assert (
        pm_client.get(f"/api/v1/ops/pilot/kpi-evaluation?site_id={world.site_b1_id}").status_code
        == 403
    )
