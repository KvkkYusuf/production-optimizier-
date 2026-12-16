"""Unit tests for Phase 7 ML readiness gate, chronological split, Ridge estimator, and drift."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from carpet_planner.ml.duration_estimator import (
    HistoricalActualSample,
    assess_ml_data_readiness,
    detect_duration_drift,
    evaluate_and_train_duration_model,
    time_ordered_split,
)


def _make_sample(
    idx: int,
    *,
    machine_code: str = "L01",
    product_code: str = "CARP-1",
    quantity: float = 100.0,
    rate_per_hour: float | None = 60.0,
    slowdown_factor: float = 1.0,
    missing_timestamps: bool = False,
) -> HistoricalActualSample:
    base = datetime(2026, 11, 1, 6, 0, tzinfo=UTC) + timedelta(hours=idx * 4)
    if missing_timestamps:
        started = None
        ended = None
    else:
        started = base
        duration_min = (quantity / (rate_per_hour or 60.0)) * 60.0 * slowdown_factor
        ended = base + timedelta(minutes=duration_min)
    return HistoricalActualSample(
        actual_id=uuid.uuid4(),
        machine_code=machine_code,
        product_code=product_code,
        operation_code="WEAVE",
        quantity=quantity,
        standard_rate_per_hour=rate_per_hour,
        setup_minutes=0,
        started_at_utc=started,
        ended_at_utc=ended,
        downtime_minutes=0,
    )


def test_readiness_gate_blocks_insufficient_or_incomplete_data() -> None:
    few = [_make_sample(i) for i in range(12)]
    assessment = assess_ml_data_readiness(few, min_samples=30)
    assert assessment.ready is False
    assert assessment.usable_records == 12
    assert any("below required minimum" in r.lower() for r in assessment.blocking_reasons)

    noisy = [_make_sample(i, missing_timestamps=(i % 2 == 0)) for i in range(70)]
    noisy_assessment = assess_ml_data_readiness(noisy, min_samples=30, max_missing_ratio=0.30)
    assert noisy_assessment.ready is False
    assert noisy_assessment.missing_timestamp_count == 35
    assert any("threshold" in r.lower() for r in noisy_assessment.blocking_reasons)


def test_time_ordered_split_preserves_strict_chronology() -> None:
    samples = [_make_sample(29 - i) for i in range(30)]  # Intentionally reversed input order
    train_s, val_s, test_s = time_ordered_split(samples)
    assert len(train_s) + len(val_s) + len(test_s) == 30

    max_train = max(s.ended_at_utc for s in train_s if s.ended_at_utc is not None)
    min_val = min(s.ended_at_utc for s in val_s if s.ended_at_utc is not None)
    max_val = max(s.ended_at_utc for s in val_s if s.ended_at_utc is not None)
    min_test = min(s.ended_at_utc for s in test_s if s.ended_at_utc is not None)
    assert max_train <= min_val <= max_val <= min_test


def test_ridge_estimator_promotes_when_systematic_pattern_beats_baseline() -> None:
    # L01 consistently runs 35% slower than nominal; L02 matches nominal.
    samples: list[HistoricalActualSample] = []
    for i in range(45):
        is_l01 = i % 2 == 0
        qty = 80.0 + float((i % 5) * 15)
        samples.append(
            _make_sample(
                i,
                machine_code="L01" if is_l01 else "L02",
                quantity=qty,
                rate_per_hour=60.0,
                slowdown_factor=1.35 if is_l01 else 1.0,
            )
        )

    eval_res, model = evaluate_and_train_duration_model(samples, min_samples=30)
    assert eval_res.ready is True
    assert eval_res.model_beats_baseline is True
    assert eval_res.recommended_mode == "ml_duration_model"
    assert model is not None
    assert eval_res.ml_test_metrics is not None and eval_res.baseline_test_metrics is not None
    assert eval_res.ml_test_metrics.mae_minutes < eval_res.baseline_test_metrics.mae_minutes
    assert (eval_res.mae_improvement_ratio or 0.0) >= 0.05

    pred = model.predict_interval(
        machine_code="L01",
        product_code="CARP-1",
        operation_code="WEAVE",
        quantity=100.0,
        standard_baseline_minutes=100.0,
        setup_minutes=0,
        planned_start_utc=datetime(2026, 12, 17, 9, 0, tzinfo=UTC),
    )
    assert pred.source == "ml_ridge_v1"
    assert pred.lower_minutes <= pred.point_minutes <= pred.upper_minutes
    assert pred.point_minutes > 120.0  # Captures L01 slowdown above 100-min baseline


def test_promotion_gate_falls_back_to_standard_rates_when_nominal_is_exact() -> None:
    # When nominal capability rate already achieves ~0 error, ML must NOT be falsely promoted.
    exact_samples = [
        _make_sample(
            i,
            machine_code="L01" if i % 2 == 0 else "L02",
            quantity=90.0 + float((i % 4) * 10),
            slowdown_factor=1.0,
        )
        for i in range(35)
    ]
    eval_res, model = evaluate_and_train_duration_model(exact_samples, min_samples=30)
    assert eval_res.ready is True
    assert eval_res.model_beats_baseline is False
    assert eval_res.recommended_mode == "standard_rates"
    assert model is None


def test_detect_duration_drift_thresholds() -> None:
    assert detect_duration_drift([2.0, 3.0], [2.0, 3.0, 2.5]).status == "insufficient_data"

    healthy = detect_duration_drift([10.0, 10.0, 10.0], [10.0, -9.0, 11.0])
    assert healthy.status == "healthy"
    assert healthy.mae_ratio == pytest.approx(1.0)

    warning = detect_duration_drift([10.0, 10.0, 10.0], [13.0, -13.0, 13.0])
    assert warning.status == "warning"

    drifted = detect_duration_drift([10.0, 10.0, 10.0], [18.0, 16.0, 17.0])
    assert drifted.status == "drift_detected"
    assert drifted.mean_bias_minutes == pytest.approx(17.0)
