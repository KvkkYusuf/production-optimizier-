"""Unit tests for Phase 9 calendar event RBAC helpers and validation bounds."""

from __future__ import annotations

import uuid

import pytest

from carpet_planner.auth.rbac import AuthorizationError, Principal, Role
from carpet_planner.optimization.db_reschedule_service import (
    ALLOWED_CALENDAR_EVENT_TYPES,
    ALLOWED_EVENT_SEVERITIES,
    ALLOWED_RESCHEDULE_EVENT_TYPES,
    RescheduleValidationError,
    _validate_event_details,
    authorize_calendar_event_write,
    authorize_reschedule_event_write,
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
    assert ALLOWED_RESCHEDULE_EVENT_TYPES == frozenset(
        {
            "breakdown",
            "maintenance",
            "planned_stop",
            "blocked",
            "urgent_order",
            "material_delay",
            "shift_change",
            "speed_deviation",
        }
    )
    assert ALLOWED_EVENT_SEVERITIES == frozenset({"low", "medium", "high", "critical"})
    assert issubclass(RescheduleValidationError, ValueError)


def test_authorize_reschedule_event_write_and_details_sanitization() -> None:
    comp_a = uuid.uuid4()
    comp_b = uuid.uuid4()
    site_a1 = uuid.uuid4()

    for allowed_role in (Role.MAINTENANCE, Role.PLANNER, Role.ADMIN):
        authorize_reschedule_event_write(
            _principal(allowed_role, comp_a, frozenset({site_a1})),
            company_id=comp_a,
            site_id=site_a1,
        )

    for denied_role in (Role.VIEWER, Role.OPERATOR, Role.WAREHOUSE, Role.PRODUCTION_MANAGER):
        with pytest.raises(AuthorizationError):
            authorize_reschedule_event_write(
                _principal(denied_role, comp_a, frozenset({site_a1})),
                company_id=comp_a,
                site_id=site_a1,
            )

    with pytest.raises(AuthorizationError):
        authorize_reschedule_event_write(
            _principal(Role.PLANNER, comp_b, frozenset({site_a1})),
            company_id=comp_a,
            site_id=site_a1,
        )

    assert _validate_event_details({"shift": "NIGHT", "operators": 1}) == {
        "shift": "NIGHT",
        "operators": 1,
    }
    for bad in (
        {"password": "secret"},
        {"api_key": "abc"},
        {"nested": {"auth_token": "tok"}},
        {"big": "x" * 9000},
    ):
        with pytest.raises(RescheduleValidationError):
            _validate_event_details(bad)
