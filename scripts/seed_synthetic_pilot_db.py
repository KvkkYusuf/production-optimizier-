"""Idempotent CLI to bootstrap and seed a local/lab PostgreSQL site with synthetic data.

Refuses to run when APP_ENV=production. Never stores or prints passwords.

Usage example:
    $env:DATABASE_URL = "<from-env-or-secret-manager>"
    $env:PILOT_BOOTSTRAP_PASSWORD = "<strong-lab-password>"
    .venv\\Scripts\\python.exe scripts/seed_synthetic_pilot_db.py
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from bootstrap_pilot_site import BootstrapUserSpec, bootstrap_pilot_entities
from carpet_planner.auth.rbac import Role
from carpet_planner.db.base import create_db_engine, create_session_factory
from carpet_planner.integrations.synthetic_pilot_seeder import (
    assert_not_production_env,
    seed_synthetic_pilot_site,
)


def _resolve_password() -> str:
    env_pw = os.environ.get("PILOT_BOOTSTRAP_PASSWORD", "").strip()
    if env_pw:
        return env_pw
    return getpass.getpass("Initial synthetic lab user password (min 12 chars, Aa1): ")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Bootstrap and seed a non-production PostgreSQL site with synthetic lab data."
    )
    parser.add_argument("--company", default="Sentetik Hali Lab A.S.", help="Company name.")
    parser.add_argument("--site", default="SYN_LAB_01", help="Site/factory name.")
    parser.add_argument("--timezone", default="Europe/Istanbul", help="IANA timezone.")
    parser.add_argument(
        "--data-dir",
        default="data/synthetic_pilot",
        help="Path to synthetic CSV directory.",
    )
    parser.add_argument(
        "--admin-email",
        default="admin@syn-lab.local",
        help="Initial admin user email.",
    )
    parser.add_argument(
        "--manager-email",
        default="manager@syn-lab.local",
        help="Initial production_manager user email.",
    )
    parser.add_argument(
        "--planner-email",
        default="planner@syn-lab.local",
        help="Initial planner user email.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and compute seed counts without committing changes.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    assert_not_production_env()

    users = [
        BootstrapUserSpec(email=args.admin_email, full_name="Synthetic Lab Admin", role=Role.ADMIN),
        BootstrapUserSpec(
            email=args.manager_email,
            full_name="Synthetic Lab Manager",
            role=Role.PRODUCTION_MANAGER,
        ),
        BootstrapUserSpec(
            email=args.planner_email,
            full_name="Synthetic Lab Planner",
            role=Role.PLANNER,
        ),
    ]
    password = _resolve_password()
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as db:
            boot_result = bootstrap_pilot_entities(
                db,
                company_name=args.company,
                site_name=args.site,
                timezone=args.timezone,
                users=users,
                initial_password=password,
                dry_run=args.dry_run,
            )
            if args.dry_run:
                print(
                    json.dumps(
                        {
                            "dry_run": True,
                            "synthetic": True,
                            "note": (
                                "Bootstrap dry-run rolled back; re-run without --dry-run "
                                "to commit synthetic lab entities and seed data."
                            ),
                            "company_id": str(boot_result.company_id),
                            "site_id": str(boot_result.site_id),
                        },
                        indent=2,
                        ensure_ascii=True,
                    )
                )
                return 0

            seed_summary = seed_synthetic_pilot_site(
                db,
                company_id=boot_result.company_id,
                site_id=boot_result.site_id,
                data_dir=Path(args.data_dir),
                dry_run=False,
            )
    finally:
        engine.dispose()

    output = seed_summary.to_dict()
    output["created_users"] = list(boot_result.created_users)
    output["existing_users"] = list(boot_result.existing_users)
    print(json.dumps(output, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
