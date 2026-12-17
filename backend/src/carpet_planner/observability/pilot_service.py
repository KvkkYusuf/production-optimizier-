"""Pilot governance, operator/manager feedback, and baseline-vs-pilot KPI evaluation services."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import AuthorizationError, Permission, Principal, Role, authorize
from carpet_planner.db.models import (
    PilotFeedbackEntry,
    PilotKpiBaseline,
    ProductionPlan,
    Site,
    User,
)
from carpet_planner.tenancy.service import NotFoundError

FeedbackCategory = Literal[
    "plan_review",
    "operator_feedback",
    "uat_check",
    "data_quality",
    "usability",
    "incident",
]
FeedbackOutcome = Literal["approved", "needs_adjustment", "blocked", "note"]
KpiPeriodType = Literal["baseline", "pilot"]
KpiDataSource = Literal["measured_factory", "synthetic_demo"]

_VALID_CATEGORIES = frozenset(
    {"plan_review", "operator_feedback", "uat_check", "data_quality", "usability", "incident"}
)
_VALID_OUTCOMES = frozenset({"approved", "needs_adjustment", "blocked", "note"})
_VALID_PERIOD_TYPES = frozenset({"baseline", "pilot"})
_VALID_DATA_SOURCES = frozenset({"measured_factory", "synthetic_demo"})
_KPI_WRITE_ROLES = frozenset({Role.ADMIN, Role.PRODUCTION_MANAGER, Role.PLANNER})
_FORBIDDEN_DETAIL_KEYS = frozenset(
    {"password", "token", "secret", "api_key", "authorization", "cookie", "credential"}
)
_MAX_DETAILS_BYTES = 8192


@dataclass(frozen=True)
class PilotFeedbackView:
    """Enriched pilot feedback or UAT checklist entry."""

    entry: PilotFeedbackEntry
    author_name: str | None


@dataclass(frozen=True)
class PilotKpiDeltaSummary:
    """Measured delta between baseline and pilot KPI snapshots (None when unavailable)."""

    on_time_delivery_delta: float | None
    machine_utilization_delta: float | None
    makespan_minutes_delta: int | None
    overtime_minutes_delta: int | None
    schedule_adherence_delta: float | None
    scrap_rate_delta: float | None
    energy_per_unit_kwh_delta: float | None


@dataclass(frozen=True)
class PilotKpiEvaluationReport:
    """Site-scoped baseline-vs-pilot KPI comparison with data-source provenance."""

    site_id: uuid.UUID
    baseline: PilotKpiBaseline | None
    pilot: PilotKpiBaseline | None
    snapshots: tuple[PilotKpiBaseline, ...]
    deltas: PilotKpiDeltaSummary
    is_real_factory_evaluated: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class PilotGovernanceSummary:
    """Advisory-mode guardrails and Phase 10 pilot exit readiness summary."""

    site_id: uuid.UUID
    advisory_mode_enforced: bool
    auto_activation_disabled: bool
    self_approval_forbidden: bool
    draft_plans_count: int
    approved_plans_count: int
    active_plans_count: int
    feedback_count: int
    uat_approved_count: int
    uat_blocked_count: int
    has_measured_baseline: bool
    has_measured_pilot: bool
    exit_blockers: tuple[str, ...]


def _normalize_utc(dt: datetime, *, field_name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone offset.")
    return dt.astimezone(UTC)


def _validate_details_payload(details: dict[str, Any] | None) -> dict[str, Any]:
    if details is None:
        return {}

    def _scan(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                lowered = str(k).strip().lower()
                if any(bad in lowered for bad in _FORBIDDEN_DETAIL_KEYS):
                    raise ValueError(f"details key '{k}' is forbidden for secret hygiene.")
                _scan(v)
        elif isinstance(node, list):
            for item in node:
                _scan(item)

    _scan(details)
    encoded = json.dumps(details, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    if len(encoded) > _MAX_DETAILS_BYTES:
        raise ValueError(f"details payload exceeds {_MAX_DETAILS_BYTES} byte limit.")
    return dict(details)


def _load_scoped_site(db: Session, *, company_id: uuid.UUID, site_id: uuid.UUID) -> Site:
    site = db.scalar(select(Site).where(Site.id == site_id, Site.company_id == company_id))
    if site is None:
        raise NotFoundError()
    return site


def _validate_ratio(value: float | None, *, field_name: str) -> Decimal | None:
    if value is None:
        return None
    if value < 0.0 or value > 1.0:
        raise ValueError(f"{field_name} must be between 0.0 and 1.0.")
    return Decimal(f"{value:.4f}")


def _validate_nonneg_int(value: int | None, *, field_name: str) -> int | None:
    if value is None:
        return None
    if value < 0:
        raise ValueError(f"{field_name} must be non-negative.")
    return int(value)


def _validate_nonneg_decimal(value: float | None, *, field_name: str) -> Decimal | None:
    if value is None:
        return None
    if value < 0.0:
        raise ValueError(f"{field_name} must be non-negative.")
    return Decimal(f"{value:.4f}")


def create_pilot_feedback(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    category: str,
    workflow_area: str,
    outcome: str,
    summary: str,
    plan_id: uuid.UUID | None = None,
    rating: int | None = None,
    details: dict[str, Any] | None = None,
) -> PilotFeedbackView:
    """Record operator, planner, or production manager feedback / UAT outcome."""
    authorize(
        principal,
        Permission.PLANS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    if principal.role == Role.VIEWER:
        raise AuthorizationError("Viewer role cannot submit pilot feedback.")

    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    clean_category = category.strip()
    if clean_category not in _VALID_CATEGORIES:
        raise ValueError("Unsupported pilot feedback category.")
    clean_outcome = outcome.strip()
    if clean_outcome not in _VALID_OUTCOMES:
        raise ValueError("Unsupported pilot feedback outcome.")
    clean_area = workflow_area.strip()
    if not clean_area or len(clean_area) > 60:
        raise ValueError("workflow_area must be between 1 and 60 characters.")
    clean_summary = summary.strip()
    if not clean_summary or len(clean_summary) > 300:
        raise ValueError("summary must be between 1 and 300 characters.")
    if rating is not None and not (1 <= rating <= 5):
        raise ValueError("rating must be between 1 and 5.")
    clean_details = _validate_details_payload(details)

    if plan_id is not None:
        plan = db.scalar(
            select(ProductionPlan)
            .join(Site, Site.id == ProductionPlan.site_id)
            .where(
                ProductionPlan.id == plan_id,
                ProductionPlan.site_id == site_id,
                Site.company_id == principal.company_id,
            )
        )
        if plan is None:
            raise NotFoundError()

    entry = PilotFeedbackEntry(
        company_id=principal.company_id,
        site_id=site_id,
        plan_id=plan_id,
        author_user_id=principal.user_id,
        author_role=principal.role.value,
        category=clean_category,
        workflow_area=clean_area,
        outcome=clean_outcome,
        rating=rating,
        summary=clean_summary,
        details=clean_details,
    )
    db.add(entry)
    db.flush()

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="pilot_feedback",
        entity_id=entry.id,
        action="create",
        new_values={
            "site_id": site_id,
            "category": clean_category,
            "workflow_area": clean_area,
            "outcome": clean_outcome,
            "rating": rating,
        },
    )
    db.commit()
    db.refresh(entry)
    return PilotFeedbackView(entry=entry, author_name=principal.full_name)


def list_pilot_feedback(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    limit: int = 50,
) -> list[PilotFeedbackView]:
    """List pilot feedback and UAT entries scoped strictly to caller's authorized site."""
    authorize(
        principal,
        Permission.PLANS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200.")

    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    rows = list(
        db.scalars(
            select(PilotFeedbackEntry)
            .where(
                PilotFeedbackEntry.company_id == principal.company_id,
                PilotFeedbackEntry.site_id == site_id,
            )
            .order_by(PilotFeedbackEntry.created_at.desc())
            .limit(limit)
        )
    )
    author_ids = {row.author_user_id for row in rows}
    author_names: dict[uuid.UUID, str] = {}
    if author_ids:
        user_rows = db.execute(
            select(User.id, User.full_name).where(User.id.in_(author_ids))
        ).all()
        author_names = {uid: name for uid, name in user_rows}

    return [
        PilotFeedbackView(entry=row, author_name=author_names.get(row.author_user_id))
        for row in rows
    ]


def create_pilot_kpi_snapshot(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
    label: str,
    period_type: str,
    data_source: str,
    period_start: datetime,
    period_end: datetime,
    measurement_method: str,
    on_time_delivery_ratio: float | None = None,
    machine_utilization_ratio: float | None = None,
    makespan_minutes: int | None = None,
    overtime_minutes: int | None = None,
    schedule_adherence_ratio: float | None = None,
    scrap_rate_ratio: float | None = None,
    energy_per_unit_kwh: float | None = None,
    data_quality_notes: str | None = None,
) -> PilotKpiBaseline:
    """Persist a baseline or pilot KPI snapshot with explicit measurement method & provenance."""
    authorize(
        principal,
        Permission.PLANS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    if principal.role not in _KPI_WRITE_ROLES:
        raise AuthorizationError("Insufficient role to record pilot KPI snapshots.")

    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    clean_label = label.strip()
    if not clean_label or len(clean_label) > 120:
        raise ValueError("label must be between 1 and 120 characters.")
    clean_period = period_type.strip()
    if clean_period not in _VALID_PERIOD_TYPES:
        raise ValueError("period_type must be 'baseline' or 'pilot'.")
    clean_source = data_source.strip()
    if clean_source not in _VALID_DATA_SOURCES:
        raise ValueError("data_source must be 'measured_factory' or 'synthetic_demo'.")
    clean_method = measurement_method.strip()
    if not clean_method or len(clean_method) > 400:
        raise ValueError("measurement_method must be between 1 and 400 characters.")

    start_utc = _normalize_utc(period_start, field_name="period_start")
    end_utc = _normalize_utc(period_end, field_name="period_end")
    if end_utc <= start_utc:
        raise ValueError("period_end must be strictly after period_start.")

    clean_notes = data_quality_notes.strip() if data_quality_notes else None
    if clean_notes is not None and len(clean_notes) > 500:
        raise ValueError("data_quality_notes must not exceed 500 characters.")

    snapshot = PilotKpiBaseline(
        company_id=principal.company_id,
        site_id=site_id,
        label=clean_label,
        period_type=clean_period,
        data_source=clean_source,
        period_start=start_utc,
        period_end=end_utc,
        measurement_method=clean_method,
        on_time_delivery_ratio=_validate_ratio(
            on_time_delivery_ratio, field_name="on_time_delivery_ratio"
        ),
        machine_utilization_ratio=_validate_ratio(
            machine_utilization_ratio, field_name="machine_utilization_ratio"
        ),
        makespan_minutes=_validate_nonneg_int(makespan_minutes, field_name="makespan_minutes"),
        overtime_minutes=_validate_nonneg_int(overtime_minutes, field_name="overtime_minutes"),
        schedule_adherence_ratio=_validate_ratio(
            schedule_adherence_ratio, field_name="schedule_adherence_ratio"
        ),
        scrap_rate_ratio=_validate_ratio(scrap_rate_ratio, field_name="scrap_rate_ratio"),
        energy_per_unit_kwh=_validate_nonneg_decimal(
            energy_per_unit_kwh, field_name="energy_per_unit_kwh"
        ),
        data_quality_notes=clean_notes,
        recorded_by=principal.user_id,
    )
    db.add(snapshot)
    db.flush()

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="pilot_kpi_baseline",
        entity_id=snapshot.id,
        action="create",
        new_values={
            "site_id": site_id,
            "period_type": clean_period,
            "data_source": clean_source,
            "label": clean_label,
        },
    )
    db.commit()
    db.refresh(snapshot)
    return snapshot


def _float_delta(
    baseline_val: Decimal | None,
    pilot_val: Decimal | None,
) -> float | None:
    if baseline_val is None or pilot_val is None:
        return None
    return round(float(pilot_val) - float(baseline_val), 4)


def _int_delta(baseline_val: int | None, pilot_val: int | None) -> int | None:
    if baseline_val is None or pilot_val is None:
        return None
    return int(pilot_val) - int(baseline_val)


def get_pilot_kpi_evaluation(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
) -> PilotKpiEvaluationReport:
    """Compare latest baseline and pilot KPI snapshots honestly without inventing missing numbers."""
    authorize(
        principal,
        Permission.PLANS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    snapshots = list(
        db.scalars(
            select(PilotKpiBaseline)
            .where(
                PilotKpiBaseline.company_id == principal.company_id,
                PilotKpiBaseline.site_id == site_id,
            )
            .order_by(PilotKpiBaseline.created_at.desc())
            .limit(20)
        )
    )
    baseline = next((s for s in snapshots if s.period_type == "baseline"), None)
    pilot = next((s for s in snapshots if s.period_type == "pilot"), None)

    warnings: list[str] = []
    if baseline is None:
        warnings.append("Pilot öncesi baz dönem KPI kaydı henüz girilmedi.")
    elif baseline.data_source == "synthetic_demo":
        warnings.append(
            "Baz dönem kaydı sentetik/demo kaynaklıdır; gerçek fabrika kıyası yerine geçmez."
        )

    if pilot is None:
        warnings.append("Pilot dönem KPI kaydı henüz girilmedi.")
    elif pilot.data_source == "synthetic_demo":
        warnings.append(
            "Pilot dönem kaydı sentetik/demo kaynaklıdır; gerçek üretim değerlendirmesi sayılmaz."
        )

    if baseline is not None and pilot is not None:
        deltas = PilotKpiDeltaSummary(
            on_time_delivery_delta=_float_delta(
                baseline.on_time_delivery_ratio, pilot.on_time_delivery_ratio
            ),
            machine_utilization_delta=_float_delta(
                baseline.machine_utilization_ratio, pilot.machine_utilization_ratio
            ),
            makespan_minutes_delta=_int_delta(baseline.makespan_minutes, pilot.makespan_minutes),
            overtime_minutes_delta=_int_delta(baseline.overtime_minutes, pilot.overtime_minutes),
            schedule_adherence_delta=_float_delta(
                baseline.schedule_adherence_ratio, pilot.schedule_adherence_ratio
            ),
            scrap_rate_delta=_float_delta(baseline.scrap_rate_ratio, pilot.scrap_rate_ratio),
            energy_per_unit_kwh_delta=_float_delta(
                baseline.energy_per_unit_kwh, pilot.energy_per_unit_kwh
            ),
        )
    else:
        deltas = PilotKpiDeltaSummary(
            on_time_delivery_delta=None,
            machine_utilization_delta=None,
            makespan_minutes_delta=None,
            overtime_minutes_delta=None,
            schedule_adherence_delta=None,
            scrap_rate_delta=None,
            energy_per_unit_kwh_delta=None,
        )

    is_real_factory_evaluated = (
        baseline is not None
        and pilot is not None
        and baseline.data_source == "measured_factory"
        and pilot.data_source == "measured_factory"
    )

    return PilotKpiEvaluationReport(
        site_id=site_id,
        baseline=baseline,
        pilot=pilot,
        snapshots=tuple(snapshots),
        deltas=deltas,
        is_real_factory_evaluated=is_real_factory_evaluated,
        warnings=tuple(warnings),
    )


def get_pilot_governance_summary(
    db: Session,
    principal: Principal,
    *,
    site_id: uuid.UUID,
) -> PilotGovernanceSummary:
    """Summarize advisory-mode enforcement, feedback/UAT progress, and remaining pilot exit blockers."""
    authorize(
        principal,
        Permission.PLANS_READ,
        company_id=principal.company_id,
        site_id=site_id,
    )
    _load_scoped_site(db, company_id=principal.company_id, site_id=site_id)

    plan_counts_rows = db.execute(
        select(ProductionPlan.status, func.count(ProductionPlan.id))
        .where(ProductionPlan.site_id == site_id)
        .group_by(ProductionPlan.status)
    ).all()
    plan_counts = {str(st): int(cnt) for st, cnt in plan_counts_rows}

    feedback_rows = list(
        db.scalars(
            select(PilotFeedbackEntry).where(
                PilotFeedbackEntry.company_id == principal.company_id,
                PilotFeedbackEntry.site_id == site_id,
            )
        )
    )
    uat_approved_count = sum(
        1 for f in feedback_rows if f.category == "uat_check" and f.outcome == "approved"
    )
    uat_blocked_count = sum(1 for f in feedback_rows if f.outcome == "blocked")

    measured_periods = set(
        db.scalars(
            select(PilotKpiBaseline.period_type).where(
                PilotKpiBaseline.company_id == principal.company_id,
                PilotKpiBaseline.site_id == site_id,
                PilotKpiBaseline.data_source == "measured_factory",
            )
        )
    )
    has_measured_baseline = "baseline" in measured_periods
    has_measured_pilot = "pilot" in measured_periods

    exit_blockers: list[str] = []
    if not has_measured_baseline:
        exit_blockers.append("Gerçek fabrika baz dönem KPI ölçümü bekleniyor (S5.2/S5.3).")
    if not has_measured_pilot:
        exit_blockers.append("Gerçek fabrika pilot dönem KPI ölçümü bekleniyor (S5.3).")
    if uat_approved_count == 0:
        exit_blockers.append("Üretim ekibi kullanıcı kabul (UAT) onayı henüz kaydedilmedi.")
    if uat_blocked_count > 0:
        exit_blockers.append(
            f"{uat_blocked_count} adet engellenmiş (blocked) geri bildirim/UAT maddesi açık."
        )

    return PilotGovernanceSummary(
        site_id=site_id,
        advisory_mode_enforced=True,
        auto_activation_disabled=True,
        self_approval_forbidden=True,
        draft_plans_count=plan_counts.get("draft", 0),
        approved_plans_count=plan_counts.get("approved", 0),
        active_plans_count=plan_counts.get("active", 0),
        feedback_count=len(feedback_rows),
        uat_approved_count=uat_approved_count,
        uat_blocked_count=uat_blocked_count,
        has_measured_baseline=has_measured_baseline,
        has_measured_pilot=has_measured_pilot,
        exit_blockers=tuple(exit_blockers),
    )
