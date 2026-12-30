"""Live PostgreSQL 17 integration tests for auth, sessions, RBAC, audit, and tenant isolation."""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from argon2 import PasswordHasher, Type
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from carpet_planner.api.main import create_app
from carpet_planner.auth.passwords import hash_password, needs_rehash
from carpet_planner.auth.rate_limiter import LoginRateLimiter
from carpet_planner.auth.service import AuthSettings
from carpet_planner.auth.tokens import hash_token
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import (
    AuditLog,
    Company,
    Machine,
    OrderRow,
    Site,
    User,
    UserSession,
    UserSite,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "CarpetTest!2026"
CSRF_TEST_SECRET = b"integration-test-csrf-secret-32-bytes!!"


@dataclass
class SeedWorld:
    """Seeded multi-tenant dataset across 2 companies and 3 sites."""

    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_a2_id: uuid.UUID
    site_b1_id: uuid.UUID
    machine_a1_id: uuid.UUID
    machine_a2_id: uuid.UUID
    machine_b1_id: uuid.UUID
    order_a1_id: uuid.UUID
    order_a2_id: uuid.UUID
    order_b1_id: uuid.UUID
    users: dict[str, uuid.UUID]


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL auth/tenancy tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture(scope="module")
def pg_session_factory() -> Generator[sessionmaker[Session], None, None]:
    db_url = _require_test_db_url()
    command.upgrade(_alembic_config(db_url), "head")
    engine = create_engine(db_url, pool_pre_ping=True)
    factory = create_session_factory(engine)
    try:
        yield factory
    finally:
        engine.dispose()


def _truncate_auth_tables(session: Session) -> None:
    session.execute(
        text(
            "TRUNCATE TABLE audit_logs, sessions, user_sites, users, "
            "orders, machines, sites, companies RESTART IDENTITY CASCADE"
        )
    )
    session.commit()


@pytest.fixture
def seed_world(pg_session_factory: sessionmaker[Session]) -> SeedWorld:
    with pg_session_factory() as session:
        _truncate_auth_tables(session)

        comp_a = Company(name="Anadolu Hali")
        comp_b = Company(name="Gaziantep Dokuma")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Tesis A1")
        site_a2 = Site(company_id=comp_a.id, name="Tesis A2")
        site_b1 = Site(company_id=comp_b.id, name="Tesis B1")
        session.add_all([site_a1, site_a2, site_b1])
        session.flush()

        pw_hash = hash_password(PASSWORD_DEFAULT)
        admin_a = User(
            company_id=comp_a.id,
            email="admin@a.example",
            password_hash=pw_hash,
            full_name="Admin A",
            role="admin",
        )
        pm_a = User(
            company_id=comp_a.id,
            email="pm@a.example",
            password_hash=pw_hash,
            full_name="PM A",
            role="production_manager",
        )
        planner_a = User(
            company_id=comp_a.id,
            email="planner@a.example",
            password_hash=pw_hash,
            full_name="Planner A",
            role="planner",
        )
        viewer_a = User(
            company_id=comp_a.id,
            email="viewer@a.example",
            password_hash=pw_hash,
            full_name="Viewer A",
            role="viewer",
        )
        operator_a = User(
            company_id=comp_a.id,
            email="operator@a.example",
            password_hash=pw_hash,
            full_name="Operator A",
            role="operator",
        )
        inactive_a = User(
            company_id=comp_a.id,
            email="inactive@a.example",
            password_hash=pw_hash,
            full_name="Inactive A",
            role="planner",
            is_active=False,
        )
        admin_b = User(
            company_id=comp_b.id,
            email="admin@b.example",
            password_hash=pw_hash,
            full_name="Admin B",
            role="admin",
        )
        planner_b = User(
            company_id=comp_b.id,
            email="planner@b.example",
            password_hash=pw_hash,
            full_name="Planner B",
            role="planner",
        )
        session.add_all(
            [admin_a, pm_a, planner_a, viewer_a, operator_a, inactive_a, admin_b, planner_b]
        )
        session.flush()

        session.add_all(
            [
                UserSite(company_id=comp_a.id, user_id=admin_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=admin_a.id, site_id=site_a2.id),
                UserSite(company_id=comp_a.id, user_id=pm_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=viewer_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=operator_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=inactive_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_b.id, user_id=admin_b.id, site_id=site_b1.id),
                UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id),
            ]
        )

        m_a1 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            code="A1-L01",
            name="A1 Loom 1",
            machine_type="loom",
        )
        m_a2 = Machine(
            company_id=comp_a.id,
            site_id=site_a2.id,
            code="A2-L01",
            name="A2 Loom 1",
            machine_type="loom",
        )
        m_b1 = Machine(
            company_id=comp_b.id,
            site_id=site_b1.id,
            code="B1-L01",
            name="B1 Loom 1",
            machine_type="loom",
        )
        session.add_all([m_a1, m_a2, m_b1])

        due = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
        o_a1 = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-A1-001",
            customer_name="Cust A1",
            order_date=date(2026, 12, 16),
            requested_due_at=due,
            priority=2,
        )
        o_a2 = OrderRow(
            company_id=comp_a.id,
            site_id=site_a2.id,
            order_no="ORD-A2-001",
            customer_name="Cust A2",
            order_date=date(2026, 12, 16),
            requested_due_at=due,
            priority=3,
        )
        o_b1 = OrderRow(
            company_id=comp_b.id,
            site_id=site_b1.id,
            order_no="ORD-B1-001",
            customer_name="Cust B1",
            order_date=date(2026, 12, 16),
            requested_due_at=due,
            priority=1,
        )
        session.add_all([o_a1, o_a2, o_b1])
        session.commit()

        return SeedWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_a2_id=site_a2.id,
            site_b1_id=site_b1.id,
            machine_a1_id=m_a1.id,
            machine_a2_id=m_a2.id,
            machine_b1_id=m_b1.id,
            order_a1_id=o_a1.id,
            order_a2_id=o_a2.id,
            order_b1_id=o_b1.id,
            users={
                "admin_a": admin_a.id,
                "pm_a": pm_a.id,
                "planner_a": planner_a.id,
                "viewer_a": viewer_a.id,
                "operator_a": operator_a.id,
                "inactive_a": inactive_a.id,
                "admin_b": admin_b.id,
                "planner_b": planner_b.id,
            },
        )


