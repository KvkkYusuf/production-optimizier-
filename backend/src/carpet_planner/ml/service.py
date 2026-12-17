"""Database-backed ML duration evaluation, model registry, and guarded inference service (Phase 7)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import (
    Machine,
    MachineCapabilityRow,
    MlModelVersion,
    Operation,
    OrderLine,
    PlanAssignment,
    Product,
    ProductionActual,
    Shift,
    Site,
    User,
)
from carpet_planner.ml.duration_estimator import (
    DataReadinessAssessment,
    DriftSummary,
    DurationModelEvaluation,
    DurationPrediction,
    ErrorMetrics,
    HistoricalActualSample,
    RidgeDurationModel,
    _standard_baseline_minutes,
    evaluate_and_train_duration_model,
    evaluate_live_drift,
    resolve_local_shift_name,
)
from carpet_planner.tenancy.service import NotFoundError


class MlValidationError(ValueError):
    """Raised when ML readiness or prediction parameters are invalid."""


class MlConflictError(ValueError):
    """Raised when an ML model registry state transition is invalid."""


@dataclass(frozen=True)
class MlOptionMachine:
    """Active site machine summary for ML prediction UI selection."""

    id: uuid.UUID
    code: str
    name: str


@dataclass(frozen=True)
class MlOptionProduct:
    """Company product summary for ML prediction UI selection."""

    id: uuid.UUID
    code: str
    name: str
    base_uom: str


@dataclass(frozen=True)
class MlOptionOperation:
    """Company operation summary for ML prediction UI selection."""

    id: uuid.UUID
    code: str
    name: str


@dataclass(frozen=True)
class MlCapabilityOption:
    """Configured machine capability rate for matching UI prediction inputs."""

    machine_id: uuid.UUID
    product_id: uuid.UUID | None
    operation_id: uuid.UUID
    rate_per_hour: float
    setup_time_minutes: int


@dataclass(frozen=True)
class SiteMlPredictionOptions:
    """Read-only lookup bundle of site machines, products, operations, and capabilities."""

    machines: tuple[MlOptionMachine, ...]
    products: tuple[MlOptionProduct, ...]
    operations: tuple[MlOptionOperation, ...]
    capabilities: tuple[MlCapabilityOption, ...]


@dataclass(frozen=True)
class MlModelVersionSummary:
    """Persisted ML model version metadata, validation metrics, and live drift."""

    id: uuid.UUID
    site_id: uuid.UUID
    model_type: str
    algorithm: str
    version_no: int
    version_tag: str
    status: str
    model_beats_baseline: bool
    feature_names: tuple[str, ...]
    train_count: int
    validation_count: int
    test_count: int
    baseline_test_metrics: ErrorMetrics | None
    ml_test_metrics: ErrorMetrics | None
    mae_improvement_ratio: float | None
    uncertainty_half_width_minutes: float | None
    validation_mae_minutes: float | None
    drift: DriftSummary
    trained_by: uuid.UUID | None
    trained_by_name: str | None
    trained_at: datetime
    promoted_by: uuid.UUID | None
    promoted_by_name: str | None
    promoted_at: datetime | None


@dataclass(frozen=True)
class SiteDurationEvaluationResult:
    """Site evaluation combined with currently active registered model metadata."""

    evaluation: DurationModelEvaluation
    active_model_id: uuid.UUID | None
    active_model_version: str | None


def _lookup_rate(
    cap_lookup: dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID], float],
    machine_id: uuid.UUID,
    product_id: uuid.UUID,
    operation_id: uuid.UUID,
) -> float | None:
    exact = cap_lookup.get((machine_id, product_id, operation_id))
    if exact is not None:
        return exact
    return cap_lookup.get((machine_id, None, operation_id))


def load_site_shift_windows(
    db: Session,
    *,
    site_id: uuid.UUID,
) -> tuple[tuple[str, time, time, bool], ...]:
    """Load site shift windows ordered deterministically by shift name."""
    rows = db.execute(
        select(Shift.name, Shift.start_time, Shift.end_time, Shift.crosses_midnight)
        .where(Shift.site_id == site_id)
        .order_by(Shift.name.asc())
    ).all()
    return tuple((str(r[0]), r[1], r[2], bool(r[3])) for r in rows)


def _load_site_historical_samples(
    db: Session,
    *,
    site: Site,
) -> tuple[
    list[HistoricalActualSample],
    dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID], float],
    tuple[tuple[str, time, time, bool], ...],
]:
    site_shifts = load_site_shift_windows(db, site_id=site.id)
    cap_rows = db.execute(
        select(MachineCapabilityRow)
        .join(Machine, MachineCapabilityRow.machine_id == Machine.id)
        .where(Machine.site_id == site.id, Machine.company_id == site.company_id)
    ).scalars()
    cap_lookup: dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID], float] = {
        (row.machine_id, row.product_id, row.operation_id): float(row.rate_per_hour)
        for row in cap_rows
        if row.operation_id is not None
    }

    rows = db.execute(
        select(
            ProductionActual,
            Machine.code,
            Operation.code,
            OrderLine.product_id,
            Product.code,
            Product.pattern_code,
            Product.width_mm,
            PlanAssignment.setup_minutes,
        )
        .join(Machine, ProductionActual.machine_id == Machine.id)
        .join(Operation, ProductionActual.operation_id == Operation.id)
        .join(OrderLine, ProductionActual.order_line_id == OrderLine.id)
        .join(Product, OrderLine.product_id == Product.id)
        .outerjoin(PlanAssignment, ProductionActual.plan_assignment_id == PlanAssignment.id)
        .where(
            Machine.site_id == site.id,
            Machine.company_id == site.company_id,
        )
        .order_by(ProductionActual.ended_at.asc(), ProductionActual.created_at.asc())
    ).all()

    samples: list[HistoricalActualSample] = []
    for (
        actual,
        machine_code,
        op_code,
        product_id,
        product_code,
        pattern_code,
        width_mm,
        setup_min,
    ) in rows:
        qty = float(actual.good_quantity + actual.scrap_quantity)
        rate = _lookup_rate(cap_lookup, actual.machine_id, product_id, actual.operation_id)
        shift_name = (
            resolve_local_shift_name(actual.started_at, site.timezone, site_shifts)
            if actual.started_at is not None
            else None
        )
        samples.append(
            HistoricalActualSample(
                actual_id=actual.id,
                machine_code=str(machine_code),
                product_code=str(product_code),
                operation_code=str(op_code),
                quantity=qty,
                standard_rate_per_hour=rate,
                setup_minutes=int(setup_min) if setup_min is not None else 0,
                started_at_utc=actual.started_at,
                ended_at_utc=actual.ended_at,
                downtime_minutes=actual.downtime_minutes,
                pattern_code=str(pattern_code) if pattern_code is not None else None,
                width_mm=float(width_mm) if width_mm is not None else None,
                shift_name=shift_name,
            )
        )
    return samples, cap_lookup, site_shifts


def get_active_site_duration_model(
    db: Session,
    *,
    company_id: uuid.UUID,
    site_id: uuid.UUID,
    model_version_id: uuid.UUID | None = None,
) -> MlModelVersion | None:
    """Fetch a pinned or active duration estimator model strictly within company & site scope."""
    stmt = select(MlModelVersion).where(
        MlModelVersion.company_id == company_id,
        MlModelVersion.site_id == site_id,
        MlModelVersion.model_type == "duration_estimator",
    )
    if model_version_id is not None:
        stmt = stmt.where(MlModelVersion.id == model_version_id)
    else:
        stmt = stmt.where(MlModelVersion.status == "active")
    return db.scalar(stmt)


def _error_metrics_to_dict(metrics: ErrorMetrics | None) -> dict[str, Any] | None:
    if metrics is None:
        return None
    return {
        "sample_count": metrics.sample_count,
        "mae_minutes": metrics.mae_minutes,
        "rmse_minutes": metrics.rmse_minutes,
        "bias_minutes": metrics.bias_minutes,
    }


def _dict_to_error_metrics(raw: Any) -> ErrorMetrics | None:
    if not isinstance(raw, dict):
        return None
    return ErrorMetrics(
        sample_count=int(raw["sample_count"]),
        mae_minutes=float(raw["mae_minutes"]),
        rmse_minutes=float(raw["rmse_minutes"]),
        bias_minutes=float(raw["bias_minutes"]),
    )


def _drift_to_dict(drift: DriftSummary) -> dict[str, Any]:
    return {
        "status": drift.status,
        "recent_sample_count": drift.recent_sample_count,
        "validation_mae_minutes": drift.validation_mae_minutes,
        "recent_mae_minutes": drift.recent_mae_minutes,
        "mae_ratio": drift.mae_ratio,
        "mean_bias_minutes": drift.mean_bias_minutes,
        "evaluation_window": drift.evaluation_window,
    }


def _dict_to_drift(raw: Any) -> DriftSummary:
    if not isinstance(raw, dict):
        return DriftSummary(
            status="insufficient_data",
            recent_sample_count=0,
            validation_mae_minutes=None,
            recent_mae_minutes=None,
            mae_ratio=None,
            mean_bias_minutes=None,
            evaluation_window="insufficient_data",
        )
    status_raw = str(raw.get("status", "insufficient_data"))
    status_val: Literal["healthy", "warning", "drift_detected", "insufficient_data"] = (
        status_raw  # type: ignore[assignment]
        if status_raw in ("healthy", "warning", "drift_detected", "insufficient_data")
        else "insufficient_data"
    )
    win_raw = str(raw.get("evaluation_window", "holdout_test"))
    win_val: Literal["holdout_test", "post_training", "insufficient_data"] = (
        win_raw  # type: ignore[assignment]
        if win_raw in ("holdout_test", "post_training", "insufficient_data")
        else "holdout_test"
    )
    return DriftSummary(
        status=status_val,
        recent_sample_count=int(raw.get("recent_sample_count", 0)),
        validation_mae_minutes=(
            float(raw["validation_mae_minutes"])
            if raw.get("validation_mae_minutes") is not None
            else None
        ),
        recent_mae_minutes=(
            float(raw["recent_mae_minutes"])
            if raw.get("recent_mae_minutes") is not None
            else None
        ),
        mae_ratio=float(raw["mae_ratio"]) if raw.get("mae_ratio") is not None else None,
        mean_bias_minutes=(
            float(raw["mean_bias_minutes"])
            if raw.get("mean_bias_minutes") is not None
            else None
        ),
        evaluation_window=win_val,
    )


def _resolve_model_user_names(
    db: Session,
    rows: list[MlModelVersion],
) -> dict[uuid.UUID, str]:
    user_ids = {
        uid
        for row in rows
        for uid in (row.trained_by, row.promoted_by)
        if uid is not None
    }
    if not user_ids:
        return {}
    res = db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).all()
    return {r[0]: str(r[1]) for r in res}


def _to_model_summary(
    row: MlModelVersion,
    *,
    user_names: dict[uuid.UUID, str],
    drift_override: DriftSummary | None = None,
) -> MlModelVersionSummary:
    metrics = dict(row.metrics_summary or {})
    val_mae_raw = metrics.get("validation_mae_minutes")
    val_mae = float(val_mae_raw) if val_mae_raw is not None else None
    drift = drift_override if drift_override is not None else _dict_to_drift(metrics.get("drift"))
    return MlModelVersionSummary(
        id=row.id,
        site_id=row.site_id,
        model_type=row.model_type,
        algorithm=row.algorithm,
        version_no=row.version_no,
        version_tag=row.version_tag,
        status=row.status,
        model_beats_baseline=row.model_beats_baseline,
        feature_names=tuple(str(f) for f in (row.feature_names or [])),
        train_count=int(metrics.get("train_count", 0)),
        validation_count=int(metrics.get("validation_count", 0)),
        test_count=int(metrics.get("test_count", 0)),
        baseline_test_metrics=_dict_to_error_metrics(metrics.get("baseline_test_metrics")),
        ml_test_metrics=_dict_to_error_metrics(metrics.get("ml_test_metrics")),
        mae_improvement_ratio=(
            float(metrics["mae_improvement_ratio"])
            if metrics.get("mae_improvement_ratio") is not None
            else None
        ),
        uncertainty_half_width_minutes=(
            float(metrics["uncertainty_half_width_minutes"])
            if metrics.get("uncertainty_half_width_minutes") is not None
            else None
        ),
        validation_mae_minutes=val_mae,
        drift=drift,
        trained_by=row.trained_by,
        trained_by_name=user_names.get(row.trained_by) if row.trained_by is not None else None,
        trained_at=row.trained_at,
        promoted_by=row.promoted_by,
        promoted_by_name=user_names.get(row.promoted_by) if row.promoted_by is not None else None,
        promoted_at=row.promoted_at,
    )


def _compute_row_live_drift(
    row: MlModelVersion,
    samples: list[HistoricalActualSample],
) -> DriftSummary:
    metrics = dict(row.metrics_summary or {})
    val_mae_raw = metrics.get("validation_mae_minutes")
    val_mae = float(val_mae_raw) if val_mae_raw is not None else None
    if val_mae is None or not row.artifact_payload:
        return _dict_to_drift(metrics.get("drift"))
    model = RidgeDurationModel.from_dict(row.artifact_payload)
    return evaluate_live_drift(
        model,
        samples,
        validation_mae_minutes=val_mae,
        trained_after_utc=row.trained_at,
    )


def evaluate_site_duration_model(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    min_samples: int = 30,
    min_improvement_ratio: float = 0.05,
) -> SiteDurationEvaluationResult:
    """Assess historical actuals for ML readiness, baseline comparison, and active model drift."""
    if min_samples < 10 or min_samples > 1000:
        raise MlValidationError("min_samples must be between 10 and 1000.")
    if min_improvement_ratio < 0.0 or min_improvement_ratio > 0.9:
        raise MlValidationError("min_improvement_ratio must be between 0.0 and 0.9.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    samples, _, _ = _load_site_historical_samples(db, site=site)
    evaluation, _ = evaluate_and_train_duration_model(
        samples,
        min_samples=min_samples,
        min_improvement_ratio=min_improvement_ratio,
        site_timezone=site.timezone,
    )

    active_row = get_active_site_duration_model(
        db, company_id=site.company_id, site_id=site.id
    )
    if active_row is not None:
        live_drift = _compute_row_live_drift(active_row, samples)
        evaluation = replace(evaluation, drift=live_drift)
        return SiteDurationEvaluationResult(
            evaluation=evaluation,
            active_model_id=active_row.id,
            active_model_version=active_row.version_tag,
        )

    return SiteDurationEvaluationResult(
        evaluation=evaluation,
        active_model_id=None,
        active_model_version=None,
    )


def list_site_ml_models(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
) -> list[MlModelVersionSummary]:
    """List registered ML duration models for an authorized site."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    rows = list(
        db.scalars(
            select(MlModelVersion)
            .where(
                MlModelVersion.company_id == site.company_id,
                MlModelVersion.site_id == site.id,
                MlModelVersion.model_type == "duration_estimator",
            )
            .order_by(MlModelVersion.version_no.desc())
        )
    )
    if not rows:
        return []

    user_names = _resolve_model_user_names(db, rows)
    has_active = any(r.status == "active" for r in rows)
    samples = _load_site_historical_samples(db, site=site)[0] if has_active else []

    summaries: list[MlModelVersionSummary] = []
    for row in rows:
        drift_override = _compute_row_live_drift(row, samples) if row.status == "active" else None
        summaries.append(
            _to_model_summary(row, user_names=user_names, drift_override=drift_override)
        )
    return summaries


