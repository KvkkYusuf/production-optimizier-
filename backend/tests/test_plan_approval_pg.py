"""Live PostgreSQL 17 integration tests for plan approval, versioning, and single active plan."""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass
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
from carpet_planner.db.models import Company, ProductionPlan, Site, User, UserSite

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "PlanTest!2026"
CSRF_TEST_SECRET = b"plan-integration-csrf-secret-32-bytes!!"


@dataclass
class PlanWorld:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_a2_id: uuid.UUID
    site_b1_id: uuid.UUID


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL plan approval tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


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
def world(pg_factory: sessionmaker[Session]) -> PlanWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, production_plans, sessions, user_sites, "
                "users, sites, companies RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="Selcuklu Hali")
        comp_b = Company(name="Anatolia Carpets")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Site A1")
        site_a2 = Site(company_id=comp_a.id, name="Site A2")
        site_b1 = Site(company_id=comp_b.id, name="Site B1")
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
            full_name="PM A1",
            role="production_manager",
        )
        pm_a2 = User(
            company_id=comp_a.id,
            email="pm2@a.example",
            password_hash=pw,
            full_name="PM A2",
            role="production_manager",
        )
        planner_a = User(
            company_id=comp_a.id,
            email="planner@a.example",
            password_hash=pw,
            full_name="Planner A1",
            role="planner",
        )
        planner_a2 = User(
            company_id=comp_a.id,
            email="planner2@a.example",
            password_hash=pw,
            full_name="Planner A2",
            role="planner",
        )
        viewer_a = User(
            company_id=comp_a.id,
            email="viewer@a.example",
            password_hash=pw,
            full_name="Viewer A1",
            role="viewer",
        )
        admin_b = User(
            company_id=comp_b.id,
            email="admin@b.example",
            password_hash=pw,
            full_name="Admin B",
            role="admin",
        )
        pm_b = User(
            company_id=comp_b.id,
            email="pm@b.example",
            password_hash=pw,
            full_name="PM B1",
            role="production_manager",
        )
        planner_b = User(
            company_id=comp_b.id,
            email="planner@b.example",
            password_hash=pw,
            full_name="Planner B1",
            role="planner",
        )
        session.add_all(
            [admin_a, pm_a, pm_a2, planner_a, planner_a2, viewer_a, admin_b, pm_b, planner_b]
        )
        session.flush()

        session.add_all(
            [
                UserSite(company_id=comp_a.id, user_id=admin_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=admin_a.id, site_id=site_a2.id),
                UserSite(company_id=comp_a.id, user_id=pm_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=pm_a2.id, site_id=site_a2.id),
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=planner_a2.id, site_id=site_a2.id),
                UserSite(company_id=comp_a.id, user_id=viewer_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_b.id, user_id=admin_b.id, site_id=site_b1.id),
                UserSite(company_id=comp_b.id, user_id=pm_b.id, site_id=site_b1.id),
                UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id),
            ]
        )
        session.commit()

        return PlanWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_a2_id=site_a2.id,
            site_b1_id=site_b1.id,
        )


def _client(pg_factory: sessionmaker[Session]) -> TestClient:
    app = create_app(
        session_factory=pg_factory,
        auth_settings=AuthSettings(cookie_secure=True, csrf_secret=CSRF_TEST_SECRET),
    )
    return TestClient(app, base_url="https://testserver")


def _login(client: TestClient, email: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD_DEFAULT},
    )
    assert resp.status_code == 200
    return str(resp.json()["csrf_token"])


def _draft_payload(site_id: uuid.UUID, name: str = "Haftalik Plan") -> dict[str, object]:
    return {
        "site_id": str(site_id),
        "plan_name": name,
        "horizon_start": "2026-12-14T05:00:00Z",
        "horizon_end": "2026-12-21T05:00:00Z",
        "objective_config": {"lateness": 10, "setup": 2},
        "solver_status": "FEASIBLE",
        "objective_value": "1250.5000",
    }