def _make_client(
    pg_session_factory: sessionmaker[Session],
    *,
    rate_limiter: LoginRateLimiter | None = None,
) -> TestClient:
    app = create_app(
        session_factory=pg_session_factory,
        auth_settings=AuthSettings(cookie_secure=True, csrf_secret=CSRF_TEST_SECRET),
        rate_limiter=rate_limiter,
    )
    return TestClient(app, base_url="https://testserver")


def _login(client: TestClient, email: str, password: str = PASSWORD_DEFAULT) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    csrf_token = resp.json()["csrf_token"]
    assert isinstance(csrf_token, str) and len(csrf_token) == 64
    return csrf_token


def test_login_cookie_flags_hashed_session_and_security_headers(
    pg_session_factory: sessionmaker[Session],
    seed_world: SeedWorld,
) -> None:
    with _make_client(pg_session_factory) as client:
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "planner@a.example", "password": PASSWORD_DEFAULT},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["user"]["email"] == "planner@a.example"
        assert "password_hash" not in body["user"]

        set_cookies = [h.lower() for h in resp.headers.get_list("set-cookie")]
        session_cookie_headers = [h for h in set_cookies if h.startswith("cp_session=")]
        assert len(session_cookie_headers) == 1
        assert "httponly" in session_cookie_headers[0]
        assert "secure" in session_cookie_headers[0]
        assert "samesite=lax" in session_cookie_headers[0]

        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "DENY"
        assert "default-src 'none'" in resp.headers["content-security-policy"]
        assert "strict-transport-security" in resp.headers
        assert resp.headers["cache-control"] == "no-store"

        raw_token = client.cookies.get("cp_session")
        assert raw_token is not None

        with pg_session_factory() as session:
            db_sess = session.scalar(
                select(UserSession).where(UserSession.user_id == seed_world.users["planner_a"])
            )
            assert db_sess is not None
            assert db_sess.token_hash == hash_token(raw_token)
            assert db_sess.token_hash != raw_token
            assert db_sess.revoked_at is None

        me_resp = client.get("/api/v1/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["user"]["company_id"] == str(seed_world.comp_a_id)
        assert me_resp.json()["user"]["site_ids"] == [str(seed_world.site_a1_id)]


def test_generic_login_errors_query_token_rejection_and_rate_limit(
    pg_session_factory: sessionmaker[Session],
    seed_world: SeedWorld,
) -> None:
    limiter = LoginRateLimiter(max_attempts_per_identity=3, max_attempts_per_ip=10, window_seconds=300)
    with _make_client(pg_session_factory, rate_limiter=limiter) as client:
        for email, pw in (
            ("planner@a.example", "wrong-pass"),
            ("unknown@nowhere.example", PASSWORD_DEFAULT),
            ("inactive@a.example", PASSWORD_DEFAULT),
        ):
            r = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
            assert r.status_code == 401
            assert r.json() == {"detail": "Invalid credentials"}

        # Query string token must never authenticate
        with _make_client(pg_session_factory) as clean_client:
            csrf = _login(clean_client, "planner@a.example")
            raw_token = clean_client.cookies.get("cp_session")
            assert raw_token is not None and csrf

            with _make_client(pg_session_factory) as unauth_client:
                q_resp = unauth_client.get(f"/api/v1/me?cp_session={raw_token}")
                assert q_resp.status_code == 401

        # Trigger rate limit (max 3 per identity)
        for _ in range(3):
            fail_resp = client.post(
                "/api/v1/auth/login",
                json={"email": "viewer@a.example", "password": "bad"},
            )
            assert fail_resp.status_code == 401
        blocked = client.post(
            "/api/v1/auth/login",
            json={"email": "viewer@a.example", "password": PASSWORD_DEFAULT},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1


def test_logout_revocation_expired_session_and_argon2_rehash(
    pg_session_factory: sessionmaker[Session],
    seed_world: SeedWorld,
) -> None:
    # Weak hash gets transparently upgraded on login
    weak_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1, type=Type.ID)
    with pg_session_factory() as session:
        user = session.get(User, seed_world.users["planner_a"])
        assert user is not None
        user.password_hash = weak_hasher.hash(PASSWORD_DEFAULT)
        session.commit()

    with _make_client(pg_session_factory) as client:
        csrf = _login(client, "planner@a.example")

        with pg_session_factory() as session:
            upgraded_user = session.get(User, seed_world.users["planner_a"])
            assert upgraded_user is not None
            assert needs_rehash(upgraded_user.password_hash) is False

        # Logout without CSRF fails, with CSRF revokes session
        assert client.post("/api/v1/auth/logout").status_code == 403
        assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "bad"}).status_code == 403
        assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
        assert client.get("/api/v1/me").status_code == 401

        # Expired session row must be rejected
        _login(client, "planner@a.example")
        raw_token = client.cookies.get("cp_session")
        assert raw_token is not None
        with pg_session_factory() as session:
            sess = session.get(UserSession, hash_token(raw_token))
            assert sess is not None
            sess.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            session.commit()
        assert client.get("/api/v1/me").status_code == 401