def train_and_register_duration_model(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    min_samples: int = 30,
    min_improvement_ratio: float = 0.05,
) -> MlModelVersionSummary:
    """Train a chronological Ridge duration model and persist it in the site's model registry."""
    if min_samples < 10 or min_samples > 1000:
        raise MlValidationError("min_samples must be between 10 and 1000.")
    if min_improvement_ratio < 0.0 or min_improvement_ratio > 0.9:
        raise MlValidationError("min_improvement_ratio must be between 0.0 and 0.9.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_CREATE, company_id=site.company_id, site_id=site.id)

    # Lock site row for monotonic version_no allocation.
    db.scalar(select(Site).where(Site.id == site.id).with_for_update())

    samples, _, _ = _load_site_historical_samples(db, site=site)
    evaluation, trained_model = evaluate_and_train_duration_model(
        samples,
        min_samples=min_samples,
        min_improvement_ratio=min_improvement_ratio,
        site_timezone=site.timezone,
        return_unpromoted_model=True,
    )
    if not evaluation.ready or trained_model is None:
        reason = "; ".join(evaluation.readiness.blocking_reasons)
        raise MlValidationError(reason or "Insufficient historical data for ML training.")

    current_max = db.scalar(
        select(func.coalesce(func.max(MlModelVersion.version_no), 0)).where(
            MlModelVersion.site_id == site.id,
            MlModelVersion.model_type == "duration_estimator",
        )
    )
    next_version = int(current_max or 0) + 1
    version_tag = f"ridge-v{next_version}"
    status_val = "candidate" if evaluation.model_beats_baseline else "rejected"

    readiness_summary: dict[str, Any] = {
        "ready": evaluation.readiness.ready,
        "total_records": evaluation.readiness.total_records,
        "usable_records": evaluation.readiness.usable_records,
        "missing_timestamp_count": evaluation.readiness.missing_timestamp_count,
        "invalid_duration_count": evaluation.readiness.invalid_duration_count,
        "missing_rate_count": evaluation.readiness.missing_rate_count,
        "missing_pattern_count": evaluation.readiness.missing_pattern_count,
        "missing_width_count": evaluation.readiness.missing_width_count,
        "distinct_machines": evaluation.readiness.distinct_machines,
        "distinct_products": evaluation.readiness.distinct_products,
        "span_days": evaluation.readiness.span_days,
    }
    metrics_summary: dict[str, Any] = {
        "train_count": evaluation.train_count,
        "validation_count": evaluation.validation_count,
        "test_count": evaluation.test_count,
        "baseline_test_metrics": _error_metrics_to_dict(evaluation.baseline_test_metrics),
        "ml_test_metrics": _error_metrics_to_dict(evaluation.ml_test_metrics),
        "mae_improvement_ratio": evaluation.mae_improvement_ratio,
        "uncertainty_half_width_minutes": evaluation.uncertainty_half_width_minutes,
        "validation_mae_minutes": evaluation.validation_mae_minutes,
        "drift": _drift_to_dict(evaluation.drift),
    }
    training_config: dict[str, Any] = {
        "min_samples": min_samples,
        "min_improvement_ratio": min_improvement_ratio,
        "site_timezone": site.timezone,
        "ridge_alpha": 1.0,
    }

    model_row = MlModelVersion(
        company_id=site.company_id,
        site_id=site.id,
        model_type="duration_estimator",
        algorithm="ridge",
        version_no=next_version,
        version_tag=version_tag,
        status=status_val,
        model_beats_baseline=evaluation.model_beats_baseline,
        feature_names=list(evaluation.feature_names),
        training_config=training_config,
        readiness_summary=readiness_summary,
        metrics_summary=metrics_summary,
        artifact_payload=trained_model.to_dict(),
        trained_by=principal.user_id,
    )
    db.add(model_row)
    db.flush()

    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="ml_model_version",
        entity_id=model_row.id,
        action="train",
        new_values={
            "site_id": site.id,
            "version_no": next_version,
            "version_tag": version_tag,
            "status": status_val,
            "model_beats_baseline": evaluation.model_beats_baseline,
            "mae_improvement_ratio": evaluation.mae_improvement_ratio,
        },
    )
    db.commit()
    db.refresh(model_row)
    user_names = _resolve_model_user_names(db, [model_row])
    return _to_model_summary(model_row, user_names=user_names)


