"""Live PostgreSQL 17 tests for Phase 6 / S5.3 execution feedback, worklist, and KPIs."""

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

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "ExecFeedback!2026"
CSRF_TEST_SECRET = b"execution-feedback-csrf-secret-32b!!"


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL execution tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@dataclass
class ExecutionWorld:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_b1_id: uuid.UUID
    active_plan_a_id: uuid.UUID
    draft_plan_a_id: uuid.UUID
    asgn_a1_weave_id: uuid.UUID
    asgn_a1_finish_id: uuid.UUID
    asgn_a_draft_id: uuid.UUID
    order_line_a1_id: uuid.UUID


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
def world(pg_factory: sessionmaker[Session]) -> ExecutionWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, production_actuals, optimization_runs, "
                "plan_assignments, production_plans, order_lines, orders, setup_transitions, "
                "product_operations, machine_capabilities, machine_calendar_events, "
                "machine_shifts, shifts, holidays, machines, machine_groups, "
                "operations, products, sessions, user_sites, users, sites, companies "
                "RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="Exec Comp A")
        comp_b = Company(name="Exec Comp B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Exec Site A1", timezone="Europe/Istanbul")
        site_b1 = Site(company_id=comp_b.id, name="Exec Site B1", timezone="Europe/Istanbul")
        session.add_all([site_a1, site_b1])
        session.flush()

        pw = hash_password(PASSWORD_DEFAULT)
        op_a = User(
            company_id=comp_a.id,
            email="operator@a.example",
            password_hash=pw,
            full_name="Operator A",
            role="operator",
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
        op_b = User(
            company_id=comp_b.id,
            email="operator@b.example",
            password_hash=pw,
            full_name="Operator B",
            role="operator",
        )
        session.add_all([op_a, planner_a, viewer_a, op_b])
        session.flush()

        for usr in (op_a, planner_a, viewer_a):
            session.add(UserSite(company_id=comp_a.id, user_id=usr.id, site_id=site_a1.id))
        session.add(UserSite(company_id=comp_b.id, user_id=op_b.id, site_id=site_b1.id))

        prod_a = Product(
            company_id=comp_a.id,
            code="CARP-PILOT-1",
            name="Pilot Hali",
            base_uom="m2",
            pattern_code="P1",
            color_code="C1",
        )
        op_weave = Operation(company_id=comp_a.id, code="WEAVE", name="Dokuma")
        op_finish = Operation(company_id=comp_a.id, code="FINISHING", name="Apre Kesim")
        mach_1 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            code="L01",
            name="Tezgah 1",
            machine_type="loom",
        )
        mach_2 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            code="F01",
            name="Konfeksiyon 1",
            machine_type="finishing",
        )
        session.add_all([prod_a, op_weave, op_finish, mach_1, mach_2])
        session.flush()

        po_1 = ProductOperation(product_id=prod_a.id, operation_id=op_weave.id, sequence_no=1)
        po_2 = ProductOperation(product_id=prod_a.id, operation_id=op_finish.id, sequence_no=2)
        session.add_all([po_1, po_2])
        session.flush()

        base = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
        order_a = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-P6-01",
            customer_name="Pilot Musteri",
            order_date=date(2026, 12, 14),
            requested_due_at=base + timedelta(hours=8),
            priority=2,
            status="open",
        )
        session.add(order_a)
        session.flush()

        line_a = OrderLine(
            order_id=order_a.id,
            line_no=1,
            product_id=prod_a.id,
            quantity=Decimal("100.0000"),
            completed_quantity=Decimal(0),
        )
        session.add(line_a)
        session.flush()

        active_plan = ProductionPlan(
            site_id=site_a1.id,
            plan_name="Pilot Haftalik",
            version_no=1,
            horizon_start=base,
            horizon_end=base + timedelta(days=2),
            status="active",
        )
        draft_plan = ProductionPlan(
            site_id=site_a1.id,
            plan_name="Taslak Plan",
            version_no=1,
            horizon_start=base,
            horizon_end=base + timedelta(days=2),
            status="draft",
        )
        session.add_all([active_plan, draft_plan])
        session.flush()

        asgn_weave = PlanAssignment(
            plan_id=active_plan.id,
            order_line_id=line_a.id,
            product_operation_id=po_1.id,
            machine_id=mach_1.id,
            assigned_quantity=Decimal("100.0000"),
            starts_at=base,
            ends_at=base + timedelta(minutes=120),
            setup_minutes=15,
            status="planned",
        )
        asgn_finish = PlanAssignment(
            plan_id=active_plan.id,
            order_line_id=line_a.id,
            product_operation_id=po_2.id,
            machine_id=mach_2.id,
            assigned_quantity=Decimal("100.0000"),
            starts_at=base + timedelta(minutes=130),
            ends_at=base + timedelta(minutes=230),
            setup_minutes=0,
            status="planned",
        )
        asgn_draft = PlanAssignment(
            plan_id=draft_plan.id,
            order_line_id=line_a.id,
            product_operation_id=po_1.id,
            machine_id=mach_1.id,
            assigned_quantity=Decimal("100.0000"),
            starts_at=base,
            ends_at=base + timedelta(minutes=120),
            setup_minutes=15,
            status="planned",
        )
        session.add_all([asgn_weave, asgn_finish, asgn_draft])
        session.commit()

        return ExecutionWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_b1_id=site_b1.id,
            active_plan_a_id=active_plan.id,
            draft_plan_a_id=draft_plan.id,
            asgn_a1_weave_id=asgn_weave.id,
            asgn_a1_finish_id=asgn_finish.id,
            asgn_a_draft_id=asgn_draft.id,
            order_line_a1_id=line_a.id,
        )


