"""Live PostgreSQL 17 integration tests for Phase 5 plan schedule view, comparison, restore, and CSV."""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, date, datetime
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
    MachineGroup,
    Operation,
    OrderLine,
    OrderRow,
    PlanAssignment,
    Product,
    ProductionPlan,
    ProductOperation,
    Site,
    User,
    UserSite,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "Phase5Test!2026"
CSRF_TEST_SECRET = b"phase5-integration-csrf-secret-32-bytes!"


@dataclass
class Phase5World:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_b1_id: uuid.UUID
    active_plan_id: uuid.UUID
    draft_plan_id: uuid.UUID
    superseded_plan_id: uuid.UUID


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL Phase 5 tests.")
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
def world(pg_factory: sessionmaker[Session]) -> Phase5World:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, plan_assignments, production_plans, "
                "order_lines, orders, product_operations, products, operations, "
                "machines, machine_groups, sessions, user_sites, users, sites, companies "
                "RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="Gaziantep Halı A.Ş.")
        comp_b = Company(name="Başka Halı A.Ş.")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Gaziantep 1", timezone="Europe/Istanbul")
        site_b1 = Site(company_id=comp_b.id, name="Bursa 1", timezone="Europe/Istanbul")
        session.add_all([site_a1, site_b1])
        session.flush()

        pw = hash_password(PASSWORD_DEFAULT)
        planner_a = User(
            company_id=comp_a.id,
            email="planner@a.example",
            password_hash=pw,
            full_name="Ahmet Planlamacı",
            role="planner",
        )
        pm_a = User(
            company_id=comp_a.id,
            email="pm@a.example",
            password_hash=pw,
            full_name="Mehmet Müdür",
            role="production_manager",
        )
        planner_b = User(
            company_id=comp_b.id,
            email="planner@b.example",
            password_hash=pw,
            full_name="Diğer Planlamacı",
            role="planner",
        )
        session.add_all([planner_a, pm_a, planner_b])
        session.flush()

        session.add_all(
            [
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=pm_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id),
            ]
        )

        mg = MachineGroup(site_id=site_a1.id, code="DOKUMA")
        session.add(mg)
        session.flush()

        m1 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            group_id=mg.id,
            code="L01",
            name="Dokuma Tezgah 1",
            machine_type="DOKUMA",
        )
        m2 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            group_id=mg.id,
            code="L02",
            name="Dokuma Tezgah 2",
            machine_type="DOKUMA",
        )
        session.add_all([m1, m2])

        op_weave = Operation(company_id=comp_a.id, code="WEAVE", name="Dokuma")
        prod = Product(company_id=comp_a.id, code="HALI-50", name="Yün Halı", base_uom="m2")
        session.add_all([op_weave, prod])
        session.flush()

        prod_op = ProductOperation(
            product_id=prod.id,
            operation_id=op_weave.id,
            sequence_no=1,
            machine_group_code="DOKUMA",
            standard_rate_per_hour=Decimal("60.0000"),
            rate_uom="m2",
        )
        session.add(prod_op)
        session.flush()

        order = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="SIP-501",
            customer_name="=CMD('calc')",
            order_date=date(2026, 12, 14),
            requested_due_at=datetime(2026, 12, 14, 10, 0, tzinfo=UTC),
            priority=2,
            status="open",
        )
        session.add(order)
        session.flush()

        line = OrderLine(
            order_id=order.id,
            line_no=1,
            product_id=prod.id,
            quantity=Decimal("100.0000"),
        )
        session.add(line)
        session.flush()

        h_start = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
        h_end = datetime(2026, 12, 21, 5, 0, tzinfo=UTC)

        active_plan = ProductionPlan(
            site_id=site_a1.id,
            plan_name="Haftalık Plan",
            version_no=2,
            horizon_start=h_start,
            horizon_end=h_end,
            status="active",
            row_version=3,
            objective_config={"objective_mode": "tardiness_first"},
            solver_status="OPTIMAL",
            objective_value=Decimal("500.0000"),
            created_by=planner_a.id,
            approved_by=pm_a.id,
            approved_at=datetime(2026, 12, 14, 4, 30, tzinfo=UTC),
        )
        draft_plan = ProductionPlan(
            site_id=site_a1.id,
            plan_name="Haftalık Plan",
            version_no=3,
            horizon_start=h_start,
            horizon_end=h_end,
            status="draft",
            row_version=1,
            objective_config={"objective_mode": "balanced"},
            solver_status="FEASIBLE",
            objective_value=Decimal("420.0000"),
            created_by=planner_a.id,
        )
        superseded_plan = ProductionPlan(
            site_id=site_a1.id,
            plan_name="Haftalık Plan",
            version_no=1,
            horizon_start=h_start,
            horizon_end=h_end,
            status="superseded",
            row_version=4,
            objective_config={},
            solver_status="OPTIMAL",
            objective_value=Decimal("600.0000"),
            created_by=planner_a.id,
            approved_by=pm_a.id,
            approved_at=datetime(2026, 12, 13, 18, 0, tzinfo=UTC),
        )
        session.add_all([active_plan, draft_plan, superseded_plan])
        session.flush()

        session.add_all(
            [
                # Active plan: late by 60 min (ends 11:00 vs due 10:00), setup 30 min on L01
                PlanAssignment(
                    plan_id=active_plan.id,
                    order_line_id=line.id,
                    product_operation_id=prod_op.id,
                    machine_id=m1.id,
                    assigned_quantity=Decimal("100.0000"),
                    starts_at=datetime(2026, 12, 14, 7, 0, tzinfo=UTC),
                    ends_at=datetime(2026, 12, 14, 11, 0, tzinfo=UTC),
                    setup_minutes=30,
                    status="released",
                ),
                # Draft plan: moved to L02, ends 09:00 (on time), setup 15 min
                PlanAssignment(
                    plan_id=draft_plan.id,
                    order_line_id=line.id,
                    product_operation_id=prod_op.id,
                    machine_id=m2.id,
                    assigned_quantity=Decimal("100.0000"),
                    starts_at=datetime(2026, 12, 14, 6, 0, tzinfo=UTC),
                    ends_at=datetime(2026, 12, 14, 9, 0, tzinfo=UTC),
                    setup_minutes=15,
                    status="planned",
                ),
                # Superseded v1 plan: L01, 08:00 - 12:00
                PlanAssignment(
                    plan_id=superseded_plan.id,
                    order_line_id=line.id,
                    product_operation_id=prod_op.id,
                    machine_id=m1.id,
                    assigned_quantity=Decimal("100.0000"),
                    starts_at=datetime(2026, 12, 14, 8, 0, tzinfo=UTC),
                    ends_at=datetime(2026, 12, 14, 12, 0, tzinfo=UTC),
                    setup_minutes=40,
                    status="completed",
                ),
            ]
        )
        session.commit()
        return Phase5World(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_b1_id=site_b1.id,
            active_plan_id=active_plan.id,
            draft_plan_id=draft_plan.id,
            superseded_plan_id=superseded_plan.id,
        )


