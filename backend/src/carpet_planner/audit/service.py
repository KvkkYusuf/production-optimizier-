"""Audit logging service and recursive sensitive-field redaction."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from carpet_planner.auth.rbac import Permission, Principal, require_permission
from carpet_planner.db.models import AuditLog

SENSITIVE_KEY_FRAGMENTS: tuple[str, ...] = (
    "password",
    "token",
    "secret",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "credential",
)

_REDACTED = "[REDACTED]"


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(fragment in lowered for fragment in SENSITIVE_KEY_FRAGMENTS)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            sanitized[key_str] = _REDACTED if _is_sensitive_key(key_str) else _sanitize_value(v)
        return sanitized
    if isinstance(value, list | tuple):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def sanitize_audit_payload(payload: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Redact sensitive keys recursively and normalize values for JSONB storage."""
    if payload is None:
        return None
    sanitized = _sanitize_value(payload)
    if not isinstance(sanitized, dict):
        raise TypeError("Audit payload must sanitize to a dictionary.")
    return sanitized


def record_audit_event(
    db: Session,
    *,
    company_id: uuid.UUID,
    user_id: uuid.UUID | None,
    entity_type: str,
    action: str,
    entity_id: uuid.UUID | None = None,
    old_values: Mapping[str, Any] | None = None,
    new_values: Mapping[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable audit log record with sensitive fields redacted."""
    entry = AuditLog(
        company_id=company_id,
        user_id=user_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        old_values=sanitize_audit_payload(old_values),
        new_values=sanitize_audit_payload(new_values),
    )
    db.add(entry)
    return entry


def list_audit_logs(
    db: Session,
    *,
    principal: Principal,
    limit: int = 100,
    offset: int = 0,
) -> list[AuditLog]:
    """List audit log records strictly scoped to the authenticated principal's company."""
    require_permission(principal, Permission.AUDIT_READ)
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")
    if offset < 0:
        raise ValueError("offset must be >= 0")

    stmt = (
        select(AuditLog)
        .where(AuditLog.company_id == principal.company_id)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(stmt))
