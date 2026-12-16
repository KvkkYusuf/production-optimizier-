"""Idempotent pilot company, site, and initial user bootstrap CLI.

Usage example:
    $env:DATABASE_URL = "<from-secret-manager>"
    $env:PILOT_BOOTSTRAP_PASSWORD = "<strong-temp-password>"
    .venv\\Scripts\\python.exe scripts/bootstrap_pilot_site.py `
        --company "Pilot Hali A.S." `
        --site "Gaziantep Merkez" `
        --timezone "Europe/Istanbul" `
        --admin-email admin@example.com `
        --manager-email manager@example.com `
        --planner-email planner@example.com
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.rbac import Role
from carpet_planner.db.base import create_db_engine, create_session_factory
from carpet_planner.db.models import Company, Site, User, UserSite


@dataclass(frozen=True)
class BootstrapUserSpec:
    """Specification for an initial pilot user account."""

    email: str
    full_name: str
    role: Role


@dataclass(frozen=True)
class BootstrapResult:
    """Outcome summary of idempotent pilot entity provisioning."""

    company_id: uuid.UUID
    site_id: uuid.UUID
    created_company: bool
    created_site: bool
    created_users: tuple[str, ...]
    existing_users: tuple[str, ...]
    dry_run: bool


def validate_bootstrap_password(password: str) -> None:
    """Enforce baseline password strength before writing pilot user accounts."""
    if len(password) < 12:
        raise ValueError("Bootstrap password must be at least 12 characters long.")
    if not any(ch.isupper() for ch in password):
        raise ValueError("Bootstrap password must include at least one uppercase letter.")
    if not any(ch.islower() for ch in password):
        raise ValueError("Bootstrap password must include at least one lowercase letter.")
    if not any(ch.isdigit() for ch in password):
        raise ValueError("Bootstrap password must include at least one digit.")


def bootstrap_pilot_entities(
    db: Session,
    *,
    company_name: str,
    site_name: str,
    timezone: str,
    users: Sequence[BootstrapUserSpec],
    initial_password: str,
    dry_run: bool = False,
) -> BootstrapResult:
    """Create or verify pilot company, site, initial RBAC users, and site memberships."""
    clean_company = company_name.strip()
    clean_site = site_name.strip()
    clean_tz = timezone.strip()
    if not clean_company or not clean_site:
        raise ValueError("company_name and site_name must be non-empty.")
    ZoneInfo(clean_tz)
    validate_bootstrap_password(initial_password)

    company = db.scalar(select(Company).where(Company.name == clean_company))
    created_company = False
    if company is None:
        company = Company(name=clean_company)
        db.add(company)
        db.flush()
        created_company = True

    site = db.scalar(
        select(Site).where(Site.company_id == company.id, Site.name == clean_site)
    )
    created_site = False
    if site is None:
        site = Site(company_id=company.id, name=clean_site, timezone=clean_tz)
        db.add(site)
        db.flush()
        created_site = True

    created_users: list[str] = []
    existing_users: list[str] = []
    for spec in users:
        normalized_email = spec.email.strip().lower()
        if not normalized_email or "@" not in normalized_email:
            raise ValueError(f"Invalid email address: {spec.email!r}")
        user = db.scalar(
            select(User).where(
                User.company_id == company.id,
                User.email == normalized_email,
            )
        )
        if user is None:
            user = User(
                company_id=company.id,
                email=normalized_email,
                password_hash=hash_password(initial_password),
                full_name=spec.full_name.strip() or normalized_email,
                role=str(spec.role),
                is_active=True,
            )
            db.add(user)
            db.flush()
            created_users.append(normalized_email)
        else:
            existing_users.append(normalized_email)

        membership = db.scalar(
            select(UserSite).where(
                UserSite.company_id == company.id,
                UserSite.user_id == user.id,
                UserSite.site_id == site.id,
            )
        )
        if membership is None:
            db.add(UserSite(company_id=company.id, user_id=user.id, site_id=site.id))

    if not dry_run:
        record_audit_event(
            db,
            company_id=company.id,
            user_id=None,
            entity_type="site",
            entity_id=site.id,
            action="pilot_bootstrap",
            new_values={
                "company_name": clean_company,
                "site_name": clean_site,
                "timezone": clean_tz,
                "created_company": created_company,
                "created_site": created_site,
                "created_users": created_users,
                "existing_users": existing_users,
            },
        )
        db.commit()
    else:
        db.rollback()

    return BootstrapResult(
        company_id=company.id,
        site_id=site.id,
        created_company=created_company,
        created_site=created_site,
        created_users=tuple(created_users),
        existing_users=tuple(existing_users),
        dry_run=dry_run,
    )


def _resolve_password() -> str:
    env_pw = os.environ.get("PILOT_BOOTSTRAP_PASSWORD", "").strip()
    if env_pw:
        return env_pw
    return getpass.getpass("Initial pilot user password (min 12 chars, Aa1): ")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for pilot provisioning without exposing secrets in argv."""
    parser = argparse.ArgumentParser(description="Bootstrap pilot company, site, and RBAC users.")
    parser.add_argument("--company", required=True, help="Pilot company name.")
    parser.add_argument("--site", required=True, help="Pilot site/factory name.")
    parser.add_argument("--timezone", default="Europe/Istanbul", help="IANA timezone.")
    parser.add_argument("--admin-email", required=True, help="Initial admin user email.")
    parser.add_argument(
        "--manager-email",
        help="Optional production_manager user email for plan approval separation of duties.",
    )
    parser.add_argument(
        "--planner-email",
        help="Optional planner user email for CSV/Excel imports and optimization runs.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and compute provisioning diff without committing changes.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for idempotent pilot bootstrap."""
    args = parse_args(argv)
    users = [
        BootstrapUserSpec(
            email=args.admin_email,
            full_name="Pilot Admin",
            role=Role.ADMIN,
        )
    ]
    if args.manager_email:
        users.append(
            BootstrapUserSpec(
                email=args.manager_email,
                full_name="Pilot Production Manager",
                role=Role.PRODUCTION_MANAGER,
            )
        )
    if args.planner_email:
        users.append(
            BootstrapUserSpec(
                email=args.planner_email,
                full_name="Pilot Planner",
                role=Role.PLANNER,
            )
        )

    password = _resolve_password()
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as db:
            result = bootstrap_pilot_entities(
                db,
                company_name=args.company,
                site_name=args.site,
                timezone=args.timezone,
                users=users,
                initial_password=password,
                dry_run=args.dry_run,
            )
    finally:
        engine.dispose()

    print(
        json.dumps(
            {
                "company_id": str(result.company_id),
                "site_id": str(result.site_id),
                "created_company": result.created_company,
                "created_site": result.created_site,
                "created_users": list(result.created_users),
                "existing_users": list(result.existing_users),
                "dry_run": result.dry_run,
            },
            indent=2,
            ensure_ascii=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
