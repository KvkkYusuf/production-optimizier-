"""KVKK retention purge and tenant-scoped PII anonymization service."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.passwords import hash_password
from carpet_planner.auth.rbac import Permission, Principal, require_permission
from carpet_planner.db.models import OrderRow, User, UserSession
from carpet_planner.tenancy.service import NotFoundError


@dataclass(frozen=True)
class SessionPurgeResult:
    """Summary of expired/revoked sessions removed by retention purge."""

    purged_sessions: int
    cutoff: datetime


def purge_expired_sessions(
    db: Session,
    *,
    principal: Principal,
    retention_days: int = 30,
    now: datetime | None = None,
) -> SessionPurgeResult:
    """Purge expired or long-revoked sessions belonging strictly to the caller's company."""
    require_permission(principal, Permission.USERS_MANAGE)
    if retention_days < 1:
        raise ValueError("retention_days must be >= 1")

    current_time = now if now is not None else datetime.now(UTC)
    cutoff = current_time - timedelta(days=retention_days)

    company_user_ids = select(User.id).where(User.company_id == principal.company_id)
    stmt = delete(UserSession).where(
        UserSession.user_id.in_(company_user_ids),
        or_(
            UserSession.expires_at < cutoff,
            and_(UserSession.revoked_at.is_not(None), UserSession.revoked_at < cutoff),
        ),
    )
    result = cast(CursorResult[Any], db.execute(stmt))
    purged_count = int(result.rowcount or 0)

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="session",
        action="retention_purge",
        new_values={
            "purged_sessions": purged_count,
            "retention_days": retention_days,
        },
    )
    db.commit()
    return SessionPurgeResult(purged_sessions=purged_count, cutoff=cutoff)


def anonymize_user_pii(
    db: Session,
    *,
    principal: Principal,
    target_user_id: uuid.UUID,
    now: datetime | None = None,
) -> User:
    """Anonymize a company user's personal data and revoke active sessions without logging PII."""
    require_permission(principal, Permission.USERS_MANAGE)
    if target_user_id == principal.user_id:
        raise ValueError("Cannot anonymize own active admin account")

    user = db.scalar(
        select(User)
        .where(
            User.id == target_user_id,
            User.company_id == principal.company_id,
        )
        .with_for_update()
    )
    if user is None:
        raise NotFoundError()

    current_time = now if now is not None else datetime.now(UTC)
    user.is_active = False
    user.email = f"anon-{user.id.hex[:12]}@redacted.invalid"
    user.full_name = "Anonymized User"
    user.password_hash = hash_password(secrets.token_urlsafe(32))

    db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=current_time)
    )
    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="user",
        entity_id=user.id,
        action="anonymize_pii",
        old_values={"pii_anonymized": False},
        new_values={"pii_anonymized": True},
    )
    db.commit()
    return user


def anonymize_completed_order_customer(
    db: Session,
    *,
    principal: Principal,
    order_id: uuid.UUID,
) -> OrderRow:
    """Anonymize customer_name on a completed/cancelled order in the admin's company & sites."""
    require_permission(principal, Permission.USERS_MANAGE)
    if not principal.allowed_site_ids:
        raise NotFoundError()

    order = db.scalar(
        select(OrderRow)
        .where(
            OrderRow.id == order_id,
            OrderRow.company_id == principal.company_id,
            OrderRow.site_id.in_(principal.allowed_site_ids),
        )
        .with_for_update()
    )
    if order is None:
        raise NotFoundError()

    if order.status not in {"completed", "cancelled"}:
        raise ValueError("Only completed or cancelled orders may be anonymized")

    order.customer_name = f"ANON-{order.id.hex[:12]}"
    order.row_version += 1
    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="order",
        entity_id=order.id,
        action="anonymize_customer",
        old_values={"customer_anonymized": False},
        new_values={"customer_anonymized": True},
    )
    db.commit()
    return order
