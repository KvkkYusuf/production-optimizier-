"""Pydantic schemas for ML duration readiness evaluation and guarded duration prediction."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class DataReadinessResponse(BaseModel):
    """Data-readiness assessment diagnostics for site historical production actuals."""

    ready: bool
    total_records: int
    usable_records: int
    missing_timestamp_count: int
    invalid_duration_count: int
    missing_rate_count: int
    distinct_machines: int
    distinct_products: int
    span_days: float
    blocking_reasons: list[str]


class ErrorMetricsResponse(BaseModel):
    """Chronological holdout error metrics."""

    sample_count: int
    mae_minutes: float
    rmse_minutes: float
    bias_minutes: float


class DriftSummaryResponse(BaseModel):
    """Recent vs. validation error drift telemetry."""

    status: Literal["healthy", "warning", "drift_detected", "insufficient_data"]
    recent_sample_count: int
    validation_mae_minutes: float | None
    recent_mae_minutes: float | None
    mae_ratio: float | None
    mean_bias_minutes: float | None


class DurationModelEvaluationResponse(BaseModel):
    """Full readiness gate, baseline vs. Ridge ML evaluation, and drift summary."""

    model_version: str
    ready: bool
    model_beats_baseline: bool
    recommended_mode: Literal["ml_duration_model", "standard_rates"]
    readiness: DataReadinessResponse
    train_count: int
    validation_count: int
    test_count: int
    baseline_test_metrics: ErrorMetricsResponse | None
    ml_test_metrics: ErrorMetricsResponse | None
    mae_improvement_ratio: float | None
    uncertainty_half_width_minutes: float | None
    drift: DriftSummaryResponse


class DurationPredictionRequest(BaseModel):
    """Operation duration prediction input parameters."""

    machine_id: uuid.UUID
    product_id: uuid.UUID
    operation_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    planned_start_utc: datetime
    setup_minutes: int = Field(default=0, ge=0)
    min_samples: int = Field(default=30, ge=10, le=1000)


class DurationPredictionResponse(BaseModel):
    """Predicted operation duration with conformal bounds or standard-rate fallback."""

    source: Literal["ml_ridge_v1", "standard_rate_fallback"]
    point_minutes: float
    lower_minutes: float
    upper_minutes: float
    standard_baseline_minutes: float
    fallback_reason: str | None
    model_version: str
    recommended_mode: Literal["ml_duration_model", "standard_rates"]


class MlOptionMachineResponse(BaseModel):
    """Active site machine option for duration prediction."""

    id: uuid.UUID
    code: str
    name: str


class MlOptionProductResponse(BaseModel):
    """Company product option for duration prediction."""

    id: uuid.UUID
    code: str
    name: str
    base_uom: str


class MlOptionOperationResponse(BaseModel):
    """Company operation option for duration prediction."""

    id: uuid.UUID
    code: str
    name: str


class MlCapabilityOptionResponse(BaseModel):
    """Configured machine capability rate entry for duration prediction."""

    machine_id: uuid.UUID
    product_id: uuid.UUID | None
    operation_id: uuid.UUID
    rate_per_hour: float
    setup_time_minutes: int


class SiteMlPredictionOptionsResponse(BaseModel):
    """Read-only lookup bundle for ML duration prediction form controls."""

    machines: list[MlOptionMachineResponse]
    products: list[MlOptionProductResponse]
    operations: list[MlOptionOperationResponse]
    capabilities: list[MlCapabilityOptionResponse]
