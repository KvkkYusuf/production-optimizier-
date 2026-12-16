"""Pure-domain production plan lifecycle state machine and concurrency invariants."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum


class PlanStatus(StrEnum):
    """Allowed production plan lifecycle states matching PostgreSQL CHECK constraint."""

    DRAFT = "draft"
    APPROVED = "approved"
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"


ALLOWED_PLAN_TRANSITIONS: Mapping[PlanStatus, frozenset[PlanStatus]] = {
    PlanStatus.DRAFT: frozenset({PlanStatus.APPROVED, PlanStatus.ARCHIVED}),
    PlanStatus.APPROVED: frozenset({PlanStatus.ACTIVE, PlanStatus.ARCHIVED}),
    PlanStatus.ACTIVE: frozenset({PlanStatus.SUPERSEDED}),
    PlanStatus.SUPERSEDED: frozenset({PlanStatus.ARCHIVED}),
    PlanStatus.ARCHIVED: frozenset(),
}


class InvalidPlanTransitionError(ValueError):
    """Raised when a requested plan lifecycle state transition is forbidden."""

    def __init__(self, current_status: PlanStatus, target_status: PlanStatus) -> None:
        self.current_status = current_status
        self.target_status = target_status
        super().__init__(
            f"Cannot transition production plan from '{current_status}' to '{target_status}'."
        )


class SelfApprovalForbiddenError(ValueError):
    """Raised when a user attempts to approve a plan draft they created."""

    def __init__(self) -> None:
        super().__init__("Self-approval is forbidden")


class StalePlanVersionError(ValueError):
    """Raised on optimistic concurrency mismatch against ``production_plans.row_version``."""

    def __init__(self, expected_version: int, actual_version: int) -> None:
        self.expected_version = expected_version
        self.actual_version = actual_version
        super().__init__(
            f"Stale plan version: expected {expected_version}, actual {actual_version}."
        )


def validate_plan_transition(current: PlanStatus, target: PlanStatus) -> None:
    """Validate that ``current -> target`` is an explicit allowed transition."""
    allowed = ALLOWED_PLAN_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidPlanTransitionError(current, target)


def validate_plan_approval(
    *,
    current: PlanStatus,
    created_by: uuid.UUID | None,
    approver_id: uuid.UUID,
) -> None:
    """Ensure only draft plans can be approved and never by their own creator."""
    validate_plan_transition(current, PlanStatus.APPROVED)
    if created_by is not None and created_by == approver_id:
        raise SelfApprovalForbiddenError()


def validate_plan_activation(
    *,
    current: PlanStatus,
    approved_by: uuid.UUID | None,
    approved_at: datetime | None,
) -> None:
    """Ensure only explicitly approved plans with approval metadata can become active."""
    validate_plan_transition(current, PlanStatus.ACTIVE)
    if approved_by is None or approved_at is None:
        raise InvalidPlanTransitionError(current, PlanStatus.ACTIVE)


def validate_row_version(*, expected: int, actual: int) -> None:
    """Enforce optimistic concurrency on plan updates."""
    if expected != actual:
        raise StalePlanVersionError(expected, actual)
