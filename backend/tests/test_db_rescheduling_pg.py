"""Live PostgreSQL 17 tests for Phase 9 breakdown events and dynamic active-plan rescheduling."""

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
    MachineGroup,
    MachineShift,
    Operation,
    OptimizationRun,
    OrderLine,
    OrderRow,
    PlanAssignment,
    Product,
    ProductionPlan,
    ProductOperation,
    Shift,
    Site,
    User,
    UserSite,
)
from carpet_planner.worker.queue import InlineOptimizationQueue

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "ReschedPg!2026"
CSRF_TEST_SECRET = b"rescheduling-pg-csrf-secret-32b!!"


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL rescheduling tests.")
    return url


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@dataclass
class ReschedWorld:
    comp_a_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_a2_id: uuid.UUID
    loom_1_id: uuid.UUID
    loom_2_id: uuid.UUID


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
def world(pg_factory: sessionmaker[Session]) -> ReschedWorld:
    with pg_factory() as session:
        session.execute(
            text(
                "TRUNCATE TABLE audit_logs, optimization_runs, plan_assignments, "
                "production_plans, order_lines, orders, setup_transitions, "
                "product_operations, machine_capabilities, machine_calendar_events, "
                "machine_shifts, shifts, holidays, machines, machine_groups, "
                "operations, products, sessions, user_sites, users, sites, companies "
                "RESTART IDENTITY CASCADE"
            )
        )
        comp_a = Company(name="Resched Comp A")
        comp_b = Company(name="Resched Comp B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Resched Site A1", timezone="UTC")
        site_a2 = Site(company_id=comp_a.id, name="Empty Site A2", timezone="UTC")
        site_b1 = Site(company_id=comp_b.id, name="Resched Site B1", timezone="UTC")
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
        pm_a = User(
            company_id=comp_a.id,
            email="pm@a.example",
            password_hash=pw,
            full_name="PM A",
            role="production_manager",
        )
        maint_a = User(
            company_id=comp_a.id,
            email="maint@a.example",
            password_hash=pw,
            full_name="Maint A",
            role="maintenance",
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
        session.add_all([planner_a, pm_a, maint_a, viewer_a, planner_b])
        session.flush()

        for usr in (planner_a, pm_a, maint_a, viewer_a):
            session.add(UserSite(company_id=comp_a.id, user_id=usr.id, site_id=site_a1.id))
        session.add(UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_a2.id))
        session.add(UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id))

        op_weave = Operation(company_id=comp_a.id, code="WEAVE", name="Dokuma")
        grp_loom = MachineGroup(site_id=site_a1.id, code="LOOMS")
        session.add_all([op_weave, grp_loom])
        session.flush()

        loom_1 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            group_id=grp_loom.id,
            code="L01",
            name="Tezgah 1",
            machine_type="loom",
        )
        loom_2 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            group_id=grp_loom.id,
            code="L02",
            name="Tezgah 2",
            machine_type="loom",
        )
        prod = Product(
            company_id=comp_a.id,
            code="CARP-RESCHED",
            name="Resched Carpet",
            base_uom="m2",
            pattern_code="P1",
            color_code="C1",
        )
        shift_day = Shift(
            site_id=site_a1.id,
            name="DAY",
            start_time=time(6, 0),
            end_time=time(18, 0),
            crosses_midnight=False,
        )
        session.add_all([loom_1, loom_2, prod, shift_day])
        session.flush()

        session.add(
            ProductOperation(
                product_id=prod.id,
                operation_id=op_weave.id,
                sequence_no=1,
                machine_group_code="LOOMS",
                fixed_setup_minutes=10,
            )
        )
        for m in (loom_1, loom_2):
            session.add(
                MachineCapabilityRow(
                    machine_id=m.id,
                    product_id=prod.id,
                    operation_id=op_weave.id,
                    rate_per_hour=Decimal(50),
                    rate_uom="m2",
                    setup_time_minutes=10,
                )
            )
            for wd in range(1, 7):  # Mon-Sat 06:00-18:00 UTC (ISO 1..6)
                session.add(MachineShift(machine_id=m.id, shift_id=shift_day.id, weekday=wd))

        base = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
        # 2 orders (100 m2 each -> 120 min + 10 min setup = 130 min each)
        for idx in (1, 2):
            ord_row = OrderRow(
                company_id=comp_a.id,
                site_id=site_a1.id,
                order_no=f"ORD-RS-{idx}",
                customer_name=f"Cust {idx}",
                order_date=date(2026, 12, 13),
                requested_due_at=base + timedelta(hours=4 + idx * 3),
                priority=idx,
                status="open",
            )
            session.add(ord_row)
            session.flush()
            session.add(
                OrderLine(
                    order_id=ord_row.id,
                    line_no=1,
                    product_id=prod.id,
                    quantity=Decimal(100),
                    completed_quantity=Decimal(0),
                )
            )
        session.commit()

        return ReschedWorld(
            comp_a_id=comp_a.id,
            site_a1_id=site_a1.id,
            site_a2_id=site_a2.id,
            loom_1_id=loom_1.id,
            loom_2_id=loom_2.id,
        )