def _client(pg_factory: sessionmaker[Session]) -> TestClient:
    settings = AuthSettings(
        csrf_secret=CSRF_TEST_SECRET,
        cookie_secure=True,
    )
    app = create_app(session_factory=pg_factory, auth_settings=settings)
    return TestClient(app, base_url="https://testserver")


def _login(client: TestClient, email: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD_DEFAULT},
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["csrf_token"])


def test_plan_schedule_view_compare_csv_and_cross_tenant_isolation(
    pg_factory: sessionmaker[Session],
    world: Phase5World,
) -> None:
    client_a = _client(pg_factory)
    _login(client_a, "planner@a.example")

    # Enriched schedule view for active plan
    sched_resp = client_a.get(f"/api/v1/plans/{world.active_plan_id}/schedule")
    assert sched_resp.status_code == 200, sched_resp.text
    sched = sched_resp.json()
    assert sched["plan"]["created_by_name"] == "Ahmet Planlamacı"
    assert sched["plan"]["approved_by_name"] == "Mehmet Müdür"
    assert sched["kpis"]["late_orders_count"] == 1
    assert sched["kpis"]["total_tardiness_minutes"] == 60
    assert sched["assignments"][0]["order_no"] == "SIP-501"
    assert sched["assignments"][0]["machine_code"] == "L01"
    assert sched["assignments"][0]["is_late"] is True
    assert len(sched["constraints_applied"]) >= 4

    # Compare draft v3 against active v2
    comp_resp = client_a.get(f"/api/v1/plans/{world.draft_plan_id}/compare")
    assert comp_resp.status_code == 200, comp_resp.text
    comp = comp_resp.json()
    assert comp["baseline_plan"]["id"] == str(world.active_plan_id)
    assert comp["kpi_delta"]["late_orders_delta"] == -1
    assert comp["kpi_delta"]["total_tardiness_minutes_delta"] == -60
    assert comp["kpi_delta"]["total_setup_minutes_delta"] == -15
    assert comp["changed_count"] == 1
    assert comp["diffs"][0]["change_type"] == "machine_changed"
    assert comp["diffs"][0]["baseline_machine_code"] == "L01"
    assert comp["diffs"][0]["candidate_machine_code"] == "L02"

    # CSV export includes UTF-8 BOM and formula neutralization on customer name
    csv_resp = client_a.get(f"/api/v1/plans/{world.active_plan_id}/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    body = csv_resp.content.decode("utf-8")
    assert body.startswith("\ufeff")
    assert "'=CMD('calc')" in body

    # Cross-tenant isolation (tenant B gets 404)
    client_b = _client(pg_factory)
    _login(client_b, "planner@b.example")
    assert client_b.get(f"/api/v1/plans/{world.active_plan_id}/schedule").status_code == 404
    assert client_b.get(f"/api/v1/plans/{world.active_plan_id}/export.csv").status_code == 404


def test_restore_superseded_plan_creates_new_draft_with_assignments_and_audit(
    pg_factory: sessionmaker[Session],
    world: Phase5World,
) -> None:
    client = _client(pg_factory)
    csrf = _login(client, "planner@a.example")

    # Cannot restore a plan that is already draft -> 409
    bad_resp = client.post(
        f"/api/v1/plans/{world.draft_plan_id}/restore-draft",
        json={},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_resp.status_code == 409

    # Restore superseded v1 -> new draft v4
    ok_resp = client.post(
        f"/api/v1/plans/{world.superseded_plan_id}/restore-draft",
        json={},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok_resp.status_code == 201, ok_resp.text
    restored = ok_resp.json()
    assert restored["status"] == "draft"
    assert restored["version_no"] == 4
    assert restored["approved_by"] is None
    assert restored["objective_config"]["restored_from_version_no"] == 1

    # Copied assignments exist as planned, and audit log recorded restore_draft
    with pg_factory() as session:
        rows = list(
            session.scalars(
                select(PlanAssignment).where(
                    PlanAssignment.plan_id == uuid.UUID(restored["id"])
                )
            )
        )
        assert len(rows) == 1
        assert rows[0].status == "planned"
        assert rows[0].setup_minutes == 40

        audit = session.scalar(
            select(AuditLog).where(
                AuditLog.entity_type == "production_plan",
                AuditLog.entity_id == uuid.UUID(restored["id"]),
                AuditLog.action == "restore_draft",
            )
        )
        assert audit is not None
