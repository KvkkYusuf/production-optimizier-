"""Live PostgreSQL 17 integration tests for CSV/XLSX import wizard, idempotency, and tenancy."""

from __future__ import annotations

import io
import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from carpet_planner.api.main import create_app
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.rate_limiter import ScopedRateLimiter
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import (
    AuditLog,
    Company,
    ImportJob,
    Machine,
    OrderLine,
    OrderRow,
    Product,
    Site,
    User,
    UserSite,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "ImportTest!2026"
CSRF_TEST_SECRET = b"import-integration-csrf-secret-32-bytes"


@dataclass
class ImportWorld:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_a2_id: uuid.UUID
    site_b1_id: uuid.UUID


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL import tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _make_xlsx(headers: list[str], rows: list[list[Any]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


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
def world(pg_factory: sessionmaker[Session]) -> ImportWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, import_jobs, order_lines, orders, "
                "products, machines, sessions, user_sites, users, sites, companies "
                "RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="Atlas Hali")
        comp_b = Company(name="Bosphorus Hali")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Tesis A1")
        site_a2 = Site(company_id=comp_a.id, name="Tesis A2")
        site_b1 = Site(company_id=comp_b.id, name="Tesis B1")
        session.add_all([site_a1, site_a2, site_b1])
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
        session.add_all([planner_a, viewer_a, operator_a, planner_b])
        session.flush()

        session.add_all(
            [
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=viewer_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=operator_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id),
            ]
        )
        session.commit()

        return ImportWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_a2_id=site_a2.id,
            site_b1_id=site_b1.id,
        )


def _client(
    pg_factory: sessionmaker[Session],
    *,
    import_limiter: ScopedRateLimiter | None = None,
) -> TestClient:
    app = create_app(
        session_factory=pg_factory,
        auth_settings=AuthSettings(cookie_secure=True, csrf_secret=CSRF_TEST_SECRET),
        import_rate_limiter=import_limiter,
    )
    return TestClient(app, base_url="https://testserver")


def _login(client: TestClient, email: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD_DEFAULT},
    )
    assert resp.status_code == 200
    return str(resp.json()["csrf_token"])


