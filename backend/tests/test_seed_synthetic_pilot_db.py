"""Unit and PostgreSQL integration tests for the synthetic pilot database seeder."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from alembic import command
from carpet_planner.db.models import Company, Site
from carpet_planner.integrations.synthetic_pilot_seeder import (
    assert_not_production_env,
    map_downtime_event_type,
    seed_synthetic_pilot_site,
)
from carpet_planner.optimization.db_loader import load_site_planning_context

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic_pilot"


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _require_test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL seeder test.")
    return url


def test_seeder_refuses_production_environment() -> None:
    with pytest.raises(RuntimeError, match="production"):
        assert_not_production_env("production")
    with pytest.raises(RuntimeError, match="production"):
        assert_not_production_env("PRODUCTION")
    assert_not_production_env("development")
    assert_not_production_env("staging")


def test_map_downtime_event_type() -> None:
    assert map_downtime_event_type("planned_maintenance") == "maintenance"
    assert map_downtime_event_type("breakdown") == "breakdown"
    assert map_downtime_event_type("maintenance") == "maintenance"
    assert map_downtime_event_type("planned_stop") == "planned_stop"
    assert map_downtime_event_type("blocked") == "blocked"
    with pytest.raises(ValueError, match="Unsupported downtime"):
        map_downtime_event_type("invalid_type")


def test_seed_synthetic_pilot_db_idempotent_and_loadable_by_optimizer() -> None:
    db_url = _require_test_db_url()
    command.upgrade(_alembic_config(db_url), "head")

    engine = create_engine(db_url)
    try:
        with Session(engine) as db:
            company = Company(name=f"Synthetic Seed Test Co {datetime.now(UTC).timestamp()}")
            db.add(company)
            db.flush()
            site = Site(
                company_id=company.id,
                name="SYN_LAB_01",
                timezone="Europe/Istanbul",
            )
            db.add(site)
            db.commit()
            company_id = company.id
            site_id = site.id

        with Session(engine) as db:
            first = seed_synthetic_pilot_site(
                db,
                company_id=company_id,
                site_id=site_id,
                data_dir=SYNTHETIC_DIR,
                app_env="development",
            )
            assert first.created_counts["products"] == 12
            assert first.created_counts["machines"] == 10
            assert first.created_counts["machine_capabilities"] == 102
            assert first.created_counts["product_operations"] == 36
            assert first.created_counts["setup_transitions"] == 522
            assert first.created_counts["machine_shifts"] == 156
            assert first.created_counts["orders"] == 30
            assert first.created_counts["order_lines"] == 30
            assert first.created_counts["downtime_events"] == 3
            assert first.created_counts["materials"] == 4
            assert first.created_counts["product_materials"] == 36
            assert first.created_counts["inventory_balances"] == 4

        with Session(engine) as db:
            second = seed_synthetic_pilot_site(
                db,
                company_id=company_id,
                site_id=site_id,
                data_dir=SYNTHETIC_DIR,
                app_env="development",
            )
            assert all(count == 0 for count in second.created_counts.values())

        with Session(engine) as db:
            ctx = load_site_planning_context(
                db,
                company_id=company_id,
                site_id=site_id,
                horizon_start=datetime(2026, 12, 21, 5, 0, tzinfo=UTC),
                horizon_end=datetime(2027, 1, 5, 5, 0, tzinfo=UTC),
                include_downtime=True,
            )
            assert len(ctx.dataset.orders) == 30
            assert len({cap.machine_code for cap in ctx.dataset.machine_capabilities}) == 10
            assert len(ctx.dataset.product_routings) == 36
            assert len(ctx.dataset.setup_transitions) == 522
    finally:
        engine.dispose()
