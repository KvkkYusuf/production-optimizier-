"""Live PostgreSQL 17 integration tests for DB -> Dramatiq/Worker -> CP-SAT -> Draft -> Active."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from time import monotonic, sleep

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from carpet_planner.api.main import create_app
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.rate_limiter import ScopedRateLimiter
from carpet_planner.auth.service import AuthSettings
from carpet_planner.db.base import create_session_factory
from carpet_planner.db.models import (
    Company,
    Machine,
    MachineCalendarEvent,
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
    SetupTransitionRow,
    Shift,
    Site,
    User,
    UserSite,
)
from carpet_planner.worker.optimization_worker import execute_optimization_run
from carpet_planner.worker.queue import (
    DramatiqOptimizationQueue,
    OptimizationJobQueue,
    RecordingOptimizationQueue,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
PASSWORD_DEFAULT = "OptWorker!2026"
CSRF_TEST_SECRET = b"opt-worker-csrf-secret-at-least-32b!!"


@dataclass
class OptWorld:
    comp_a_id: uuid.UUID
    comp_b_id: uuid.UUID
    site_a1_id: uuid.UUID
    site_a2_id: uuid.UUID
    site_b1_id: uuid.UUID
    ord_a1_id: uuid.UUID
    ord_a2_id: uuid.UUID
    ord_inc_id: uuid.UUID
    ord_b1_id: uuid.UUID
    planner_a_id: uuid.UUID


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL worker tests.")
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
def world(pg_factory: sessionmaker[Session]) -> OptWorld:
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
        comp_a = Company(name="Worker Comp A")
        comp_b = Company(name="Worker Comp B")
        session.add_all([comp_a, comp_b])
        session.flush()

        site_a1 = Site(company_id=comp_a.id, name="Site A1", timezone="Europe/Istanbul")
        site_a2 = Site(company_id=comp_a.id, name="Site A2", timezone="Europe/Istanbul")
        site_b1 = Site(company_id=comp_b.id, name="Site B1", timezone="Europe/Istanbul")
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
        session.add_all([planner_a, pm_a, viewer_a, planner_b])
        session.flush()

        session.add_all(
            [
                UserSite(company_id=comp_a.id, user_id=planner_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=pm_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_a.id, user_id=viewer_a.id, site_id=site_a1.id),
                UserSite(company_id=comp_b.id, user_id=planner_b.id, site_id=site_b1.id),
            ]
        )

        op_weave_a = Operation(company_id=comp_a.id, code="WEAVE", name="Dokuma")
        op_finish_a = Operation(company_id=comp_a.id, code="FINISH", name="Apre")
        op_weave_b = Operation(company_id=comp_b.id, code="WEAVE", name="Dokuma B")
        session.add_all([op_weave_a, op_finish_a, op_weave_b])
        session.flush()

        grp_dokuma_a = MachineGroup(site_id=site_a1.id, code="DOKUMA")
        grp_terbiye_a = MachineGroup(site_id=site_a1.id, code="TERBIYE")
        grp_dokuma_b = MachineGroup(site_id=site_b1.id, code="DOKUMA")
        session.add_all([grp_dokuma_a, grp_terbiye_a, grp_dokuma_b])
        session.flush()

        m_l01 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            group_id=grp_dokuma_a.id,
            code="L01",
            name="Loom 1",
            machine_type="loom",
        )
        m_l02 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            group_id=grp_dokuma_a.id,
            code="L02",
            name="Loom 2",
            machine_type="loom",
        )
        m_f01 = Machine(
            company_id=comp_a.id,
            site_id=site_a1.id,
            group_id=grp_terbiye_a.id,
            code="F01",
            name="Finish 1",
            machine_type="finish",
        )
        m_b01 = Machine(
            company_id=comp_b.id,
            site_id=site_b1.id,
            group_id=grp_dokuma_b.id,
            code="BL01",
            name="B Loom 1",
            machine_type="loom",
        )
        session.add_all([m_l01, m_l02, m_f01, m_b01])
        session.flush()

        p_klasik = Product(
            company_id=comp_a.id,
            code="H-KLASIK",
            name="Klasik Bej",
            base_uom="m2",
            pattern_code="KLASIK",
            color_code="BEJ",
        )
        p_inc = Product(
            company_id=comp_a.id,
            code="H-INCOMPLETE",
            name="Eksik Rota Urunu",
            base_uom="m2",
        )
        p_b = Product(
            company_id=comp_b.id,
            code="B-CARPET",
            name="B Hali",
            base_uom="m2",
        )
        session.add_all([p_klasik, p_inc, p_b])
        session.flush()

        session.add_all(
            [
                ProductOperation(
                    product_id=p_klasik.id,
                    operation_id=op_weave_a.id,
                    sequence_no=10,
                    machine_group_code="DOKUMA",
                    fixed_setup_minutes=15,
                    min_wait_minutes=0,
                ),
                ProductOperation(
                    product_id=p_klasik.id,
                    operation_id=op_finish_a.id,
                    sequence_no=20,
                    machine_group_code="TERBIYE",
                    fixed_setup_minutes=10,
                    min_wait_minutes=30,
                ),
                ProductOperation(
                    product_id=p_b.id,
                    operation_id=op_weave_b.id,
                    sequence_no=10,
                    machine_group_code="DOKUMA",
                ),
            ]
        )

        session.add_all(
            [
                MachineCapabilityRow(
                    machine_id=m_l01.id,
                    product_id=p_klasik.id,
                    operation_id=op_weave_a.id,
                    rate_per_hour=Decimal("60.0"),
                    rate_uom="m2",
                    setup_time_minutes=20,
                ),
                MachineCapabilityRow(
                    machine_id=m_l02.id,
                    product_id=p_klasik.id,
                    operation_id=op_weave_a.id,
                    rate_per_hour=Decimal("50.0"),
                    rate_uom="m2",
                    setup_time_minutes=20,
                ),
                MachineCapabilityRow(
                    machine_id=m_f01.id,
                    product_id=None,
                    operation_id=op_finish_a.id,
                    rate_per_hour=Decimal("80.0"),
                    rate_uom="m2",
                    setup_time_minutes=10,
                ),
                MachineCapabilityRow(
                    machine_id=m_b01.id,
                    product_id=p_b.id,
                    operation_id=op_weave_b.id,
                    rate_per_hour=Decimal("50.0"),
                    rate_uom="m2",
                ),
            ]
        )

        session.add(
            SetupTransitionRow(
                machine_id=m_l01.id,
                from_key="KLASIK-BEJ",
                to_key="KLASIK-BEJ",
                minutes=5,
            )
        )

        shift_day_a = Shift(
            site_id=site_a1.id,
            name="Gunduz",
            start_time=time(8, 0),
            end_time=time(16, 0),
            crosses_midnight=False,
        )
        shift_night_a = Shift(
            site_id=site_a1.id,
            name="Gece",
            start_time=time(22, 0),
            end_time=time(6, 0),
            crosses_midnight=True,
        )
        shift_day_b = Shift(
            site_id=site_b1.id,
            name="Gunduz B",
            start_time=time(8, 0),
            end_time=time(16, 0),
            crosses_midnight=False,
        )
        session.add_all([shift_day_a, shift_night_a, shift_day_b])
        session.flush()

        for m in (m_l01, m_l02, m_f01):
            for wd in range(1, 6):
                session.add(MachineShift(machine_id=m.id, shift_id=shift_day_a.id, weekday=wd))
                session.add(MachineShift(machine_id=m.id, shift_id=shift_night_a.id, weekday=wd))
        for wd in range(1, 6):
            session.add(MachineShift(machine_id=m_b01.id, shift_id=shift_day_b.id, weekday=wd))

        horizon_start = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
        session.add(
            MachineCalendarEvent(
                machine_id=m_l02.id,
                event_type="maintenance",
                starts_at=horizon_start + timedelta(hours=3),
                ends_at=horizon_start + timedelta(hours=5),
                reason="Planned PM",
            )
        )

        ord_a1 = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-A1",
            customer_name="Musteri 1",
            order_date=date(2026, 12, 14),
            requested_due_at=horizon_start + timedelta(days=2),
            priority=1,
            status="open",
        )
        ord_a2 = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-A2",
            customer_name="Musteri 2",
            order_date=date(2026, 12, 14),
            requested_due_at=horizon_start + timedelta(days=3),
            priority=2,
            status="open",
        )
        ord_inc = OrderRow(
            company_id=comp_a.id,
            site_id=site_a1.id,
            order_no="ORD-INC",
            customer_name="Eksik Musteri",
            order_date=date(2026, 12, 14),
            requested_due_at=horizon_start + timedelta(days=3),
            priority=3,
            status="draft",
        )
        ord_b1 = OrderRow(
            company_id=comp_b.id,
            site_id=site_b1.id,
            order_no="ORD-B1",
            customer_name="B Musteri",
            order_date=date(2026, 12, 14),
            requested_due_at=horizon_start + timedelta(days=2),
            priority=1,
            status="open",
        )
        session.add_all([ord_a1, ord_a2, ord_inc, ord_b1])
        session.flush()

        session.add_all(
            [
                OrderLine(
                    order_id=ord_a1.id,
                    line_no=1,
                    product_id=p_klasik.id,
                    quantity=Decimal("120.0000"),
                ),
                OrderLine(
                    order_id=ord_a2.id,
                    line_no=1,
                    product_id=p_klasik.id,
                    quantity=Decimal("100.0000"),
                ),
                OrderLine(
                    order_id=ord_inc.id,
                    line_no=1,
                    product_id=p_inc.id,
                    quantity=Decimal("50.0000"),
                ),
                OrderLine(
                    order_id=ord_b1.id,
                    line_no=1,
                    product_id=p_b.id,
                    quantity=Decimal("80.0000"),
                ),
            ]
        )
        session.commit()

        return OptWorld(
            comp_a_id=comp_a.id,
            comp_b_id=comp_b.id,
            site_a1_id=site_a1.id,
            site_a2_id=site_a2.id,
            site_b1_id=site_b1.id,
            ord_a1_id=ord_a1.id,
            ord_a2_id=ord_a2.id,
            ord_inc_id=ord_inc.id,
            ord_b1_id=ord_b1.id,
            planner_a_id=planner_a.id,
        )


def _client(
    pg_factory: sessionmaker[Session],
    *,
    queue: OptimizationJobQueue | None = None,
    limiter: ScopedRateLimiter | None = None,
) -> TestClient:
    app = create_app(
        session_factory=pg_factory,
        auth_settings=AuthSettings(cookie_secure=True, csrf_secret=CSRF_TEST_SECRET),
        optimization_queue=queue or RecordingOptimizationQueue(),
        optimization_rate_limiter=limiter,
    )
    return TestClient(app, base_url="https://testserver")


def _login(client: TestClient, email: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD_DEFAULT},
    )
    assert resp.status_code == 200
    return str(resp.json()["csrf_token"])


def test_db_to_worker_cpsat_draft_plan_approval_and_activation(
    pg_factory: sessionmaker[Session],
    world: OptWorld,
) -> None:
    rec_queue = RecordingOptimizationQueue()
    with _client(pg_factory, queue=rec_queue) as planner_client:
        p_csrf = _login(planner_client, "planner@a.example")

        enq_resp = planner_client.post(
            "/api/v1/optimization-runs",
            json={
                "site_id": str(world.site_a1_id),
                "plan_name": "Pilot Haftalik Plan",
                "horizon_start": "2026-12-14T05:00:00Z",
                "horizon_end": "2026-12-19T05:00:00Z",
                "order_ids": [str(world.ord_a1_id), str(world.ord_a2_id)],
                "max_time_seconds": 5.0,
                "include_downtime": True,
                "objective_config": {"lateness": 10, "setup": 2},
            },
            headers={"X-CSRF-Token": p_csrf},
        )
        assert enq_resp.status_code == 202, enq_resp.text
        run_data = enq_resp.json()
        run_id = uuid.UUID(run_data["id"])
        assert run_data["status"] == "queued"
        assert run_data["plan_id"] is None
        assert rec_queue.enqueued_run_ids == [run_id]

        # Worker executes asynchronously using ONLY run_id
        worker_status = execute_optimization_run(pg_factory, run_id)
        assert worker_status in {"optimal", "feasible"}

        run_after = planner_client.get(f"/api/v1/optimization-runs/{run_id}")
        assert run_after.status_code == 200
        run_json = run_after.json()
        assert run_json["status"] == worker_status
        plan_id = run_json["plan_id"]
        assert plan_id is not None

        # Generated plan MUST start as draft (FR-09)
        plan_resp = planner_client.get(f"/api/v1/plans/{plan_id}")
        assert plan_resp.status_code == 200
        assert plan_resp.json()["status"] == "draft"
        assert plan_resp.json()["row_version"] == 1

        assign_resp = planner_client.get(f"/api/v1/plans/{plan_id}/assignments")
        assert assign_resp.status_code == 200
        assignments = assign_resp.json()
        assert len(assignments) == 4

        # Verify no machine time overlaps and route min_wait >= 30m
        by_order_line: dict[str, dict[int, tuple[datetime, datetime]]] = {}
        by_machine: dict[str, list[tuple[datetime, datetime]]] = {}
        with pg_factory() as session:
            seq_map = {
                po.id: po.sequence_no for po in session.scalars(select(ProductOperation))
            }
        for row in assignments:
            st = datetime.fromisoformat(row["starts_at"])
            en = datetime.fromisoformat(row["ends_at"])
            assert en > st
            by_machine.setdefault(row["machine_id"], []).append((st, en))
            by_order_line.setdefault(row["order_line_id"], {})[
                seq_map[uuid.UUID(row["product_operation_id"])]
            ] = (st, en)

        for intervals in by_machine.values():
            intervals.sort()
            for idx in range(1, len(intervals)):
                assert intervals[idx][0] >= intervals[idx - 1][1]

        for seqs in by_order_line.values():
            assert seqs[20][0] >= seqs[10][1] + timedelta(minutes=30)

    # Production manager approves and activates the worker-generated draft plan
    with _client(pg_factory) as pm_client:
        pm_csrf = _login(pm_client, "pm@a.example")
        app_resp = pm_client.post(
            f"/api/v1/plans/{plan_id}/approve",
            json={"expected_row_version": 1},
            headers={"X-CSRF-Token": pm_csrf},
        )
        assert app_resp.status_code == 200
        act_resp = pm_client.post(
            f"/api/v1/plans/{plan_id}/activate",
            json={"expected_row_version": 2},
            headers={"X-CSRF-Token": pm_csrf},
        )
        assert act_resp.status_code == 200
        assert act_resp.json()["plan"]["status"] == "active"


def test_optimization_incomplete_data_reauth_cancel_and_tenant_isolation(
    pg_factory: sessionmaker[Session],
    world: OptWorld,
) -> None:
    rec_queue = RecordingOptimizationQueue()
    with _client(pg_factory, queue=rec_queue) as planner_client:
        p_csrf = _login(planner_client, "planner@a.example")

        # 1. Incomplete data (missing routing) returns 422 without silent defaults
        inc_resp = planner_client.post(
            "/api/v1/optimization-runs",
            json={
                "site_id": str(world.site_a1_id),
                "plan_name": "Incomplete Test",
                "horizon_start": "2026-12-14T05:00:00Z",
                "horizon_end": "2026-12-16T05:00:00Z",
                "order_ids": [str(world.ord_inc_id)],
            },
            headers={"X-CSRF-Token": p_csrf},
        )
        assert inc_resp.status_code == 422
        assert inc_resp.json()["issues"][0]["code"] == "MISSING_PRODUCT_ROUTING"

        # 2. Cross-site, cross-tenant orders, missing CSRF
        assert (
            planner_client.post(
                "/api/v1/optimization-runs",
                json={
                    "site_id": str(world.site_a2_id),
                    "plan_name": "Cross Site",
                    "horizon_start": "2026-12-14T05:00:00Z",
                    "horizon_end": "2026-12-16T05:00:00Z",
                },
                headers={"X-CSRF-Token": p_csrf},
            ).status_code
            == 403
        )
        assert (
            planner_client.post(
                "/api/v1/optimization-runs",
                json={
                    "site_id": str(world.site_a1_id),
                    "plan_name": "Cross Order",
                    "horizon_start": "2026-12-14T05:00:00Z",
                    "horizon_end": "2026-12-16T05:00:00Z",
                    "order_ids": [str(world.ord_b1_id)],
                },
                headers={"X-CSRF-Token": p_csrf},
            ).status_code
            == 404
        )
        assert (
            planner_client.post(
                "/api/v1/optimization-runs",
                json={
                    "site_id": str(world.site_a1_id),
                    "plan_name": "No CSRF",
                    "horizon_start": "2026-12-14T05:00:00Z",
                    "horizon_end": "2026-12-16T05:00:00Z",
                },
            ).status_code
            == 403
        )

        # 3. Cooperative cancel before worker starts
        cancel_run_resp = planner_client.post(
            "/api/v1/optimization-runs",
            json={
                "site_id": str(world.site_a1_id),
                "plan_name": "To Cancel",
                "horizon_start": "2026-12-14T05:00:00Z",
                "horizon_end": "2026-12-16T05:00:00Z",
                "order_ids": [str(world.ord_a1_id)],
            },
            headers={"X-CSRF-Token": p_csrf},
        )
        assert cancel_run_resp.status_code == 202
        cancel_run_id = uuid.UUID(cancel_run_resp.json()["id"])

        cancelled = planner_client.post(
            f"/api/v1/optimization-runs/{cancel_run_id}/cancel",
            headers={"X-CSRF-Token": p_csrf},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert execute_optimization_run(pg_factory, cancel_run_id) == "cancelled"

        # 4. Worker re-auth check when user is deactivated after enqueue
        revoke_run_resp = planner_client.post(
            "/api/v1/optimization-runs",
            json={
                "site_id": str(world.site_a1_id),
                "plan_name": "Revoked User Run",
                "horizon_start": "2026-12-14T05:00:00Z",
                "horizon_end": "2026-12-16T05:00:00Z",
                "order_ids": [str(world.ord_a1_id)],
            },
            headers={"X-CSRF-Token": p_csrf},
        )
        assert revoke_run_resp.status_code == 202
        revoke_run_id = uuid.UUID(revoke_run_resp.json()["id"])

    with pg_factory() as session:
        user_a = session.get(User, world.planner_a_id)
        assert user_a is not None
        user_a.is_active = False
        session.commit()

    assert execute_optimization_run(pg_factory, revoke_run_id) == "failed"
    with pg_factory() as session:
        failed_run = session.get(OptimizationRun, revoke_run_id)
        assert failed_run is not None
        assert failed_run.status == "failed"
        assert failed_run.infeasibility_report is not None
        assert failed_run.infeasibility_report["code"] == "AUTHORIZATION_REVOKED"
        assert list(session.scalars(select(ProductionPlan))) == []
        assert list(session.scalars(select(PlanAssignment))) == []

    # Re-enable user_a and check cross-tenant run visibility + viewer/rate limits
    with pg_factory() as session:
        user_a = session.get(User, world.planner_a_id)
        assert user_a is not None
        user_a.is_active = True
        session.commit()

    with _client(pg_factory, queue=rec_queue) as client_b:
        csrf_b = _login(client_b, "planner@b.example")
        run_b = client_b.post(
            "/api/v1/optimization-runs",
            json={
                "site_id": str(world.site_b1_id),
                "plan_name": "B Plan",
                "horizon_start": "2026-12-14T05:00:00Z",
                "horizon_end": "2026-12-16T05:00:00Z",
            },
            headers={"X-CSRF-Token": csrf_b},
        )
        assert run_b.status_code == 202
        run_b_id = run_b.json()["id"]

    with _client(pg_factory, limiter=ScopedRateLimiter(max_requests=2, window_seconds=300)) as pa:
        csrf_pa = _login(pa, "planner@a.example")
        assert pa.get(f"/api/v1/optimization-runs/{run_b_id}").status_code == 404
        assert (
            pa.post(
                f"/api/v1/optimization-runs/{run_b_id}/cancel",
                headers={"X-CSRF-Token": csrf_pa},
            ).status_code
            == 404
        )
        for idx in range(2):
            r = pa.post(
                "/api/v1/optimization-runs",
                json={
                    "site_id": str(world.site_a1_id),
                    "plan_name": f"RL-{idx}",
                    "horizon_start": "2026-12-14T05:00:00Z",
                    "horizon_end": "2026-12-16T05:00:00Z",
                    "order_ids": [str(world.ord_a1_id)],
                },
                headers={"X-CSRF-Token": csrf_pa},
            )
            assert r.status_code == 202
        blocked = pa.post(
            "/api/v1/optimization-runs",
            json={
                "site_id": str(world.site_a1_id),
                "plan_name": "RL-BLOCK",
                "horizon_start": "2026-12-14T05:00:00Z",
                "horizon_end": "2026-12-16T05:00:00Z",
                "order_ids": [str(world.ord_a1_id)],
            },
            headers={"X-CSRF-Token": csrf_pa},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1

    with _client(pg_factory) as vc:
        v_csrf = _login(vc, "viewer@a.example")
        assert (
            vc.post(
                "/api/v1/optimization-runs",
                json={
                    "site_id": str(world.site_a1_id),
                    "plan_name": "Viewer Run",
                    "horizon_start": "2026-12-14T05:00:00Z",
                    "horizon_end": "2026-12-16T05:00:00Z",
                },
                headers={"X-CSRF-Token": v_csrf},
            ).status_code
            == 403
        )


def test_optimization_idempotency_and_worker_retry_recovery_pg(
    pg_factory: sessionmaker[Session],
    world: OptWorld,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from carpet_planner.worker import optimization_worker as worker_mod

    rec_queue = RecordingOptimizationQueue()
    with _client(pg_factory, queue=rec_queue) as planner_client:
        p_csrf = _login(planner_client, "planner@a.example")
        payload = {
            "site_id": str(world.site_a1_id),
            "plan_name": "Idem Pilot Plan",
            "horizon_start": "2026-12-14T05:00:00Z",
            "horizon_end": "2026-12-16T05:00:00Z",
            "order_ids": [str(world.ord_a1_id)],
        }
        first = planner_client.post(
            "/api/v1/optimization-runs",
            json=payload,
            headers={"X-CSRF-Token": p_csrf, "Idempotency-Key": "idem-key-001"},
        )
        assert first.status_code == 202
        assert "X-Idempotent-Replay" not in first.headers
        run_id = uuid.UUID(first.json()["id"])

        # Same Idempotency-Key + same payload returns original run without re-enqueueing
        replay = planner_client.post(
            "/api/v1/optimization-runs",
            json=payload,
            headers={"X-CSRF-Token": p_csrf, "Idempotency-Key": "idem-key-001"},
        )
        assert replay.status_code == 202
        assert replay.headers.get("X-Idempotent-Replay") == "true"
        assert replay.json()["id"] == str(run_id)
        assert rec_queue.enqueued_run_ids == [run_id]

        # Same Idempotency-Key + different parameters -> 409 Conflict
        conflict = planner_client.post(
            "/api/v1/optimization-runs",
            json={**payload, "plan_name": "Different Plan Name"},
            headers={"X-CSRF-Token": p_csrf, "Idempotency-Key": "idem-key-001"},
        )
        assert conflict.status_code == 409

    # Simulate transient worker crash on attempt 1 -> re-queued -> succeeds on attempt 2
    real_solve = worker_mod.solve_cpsat
    calls = {"n": 0}

    def flaky_solve(*args: object, **kwargs: object) -> object:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("Transient solver worker interruption")
        return real_solve(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(worker_mod, "solve_cpsat", flaky_solve)

    with pytest.raises(RuntimeError, match="Transient"):
        execute_optimization_run(pg_factory, run_id)

    with pg_factory() as session:
        queued_again = session.get(OptimizationRun, run_id)
        assert queued_again is not None
        assert queued_again.status == "queued"
        assert queued_again.parameters["attempt_count"] == 1
        assert queued_again.infeasibility_report is not None
        assert queued_again.infeasibility_report["code"] == "TRANSIENT_WORKER_ERROR"

    assert execute_optimization_run(pg_factory, run_id) == "optimal"
    # Redelivering completed run is a safe idempotent no-op (no duplicate draft plan).
    assert execute_optimization_run(pg_factory, run_id) == "optimal"

    with pg_factory() as session:
        done_run = session.get(OptimizationRun, run_id)
        assert done_run is not None
        assert done_run.parameters["attempt_count"] == 2
        plans = list(
            session.scalars(
                select(ProductionPlan).where(ProductionPlan.site_id == world.site_a1_id)
            )
        )
        assert len(plans) == 1


def test_worker_rejects_changed_input_snapshot(pg_factory: sessionmaker[Session], world: OptWorld) -> None:
    with _client(pg_factory) as client:
        csrf = _login(client, "planner@a.example")
        response = client.post("/api/v1/optimization-runs", headers={"X-CSRF-Token": csrf}, json={
            "site_id": str(world.site_a1_id), "plan_name": "Snapshot Guard",
            "horizon_start": "2026-12-14T05:00:00Z", "horizon_end": "2026-12-19T05:00:00Z",
            "order_ids": [str(world.ord_a1_id)], "random_seed": 42,
        })
        assert response.status_code == 202, response.text
        body = response.json()
        run_id = uuid.UUID(body["id"])
        assert "solver_inputs" not in body["input_snapshot"]
        assert len(body["input_snapshot"]["solver_input_sha256"]) == 64
    with pg_factory() as db:
        order = db.get(OrderRow, world.ord_a1_id)
        assert order is not None
        order.priority = 2 if order.priority != 2 else 3
        db.commit()
    assert execute_optimization_run(pg_factory, run_id) == "failed"
    with pg_factory() as db:
        run = db.get(OptimizationRun, run_id)
        assert run is not None and run.plan_id is None
        assert run.infeasibility_report is not None
        assert run.infeasibility_report["code"] == "STALE_INPUT_SNAPSHOT"
        assert run.input_snapshot["solver_inputs"]
        assert run.random_seed == 42


def test_real_redis_and_separate_worker_to_draft(pg_factory: sessionmaker[Session], world: OptWorld) -> None:
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    if not redis_url:
        pytest.skip("TEST_REDIS_URL is not set; skipping real broker worker test")
    db_url = _require_test_db_url()
    queue = DramatiqOptimizationQueue(redis_url=redis_url)
    env = {**os.environ, "DATABASE_URL": db_url, "REDIS_URL": redis_url, "APP_ENV": "development"}
    process = subprocess.Popen(
        [sys.executable, "-m", "dramatiq", "carpet_planner.worker.dramatiq_app", "--processes", "1", "--threads", "1"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        with _client(pg_factory, queue=queue) as client:
            csrf = _login(client, "planner@a.example")
            enqueue = client.post("/api/v1/optimization-runs", headers={"X-CSRF-Token": csrf}, json={
                "site_id": str(world.site_a1_id), "plan_name": "Real Redis Worker",
                "horizon_start": "2026-12-14T05:00:00Z", "horizon_end": "2026-12-19T05:00:00Z",
                "order_ids": [str(world.ord_a1_id), str(world.ord_a2_id)], "random_seed": 101,
                "max_time_seconds": 5.0,
            })
            assert enqueue.status_code == 202, enqueue.text
            run_id = enqueue.json()["id"]
            deadline = monotonic() + 45
            while monotonic() < deadline:
                assert process.poll() is None, "Dramatiq worker exited early"
                response = client.get(f"/api/v1/optimization-runs/{run_id}")
                assert response.status_code == 200
                result = response.json()
                if result["status"] not in {"queued", "running"}:
                    break
                sleep(0.4)
            else:
                pytest.fail("Redis-backed run did not finish within 45 seconds")
            assert result["status"] in {"optimal", "feasible"}, result.get("infeasibility_report")
            assert result["parameters"]["solver_config"]["random_seed"] == 101
            assert result["plan_id"] is not None
            plan = client.get(f"/api/v1/plans/{result['plan_id']}")
            assert plan.status_code == 200
            assert plan.json()["status"] == "draft"
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_reclaimed_attempt_cannot_commit_stale_draft_pg(
    pg_factory: sessionmaker[Session], world: OptWorld, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from carpet_planner.worker import optimization_worker as worker_mod

    queue = RecordingOptimizationQueue()
    with _client(pg_factory, queue=queue) as client:
        csrf = _login(client, "planner@a.example")
        response = client.post("/api/v1/optimization-runs", headers={"X-CSRF-Token": csrf}, json={
            "site_id": str(world.site_a1_id), "plan_name": "Fenced attempt",
            "horizon_start": "2026-12-14T05:00:00Z", "horizon_end": "2026-12-19T05:00:00Z",
            "order_ids": [str(world.ord_a1_id)], "max_time_seconds": 5.0,
        })
        assert response.status_code == 202, response.text
        run_id = uuid.UUID(response.json()["id"])
    real_solve = worker_mod.solve_cpsat

    def supersede(*args: object, **kwargs: object) -> object:
        with pg_factory() as session:
            row = session.get(OptimizationRun, run_id)
            assert row is not None and row.status == "running"
            row.parameters = {**row.parameters, "attempt_count": 2}
            session.commit()
        # Simulate a native solver returning after its claim was superseded,
        # including a solver that did not observe the cancellation callback.
        kwargs.pop("cancel_check", None)
        return real_solve(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(worker_mod, "solve_cpsat", supersede)
    assert execute_optimization_run(pg_factory, run_id) == "running"
    with pg_factory() as session:
        row = session.get(OptimizationRun, run_id)
        assert row is not None and row.plan_id is None and row.parameters["attempt_count"] == 2
        assert session.scalar(select(func.count()).select_from(ProductionPlan).where(
            ProductionPlan.site_id == world.site_a1_id
        )) == 0


def test_broker_failure_idempotent_redelivery_pg(
    pg_factory: sessionmaker[Session], world: OptWorld,
) -> None:
    class FlakyQueue(RecordingOptimizationQueue):
        fail = True

        def enqueue_run(self, run_id: uuid.UUID) -> None:
            if self.fail:
                raise OSError("synthetic broker outage")
            super().enqueue_run(run_id)

    queue = FlakyQueue()
    with _client(pg_factory, queue=queue) as client:
        csrf = _login(client, "planner@a.example")
        headers = {"X-CSRF-Token": csrf, "Idempotency-Key": "broker-recovery"}
        payload = {
            "site_id": str(world.site_a1_id), "plan_name": "Broker recovery",
            "horizon_start": "2026-12-14T05:00:00Z", "horizon_end": "2026-12-19T05:00:00Z",
            "order_ids": [str(world.ord_a1_id)], "max_time_seconds": 5.0,
        }
        first = client.post("/api/v1/optimization-runs", headers=headers, json=payload)
        assert first.status_code == 503
        run_id = uuid.UUID(first.json()["run_id"])
        assert "synthetic broker outage" not in first.text
        queue.fail = False
        replay = client.post("/api/v1/optimization-runs", headers=headers, json=payload)
        assert replay.status_code == 202 and replay.json()["id"] == str(run_id)
        assert replay.headers["X-Idempotent-Replay"] == "true"
        assert queue.enqueued_run_ids == [run_id]
        assert client.post("/api/v1/optimization-runs", headers=headers, json=payload).status_code == 202
        assert queue.enqueued_run_ids == [run_id]


def test_technical_input_envelope_rejects_oversized_horizon_pg(
    pg_factory: sessionmaker[Session], world: OptWorld,
) -> None:
    queue = RecordingOptimizationQueue()
    with _client(pg_factory, queue=queue) as client:
        csrf = _login(client, "planner@a.example")
        response = client.post(
            "/api/v1/optimization-runs",
            headers={"X-CSRF-Token": csrf},
            json={
                "site_id": str(world.site_a1_id),
                "plan_name": "Oversized horizon",
                "horizon_start": "2026-12-14T05:00:00Z",
                "horizon_end": "2027-05-01T05:00:00Z",
                "order_ids": [str(world.ord_a1_id)],
            },
        )
        assert response.status_code == 422
        assert response.json()["issues"][0]["code"] == "PLANNING_INPUT_LIMIT"
        assert not queue.enqueued_run_ids

def test_optimization_idempotency_keys_are_actor_scoped(
    pg_factory: sessionmaker[Session], world: OptWorld,
) -> None:
    # Existing second user receives planner permission for this isolated test only.
    with pg_factory() as db:
        second = db.scalar(select(User).where(User.email == "pm@a.example"))
        assert second is not None
        second.role = "planner"
        db.commit()
    payload = {
        "site_id": str(world.site_a1_id), "plan_name": "Actor scoped",
        "horizon_start": "2026-12-14T05:00:00Z", "horizon_end": "2026-12-16T05:00:00Z",
        "order_ids": [str(world.ord_a1_id)],
    }
    queue = RecordingOptimizationQueue()
    run_ids = []
    for email in ("planner@a.example", "pm@a.example"):
        with _client(pg_factory, queue=queue) as client:
            csrf = _login(client, email)
            headers = {"X-CSRF-Token": csrf, "Idempotency-Key": "same-local-key"}
            first = client.post("/api/v1/optimization-runs", json=payload, headers=headers)
            assert first.status_code == 202 and "X-Idempotent-Replay" not in first.headers
            repeat = client.post("/api/v1/optimization-runs", json=payload, headers=headers)
            assert repeat.status_code == 202 and repeat.headers["X-Idempotent-Replay"] == "true"
            assert first.json()["id"] == repeat.json()["id"]
            run_ids.append(first.json()["id"])
    assert len(set(run_ids)) == 2
    assert len(queue.enqueued_run_ids) == 2