def promote_ml_model_version(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    model_id: uuid.UUID,
) -> MlModelVersionSummary:
    """Promote a candidate/archived ML duration model that beats baseline to active."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_CREATE, company_id=site.company_id, site_id=site.id)

    db.scalar(select(Site).where(Site.id == site.id).with_for_update())

    model_row = db.scalar(
        select(MlModelVersion)
        .where(
            MlModelVersion.id == model_id,
            MlModelVersion.site_id == site.id,
            MlModelVersion.company_id == site.company_id,
        )
        .with_for_update()
    )
    if model_row is None:
        raise NotFoundError()

    if not model_row.model_beats_baseline or model_row.status == "rejected":
        raise MlConflictError(
            "Model did not beat standard baseline threshold and cannot be promoted."
        )

    old_status = model_row.status
    if old_status != "active":
        previous_active = list(
            db.scalars(
                select(MlModelVersion)
                .where(
                    MlModelVersion.site_id == site.id,
                    MlModelVersion.model_type == model_row.model_type,
                    MlModelVersion.status == "active",
                    MlModelVersion.id != model_row.id,
                )
                .with_for_update()
            )
        )
        for prev in previous_active:
            prev.status = "archived"
        if previous_active:
            db.flush()

        now_utc = datetime.now(UTC)
        model_row.status = "active"
        model_row.promoted_by = principal.user_id
        model_row.promoted_at = now_utc

        record_audit_event(
            db,
            company_id=site.company_id,
            user_id=principal.user_id,
            entity_type="ml_model_version",
            entity_id=model_row.id,
            action="promote",
            old_values={"status": old_status},
            new_values={
                "status": "active",
                "version_tag": model_row.version_tag,
                "archived_previous_ids": [str(p.id) for p in previous_active],
            },
        )
        db.commit()
        db.refresh(model_row)

    samples = _load_site_historical_samples(db, site=site)[0]
    live_drift = _compute_row_live_drift(model_row, samples)
    user_names = _resolve_model_user_names(db, [model_row])
    return _to_model_summary(model_row, user_names=user_names, drift_override=live_drift)


def archive_ml_model_version(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    model_id: uuid.UUID,
) -> MlModelVersionSummary:
    """Archive an active or candidate ML duration model version."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_CREATE, company_id=site.company_id, site_id=site.id)

    model_row = db.scalar(
        select(MlModelVersion)
        .where(
            MlModelVersion.id == model_id,
            MlModelVersion.site_id == site.id,
            MlModelVersion.company_id == site.company_id,
        )
        .with_for_update()
    )
    if model_row is None:
        raise NotFoundError()

    if model_row.status not in {"active", "candidate"}:
        raise MlConflictError("Only active or candidate model versions can be archived.")

    old_status = model_row.status
    model_row.status = "archived"
    record_audit_event(
        db,
        company_id=site.company_id,
        user_id=principal.user_id,
        entity_type="ml_model_version",
        entity_id=model_row.id,
        action="archive",
        old_values={"status": old_status},
        new_values={"status": "archived", "version_tag": model_row.version_tag},
    )
    db.commit()
    db.refresh(model_row)
    user_names = _resolve_model_user_names(db, [model_row])
    return _to_model_summary(model_row, user_names=user_names)


