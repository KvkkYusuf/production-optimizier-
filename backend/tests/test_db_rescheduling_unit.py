"""Unit tests for Phase 9 calendar event RBAC helpers and validation bounds."""

from __future__ import annotations

import uuid

import pytest

from carpet_planner.auth.rbac import AuthorizationError, Principal, Role
from carpet_planner.optimization.db_reschedule_service import (
    ALLOWED_CALENDAR_EVENT_TYPES,
    RescheduleValidationError,
    authorize_calendar_event_write,
)


def _principal(role: Role, company_id: uuid.UUID, site_ids: frozenset[uuid.UUID]) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        company_id=company_id,
        email=f"{role.value}@mill.example",
        full_name=role.value,
        role=role,
        allowed_site_ids=site_ids,
        session_token_hash="tok-hash",
    )


def test_authorize_calendar_event_write_rbac_and_site_scope() -> None:
    comp_a = uuid.uuid4()
    comp_b = uuid.uuid4()
    site_a1 = uuid.uuid4()
    site_a2 = uuid.uuid4()

    for allowed_role in (Role.MAINTENANCE, Role.PLANNER, Role.ADMIN):
        authorize_calendar_event_write(
            _principal(allowed_role, comp_a, frozenset({site_a1})),
            company_id=comp_a,
            site_id=site_a1,
        )

    for denied_role in (Role.VIEWER, Role.OPERATOR, Role.WAREHOUSE, Role.PRODUCTION_MANAGER):
        with pytest.raises(AuthorizationError):
            authorize_calendar_event_write(
                _principal(denied_role, comp_a, frozenset({site_a1})),
                company_id=comp_a,
                site_id=site_a1,
            )

    # Unassigned site in same company -> denied
    with pytest.raises(AuthorizationError):
        authorize_calendar_event_write(
            _principal(Role.MAINTENANCE, comp_a, frozenset({site_a1})),
            company_id=comp_a,
            site_id=site_a2,
        )

    # Different company -> denied
    with pytest.raises(AuthorizationError):
        authorize_calendar_event_write(
            _principal(Role.MAINTENANCE, comp_b, frozenset({site_a1})),
            company_id=comp_a,
            site_id=site_a1,
        )


def test_allowed_event_types_and_validation_error_type() -> None:
    assert ALLOWED_CALENDAR_EVENT_TYPES == frozenset(
        {"maintenance", "planned_stop", "breakdown", "blocked"}
    )
    assert issubclass(RescheduleValidationError, ValueError)