def test_template_download_and_csv_xlsx_import_with_idempotency(
    pg_factory: sessionmaker[Session],
    world: ImportWorld,
) -> None:
    with _client(pg_factory) as client:
        csrf = _login(client, "planner@a.example")

        tpl = client.get("/api/v1/imports/templates/orders")
        assert tpl.status_code == 200
        assert tpl.headers["content-type"].startswith("text/csv")
        assert "order_no,customer_name,product_code" in tpl.text

        # 1. CSV Products preview & commit
        products_csv = (
            "\ufeffproduct_code,name,base_uom,pattern_code,color_code,width_mm,length_mm\n"
            "HALI-01,Anadolu Klasik,m2,KLASIK,KREM,2000,3000\n"
            "HALI-02,Modern Geometrik,m2,MODERN,GRI,1600,2300\n"
        ).encode("utf-8")
        p_prev = client.post(
            "/api/v1/imports/preview",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "products",
                "idempotency_key": "prod-batch-001",
            },
            files={"file": ("products.csv", products_csv, "text/csv")},
            headers={"X-CSRF-Token": csrf},
        )
        assert p_prev.status_code == 200
        assert p_prev.json()["valid_rows"] == 2
        assert p_prev.json()["can_commit"] is True

        p_commit = client.post(
            "/api/v1/imports/commit",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "products",
                "idempotency_key": "prod-batch-001",
            },
            files={"file": ("products.csv", products_csv, "text/csv")},
            headers={"X-CSRF-Token": csrf},
        )
        assert p_commit.status_code == 200
        assert p_commit.json()["inserted_count"] == 2
        assert p_commit.json()["idempotent_replay"] is False

        # 2. XLSX Machines commit
        machines_xlsx = _make_xlsx(
            ["machine_code", "name", "machine_type", "capacity_per_hour", "capacity_uom", "status"],
            [["L-IMP-1", "Imported Loom 1", "loom", 48, "m2", "available"]],
        )
        m_commit = client.post(
            "/api/v1/imports/commit",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "machines",
                "idempotency_key": "mach-batch-001",
            },
            files={
                "file": (
                    "machines.xlsx",
                    machines_xlsx,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert m_commit.status_code == 200
        assert m_commit.json()["inserted_count"] == 1

        # 3. XLSX multi-line Orders commit + Idempotency replay
        orders_xlsx = _make_xlsx(
            [
                "order_no",
                "customer_name",
                "product_code",
                "quantity",
                "uom",
                "order_date",
                "requested_due_at",
                "priority",
            ],
            [
                [
                    "ORD-IMP-1",
                    "Secret Customer Gizli",
                    "HALI-01",
                    120,
                    "m2",
                    "2026-12-16",
                    "2026-12-26T12:00:00Z",
                    1,
                ],
                [
                    "ORD-IMP-1",
                    "Secret Customer Gizli",
                    "HALI-02",
                    80,
                    "m2",
                    "2026-12-16",
                    "2026-12-26T12:00:00Z",
                    1,
                ],
            ],
        )
        o_commit = client.post(
            "/api/v1/imports/commit",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "orders",
                "idempotency_key": "ord-batch-001",
            },
            files={
                "file": (
                    "orders.xlsx",
                    orders_xlsx,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert o_commit.status_code == 200
        assert o_commit.json()["inserted_count"] == 1
        assert o_commit.json()["inserted_lines"] == 2
        assert o_commit.json()["idempotent_replay"] is False

        # Replay with same idempotency_key creates zero duplicates
        o_replay = client.post(
            "/api/v1/imports/commit",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "orders",
                "idempotency_key": "ord-batch-001",
            },
            files={
                "file": (
                    "orders.xlsx",
                    orders_xlsx,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert o_replay.status_code == 200
        assert o_replay.json()["idempotent_replay"] is True
        assert o_replay.json()["inserted_count"] == 0

    with pg_factory() as session:
        prods = list(session.scalars(select(Product).where(Product.company_id == world.comp_a_id)))
        machs = list(session.scalars(select(Machine).where(Machine.site_id == world.site_a1_id)))
        orders = list(session.scalars(select(OrderRow).where(OrderRow.site_id == world.site_a1_id)))
        lines = list(session.scalars(select(OrderLine)))
        jobs = list(session.scalars(select(ImportJob)))
        audits = list(session.scalars(select(AuditLog)))
        assert len(prods) == 2
        assert len(machs) == 1
        assert len(orders) == 1
        assert len(lines) == 2
        assert all(j.status == "committed" for j in jobs)
        # Summary-only audit log never stores raw sheet contents
        assert "Secret Customer Gizli" not in repr([(a.old_values, a.new_values) for a in audits])


def test_atomic_rollback_on_validation_errors_and_security_boundaries(
    pg_factory: sessionmaker[Session],
    world: ImportWorld,
) -> None:
    bad_products_csv = (
        b"product_code,name,base_uom\n"
        b"P-VALID,Good Carpet,m2\n"
        b'P-EVIL,"=SUM(1,2)",m2\n'
    )
    with _client(pg_factory) as client:
        csrf = _login(client, "planner@a.example")

        # Preview flags error row & disables commit
        prev = client.post(
            "/api/v1/imports/preview",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "products",
                "idempotency_key": "rollback-key-001",
            },
            files={"file": ("bad.csv", bad_products_csv, "text/csv")},
            headers={"X-CSRF-Token": csrf},
        )
        assert prev.status_code == 200
        assert prev.json()["valid_rows"] == 1
        assert prev.json()["error_rows"] == 1
        assert prev.json()["can_commit"] is False
        assert prev.json()["errors"][0]["code"] == "FORMULA_INJECTION"

        # Attempting commit fails atomically with 422 and inserts zero rows
        comm = client.post(
            "/api/v1/imports/commit",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "products",
                "idempotency_key": "rollback-key-001",
            },
            files={"file": ("bad.csv", bad_products_csv, "text/csv")},
            headers={"X-CSRF-Token": csrf},
        )
        assert comm.status_code == 422
        assert comm.json()["preview"]["error_rows"] == 1

        # Malicious upload blocked at parser level (400)
        bad_sig = client.post(
            "/api/v1/imports/preview",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "products",
                "idempotency_key": "bad-sig-key-001",
            },
            files={"file": ("evil.xlsx", b"not-a-zip", "application/octet-stream")},
            headers={"X-CSRF-Token": csrf},
        )
        assert bad_sig.status_code == 400
        assert bad_sig.json()["code"] == "INVALID_SIGNATURE"

        # Missing CSRF rejected (403)
        no_csrf = client.post(
            "/api/v1/imports/preview",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "products",
                "idempotency_key": "csrf-miss-001",
            },
            files={"file": ("p.csv", b"product_code,name,base_uom\nP1,N1,m2\n", "text/csv")},
        )
        assert no_csrf.status_code == 403

        # Cross-site (Site A2) & cross-tenant (Site B1) denied (403)
        for forbidden_site in (world.site_a2_id, world.site_b1_id):
            cross = client.post(
                "/api/v1/imports/commit",
                data={
                    "site_id": str(forbidden_site),
                    "entity_type": "products",
                    "idempotency_key": f"cross-{forbidden_site}",
                },
                files={"file": ("p.csv", b"product_code,name,base_uom\nPX,NX,m2\n", "text/csv")},
                headers={"X-CSRF-Token": csrf},
            )
            assert cross.status_code == 403

    with pg_factory() as session:
        assert list(session.scalars(select(Product))) == []

    # Viewer and operator denied (403)
    for role_email in ("viewer@a.example", "operator@a.example"):
        with _client(pg_factory) as role_client:
            role_csrf = _login(role_client, role_email)
            assert role_client.get("/api/v1/imports/templates/products").status_code == 403
            r_prev = role_client.post(
                "/api/v1/imports/preview",
                data={
                    "site_id": str(world.site_a1_id),
                    "entity_type": "products",
                    "idempotency_key": f"role-{role_email}",
                },
                files={"file": ("p.csv", b"product_code,name,base_uom\nP1,N1,m2\n", "text/csv")},
                headers={"X-CSRF-Token": role_csrf},
            )
            assert r_prev.status_code == 403

    # Import rate limiting returns 429 with Retry-After
    tight_limiter = ScopedRateLimiter(max_requests=2, window_seconds=300)
    with _client(pg_factory, import_limiter=tight_limiter) as rl_client:
        rl_csrf = _login(rl_client, "planner@a.example")
        for idx in range(2):
            ok_resp = rl_client.post(
                "/api/v1/imports/preview",
                data={
                    "site_id": str(world.site_a1_id),
                    "entity_type": "products",
                    "idempotency_key": f"rl-key-00{idx}",
                },
                files={"file": ("p.csv", b"product_code,name,base_uom\nP1,N1,m2\n", "text/csv")},
                headers={"X-CSRF-Token": rl_csrf},
            )
            assert ok_resp.status_code == 200
        blocked = rl_client.post(
            "/api/v1/imports/preview",
            data={
                "site_id": str(world.site_a1_id),
                "entity_type": "products",
                "idempotency_key": "rl-key-003",
            },
            files={"file": ("p.csv", b"product_code,name,base_uom\nP1,N1,m2\n", "text/csv")},
            headers={"X-CSRF-Token": rl_csrf},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1