def _evaluation_from_active_row(
    active_row: MlModelVersion,
    *,
    samples: list[HistoricalActualSample],
) -> DurationModelEvaluation:
    readiness_raw = dict(active_row.readiness_summary or {})
    metrics_raw = dict(active_row.metrics_summary or {})
    readiness = DataReadinessAssessment(
        ready=bool(readiness_raw.get("ready", True)),
        total_records=int(readiness_raw.get("total_records", 0)),
        usable_records=int(readiness_raw.get("usable_records", 0)),
        missing_timestamp_count=int(readiness_raw.get("missing_timestamp_count", 0)),
        invalid_duration_count=int(readiness_raw.get("invalid_duration_count", 0)),
        missing_rate_count=int(readiness_raw.get("missing_rate_count", 0)),
        distinct_machines=int(readiness_raw.get("distinct_machines", 0)),
        distinct_products=int(readiness_raw.get("distinct_products", 0)),
        span_days=float(readiness_raw.get("span_days", 0.0)),
        blocking_reasons=(),
        missing_pattern_count=int(readiness_raw.get("missing_pattern_count", 0)),
        missing_width_count=int(readiness_raw.get("missing_width_count", 0)),
    )
    return DurationModelEvaluation(
        model_version=active_row.version_tag,
        ready=readiness.ready,
        model_beats_baseline=active_row.model_beats_baseline,
        recommended_mode="ml_duration_model" if active_row.model_beats_baseline else "standard_rates",
        readiness=readiness,
        train_count=int(metrics_raw.get("train_count", 0)),
        validation_count=int(metrics_raw.get("validation_count", 0)),
        test_count=int(metrics_raw.get("test_count", 0)),
        baseline_test_metrics=_dict_to_error_metrics(metrics_raw.get("baseline_test_metrics")),
        ml_test_metrics=_dict_to_error_metrics(metrics_raw.get("ml_test_metrics")),
        mae_improvement_ratio=(
            float(metrics_raw["mae_improvement_ratio"])
            if metrics_raw.get("mae_improvement_ratio") is not None
            else None
        ),
        uncertainty_half_width_minutes=(
            float(metrics_raw["uncertainty_half_width_minutes"])
            if metrics_raw.get("uncertainty_half_width_minutes") is not None
            else None
        ),
        drift=_compute_row_live_drift(active_row, samples),
        feature_names=tuple(str(f) for f in (active_row.feature_names or [])),
        validation_mae_minutes=(
            float(metrics_raw["validation_mae_minutes"])
            if metrics_raw.get("validation_mae_minutes") is not None
            else None
        ),
    )


