"""FastAPI routes for ML duration readiness, baseline comparison, and prediction."""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, HTTPException, Query, status

from carpet_planner.api.auth_deps import CsrfProtectedPrincipal, CurrentPrincipal, DbSession
from carpet_planner.api.ml_schemas import (
    DataReadinessResponse,
    DriftSummaryResponse,
    DurationModelEvaluationResponse,
    DurationPredictionRequest,
    DurationPredictionResponse,
    ErrorMetricsResponse,
    MlCapabilityOptionResponse,
    MlModelTrainRequest,
    MlModelVersionResponse,
    MlOptionMachineResponse,
    MlOptionOperationResponse,
    MlOptionProductResponse,
    SiteMlPredictionOptionsResponse,
)
from carpet_planner.auth.rbac import AuthorizationError
from carpet_planner.ml.duration_estimator import DriftSummary, ErrorMetrics
from carpet_planner.ml.service import (
    MlConflictError,
    MlModelVersionSummary,
    MlValidationError,
    archive_ml_model_version,
    evaluate_site_duration_model,
    list_site_ml_models,
    list_site_ml_prediction_options,
    predict_site_operation_duration,
    promote_ml_model_version,
    train_and_register_duration_model,
)
from carpet_planner.tenancy.service import NotFoundError

router = APIRouter(prefix="/api/v1/ml", tags=["ml"])


