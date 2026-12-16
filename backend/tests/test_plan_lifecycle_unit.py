"""Unit tests for pure-domain production plan lifecycle and optimistic concurrency."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from carpet_planner.planning.lifecycle import (
    ALLOWED_PLAN_TRANSITIONS,
    InvalidPlanTransitionError,
    PlanStatus,
    SelfApprovalForbiddenError,
    StalePlanVersionError,
    validate_plan_activation,
    validate_plan_approval,
    validate_plan_transition,
    validate_row_version,
)


def test_allowed_and_forbidden_plan_transitions_exhaustive() -> None:
    for current in PlanStatus:
        allowed = ALLOWED_PLAN_TRANSITIONS[current]
        for target in PlanStatus:
            if target in allowed:
                validate_plan_transition(current, target)
            else:
                with pytest.raises(InvalidPlanTransitionError) as exc_info:
                    validate_plan_transition(current, target)
                assert exc_info.value.current_status == current
                assert exc_info.value.target_status == target

    # Explicit critical invariants
    with pytest.raises(InvalidPlanTransitionError):
        validate_plan_transition(PlanStatus.DRAFT, PlanStatus.ACTIVE)
    with pytest.raises(InvalidPlanTransitionError):
        validate_plan_transition(PlanStatus.ACTIVE, PlanStatus.ARCHIVED)
    with pytest.raises(InvalidPlanTransitionError):
        validate_plan_transition(PlanStatus.SUPERSEDED, PlanStatus.ACTIVE)


def test_plan_approval_forbids_self_approval_and_non_draft() -> None:
    creator_id = uuid.uuid4()
    approver_id = uuid.uuid4()

    validate_plan_approval(
        current=PlanStatus.DRAFT,
        created_by=creator_id,
        approver_id=approver_id,
    )

    with pytest.raises(SelfApprovalForbiddenError):
        validate_plan_approval(
            current=PlanStatus.DRAFT,
            created_by=creator_id,
            approver_id=creator_id,
        )

    with pytest.raises(InvalidPlanTransitionError):
        validate_plan_approval(
            current=PlanStatus.APPROVED,
            created_by=creator_id,
            approver_id=approver_id,
        )


def test_plan_activation_requires_approved_status_and_metadata() -> None:
    approver_id = uuid.uuid4()
    now = datetime.now(UTC)

    validate_plan_activation(
        current=PlanStatus.APPROVED,
        approved_by=approver_id,
        approved_at=now,
    )

    with pytest.raises(InvalidPlanTransitionError):
        validate_plan_activation(
            current=PlanStatus.DRAFT,
            approved_by=approver_id,
            approved_at=now,
        )

    with pytest.raises(InvalidPlanTransitionError):
        validate_plan_activation(
            current=PlanStatus.APPROVED,
            approved_by=None,
            approved_at=now,
        )

    with pytest.raises(InvalidPlanTransitionError):
        validate_plan_activation(
            current=PlanStatus.APPROVED,
            approved_by=approver_id,
            approved_at=None,
        )


def test_optimistic_row_version_check() -> None:
    validate_row_version(expected=2, actual=2)
    with pytest.raises(StalePlanVersionError) as exc_info:
        validate_row_version(expected=1, actual=2)
    assert exc_info.value.expected_version == 1
    assert exc_info.value.actual_version == 2