def _login(
    pg_factory: sessionmaker[Session],
    email: str,
    *,
    with_inline_queue: bool = False,
) -> tuple[TestClient, str]:
    settings = AuthSettings(cookie_secure=False, csrf_secret=CSRF_TEST_SECRET)
    queue = InlineOptimizationQueue(pg_factory) if with_inline_queue else None
    client = TestClient(
        create_app(
            session_factory=pg_factory,
            auth_settings=settings,
            optimization_queue=queue,
        )
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD_DEFAULT},
    )
    assert resp.status_code == 200
    return client, str(resp.json()["csrf_token"])


def test_breakdown_event_and_dynamic_reschedule_creates_draft_leaving_active_intact(
    pg_factory: sessionmaker[Session],
    world: ReschedWorld,
) -> None:
    planner_client, planner_csrf = _login(pg_factory, "planner@a.example", with_inline_queue=True)
    pm_client, pm_csrf = _login(pg_factory, "pm@a.example")
    maint_client, maint_csrf = _login(pg_factory, "maint@a.example")

    base = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
    horizon_end = base + timedelta(days=3)

    # 1. Solve, approve, and activate an initial plan
    run_resp = planner_client.post(
        "/api/v1/optimization-runs",
        headers={"X-CSRF-Token": planner_csrf},
        json={
            "site_id": str(world.site_a1_id),
            "horizon_start": base.isoformat(),
            "horizon_end": horizon_end.isoformat(),
            "plan_name": "Base Haftalik",
            "max_time_seconds": 5.0,
        },
    )
    assert run_resp.status_code == 202
    run_id = run_resp.json()["id"]
    poll_resp = planner_client.get(f"/api/v1/optimization-runs/{run_id}")
    assert poll_resp.status_code == 200
    base_plan_id = poll_resp.json()["plan_id"]
    assert base_plan_id is not None

    approve_resp = pm_client.post(
        f"/api/v1/plans/{base_plan_id}/approve",
        headers={"X-CSRF-Token": pm_csrf},
        json={"expected_row_version": 1},
    )
    assert approve_resp.status_code == 200
    activate_resp = pm_client.post(
        f"/api/v1/plans/{base_plan_id}/activate",
        headers={"X-CSRF-Token": pm_csrf},
        json={"expected_row_version": 2},
    )
    assert activate_resp.status_code == 200

    # Snapshot original active assignments before breakdown/reschedule
    with pg_factory() as session:
        orig_assignments = [
            (a.id, a.machine_id, a.starts_at, a.ends_at)
            for a in session.scalars(
                select(PlanAssignment)
                .where(PlanAssignment.plan_id == uuid.UUID(base_plan_id))
                .order_by(PlanAssignment.starts_at)
            )
        ]
        assert len(orig_assignments) == 2

    # 2. Maintenance logs a breakdown on BOTH L01 and L02 starting at 09:00 UTC for 3 hours on L01
    event_time = base + timedelta(hours=2, minutes=30)  # 08:30 UTC (past first op's end if finished)
    ev_resp = maint_client.post(
        f"/api/v1/rescheduling/sites/{world.site_a1_id}/events",
        headers={"X-CSRF-Token": maint_csrf},
        json={
            "machine_id": str(world.loom_1_id),
            "event_type": "breakdown",
            "starts_at": event_time.isoformat(),
            "ends_at": (event_time + timedelta(hours=5)).isoformat(),
            "reason": "Main drive belt failure",
        },
    )
    assert ev_resp.status_code == 201
    assert ev_resp.json()["machine_code"] == "L01"

    events_list = planner_client.get(f"/api/v1/rescheduling/sites/{world.site_a1_id}/events")
    assert events_list.status_code == 200
    assert len(events_list.json()) == 1

    # 3. Planner triggers dynamic reschedule -> produces a NEW draft plan without mutating active
    res_resp = planner_client.post(
        f"/api/v1/rescheduling/sites/{world.site_a1_id}/reschedule",
        headers={"X-CSRF-Token": planner_csrf},
        json={
            "event_time_utc": event_time.isoformat(),
            "max_time_seconds": 5.0,
            "deviation_weight": 10,
        },
    )
    assert res_resp.status_code == 201
    assert res_resp.headers.get("Cache-Control") == "no-store"
    body = res_resp.json()
    assert body["base_plan_id"] == base_plan_id
    assert body["draft_plan_id"] is not None
    assert body["draft_plan_id"] != base_plan_id
    assert body["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert body["completed_count"] >= 0
    assert len(body["changes"]) == 2

    # Active plan & its assignments MUST remain completely untouched
    with pg_factory() as session:
        active_plan = session.get(ProductionPlan, uuid.UUID(base_plan_id))
        assert active_plan is not None
        assert active_plan.status == "active"

        draft_plan = session.get(ProductionPlan, uuid.UUID(body["draft_plan_id"]))
        assert draft_plan is not None
        assert draft_plan.status == "draft"

        current_assignments = [
            (a.id, a.machine_id, a.starts_at, a.ends_at)
            for a in session.scalars(
                select(PlanAssignment)
                .where(PlanAssignment.plan_id == uuid.UUID(base_plan_id))
                .order_by(PlanAssignment.starts_at)
            )
        ]
        assert current_assignments == orig_assignments

        # No assignment in the new draft overlaps L01's breakdown [08:30, 13:30)
        draft_l01_ops = session.scalars(
            select(PlanAssignment).where(
                PlanAssignment.plan_id == draft_plan.id,
                PlanAssignment.machine_id == world.loom_1_id,
            )
        ).all()
        bd_start = event_time
        bd_end = event_time + timedelta(hours=5)
        for op in draft_l01_ops:
            assert op.ends_at <= bd_start or op.starts_at >= bd_end

        run = session.get(OptimizationRun, uuid.UUID(body["run_id"]))
        assert run is not None and run.plan_id == draft_plan.id

        audit_actions = set(
            session.scalars(
                select(AuditLog.action).where(AuditLog.company_id == world.comp_a_id)
            ).all()
        )
        assert "dynamic_reschedule" in audit_actions
        assert "create" in audit_actions


def test_rescheduling_rbac_cross_tenant_no_active_plan_and_validation(
    pg_factory: sessionmaker[Session],
    world: ReschedWorld,
) -> None:
    maint_client, maint_csrf = _login(pg_factory, "maint@a.example")
    viewer_client, viewer_csrf = _login(pg_factory, "viewer@a.example")
    planner_a_client, planner_a_csrf = _login(pg_factory, "planner@a.example")
    planner_b_client, planner_b_csrf = _login(pg_factory, "planner@b.example")

    base = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)

    # Maintenance can write events, but CANNOT trigger rescheduling (lacks plans:create)
    assert (
        maint_client.post(
            f"/api/v1/rescheduling/sites/{world.site_a1_id}/reschedule",
            headers={"X-CSRF-Token": maint_csrf},
            json={"event_time_utc": base.isoformat()},
        ).status_code
        == 403
    )

    # Viewer denied on both event write and reschedule
    assert (
        viewer_client.post(
            f"/api/v1/rescheduling/sites/{world.site_a1_id}/events",
            headers={"X-CSRF-Token": viewer_csrf},
            json={
                "machine_id": str(world.loom_1_id),
                "event_type": "breakdown",
                "starts_at": base.isoformat(),
                "ends_at": (base + timedelta(hours=1)).isoformat(),
            },
        ).status_code
        == 403
    )

    # Inverted interval -> 422
    assert (
        planner_a_client.post(
            f"/api/v1/rescheduling/sites/{world.site_a1_id}/events",
            headers={"X-CSRF-Token": planner_a_csrf},
            json={
                "machine_id": str(world.loom_1_id),
                "event_type": "breakdown",
                "starts_at": (base + timedelta(hours=2)).isoformat(),
                "ends_at": base.isoformat(),
            },
        ).status_code
        == 422
    )

    # Site with no active plan -> 409 Conflict
    assert (
        planner_a_client.post(
            f"/api/v1/rescheduling/sites/{world.site_a2_id}/reschedule",
            headers={"X-CSRF-Token": planner_a_csrf},
            json={"event_time_utc": base.isoformat()},
        ).status_code
        == 409
    )

    # Cross-tenant denied on GET/POST events and reschedule
    assert (
        planner_b_client.get(f"/api/v1/rescheduling/sites/{world.site_a1_id}/events").status_code
        == 403
    )
    assert (
        planner_b_client.post(
            f"/api/v1/rescheduling/sites/{world.site_a1_id}/reschedule",
            headers={"X-CSRF-Token": planner_b_csrf},
            json={"event_time_utc": base.isoformat()},
        ).status_code
        == 403
    )
