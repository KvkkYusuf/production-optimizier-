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
    MlOptionMachineResponse,
    MlOptionOperationResponse,
    MlOptionProductResponse,
    SiteMlPredictionOptionsResponse,
)
from carpet_planner.auth.rbac import AuthorizationError
from carpet_planner.ml.service import (
    MlValidationError,
    evaluate_site_duration_model,
    list_site_ml_prediction_options,
    predict_site_operation_duration,
)
from carpet_planner.tenancy.service import NotFoundError

router = APIRouter(prefix="/api/v1/ml", tags=["ml"])


def _handle_domain_error(exc: Exception) -> NoReturn:
    if isinstance(exc, AuthorizationError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden") from exc
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, MlValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    raise exc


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
        ev = evaluate_site_duration_model(
            db,
            principal=principal,
            site_id=site_id,
            min_samples=min_samples,
        )
    except (AuthorizationError, NotFoundError, MlValidationError) as exc:
        _handle_domain_error(exc)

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
            distinct_machines=ev.readiness.distinct_machines,
            distinct_products=ev.readiness.distinct_products,
            span_days=ev.readiness.span_days,
            blocking_reasons=list(ev.readiness.blocking_reasons),
        ),
        train_count=ev.train_count,
        validation_count=ev.validation_count,
        test_count=ev.test_count,
        baseline_test_metrics=(
            ErrorMetricsResponse(
                sample_count=ev.baseline_test_metrics.sample_count,
                mae_minutes=ev.baseline_test_metrics.mae_minutes,
                rmse_minutes=ev.baseline_test_metrics.rmse_minutes,
                bias_minutes=ev.baseline_test_metrics.bias_minutes,
            )
            if ev.baseline_test_metrics is not None
            else None
        ),
        ml_test_metrics=(
            ErrorMetricsResponse(
                sample_count=ev.ml_test_metrics.sample_count,
                mae_minutes=ev.ml_test_metrics.mae_minutes,
                rmse_minutes=ev.ml_test_metrics.rmse_minutes,
                bias_minutes=ev.ml_test_metrics.bias_minutes,
            )
            if ev.ml_test_metrics is not None
            else None
        ),
        mae_improvement_ratio=ev.mae_improvement_ratio,
        uncertainty_half_width_minutes=ev.uncertainty_half_width_minutes,
        drift=DriftSummaryResponse(
            status=ev.drift.status,
            recent_sample_count=ev.drift.recent_sample_count,
            validation_mae_minutes=ev.drift.validation_mae_minutes,
            recent_mae_minutes=ev.drift.recent_mae_minutes,
            mae_ratio=ev.drift.mae_ratio,
            mean_bias_minutes=ev.drift.mean_bias_minutes,
        ),
    )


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
