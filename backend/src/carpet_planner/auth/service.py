"""Session-based authentication application service."""

from __future__ import annotations

import os
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.passwords import (
    hash_password,
    needs_rehash,
    verify_dummy_password,
    verify_password,
)
from carpet_planner.auth.rbac import Principal, Role
from carpet_planner.auth.tokens import (
    derive_csrf_token,
    generate_session_token,
    hash_token,
)
from carpet_planner.db.models import User, UserSession, UserSite


class InvalidCredentialsError(Exception):
    """Raised when login fails; callers must map to a generic HTTP 401 message."""

    def __init__(self) -> None:
        super().__init__("Invalid credentials")


@dataclass(frozen=True)
class AuthSettings:
    """Configuration for server-managed cookie sessions and CSRF protection."""

    session_ttl_seconds: int = 12 * 3600
    cookie_name: str = "cp_session"
    csrf_cookie_name: str = "cp_csrf"
    cookie_secure: bool = True
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    csrf_secret: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    allowed_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")

    @classmethod
    def from_env(cls) -> AuthSettings:
        """Load auth settings from environment variables with safe production guards."""
        app_env = os.environ.get("APP_ENV", "development").strip().lower()
        raw_secret = os.environ.get("SESSION_CSRF_SECRET", "").strip()
        if app_env == "production" and (
            not raw_secret or raw_secret.startswith("change-me") or len(raw_secret) < 16
        ):
            raise RuntimeError(
                "SESSION_CSRF_SECRET must be configured with >= 16 chars in production."
            )
        csrf_secret = raw_secret.encode("utf-8") if raw_secret else secrets.token_bytes(32)

        raw_cookie_secure = os.environ.get("COOKIE_SECURE", "true").strip().lower()
        cookie_secure = raw_cookie_secure not in {"0", "false", "no"}
        if app_env == "production" and not cookie_secure:
            raise RuntimeError("COOKIE_SECURE cannot be false in production.")

        raw_origins = os.environ.get("ALLOWED_ORIGINS", "").strip()
        allowed_origins = (
            tuple(o.strip() for o in raw_origins.split(",") if o.strip())
            if raw_origins
            else ("http://localhost:5173", "http://127.0.0.1:5173")
        )
        if app_env == "production" and (
            not allowed_origins
            or any(origin == "*" or not origin.startswith("https://") for origin in allowed_origins)
        ):
            raise RuntimeError("ALLOWED_ORIGINS must use https:// origins in production.")

        return cls(
            cookie_secure=cookie_secure,
            csrf_secret=csrf_secret,
            allowed_origins=allowed_origins,
        )


@dataclass(frozen=True)
class LoginResult:
    """Result returned on successful authentication and session creation."""

    principal: Principal
    raw_session_token: str
    csrf_token: str
    expires_at: datetime


def _load_principal_sites(db: Session, *, company_id: uuid.UUID, user_id: uuid.UUID) -> frozenset[uuid.UUID]:
    site_rows = db.scalars(
        select(UserSite.site_id).where(
            UserSite.company_id == company_id,
            UserSite.user_id == user_id,
        )
    )
    return frozenset(site_rows)


def authenticate_and_create_session(
    db: Session,
    *,
    email: str,
    password: str,
    settings: AuthSettings,
    company_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> LoginResult:
    """Verify credentials against Argon2id hash, create server session, and audit outcome."""
    normalized_email = email.strip().lower()
    if not normalized_email or not password:
        verify_dummy_password(password)
        raise InvalidCredentialsError()

    stmt = select(User).where(func.lower(User.email) == normalized_email)
    if company_id is not None:
        stmt = stmt.where(User.company_id == company_id)

    candidates = list(db.scalars(stmt))
    if not candidates:
        verify_dummy_password(password)
        raise InvalidCredentialsError()

    user: User | None = None
    if len(candidates) == 1:
        candidate = candidates[0]
        pw_ok = verify_password(candidate.password_hash, password)
        if not candidate.is_active:
            record_audit_event(
                db,
                company_id=candidate.company_id,
                user_id=candidate.id,
                entity_type="session",
                action="login_failed",
                new_values={"reason": "inactive_user"},
            )
            db.commit()
            raise InvalidCredentialsError()
        if not pw_ok:
            record_audit_event(
                db,
                company_id=candidate.company_id,
                user_id=candidate.id,
                entity_type="session",
                action="login_failed",
                new_values={"reason": "bad_password"},
            )
            db.commit()
            raise InvalidCredentialsError()
        user = candidate
    else:
        # Evaluate all candidates to avoid leaking whether an email exists across companies.
        active_matches: list[User] = []
        for candidate in candidates:
            pw_ok = verify_password(candidate.password_hash, password)
            if pw_ok and candidate.is_active:
                active_matches.append(candidate)
        if len(active_matches) != 1:
            raise InvalidCredentialsError()
        user = active_matches[0]

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    current_time = now if now is not None else datetime.now(UTC)
    expires_at = current_time + timedelta(seconds=settings.session_ttl_seconds)
    raw_token = generate_session_token()
    token_hash = hash_token(raw_token)

    db.add(
        UserSession(
            token_hash=token_hash,
            user_id=user.id,
            expires_at=expires_at,
        )
    )
    allowed_site_ids = _load_principal_sites(db, company_id=user.company_id, user_id=user.id)
    principal = Principal(
        user_id=user.id,
        company_id=user.company_id,
        email=user.email,
        full_name=user.full_name,
        role=Role(user.role),
        allowed_site_ids=allowed_site_ids,
        session_token_hash=token_hash,
    )
    record_audit_event(
        db,
        company_id=user.company_id,
        user_id=user.id,
        entity_type="session",
        action="login_success",
        new_values={"role": user.role},
    )
    db.commit()

    csrf_token = derive_csrf_token(settings.csrf_secret, token_hash)
    return LoginResult(
        principal=principal,
        raw_session_token=raw_token,
        csrf_token=csrf_token,
        expires_at=expires_at,
    )


def resolve_session_principal(
    db: Session,
    *,
    raw_token: str,
    now: datetime | None = None,
) -> Principal | None:
    """Resolve an active, unrevoked session token into a Principal via one indexed query."""
    if not raw_token:
        return None
    token_hash = hash_token(raw_token)
    current_time = now if now is not None else datetime.now(UTC)

    stmt = (
        select(User.id, User.company_id, User.email, User.full_name, User.role, UserSite.site_id)
        .join(UserSession, UserSession.user_id == User.id)
        .outerjoin(
            UserSite,
            and_(UserSite.user_id == User.id, UserSite.company_id == User.company_id),
        )
        .where(
            UserSession.token_hash == token_hash,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > current_time,
            User.is_active.is_(True),
        )
    )
    rows = db.execute(stmt).all()
    if not rows:
        return None

    user = rows[0]
    allowed_site_ids = frozenset(row.site_id for row in rows if row.site_id is not None)
    return Principal(
        user_id=user.id,
        company_id=user.company_id,
        email=user.email,
        full_name=user.full_name,
        role=Role(user.role),
        allowed_site_ids=allowed_site_ids,
        session_token_hash=token_hash,
    )


def revoke_session(
    db: Session,
    *,
    principal: Principal,
    now: datetime | None = None,
) -> None:
    """Revoke the current server-side session and record a logout audit event."""
    current_time = now if now is not None else datetime.now(UTC)
    db.execute(
        update(UserSession)
        .where(
            UserSession.token_hash == principal.session_token_hash,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=current_time)
    )
    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="session",
        action="logout",
    )
    db.commit()