def test_plan_versioning_approval_and_single_active_plan_swap(
    pg_factory: sessionmaker[Session],
    world: PlanWorld,
) -> None:
    with _client(pg_factory) as planner_client:
        p_csrf = _login(planner_client, "planner@a.example")

        # Mass assignment (status in body) rejected
        mass_resp = planner_client.post(
            "/api/v1/plans",
            json={**_draft_payload(world.site_a1_id), "status": "active"},
            headers={"X-CSRF-Token": p_csrf},
        )
        assert mass_resp.status_code == 422

        # Create v1 and v2 drafts -> version_no increments 1 -> 2
        v1_resp = planner_client.post(
            "/api/v1/plans",
            json=_draft_payload(world.site_a1_id),
            headers={"X-CSRF-Token": p_csrf},
        )
        assert v1_resp.status_code == 201
        v1 = v1_resp.json()
        assert v1["version_no"] == 1
        assert v1["status"] == "draft"
        assert v1["row_version"] == 1

        v2_resp = planner_client.post(
            "/api/v1/plans",
            json=_draft_payload(world.site_a1_id),
            headers={"X-CSRF-Token": p_csrf},
        )
        assert v2_resp.status_code == 201
        v2 = v2_resp.json()
        assert v2["version_no"] == 2
        assert v2["status"] == "draft"

        # Planner cannot approve or activate (separation of duties)
        assert (
            planner_client.post(
                f"/api/v1/plans/{v1['id']}/approve",
                json={"expected_row_version": 1},
                headers={"X-CSRF-Token": p_csrf},
            ).status_code
            == 403
        )
        assert (
            planner_client.post(
                f"/api/v1/plans/{v1['id']}/activate",
                json={"expected_row_version": 1},
                headers={"X-CSRF-Token": p_csrf},
            ).status_code
            == 403
        )

    with _client(pg_factory) as pm_client:
        pm_csrf = _login(pm_client, "pm@a.example")

        # PM cannot create drafts
        assert (
            pm_client.post(
                "/api/v1/plans",
                json=_draft_payload(world.site_a1_id),
                headers={"X-CSRF-Token": pm_csrf},
            ).status_code
            == 403
        )

        # Unapproved draft cannot be activated (FR-09)
        assert (
            pm_client.post(
                f"/api/v1/plans/{v1['id']}/activate",
                json={"expected_row_version": 1},
                headers={"X-CSRF-Token": pm_csrf},
            ).status_code
            == 409
        )

        # Approve v1 (row_version 1 -> 2), then stale version rejected
        app_v1 = pm_client.post(
            f"/api/v1/plans/{v1['id']}/approve",
            json={"expected_row_version": 1},
            headers={"X-CSRF-Token": pm_csrf},
        )
        assert app_v1.status_code == 200
        assert app_v1.json()["status"] == "approved"
        assert app_v1.json()["row_version"] == 2
        assert app_v1.json()["approved_by"] is not None
        assert app_v1.json()["approved_at"] is not None

        stale = pm_client.post(
            f"/api/v1/plans/{v1['id']}/activate",
            json={"expected_row_version": 1},
            headers={"X-CSRF-Token": pm_csrf},
        )
        assert stale.status_code == 409

        # Activate v1
        act_v1 = pm_client.post(
            f"/api/v1/plans/{v1['id']}/activate",
            json={"expected_row_version": 2},
            headers={"X-CSRF-Token": pm_csrf},
        )
        assert act_v1.status_code == 200
        assert act_v1.json()["plan"]["status"] == "active"
        assert act_v1.json()["plan"]["row_version"] == 3
        assert act_v1.json()["superseded_plan_id"] is None

        active_now = pm_client.get(f"/api/v1/plans/active?site_id={world.site_a1_id}")
        assert active_now.status_code == 200
        assert active_now.json()["id"] == v1["id"]

        # Approve and activate v2 -> v1 automatically superseded, only v2 active on Site A1
        app_v2 = pm_client.post(
            f"/api/v1/plans/{v2['id']}/approve",
            json={"expected_row_version": 1},
            headers={"X-CSRF-Token": pm_csrf},
        )
        assert app_v2.status_code == 200

        act_v2 = pm_client.post(
            f"/api/v1/plans/{v2['id']}/activate",
            json={"expected_row_version": 2},
            headers={"X-CSRF-Token": pm_csrf},
        )
        assert act_v2.status_code == 200
        assert act_v2.json()["plan"]["status"] == "active"
        assert act_v2.json()["superseded_plan_id"] == v1["id"]

        v1_after = pm_client.get(f"/api/v1/plans/{v1['id']}")
        assert v1_after.status_code == 200
        assert v1_after.json()["status"] == "superseded"
        assert v1_after.json()["row_version"] == 4

        active_after = pm_client.get(f"/api/v1/plans/active?site_id={world.site_a1_id}")
        assert active_after.status_code == 200
        assert active_after.json()["id"] == v2["id"]

        # Re-activating superseded v1 & archiving active v2 are forbidden (409)
        assert (
            pm_client.post(
                f"/api/v1/plans/{v1['id']}/activate",
                json={"expected_row_version": 4},
                headers={"X-CSRF-Token": pm_csrf},
            ).status_code
            == 409
        )
        assert (
            pm_client.post(
                f"/api/v1/plans/{v2['id']}/archive",
                json={"expected_row_version": 3},
                headers={"X-CSRF-Token": pm_csrf},
            ).status_code
            == 409
        )

        # Superseded v1 can be archived cleanly
        arch_v1 = pm_client.post(
            f"/api/v1/plans/{v1['id']}/archive",
            json={"expected_row_version": 4},
            headers={"X-CSRF-Token": pm_csrf},
        )
        assert arch_v1.status_code == 200
        assert arch_v1.json()["status"] == "archived"

    with pg_factory() as session:
        active_rows = list(
            session.scalars(
                select(ProductionPlan).where(
                    ProductionPlan.site_id == world.site_a1_id,
                    ProductionPlan.status == "active",
                )
            )
        )
        assert len(active_rows) == 1
        assert str(active_rows[0].id) == v2["id"]