def test_cross_tenant_and_cross_site_isolation_for_machines_and_orders(
    pg_session_factory: sessionmaker[Session],
    seed_world: SeedWorld,
) -> None:
    with _make_client(pg_session_factory) as client:
        csrf = _login(client, "planner@a.example")

        # Sites: only Site A1 (not A2, not B1)
        sites_resp = client.get("/api/v1/sites")
        assert sites_resp.status_code == 200
        assert [s["id"] for s in sites_resp.json()] == [str(seed_world.site_a1_id)]

        # Machines list, filter, detail
        machines_resp = client.get("/api/v1/machines")
        assert machines_resp.status_code == 200
        assert [m["id"] for m in machines_resp.json()] == [str(seed_world.machine_a1_id)]

        assert client.get(f"/api/v1/machines?site_id={seed_world.site_a2_id}").status_code == 403
        assert client.get(f"/api/v1/machines?site_id={seed_world.site_b1_id}").status_code == 403
        assert client.get(f"/api/v1/machines/{seed_world.machine_a1_id}").status_code == 200
        assert client.get(f"/api/v1/machines/{seed_world.machine_a2_id}").status_code == 404
        assert client.get(f"/api/v1/machines/{seed_world.machine_b1_id}").status_code == 404

        # Machine create: CSRF + Origin + mass assignment + cross-site/tenant rejection
        valid_machine_payload = {
            "site_id": str(seed_world.site_a1_id),
            "code": "A1-L02",
            "name": "A1 Loom 2",
            "machine_type": "loom",
        }
        assert client.post("/api/v1/machines", json=valid_machine_payload).status_code == 403
        assert (
            client.post(
                "/api/v1/machines",
                json=valid_machine_payload,
                headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/machines",
                json={**valid_machine_payload, "company_id": str(seed_world.comp_b_id)},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/machines",
                json={**valid_machine_payload, "site_id": str(seed_world.site_a2_id)},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/machines",
                json={**valid_machine_payload, "site_id": str(seed_world.site_b1_id)},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )

        created_m = client.post(
            "/api/v1/machines",
            json=valid_machine_payload,
            headers={"X-CSRF-Token": csrf},
        )
        assert created_m.status_code == 201
        assert created_m.json()["company_id"] == str(seed_world.comp_a_id)

        # Machine update: allowed in scope, 404 out of scope
        patch_m = client.patch(
            f"/api/v1/machines/{seed_world.machine_a1_id}",
            json={"status": "maintenance"},
            headers={"X-CSRF-Token": csrf},
        )
        assert patch_m.status_code == 200
        assert patch_m.json()["status"] == "maintenance"
        assert (
            client.patch(
                f"/api/v1/machines/{seed_world.machine_a2_id}",
                json={"status": "maintenance"},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/v1/machines/{seed_world.machine_b1_id}",
                json={"status": "maintenance"},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 404
        )

        # Orders list, filter, detail, create, update
        orders_resp = client.get("/api/v1/orders")
        assert orders_resp.status_code == 200
        assert [o["id"] for o in orders_resp.json()] == [str(seed_world.order_a1_id)]
        assert client.get(f"/api/v1/orders?site_id={seed_world.site_a2_id}").status_code == 403
        assert client.get(f"/api/v1/orders?site_id={seed_world.site_b1_id}").status_code == 403
        assert client.get(f"/api/v1/orders/{seed_world.order_a2_id}").status_code == 404
        assert client.get(f"/api/v1/orders/{seed_world.order_b1_id}").status_code == 404

        order_payload = {
            "site_id": str(seed_world.site_a1_id),
            "order_no": "ORD-A1-002",
            "customer_name": "Cust A1 New",
            "order_date": "2026-12-16",
            "requested_due_at": "2026-12-28T12:00:00Z",
            "priority": 1,
        }
        assert (
            client.post(
                "/api/v1/orders",
                json={**order_payload, "site_id": str(seed_world.site_b1_id)},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )
        assert client.post("/api/v1/orders", json=order_payload).status_code == 403
        assert client.post("/api/v1/orders", json=order_payload, headers={
            "X-CSRF-Token": csrf, "Origin": "https://evil.example",
        }).status_code == 403
        created_o = client.post(
            "/api/v1/orders",
            json=order_payload,
            headers={"X-CSRF-Token": csrf},
        )
        assert created_o.status_code == 201
        assert created_o.json()["company_id"] == str(seed_world.comp_a_id)
        page1 = client.get(f"/api/v1/orders?site_id={seed_world.site_a1_id}&limit=1")
        assert page1.status_code == 200 and page1.headers["X-Next-Offset"] == "1"
        page2 = client.get(f"/api/v1/orders?site_id={seed_world.site_a1_id}&limit=1&offset=1")
        assert page2.status_code == 200 and "X-Next-Offset" not in page2.headers
        assert {page1.json()[0]["id"], page2.json()[0]["id"]} == {str(seed_world.order_a1_id), created_o.json()["id"]}
        assert client.get(f"/api/v1/orders?site_id={seed_world.site_b1_id}&limit=1").status_code == 403
        assert client.get("/api/v1/orders?limit=201").status_code == 422
        assert client.get("/api/v1/orders?offset=-1").status_code == 422

        assert client.get(f"/api/v1/orders?site_id={seed_world.site_a1_id}&offset=100").json() == []
        assert client.post("/api/v1/orders", json=order_payload, headers={"X-CSRF-Token": csrf}).status_code == 409

        patch_o = client.patch(
            f"/api/v1/orders/{seed_world.order_a1_id}",
            json={"priority": 4, "status": "in_progress"},
            headers={"X-CSRF-Token": csrf},
        )
        assert patch_o.status_code == 200
        assert patch_o.json()["priority"] == 4
        assert patch_o.json()["row_version"] == 2
        assert (
            client.patch(
                f"/api/v1/orders/{seed_world.order_b1_id}",
                json={"priority": 4},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 404
        )


def test_role_boundaries_and_tenant_scoped_audit_logs(
    pg_session_factory: sessionmaker[Session],
    seed_world: SeedWorld,
) -> None:
    # Viewer & operator boundaries
    with _make_client(pg_session_factory) as viewer_client:
        csrf = _login(viewer_client, "viewer@a.example")
        assert viewer_client.get("/api/v1/machines").status_code == 200
        assert viewer_client.get("/api/v1/orders").status_code == 200
        assert viewer_client.get("/api/v1/audit-logs").status_code == 403
        assert (
            viewer_client.post(
                "/api/v1/machines",
                json={
                    "site_id": str(seed_world.site_a1_id),
                    "code": "X",
                    "name": "X",
                    "machine_type": "loom",
                },
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )
        assert (
            viewer_client.patch(
                f"/api/v1/machines/{seed_world.machine_a1_id}",
                json={"status": "down"},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )
        assert (
            viewer_client.post(
                "/api/v1/orders",
                json={
                    "site_id": str(seed_world.site_a1_id),
                    "order_no": "X",
                    "customer_name": "X",
                    "order_date": "2026-12-16",
                    "requested_due_at": "2026-12-20T12:00:00Z",
                },
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )

    with _make_client(pg_session_factory) as op_client:
        csrf_op = _login(op_client, "operator@a.example")
        assert op_client.get("/api/v1/machines").status_code == 200
        assert op_client.get("/api/v1/audit-logs").status_code == 403
        assert (
            op_client.post(
                "/api/v1/machines",
                json={
                    "site_id": str(seed_world.site_a1_id),
                    "code": "X2",
                    "name": "X2",
                    "machine_type": "loom",
                },
                headers={"X-CSRF-Token": csrf_op},
            ).status_code
            == 403
        )

    # Planner cannot read audit logs; generates mutations for Company A
    with _make_client(pg_session_factory) as planner_a_client:
        csrf_pa = _login(planner_a_client, "planner@a.example")
        assert planner_a_client.get("/api/v1/audit-logs").status_code == 403
        assert (
            planner_a_client.patch(
                f"/api/v1/machines/{seed_world.machine_a1_id}",
                json={"status": "down"},
                headers={"X-CSRF-Token": csrf_pa},
            ).status_code
            == 200
        )

    with _make_client(pg_session_factory) as planner_b_client:
        csrf_pb = _login(planner_b_client, "planner@b.example")
        assert (
            planner_b_client.patch(
                f"/api/v1/machines/{seed_world.machine_b1_id}",
                json={"status": "down"},
                headers={"X-CSRF-Token": csrf_pb},
            ).status_code
            == 200
        )

    # Admin A sees ONLY Company A audit logs; Admin B sees ONLY Company B audit logs
    with _make_client(pg_session_factory) as admin_a_client:
        _login(admin_a_client, "admin@a.example")
        logs_a = admin_a_client.get("/api/v1/audit-logs")
        assert logs_a.status_code == 200
        entries_a = logs_a.json()
        assert len(entries_a) >= 2
        assert all(item["company_id"] == str(seed_world.comp_a_id) for item in entries_a)
        assert any(
            item["entity_type"] == "machine"
            and item["action"] == "update"
            and item["old_values"] == {"status": "available"}
            and item["new_values"] == {"status": "down"}
            for item in entries_a
        )

    with _make_client(pg_session_factory) as admin_b_client:
        _login(admin_b_client, "admin@b.example")
        logs_b = admin_b_client.get("/api/v1/audit-logs")
        assert logs_b.status_code == 200
        entries_b = logs_b.json()
        assert len(entries_b) >= 2
        assert all(item["company_id"] == str(seed_world.comp_b_id) for item in entries_b)

    with pg_session_factory() as session:
        all_audits = list(session.scalars(select(AuditLog)))
        serialized = repr([(a.old_values, a.new_values) for a in all_audits])
        assert PASSWORD_DEFAULT not in serialized
        assert "cp_session" not in serialized