def _login(pg_factory: sessionmaker[Session], email: str) -> tuple[TestClient, str]:
    settings = AuthSettings(cookie_secure=False, csrf_secret=CSRF_TEST_SECRET)
    client = TestClient(create_app(session_factory=pg_factory, auth_settings=settings))
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD_DEFAULT},
    )
    assert resp.status_code == 200
    csrf_token = str(resp.json()["csrf_token"])
    return client, csrf_token


def test_operator_execution_feedback_rollup_and_measured_kpis(
    pg_factory: sessionmaker[Session],
    world: ExecutionWorld,
) -> None:
    base = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
    op_client, op_csrf = _login(pg_factory, "operator@a.example")

    worklist_resp = op_client.get(f"/api/v1/execution/sites/{world.site_a1_id}/worklist")
    assert worklist_resp.status_code == 200
    assert worklist_resp.headers.get("Cache-Control") == "no-store"
    wl_data = worklist_resp.json()
    assert wl_data["active_plan_id"] == str(world.active_plan_a_id)
    assert len(wl_data["items"]) == 2

    # 1. Start, pause (releasing for resume), resume, and record final segment of seq=1 (WEAVE)
    # -> must NOT update order_line.completed_quantity yet.
    start_resp = op_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/start",
        headers={"X-CSRF-Token": op_csrf},
        json={"started_at": base.isoformat()},
    )
    assert start_resp.status_code == 200
    assert start_resp.json()["assignment_status"] == "started"

    pause_resp = op_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/pause",
        headers={"X-CSRF-Token": op_csrf},
        json={
            "paused_at": (base + timedelta(minutes=45)).isoformat(),
            "good_quantity": "30.0",
            "scrap_quantity": "2.0",
            "downtime_minutes": 10,
            "downtime_reason": "Yarn break",
            "energy_kwh": None,
        },
    )
    assert pause_resp.status_code == 200
    assert pause_resp.json()["assignment_status"] == "released"
    assert Decimal(pause_resp.json()["order_line_completed_quantity"]) == Decimal(0)

    resume_resp = op_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/start",
        headers={"X-CSRF-Token": op_csrf},
        json={"started_at": (base + timedelta(minutes=55)).isoformat()},
    )
    assert resume_resp.status_code == 200
    assert resume_resp.json()["assignment_status"] == "started"

    rec_weave = op_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/record-actual",
        headers={"X-CSRF-Token": op_csrf},
        json={
            "ended_at": (base + timedelta(minutes=125)).isoformat(),
            "good_quantity": "65.0",
            "scrap_quantity": "3.0",
            "downtime_minutes": 0,
            "energy_kwh": None,
            "mark_completed": True,
        },
    )
    assert rec_weave.status_code == 200
    assert rec_weave.json()["assignment_status"] == "completed"
    assert Decimal(rec_weave.json()["order_line_completed_quantity"]) == Decimal(0)

    # 2. Record final seq=2 (FINISHING) -> rolls up order_line.completed_quantity.
    rec_finish = op_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_finish_id}/record-actual",
        headers={"X-CSRF-Token": op_csrf},
        json={
            "started_at": (base + timedelta(minutes=135)).isoformat(),
            "ended_at": (base + timedelta(minutes=235)).isoformat(),
            "good_quantity": "90.0",
            "scrap_quantity": "5.0",
            "downtime_minutes": 5,
            "energy_kwh": None,
            "mark_completed": True,
        },
    )
    assert rec_finish.status_code == 200
    assert Decimal(rec_finish.json()["order_line_completed_quantity"]) == Decimal(90)

    # 3. Verify KPI report measures adherence/OTD/scrap/utilization honestly, keeping energy None.
    kpi_resp = op_client.get(f"/api/v1/execution/plans/{world.active_plan_a_id}/kpi-report")
    assert kpi_resp.status_code == 200
    kpi = kpi_resp.json()
    assert kpi["schedule_adherence"]["value"] == 1.0
    assert kpi["on_time_delivery"]["value"] == 1.0
    assert kpi["scrap_rate"]["value"] == pytest.approx(10.0 / 195.0, abs=1e-4)
    assert kpi["machine_utilization"]["value"] == pytest.approx(200.0 / 215.0, abs=1e-4)
    assert kpi["energy_per_good_unit"]["value"] is None
    assert kpi["energy_per_good_unit"]["unavailable_reason"] is not None

    with pg_factory() as session:
        audits = session.scalars(
            select(AuditLog).where(
                AuditLog.company_id == world.comp_a_id,
                AuditLog.entity_type == "production_actual",
            )
        ).all()
        assert len(audits) == 5  # start + pause + resume start + 2 record_actual
        assert any(row.action == "pause_operation" for row in audits)


