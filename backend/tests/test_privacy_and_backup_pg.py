"""Live PostgreSQL 17 integration tests for KVKK session retention and PII anonymization."""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from carpet_planner.audit.retention import (
    anonymize_completed_order_customer,
    anonymize_user_pii,
    purge_expired_sessions,
)
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.rbac import AuthorizationError, Principal, Role
from carpet_planner.auth.service import resolve_session_principal
from carpet_planner.auth.tokens import generate_session_token, hash_token
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import (
    AuditLog,
    Company,
    OrderRow,
    Site,
    User,
    UserSession,
    UserSite,
)
from carpet_planner.tenancy.service import NotFoundError

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "PrivacyTest!2026"


@dataclass
class PrivacyWorld:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_b1_id: uuid.UUID
    admin_a_id: uuid.UUID
    planner_a_id: uuid.UUID
    viewer_a_id: uuid.UUID
    planner_b_id: uuid.UUID
    planner_a_raw_token: str
    expired_a_token_hash: str
    revoked_a_token_hash: str
    expired_b_token_hash: str
    open_order_a1_id: uuid.UUID
    completed_order_a1_id: uuid.UUID
    completed_order_b1_id: uuid.UUID


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL privacy tests.")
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
def world(pg_factory: sessionmaker[Session]) -> PrivacyWorld:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, sessions, orders, user_sites, "
                "users, sites, companies RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="KVKK A")
        comp_b = Company(name="KVKK B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Site A1")
        site_b1 = Site(company_id=comp_b.id, name="Site B1")
        session.add_all([site_a1, site_b1])
        session.flush()

        pw = hash_password(PASSWORD_DEFAULT)
        admin_a = User(
            company_id=comp_a.id,
            email="admin@a.example",
            password_hash=pw,
            full_name="Admin A",
            role="admin",
        )
        planner_a = User(
            company_id=comp_a.id,
            email="ahmet.yilmaz@a.example",
            password_hash=pw,
            full_name="Ahmet Yilmaz",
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
        session.add_all([admin_a, planner_a, viewer_a, planner_b])
        session.flush()

        session.add_all(
            [
                UserSite(company_id=comp_a.id, user_id=admin_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=viewer_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id),
            ]
        )

        active_raw = generate_session_token()
        active_hash = hash_token(active_raw)
        expired_a_hash = hash_token("expired-a-tok")
        revoked_a_hash = hash_token("revoked-a-tok")
        expired_b_hash = hash_token("expired-b-tok")
        session.add_all(
            [
                UserSession(
                    token_hash=active_hash,
                    user_id=planner_a.id,
                    expires_at=now + timedelta(hours=8),
                ),
                UserSession(
                    token_hash=expired_a_hash,
                    user_id=planner_a.id,
                    expires_at=now - timedelta(days=45),
                ),
                UserSession(
                    token_hash=revoked_a_hash,
                    user_id=viewer_a.id,
                    expires_at=now + timedelta(days=5),
                    revoked_at=now - timedelta(days=40),
                ),
                UserSession(
                    token_hash=expired_b_hash,
                    user_id=planner_b.id,
                    expires_at=now - timedelta(days=60),
                ),
            ]
        )

        open_o = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-OPEN-1",
            customer_name="Acik Musteri AS",
            order_date=date(2026, 12, 16),
            requested_due_at=now + timedelta(days=5),
            status="open",
        )
        done_o = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-DONE-1",
            customer_name="Kapali Ozel Musteri Ltd",
            order_date=date(2026, 11, 1),
            requested_due_at=now - timedelta(days=10),
            status="completed",
        )
        done_b = OrderRow(
            company_id=comp_b.id,
            site_id=site_b1.id,
            order_no="ORD-B-DONE-1",
            customer_name="CompB Musteri",
            order_date=date(2026, 11, 1),
            requested_due_at=now - timedelta(days=10),
            status="completed",
        )
        session.add_all([open_o, done_o, done_b])
        session.commit()

        return PrivacyWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_b1_id=site_b1.id,
            admin_a_id=admin_a.id,
            planner_a_id=planner_a.id,
            viewer_a_id=viewer_a.id,
            planner_b_id=planner_b.id,
            planner_a_raw_token=active_raw,
            expired_a_token_hash=expired_a_hash,
            revoked_a_token_hash=revoked_a_hash,
            expired_b_token_hash=expired_b_hash,
            open_order_a1_id=open_o.id,
            completed_order_a1_id=done_o.id,
            completed_order_b1_id=done_b.id,
        )