def _handle_domain_error(exc: Exception) -> NoReturn:
    if isinstance(exc, AuthorizationError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, MlConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, MlValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    raise exc


def _to_error_metrics_response(m: ErrorMetrics | None) -> ErrorMetricsResponse | None:
    if m is None:
        return None
    return ErrorMetricsResponse(
        sample_count=m.sample_count,
        mae_minutes=m.mae_minutes,
        rmse_minutes=m.rmse_minutes,
        bias_minutes=m.bias_minutes,
    )


def _to_drift_response(d: DriftSummary) -> DriftSummaryResponse:
    return DriftSummaryResponse(
        status=d.status,
        recent_sample_count=d.recent_sample_count,
        validation_mae_minutes=d.validation_mae_minutes,
        recent_mae_minutes=d.recent_mae_minutes,
        mae_ratio=d.mae_ratio,
        mean_bias_minutes=d.mean_bias_minutes,
        evaluation_window=d.evaluation_window,
    )


def _to_model_version_response(m: MlModelVersionSummary) -> MlModelVersionResponse:
    return MlModelVersionResponse(
        id=m.id,
        site_id=m.site_id,
        model_type=m.model_type,
        algorithm=m.algorithm,
        version_no=m.version_no,
        version_tag=m.version_tag,
        status=m.status,
        model_beats_baseline=m.model_beats_baseline,
        feature_names=list(m.feature_names),
        train_count=m.train_count,
        validation_count=m.validation_count,
        test_count=m.test_count,
        baseline_test_metrics=_to_error_metrics_response(m.baseline_test_metrics),
        ml_test_metrics=_to_error_metrics_response(m.ml_test_metrics),
        mae_improvement_ratio=m.mae_improvement_ratio,
        uncertainty_half_width_minutes=m.uncertainty_half_width_minutes,
        validation_mae_minutes=m.validation_mae_minutes,
        drift=_to_drift_response(m.drift),
        trained_by=m.trained_by,
        trained_by_name=m.trained_by_name,
        trained_at=m.trained_at,
        promoted_by=m.promoted_by,
        promoted_by_name=m.promoted_by_name,
        promoted_at=m.promoted_at,
    )


@router.get(
    "/sites/{site_id}/duration-readiness",
    response_model=DurationModelEvaluationResponse,
)
def get_site_duration_readiness(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    min_samples: Annotated[int, Query(ge=10, le=1000)] = 30,
) -> DurationModelEvaluationResponse:
    """Assess historical actuals readiness and evaluate ML vs. standard capability rates."""
    try:
        res = evaluate_site_duration_model(
            db,
            principal=principal,
            site_id=site_id,
            min_samples=min_samples,
        )
    except (AuthorizationError, NotFoundError, MlValidationError) as exc:
        _handle_domain_error(exc)

    ev = res.evaluation
    return DurationModelEvaluationResponse(
        model_version=ev.model_version,
        ready=ev.ready,
        model_beats_baseline=ev.model_beats_baseline,
        recommended_mode=ev.recommended_mode,
        readiness=DataReadinessResponse(
            ready=ev.readiness.ready,
            total_records=ev.readiness.total_records,
            usable_records=ev.readiness.usable_records,
            missing_timestamp_count=ev.readiness.missing_timestamp_count,
            invalid_duration_count=ev.readiness.invalid_duration_count,
            missing_rate_count=ev.readiness.missing_rate_count,
            missing_pattern_count=ev.readiness.missing_pattern_count,
            missing_width_count=ev.readiness.missing_width_count,
            distinct_machines=ev.readiness.distinct_machines,
            distinct_products=ev.readiness.distinct_products,
            span_days=ev.readiness.span_days,
            blocking_reasons=list(ev.readiness.blocking_reasons),
        ),
        train_count=ev.train_count,
        validation_count=ev.validation_count,
        test_count=ev.test_count,
        baseline_test_metrics=_to_error_metrics_response(ev.baseline_test_metrics),
        ml_test_metrics=_to_error_metrics_response(ev.ml_test_metrics),
        mae_improvement_ratio=ev.mae_improvement_ratio,
        uncertainty_half_width_minutes=ev.uncertainty_half_width_minutes,
        drift=_to_drift_response(ev.drift),
        feature_names=list(ev.feature_names),
        active_model_id=res.active_model_id,
        active_model_version=res.active_model_version,
    )


@router.get(
    "/sites/{site_id}/models",
    response_model=list[MlModelVersionResponse],
)
def get_site_ml_models(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> list[MlModelVersionResponse]:
    """List persisted ML duration model versions for an authorized site."""
    try:
        models = list_site_ml_models(db, principal=principal, site_id=site_id)
    except (AuthorizationError, NotFoundError, MlValidationError, MlConflictError) as exc:
        _handle_domain_error(exc)
    return [_to_model_version_response(m) for m in models]


@router.post(
    "/sites/{site_id}/models/train",
    response_model=MlModelVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_train_site_ml_model(
    site_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
    payload: MlModelTrainRequest | None = None,
) -> MlModelVersionResponse:
    """Train and register a versioned ML duration model if data readiness passes."""
    req = payload if payload is not None else MlModelTrainRequest()
    try:
        summary = train_and_register_duration_model(
            db,
            principal=principal,
            site_id=site_id,
            min_samples=req.min_samples,
            min_improvement_ratio=req.min_improvement_ratio,
        )
    except (AuthorizationError, NotFoundError, MlValidationError, MlConflictError) as exc:
        _handle_domain_error(exc)
    return _to_model_version_response(summary)


@router.post(
    "/sites/{site_id}/models/{model_id}/promote",
    response_model=MlModelVersionResponse,
)
def post_promote_site_ml_model(
    site_id: uuid.UUID,
    model_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> MlModelVersionResponse:
    """Promote a validated candidate/archived ML duration model to active for the site."""
    try:
        summary = promote_ml_model_version(
            db,
            principal=principal,
            site_id=site_id,
            model_id=model_id,
        )
    except (AuthorizationError, NotFoundError, MlValidationError, MlConflictError) as exc:
        _handle_domain_error(exc)
    return _to_model_version_response(summary)


@router.post(
    "/sites/{site_id}/models/{model_id}/archive",
    response_model=MlModelVersionResponse,
)
def post_archive_site_ml_model(
    site_id: uuid.UUID,
    model_id: uuid.UUID,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> MlModelVersionResponse:
    """Archive an active or candidate ML duration model version."""
    try:
        summary = archive_ml_model_version(
            db,
            principal=principal,
            site_id=site_id,
            model_id=model_id,
        )
    except (AuthorizationError, NotFoundError, MlValidationError, MlConflictError) as exc:
        _handle_domain_error(exc)
    return _to_model_version_response(summary)


@router.post(
    "/sites/{site_id}/predict-duration",
    response_model=DurationPredictionResponse,
)
def post_site_predict_duration(
    site_id: uuid.UUID,
    payload: DurationPredictionRequest,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> DurationPredictionResponse:
    """Predict operation duration using promoted ML model or standard capability fallback."""
    try:
        prediction, ev = predict_site_operation_duration(
            db,
            principal=principal,
            site_id=site_id,
            machine_id=payload.machine_id,
            product_id=payload.product_id,
            operation_id=payload.operation_id,
            quantity=payload.quantity,
            planned_start_utc=payload.planned_start_utc,
            setup_minutes=payload.setup_minutes,
            min_samples=payload.min_samples,
        )
    except (AuthorizationError, NotFoundError, MlValidationError) as exc:
        _handle_domain_error(exc)

    return DurationPredictionResponse(
        source=prediction.source,
        point_minutes=prediction.point_minutes,
        lower_minutes=prediction.lower_minutes,
        upper_minutes=prediction.upper_minutes,
        standard_baseline_minutes=prediction.standard_baseline_minutes,
        fallback_reason=prediction.fallback_reason,
        model_version=ev.model_version,
        recommended_mode=ev.recommended_mode,
    )


@router.get(
    "/sites/{site_id}/prediction-options",
    response_model=SiteMlPredictionOptionsResponse,
)
def get_site_ml_prediction_options(
    site_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
) -> SiteMlPredictionOptionsResponse:
    """Return site machines, products, operations, and capability rates for ML prediction UI."""
    try:
        opts = list_site_ml_prediction_options(db, principal=principal, site_id=site_id)
    except (AuthorizationError, NotFoundError, MlValidationError) as exc:
        _handle_domain_error(exc)

    return SiteMlPredictionOptionsResponse(
        machines=[
            MlOptionMachineResponse(id=m.id, code=m.code, name=m.name) for m in opts.machines
        ],
        products=[
            MlOptionProductResponse(id=p.id, code=p.code, name=p.name, base_uom=p.base_uom)
            for p in opts.products
        ],
        operations=[
            MlOptionOperationResponse(id=op.id, code=op.code, name=op.name)
            for op in opts.operations
        ],
        capabilities=[
            MlCapabilityOptionResponse(
                machine_id=cap.machine_id,
                product_id=cap.product_id,
                operation_id=cap.operation_id,
                rate_per_hour=cap.rate_per_hour,
                setup_time_minutes=cap.setup_time_minutes,
            )
            for cap in opts.capabilities
        ],
    )