def test_execution_rbac_isolation_draft_conflict_and_validation(
    pg_factory: sessionmaker[Session],
    world: ExecutionWorld,
) -> None:
    base = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
    op_a_client, op_a_csrf = _login(pg_factory, "operator@a.example")

    # Starting/pausing a draft plan assignment or pausing a planned assignment -> 409 Conflict.
    draft_start = op_a_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a_draft_id}/start",
        headers={"X-CSRF-Token": op_a_csrf},
    )
    assert draft_start.status_code == 409

    planned_pause = op_a_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/pause",
        headers={"X-CSRF-Token": op_a_csrf},
        json={"downtime_minutes": 5},
    )
    assert planned_pause.status_code == 409

    # Inverted timestamps -> 422 Unprocessable Entity.
    bad_ts = op_a_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/record-actual",
        headers={"X-CSRF-Token": op_a_csrf},
        json={
            "started_at": (base + timedelta(minutes=60)).isoformat(),
            "ended_at": base.isoformat(),
            "good_quantity": "10",
            "scrap_quantity": "0",
            "downtime_minutes": 0,
        },
    )
    assert bad_ts.status_code == 422

    # Planner & viewer cannot record shop-floor actuals -> 403 Forbidden.
    for role_email in ("planner@a.example", "viewer@a.example"):
        client, csrf = _login(pg_factory, role_email)
        assert (
            client.post(
                f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/start",
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/pause",
                headers={"X-CSRF-Token": csrf},
                json={"downtime_minutes": 5},
            ).status_code
            == 403
        )

    # Cross-tenant operator B cannot read Company A worklist/KPIs or mutate Company A assignment.
    op_b_client, op_b_csrf = _login(pg_factory, "operator@b.example")
    assert op_b_client.get(f"/api/v1/execution/sites/{world.site_a1_id}/worklist").status_code == 403
    assert (
        op_b_client.get(f"/api/v1/execution/plans/{world.active_plan_a_id}/kpi-report").status_code
        == 403
    )
    assert (
        op_b_client.post(
            f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/start",
            headers={"X-CSRF-Token": op_b_csrf},
        ).status_code
        == 403
    )
    assert (
        op_b_client.post(
            f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/pause",
            headers={"X-CSRF-Token": op_b_csrf},
            json={"downtime_minutes": 5},
        ).status_code
        == 403
    )

    # Start asgn_a1_weave_id, then verify paused_at <= started_at -> 422 Unprocessable Entity.
    started_ok = op_a_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/start",
        headers={"X-CSRF-Token": op_a_csrf},
        json={"started_at": base.isoformat()},
    )
    assert started_ok.status_code == 200
    bad_pause_ts = op_a_client.post(
        f"/api/v1/execution/assignments/{world.asgn_a1_weave_id}/pause",
        headers={"X-CSRF-Token": op_a_csrf},
        json={"paused_at": base.isoformat(), "downtime_minutes": 5},
    )
    assert bad_pause_ts.status_code == 422