def predict_site_operation_duration(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    machine_id: uuid.UUID,
    product_id: uuid.UUID,
    operation_id: uuid.UUID,
    quantity: Decimal,
    planned_start_utc: datetime,
    setup_minutes: int = 0,
    min_samples: int = 30,
) -> tuple[DurationPrediction, DurationModelEvaluation]:
    """Predict duration using active promoted ML model or chronological evaluation; else fallback."""
    if quantity <= 0:
        raise MlValidationError("quantity must be strictly positive.")
    if setup_minutes < 0:
        raise MlValidationError("setup_minutes must be >= 0.")
    if min_samples < 10 or min_samples > 1000:
        raise MlValidationError("min_samples must be between 10 and 1000.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    machine = db.get(Machine, machine_id)
    if machine is None or machine.site_id != site.id or machine.company_id != site.company_id:
        raise NotFoundError()

    product = db.get(Product, product_id)
    if product is None or product.company_id != site.company_id:
        raise NotFoundError()

    operation = db.get(Operation, operation_id)
    if operation is None or operation.company_id != site.company_id:
        raise NotFoundError()

    samples, cap_lookup, site_shifts = _load_site_historical_samples(db, site=site)
    rate_per_hour = _lookup_rate(cap_lookup, machine.id, product.id, operation.id)
    if rate_per_hour is None:
        raise MlValidationError(
            "No machine capability rate configured for this machine, product, and operation."
        )

    qty_float = float(quantity)
    baseline_min = _standard_baseline_minutes(qty_float, rate_per_hour, setup_minutes)
    assert baseline_min is not None
    rounded_baseline = round(baseline_min, 2)
    shift_name = resolve_local_shift_name(planned_start_utc, site.timezone, site_shifts)
    width_mm_val = float(product.width_mm) if product.width_mm is not None else None

    active_row = get_active_site_duration_model(
        db, company_id=site.company_id, site_id=site.id
    )
    if active_row is not None and active_row.model_beats_baseline:
        active_model = RidgeDurationModel.from_dict(active_row.artifact_payload)
        prediction = active_model.predict_interval(
            machine_code=machine.code,
            product_code=product.code,
            operation_code=operation.code,
            quantity=qty_float,
            standard_baseline_minutes=baseline_min,
            setup_minutes=setup_minutes,
            planned_start_utc=planned_start_utc,
            pattern_code=product.pattern_code,
            width_mm=width_mm_val,
            shift_name=shift_name,
        )
        return prediction, _evaluation_from_active_row(active_row, samples=samples)

    evaluation, model = evaluate_and_train_duration_model(
        samples,
        min_samples=min_samples,
        site_timezone=site.timezone,
    )
    if evaluation.recommended_mode == "ml_duration_model" and model is not None:
        prediction = model.predict_interval(
            machine_code=machine.code,
            product_code=product.code,
            operation_code=operation.code,
            quantity=qty_float,
            standard_baseline_minutes=baseline_min,
            setup_minutes=setup_minutes,
            planned_start_utc=planned_start_utc,
            pattern_code=product.pattern_code,
            width_mm=width_mm_val,
            shift_name=shift_name,
        )
        return prediction, evaluation

    fallback_reason = (
        "; ".join(evaluation.readiness.blocking_reasons)
        if not evaluation.ready
        else "ML model did not improve holdout MAE by required threshold over standard rates."
    )
    return (
        DurationPrediction(
            source="standard_rate_fallback",
            point_minutes=rounded_baseline,
            lower_minutes=rounded_baseline,
            upper_minutes=rounded_baseline,
            standard_baseline_minutes=rounded_baseline,
            fallback_reason=fallback_reason,
        ),
        evaluation,
    )


def list_site_ml_prediction_options(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
) -> SiteMlPredictionOptions:
    """List authorized site machines, company products/operations, and capability rates."""
    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    machines = tuple(
        MlOptionMachine(id=m.id, code=m.code, name=m.name)
        for m in db.scalars(
            select(Machine)
            .where(
                Machine.company_id == site.company_id,
                Machine.site_id == site.id,
                Machine.is_active.is_(True),
            )
            .order_by(Machine.code.asc())
        )
    )
    products = tuple(
        MlOptionProduct(id=p.id, code=p.code, name=p.name, base_uom=p.base_uom)
        for p in db.scalars(
            select(Product)
            .where(Product.company_id == site.company_id)
            .order_by(Product.code.asc())
        )
    )
    operations = tuple(
        MlOptionOperation(id=op.id, code=op.code, name=op.name)
        for op in db.scalars(
            select(Operation)
            .where(Operation.company_id == site.company_id)
            .order_by(Operation.code.asc())
        )
    )
    cap_rows = db.scalars(
        select(MachineCapabilityRow)
        .join(Machine, MachineCapabilityRow.machine_id == Machine.id)
        .where(
            Machine.site_id == site.id,
            Machine.company_id == site.company_id,
            Machine.is_active.is_(True),
            MachineCapabilityRow.operation_id.is_not(None),
        )
        .order_by(Machine.code.asc(), MachineCapabilityRow.id.asc())
    )
    capabilities = tuple(
        MlCapabilityOption(
            machine_id=row.machine_id,
            product_id=row.product_id,
            operation_id=row.operation_id,
            rate_per_hour=float(row.rate_per_hour),
            setup_time_minutes=int(row.setup_time_minutes),
        )
        for row in cap_rows
        if row.operation_id is not None
    )
    return SiteMlPredictionOptions(
        machines=machines,
        products=products,
        operations=operations,
        capabilities=capabilities,
    )