def _principal_for(
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    site_id: uuid.UUID,
    role: Role,
) -> Principal:
    return Principal(
        user_id=user_id,
        company_id=company_id,
        email=f"{role}@example.com",
        full_name=f"{role} user",
        role=role,
        allowed_site_ids=frozenset({site_id}),
        session_token_hash="test-session-hash",
    )


def test_kvkk_retention_purge_scoped_by_company_and_role(
    pg_factory: sessionmaker[Session],
    world: PrivacyWorld,
) -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    admin_a = _principal_for(world.admin_a_id, world.comp_a_id, world.site_a1_id, Role.ADMIN)
    planner_a = _principal_for(world.planner_a_id, world.comp_a_id, world.site_a1_id, Role.PLANNER)

    with pg_factory() as session:
        with pytest.raises(AuthorizationError):
            purge_expired_sessions(session, principal=planner_a, retention_days=30, now=now)

        res = purge_expired_sessions(session, principal=admin_a, retention_days=30, now=now)
        assert res.purged_sessions == 2

        remaining_hashes = set(session.scalars(select(UserSession.token_hash)))
        assert hash_token(world.planner_a_raw_token) in remaining_hashes
        assert world.expired_a_token_hash not in remaining_hashes
        assert world.revoked_a_token_hash not in remaining_hashes
        # Company B's expired session untouched
        assert world.expired_b_token_hash in remaining_hashes


def test_kvkk_user_and_order_anonymization_revokes_access_without_leaking_pii(
    pg_factory: sessionmaker[Session],
    world: PrivacyWorld,
) -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    admin_a = _principal_for(world.admin_a_id, world.comp_a_id, world.site_a1_id, Role.ADMIN)
    planner_a = _principal_for(world.planner_a_id, world.comp_a_id, world.site_a1_id, Role.PLANNER)

    with pg_factory() as session:
        assert (
            resolve_session_principal(session, raw_token=world.planner_a_raw_token, now=now)
            is not None
        )

        # Authorization & guard errors
        with pytest.raises(AuthorizationError):
            anonymize_user_pii(session, principal=planner_a, target_user_id=world.viewer_a_id)
        with pytest.raises(ValueError, match="own active admin"):
            anonymize_user_pii(session, principal=admin_a, target_user_id=world.admin_a_id)
        with pytest.raises(NotFoundError):
            anonymize_user_pii(session, principal=admin_a, target_user_id=world.planner_b_id)

        # Anonymize Company A planner
        anon_user = anonymize_user_pii(
            session, principal=admin_a, target_user_id=world.planner_a_id, now=now
        )
        assert anon_user.is_active is False
        assert anon_user.email.endswith("@redacted.invalid")
        assert anon_user.full_name == "Anonymized User"
        assert (
            resolve_session_principal(session, raw_token=world.planner_a_raw_token, now=now)
            is None
        )

        # Completed order customer anonymization
        with pytest.raises(AuthorizationError):
            anonymize_completed_order_customer(
                session, principal=planner_a, order_id=world.completed_order_a1_id
            )
        with pytest.raises(ValueError, match="completed or cancelled"):
            anonymize_completed_order_customer(
                session, principal=admin_a, order_id=world.open_order_a1_id
            )
        with pytest.raises(NotFoundError):
            anonymize_completed_order_customer(
                session, principal=admin_a, order_id=world.completed_order_b1_id
            )

        anon_order = anonymize_completed_order_customer(
            session, principal=admin_a, order_id=world.completed_order_a1_id
        )
        assert anon_order.customer_name.startswith("ANON-")
        assert anon_order.row_version == 2

        audits = list(session.scalars(select(AuditLog)))
        serialized = repr([(a.old_values, a.new_values) for a in audits])
        assert "ahmet.yilmaz@a.example" not in serialized
        assert "Ahmet Yilmaz" not in serialized
        assert "Kapali Ozel Musteri Ltd" not in serialized
