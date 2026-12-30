"""Transactional plan versioning, approval, single-active-plan swap, and audit service."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import (
    AuthorizationError,
    Permission,
    Principal,
    authorize,
    has_permission,
    require_permission,
)
from carpet_planner.db.models import ProductionPlan, Site
from carpet_planner.planning.lifecycle import (
    PlanStatus,
    validate_plan_activation,
    validate_plan_approval,
    validate_plan_transition,
    validate_row_version,
)
from carpet_planner.tenancy.service import ConflictError, NotFoundError


@dataclass(frozen=True)
class PlanActivationResult:
    """Outcome of activating an approved plan, including any superseded predecessor."""

    plan: ProductionPlan
    superseded_plan_id: uuid.UUID | None


def _normalize_utc(dt: datetime, *, field_name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone offset.")
    return dt.astimezone(UTC)


def _load_scoped_plan(
    db: Session,
    principal: Principal,
    *,
    plan_id: uuid.UUID,
    for_update: bool,
) -> ProductionPlan:
    if not principal.allowed_site_ids:
        raise NotFoundError()

    stmt = (
        select(ProductionPlan)
        .join(Site, Site.id == ProductionPlan.site_id)
        .where(
            ProductionPlan.id == plan_id,
            Site.company_id == principal.company_id,
            ProductionPlan.site_id.in_(principal.allowed_site_ids),
        )
    )
    if for_update:
        stmt = stmt.with_for_update()

    plan = db.scalar(stmt)
    if plan is None:
        raise NotFoundError()
    return plan


def create_draft_plan(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    plan_name: str,
    horizon_start: datetime,
    horizon_end: datetime,
    objective_config: dict[str, Any] | None = None,
    solver_status: str | None = None,
    objective_value: Decimal | None = None,
) -> ProductionPlan:
    """Create a versioned draft production plan inside an authorized site."""
    authorize(
        principal,
        Permission.PLANS_CREATE,
        company_id=principal.company_id,
        site_id=site_id,
    )
    start_utc = _normalize_utc(horizon_start, field_name="horizon_start")
    end_utc = _normalize_utc(horizon_end, field_name="horizon_end")
    if end_utc <= start_utc:
        raise ValueError("horizon_end must be strictly after horizon_start.")

    clean_name = plan_name.strip()
    if not clean_name:
        raise ValueError("plan_name must not be blank.")

    site = db.scalar(
        select(Site)
        .where(Site.id == site_id, Site.company_id == principal.company_id)
        .with_for_update()
    )
    if site is None:
        raise NotFoundError()

    current_max = db.scalar(
        select(func.coalesce(func.max(ProductionPlan.version_no), 0)).where(
            ProductionPlan.site_id == site_id,
            ProductionPlan.plan_name == clean_name,
        )
    )
    next_version = int(current_max or 0) + 1

    plan = ProductionPlan(
        site_id=site_id,
        plan_name=clean_name,
        version_no=next_version,
        horizon_start=start_utc,
        horizon_end=end_utc,
        status=PlanStatus.DRAFT.value,
        row_version=1,
        objective_config=dict(objective_config) if objective_config is not None else {},
        solver_status=solver_status,
        objective_value=objective_value,
        created_by=principal.user_id,
        approved_by=None,
        approved_at=None,
    )
    db.add(plan)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="production_plan",
        entity_id=plan.id,
        action="create_draft",
        new_values={
            "site_id": site_id,
            "plan_name": clean_name,
            "version_no": next_version,
            "status": plan.status,
        },
    )
    db.commit()
    return plan


def list_plans(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID | None = None,
    status: PlanStatus | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[ProductionPlan]:
    """List plans scoped to the caller's company and authorized sites."""
    authorize(
        principal,
        Permission.PLANS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    if not principal.allowed_site_ids:
        return []

    stmt = (
        select(ProductionPlan)
        .join(Site, Site.id == ProductionPlan.site_id)
        .where(Site.company_id == principal.company_id)
    )
    if site_id is not None:
        stmt = stmt.where(ProductionPlan.site_id == site_id)
    else:
        stmt = stmt.where(ProductionPlan.site_id.in_(principal.allowed_site_ids))
    if status is not None:
        stmt = stmt.where(ProductionPlan.status == status.value)

    stmt = stmt.order_by(ProductionPlan.created_at.desc(), ProductionPlan.version_no.desc(), ProductionPlan.id.desc()).offset(offset).limit(limit)
    return list(db.scalars(stmt))


def get_plan(
    db: Session,
    principal: Principal,
    *,
    plan_id: uuid.UUID,
) -> ProductionPlan:
    """Fetch a single plan strictly inside the caller's company and site scope."""
    authorize(principal, Permission.PLANS_READ, company_id=principal.company_id)
    return _load_scoped_plan(db, principal, plan_id=plan_id, for_update=False)


def get_active_plan(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
) -> ProductionPlan | None:
    """Return the single active production plan for an authorized site, if any."""
    authorize(
        principal,
        Permission.PLANS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    return db.scalar(
        select(ProductionPlan)
        .join(Site, Site.id == ProductionPlan.site_id)
        .where(
            Site.company_id == principal.company_id,
            ProductionPlan.site_id == site_id,
            ProductionPlan.status == PlanStatus.ACTIVE.value,
        )
    )


def approve_plan(
    db: Session,
    principal: Principal,
    *,
    plan_id: uuid.UUID,
    expected_row_version: int,
    now: datetime | None = None,
) -> ProductionPlan:
    """Approve a draft plan with RBAC, self-approval ban, and optimistic concurrency."""
    require_permission(principal, Permission.PLANS_APPROVE)
    plan = _load_scoped_plan(db, principal, plan_id=plan_id, for_update=True)

    validate_row_version(expected=expected_row_version, actual=plan.row_version)
    validate_plan_approval(
        current=PlanStatus(plan.status),
        created_by=plan.created_by,
        approver_id=principal.user_id,
    )

    current_time = now if now is not None else datetime.now(UTC)
    old_values = {
        "status": plan.status,
        "approved_by": plan.approved_by,
        "approved_at": plan.approved_at,
        "row_version": plan.row_version,
    }
    plan.status = PlanStatus.APPROVED.value
    plan.approved_by = principal.user_id
    plan.approved_at = current_time
    plan.row_version += 1

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="production_plan",
        entity_id=plan.id,
        action="approve",
        old_values=old_values,
        new_values={
            "status": plan.status,
            "approved_by": plan.approved_by,
            "approved_at": plan.approved_at,
            "row_version": plan.row_version,
        },
    )
    db.commit()
    return plan


def activate_plan(
    db: Session,
    principal: Principal,
    *,
    plan_id: uuid.UUID,
    expected_row_version: int,
) -> PlanActivationResult:
    """Atomically activate an approved plan and supersede any previous active plan on the site."""
    require_permission(principal, Permission.PLANS_ACTIVATE)

    scoped = _load_scoped_plan(db, principal, plan_id=plan_id, for_update=False)
    site_id = scoped.site_id

    # Serialize activations on the site row so uq_active_plan swaps cannot race.
    db.scalar(
        select(Site)
        .where(Site.id == site_id, Site.company_id == principal.company_id)
        .with_for_update()
    )
    plan = _load_scoped_plan(db, principal, plan_id=plan_id, for_update=True)

    validate_row_version(expected=expected_row_version, actual=plan.row_version)
    validate_plan_activation(
        current=PlanStatus(plan.status),
        approved_by=plan.approved_by,
        approved_at=plan.approved_at,
    )

    previous_active = db.scalar(
        select(ProductionPlan)
        .where(
            ProductionPlan.site_id == site_id,
            ProductionPlan.status == PlanStatus.ACTIVE.value,
        )
        .with_for_update()
    )
    superseded_plan_id: uuid.UUID | None = None
    if previous_active is not None:
        superseded_plan_id = previous_active.id
        prev_old = {
            "status": previous_active.status,
            "row_version": previous_active.row_version,
        }
        previous_active.status = PlanStatus.SUPERSEDED.value
        previous_active.row_version += 1
        # Flush superseded status before setting new active row to satisfy uq_active_plan.
        db.flush()
        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type="production_plan",
            entity_id=previous_active.id,
            action="supersede",
            old_values=prev_old,
            new_values={
                "status": previous_active.status,
                "row_version": previous_active.row_version,
                "superseded_by_plan_id": plan.id,
            },
        )

    plan_old = {"status": plan.status, "row_version": plan.row_version}
    plan.status = PlanStatus.ACTIVE.value
    plan.row_version += 1
    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="production_plan",
        entity_id=plan.id,
        action="activate",
        old_values=plan_old,
        new_values={
            "status": plan.status,
            "row_version": plan.row_version,
            "superseded_plan_id": superseded_plan_id,
        },
    )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError() from exc

    return PlanActivationResult(plan=plan, superseded_plan_id=superseded_plan_id)


def archive_plan(
    db: Session,
    principal: Principal,
    *,
    plan_id: uuid.UUID,
    expected_row_version: int,
) -> ProductionPlan:
    """Archive a non-active plan (planners may archive drafts; managers may archive any eligible)."""
    can_approve = has_permission(principal.role, Permission.PLANS_APPROVE)
    can_create = has_permission(principal.role, Permission.PLANS_CREATE)
    if not (can_approve or can_create):
        raise AuthorizationError("PERMISSION_DENIED")

    plan = _load_scoped_plan(db, principal, plan_id=plan_id, for_update=True)
    current_status = PlanStatus(plan.status)
    if not can_approve and current_status != PlanStatus.DRAFT:
        raise AuthorizationError("PERMISSION_DENIED")

    validate_row_version(expected=expected_row_version, actual=plan.row_version)
    validate_plan_transition(current_status, PlanStatus.ARCHIVED)

    old_values = {"status": plan.status, "row_version": plan.row_version}
    plan.status = PlanStatus.ARCHIVED.value
    plan.row_version += 1
    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="production_plan",
        entity_id=plan.id,
        action="archive",
        old_values=old_values,
        new_values={"status": plan.status, "row_version": plan.row_version},
    )
    db.commit()
    return plan
