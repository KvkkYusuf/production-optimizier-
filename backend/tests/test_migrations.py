"""Offline Alembic SQL tests and live PostgreSQL 17 migration + constraint tests."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import carpet_planner.db.models  # noqa: F401
from alembic import command
from carpet_planner.db.base import Base
from carpet_planner.db.models import (
    Company,
    Machine,
    MachineCapabilityRow,
    MlModelVersion,
    Operation,
    OrderRow,
    PilotFeedbackEntry,
    PilotKpiBaseline,
    ProductionPlan,
    RescheduleEvent,
    Site,
    User,
    UserSite,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"

EXPECTED_TABLES: frozenset[str] = frozenset(
    {
        "companies",
        "sites",
        "users",
        "user_sites",
        "sessions",
        "product_families",
        "products",
        "operations",
        "machine_groups",
        "machines",
        "machine_capabilities",
        "product_operations",
        "setup_transitions",
        "materials",
        "product_materials",
        "inventory_balances",
        "inventory_transactions",
        "shifts",
        "machine_shifts",
        "holidays",
        "machine_calendar_events",
        "orders",
        "order_lines",
        "production_plans",
        "plan_assignments",
        "production_actuals",
        "machine_events",
        "optimization_runs",
        "import_jobs",
        "audit_logs",
        "ml_model_versions",
        "reschedule_events",
        "pilot_feedback_entries",
        "pilot_kpi_baselines",
    }
)


def _alembic_config(db_url: str | None = None) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    if db_url is not None:
        cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_metadata_contains_all_34_tables_from_02_02a_and_pilot_extensions() -> None:
    assert len(EXPECTED_TABLES) == 34
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES


def test_alembic_offline_sql_generation_upgrade_and_downgrade(
    capsys: pytest.CaptureFixture[str],
) -> None:
    command.upgrade(_alembic_config(), "head", sql=True)
    up_sql = capsys.readouterr().out
    assert "CREATE EXTENSION IF NOT EXISTS pgcrypto" in up_sql
    assert "CREATE TABLE user_sites" in up_sql
    assert "CREATE TABLE sessions" in up_sql
    assert "CREATE TABLE ml_model_versions" in up_sql
    assert "CREATE TABLE reschedule_events" in up_sql
    assert "CREATE TABLE pilot_feedback_entries" in up_sql
    assert "CREATE TABLE pilot_kpi_baselines" in up_sql
    assert "ix_orders_company_site_due_page" in up_sql
    assert "uq_active_ml_model" in up_sql
    assert "NULLS NOT DISTINCT" in up_sql
    assert "WHERE status = 'active'" in up_sql

    command.downgrade(_alembic_config(), "0005_paging_indexes:base", sql=True)
    down_sql = capsys.readouterr().out
    assert "DROP INDEX ix_orders_company_site_due_page" in down_sql
    assert "DROP TABLE pilot_kpi_baselines" in down_sql
    assert "DROP TABLE pilot_feedback_entries" in down_sql
    assert "DROP TABLE reschedule_events" in down_sql
    assert "DROP TABLE ml_model_versions" in down_sql
    assert "DROP TABLE companies" in down_sql
    assert "DROP TABLE audit_logs" in down_sql


def test_alembic_cli_from_repo_root_offline() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head", "--sql"],
        cwd=BACKEND_DIR.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"alembic CLI failed: {proc.stderr}"
    assert "CREATE TABLE companies" in proc.stdout


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL migration tests.")
    return url


def test_postgres_upgrade_downgrade_upgrade_clean() -> None:
    db_url = _require_test_db_url()
    cfg = _alembic_config(db_url=db_url)
    engine = create_engine(db_url)
    try:
        command.downgrade(cfg, "base")
        assert set(inspect(engine).get_table_names()) & EXPECTED_TABLES == set()

        command.upgrade(cfg, "head")
        inspector = inspect(engine)
        assert EXPECTED_TABLES.issubset(set(inspector.get_table_names()))
        plan_indexes = {idx["name"] for idx in inspector.get_indexes("production_plans")}
        cap_indexes = {idx["name"] for idx in inspector.get_indexes("machine_capabilities")}
        assert "uq_active_plan" in plan_indexes
        assert "uq_capability" in cap_indexes

        command.downgrade(cfg, "base")
        assert set(inspect(engine).get_table_names()) & EXPECTED_TABLES == set()

        command.upgrade(cfg, "head")
        assert EXPECTED_TABLES.issubset(set(inspect(engine).get_table_names()))
    finally:
        engine.dispose()


def test_postgres_enforces_tenant_fks_active_plan_and_capability_constraints() -> None:
    db_url = _require_test_db_url()
    cfg = _alembic_config(db_url=db_url)
    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    try:
        with Session(engine) as session:
            comp_a = Company(name="Company A")
            comp_b = Company(name="Company B")
            session.add_all([comp_a, comp_b])
            session.flush()

            site_a = Site(company_id=comp_a.id, name="Site A")
            site_b = Site(company_id=comp_b.id, name="Site B")
            user_a = User(
                company_id=comp_a.id,
                email="planner@a.example",
                password_hash="argon2-placeholder",
                full_name="Planner A",
                role="planner",
            )
            op_weave = Operation(company_id=comp_a.id, code="WEAVE", name="Weave")
            session.add_all([site_a, site_b, user_a, op_weave])
            session.flush()

            # 1. Cross-tenant order (company_a -> site_b) rejected by composite FK
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    OrderRow(
                        company_id=comp_a.id,
                        site_id=site_b.id,
                        order_no="ORD-CROSS-1",
                        customer_name="Cust",
                        order_date=date(2026, 12, 16),
                        requested_due_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
                    )
                )
                session.flush()

            # 2. Cross-tenant machine (company_a -> site_b) rejected by composite FK
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    Machine(
                        company_id=comp_a.id,
                        site_id=site_b.id,
                        code="L-CROSS",
                        name="Cross Loom",
                        machine_type="loom",
                    )
                )
                session.flush()

            # 3. Cross-tenant user_site (company_a, user_a -> site_b) rejected
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    UserSite(company_id=comp_a.id, user_id=user_a.id, site_id=site_b.id)
                )
                session.flush()

            # Valid machine & user_site succeed
            machine_a = Machine(
                company_id=comp_a.id,
                site_id=site_a.id,
                code="L01",
                name="Loom 1",
                machine_type="loom",
            )
            session.add(machine_a)
            session.add(UserSite(company_id=comp_a.id, user_id=user_a.id, site_id=site_a.id))
            session.flush()

            # 4. Two drafts allowed, but second active plan on same site rejected
            start = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
            end = start + timedelta(days=7)
            session.add_all(
                [
                    ProductionPlan(
                        site_id=site_a.id,
                        plan_name="Plan",
                        version_no=1,
                        horizon_start=start,
                        horizon_end=end,
                        status="draft",
                    ),
                    ProductionPlan(
                        site_id=site_a.id,
                        plan_name="Plan",
                        version_no=2,
                        horizon_start=start,
                        horizon_end=end,
                        status="draft",
                    ),
                    ProductionPlan(
                        site_id=site_a.id,
                        plan_name="Plan",
                        version_no=3,
                        horizon_start=start,
                        horizon_end=end,
                        status="active",
                    ),
                ]
            )
            session.flush()

            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    ProductionPlan(
                        site_id=site_a.id,
                        plan_name="Plan",
                        version_no=4,
                        horizon_start=start,
                        horizon_end=end,
                        status="active",
                    )
                )
                session.flush()

            # 5. machine_capabilities CHECK requires product_id or operation_id
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    MachineCapabilityRow(
                        machine_id=machine_a.id,
                        product_id=None,
                        operation_id=None,
                        rate_per_hour=Decimal("45.0"),
                        rate_uom="m2",
                    )
                )
                session.flush()

            # 6. uq_capability NULLS NOT DISTINCT rejects duplicate NULL product_id/valid_from
            session.add(
                MachineCapabilityRow(
                    machine_id=machine_a.id,
                    product_id=None,
                    operation_id=op_weave.id,
                    rate_per_hour=Decimal("45.0"),
                    rate_uom="m2",
                )
            )
            session.flush()

            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    MachineCapabilityRow(
                        machine_id=machine_a.id,
                        product_id=None,
                        operation_id=op_weave.id,
                        rate_per_hour=Decimal("50.0"),
                        rate_uom="m2",
                    )
                )
                session.flush()

            # 7. Cross-tenant ml_model_versions (company_a -> site_b) rejected by composite FK
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    MlModelVersion(
                        company_id=comp_a.id,
                        site_id=site_b.id,
                        version_no=1,
                        version_tag="ridge-v1",
                        status="candidate",
                        model_beats_baseline=True,
                        feature_names=["quantity"],
                        training_config={},
                        readiness_summary={},
                        metrics_summary={},
                        artifact_payload={},
                    )
                )
                session.flush()

            # 8. Only one active ml_model_version per (site_id, model_type)
            session.add(
                MlModelVersion(
                    company_id=comp_a.id,
                    site_id=site_a.id,
                    version_no=1,
                    version_tag="ridge-v1",
                    status="active",
                    model_beats_baseline=True,
                    feature_names=["quantity"],
                    training_config={},
                    readiness_summary={},
                    metrics_summary={},
                    artifact_payload={},
                )
            )
            session.flush()

            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    MlModelVersion(
                        company_id=comp_a.id,
                        site_id=site_a.id,
                        version_no=2,
                        version_tag="ridge-v2",
                        status="active",
                        model_beats_baseline=True,
                        feature_names=["quantity"],
                        training_config={},
                        readiness_summary={},
                        metrics_summary={},
                        artifact_payload={},
                    )
                )
                session.flush()

            # 9. Cross-tenant reschedule_events (company_a -> site_b) rejected by composite FK
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    RescheduleEvent(
                        company_id=comp_a.id,
                        site_id=site_b.id,
                        event_type="shift_change",
                        severity="medium",
                        status="open",
                        occurred_at=start,
                        summary="Cross-tenant event",
                        details={},
                    )
                )
                session.flush()

            # 10. Cross-tenant pilot_feedback_entries & pilot_kpi_baselines rejected by composite FK
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    PilotFeedbackEntry(
                        company_id=comp_a.id,
                        site_id=site_b.id,
                        author_user_id=user_a.id,
                        author_role="planner",
                        category="uat_check",
                        workflow_area="planning",
                        outcome="approved",
                        summary="Cross-tenant feedback",
                        details={},
                    )
                )
                session.flush()

            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    PilotKpiBaseline(
                        company_id=comp_a.id,
                        site_id=site_b.id,
                        label="Cross-tenant baseline",
                        period_type="baseline",
                        data_source="synthetic_demo",
                        period_start=start,
                        period_end=end,
                        measurement_method="Test method",
                        recorded_by=user_a.id,
                    )
                )
                session.flush()

            session.rollback()
    finally:
        engine.dispose()