def test_site_independence_cross_tenant_isolation_and_audit_trail(
    pg_factory: sessionmaker[Session],
    world: PlanWorld,
) -> None:
    # Create & activate active plan on Site A1, Site A2, and Site B1 independently
    site_configs = [
        ("planner@a.example", "pm@a.example", world.site_a1_id),
        ("planner2@a.example", "pm2@a.example", world.site_a2_id),
        ("planner@b.example", "pm@b.example", world.site_b1_id),
    ]
    created_ids: dict[uuid.UUID, str] = {}
    for planner_email, pm_email, site_id in site_configs:
        with _client(pg_factory) as pc:
            p_csrf = _login(pc, planner_email)
            draft = pc.post(
                "/api/v1/plans",
                json=_draft_payload(site_id),
                headers={"X-CSRF-Token": p_csrf},
            )
            assert draft.status_code == 201
            plan_id = str(draft.json()["id"])
            created_ids[site_id] = plan_id

        with _client(pg_factory) as mc:
            m_csrf = _login(mc, pm_email)
            assert (
                mc.post(
                    f"/api/v1/plans/{plan_id}/approve",
                    json={"expected_row_version": 1},
                    headers={"X-CSRF-Token": m_csrf},
                ).status_code
                == 200
            )
            assert (
                mc.post(
                    f"/api/v1/plans/{plan_id}/activate",
                    json={"expected_row_version": 2},
                    headers={"X-CSRF-Token": m_csrf},
                ).status_code
                == 200
            )

    # Site A1 planner/PM isolation checks against Site A2 and Site B1
    with _client(pg_factory) as a1_pm:
        a1_csrf = _login(a1_pm, "pm@a.example")
        listed = a1_pm.get("/api/v1/plans")
        assert listed.status_code == 200
        assert [p["id"] for p in listed.json()] == [created_ids[world.site_a1_id]]

        for other_site in (world.site_a2_id, world.site_b1_id):
            other_plan_id = created_ids[other_site]
            assert a1_pm.get(f"/api/v1/plans?site_id={other_site}").status_code == 403
            assert a1_pm.get(f"/api/v1/plans/active?site_id={other_site}").status_code == 403
            assert a1_pm.get(f"/api/v1/plans/{other_plan_id}").status_code == 404
            assert (
                a1_pm.post(
                    f"/api/v1/plans/{other_plan_id}/approve",
                    json={"expected_row_version": 1},
                    headers={"X-CSRF-Token": a1_csrf},
                ).status_code
                == 404
            )
            assert (
                a1_pm.post(
                    f"/api/v1/plans/{other_plan_id}/activate",
                    json={"expected_row_version": 2},
                    headers={"X-CSRF-Token": a1_csrf},
                ).status_code
                == 404
            )

        # Missing CSRF rejected
        assert (
            a1_pm.post(
                f"/api/v1/plans/{created_ids[world.site_a1_id]}/archive",
                json={"expected_row_version": 3},
            ).status_code
            == 403
        )

    # Admin A vs Admin B audit isolation
    with _client(pg_factory) as admin_a:
        _login(admin_a, "admin@a.example")
        logs_a = admin_a.get("/api/v1/audit-logs").json()
        assert all(row["company_id"] == str(world.comp_a_id) for row in logs_a)
        plan_actions = {
            row["action"] for row in logs_a if row["entity_type"] == "production_plan"
        }
        assert {"create_draft", "approve", "activate", "access_denied"}.issubset(plan_actions)
        assert all(row["entity_id"] != created_ids[world.site_b1_id] for row in logs_a)

    with _client(pg_factory) as admin_b:
        _login(admin_b, "admin@b.example")
        logs_b = admin_b.get("/api/v1/audit-logs").json()
        assert all(row["company_id"] == str(world.comp_b_id) for row in logs_b)
        assert all(row["entity_id"] != created_ids[world.site_a1_id] for row in logs_b)
