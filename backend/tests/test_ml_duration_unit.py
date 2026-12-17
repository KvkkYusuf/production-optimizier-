"""Unit tests for Phase 7 ML readiness gate, chronological split, Ridge estimator, and drift."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta

import pytest

from carpet_planner.ml.duration_estimator import (
    HistoricalActualSample,
    RidgeDurationModel,
    assess_ml_data_readiness,
    detect_duration_drift,
    evaluate_and_train_duration_model,
    evaluate_live_drift,
    resolve_local_shift_name,
    time_ordered_split,
)
from carpet_planner.optimization.cpsat_scheduler import CpSatConfig, solve_cpsat
from carpet_planner.planning.models import (
    MachineCapability,
    OperationDurationOverride,
    Order,
    PlanningDataset,
    Product,
    ProductRoutingStep,
    ShiftWindow,
)
from carpet_planner.planning.schedule import (
    ScheduleConfig,
    resolve_processing_minutes,
    verify_schedule,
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
    pattern_code: str | None = None,
    width_mm: float | None = None,
    shift_name: str | None = None,
    extra_minutes: float = 0.0,
    started_at: datetime | None = None,
) -> HistoricalActualSample:
    base = started_at or (datetime(2026, 11, 1, 6, 0, tzinfo=UTC) + timedelta(hours=idx * 4))
    if missing_timestamps:
        started = None
        ended = None
    else:
        started = base
        duration_min = (quantity / (rate_per_hour or 60.0)) * 60.0 * slowdown_factor + extra_minutes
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
        pattern_code=pattern_code,
        width_mm=width_mm,
        shift_name=shift_name,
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


def test_enriched_features_pattern_width_shift_improve_accuracy_and_preserve_leakage_safety() -> None:
    # Duration depends systematically on pattern, width_mm, and site-local shift.
    shift_windows = (
        ("Gunduz", time(8, 0), time(16, 0), False),
        ("Gece", time(22, 0), time(6, 0), True),
    )
    samples: list[HistoricalActualSample] = []
    for i in range(45):
        is_night = i % 2 == 0
        is_jacquard = i % 3 == 0
        width = 4000.0 if i % 2 == 0 else 2000.0
        qty = 90.0 + float((i % 4) * 15)
        # In Europe/Istanbul (UTC+3): 06:00 UTC -> 09:00 local (Gunduz), 20:00 UTC -> 23:00 local (Gece)
        start_ts = datetime(2026, 11, 1, 20 if is_night else 6, 0, tzinfo=UTC) + timedelta(
            days=i
        )
        shift_lbl = resolve_local_shift_name(start_ts, "Europe/Istanbul", shift_windows)
        extra = (25.0 if is_jacquard else 0.0) + (15.0 if shift_lbl == "Gece" else 0.0) + (width / 200.0)
        samples.append(
            _make_sample(
                i,
                machine_code="L01",
                product_code="CARP-PAT",
                quantity=qty,
                rate_per_hour=60.0,
                pattern_code="JACQUARD" if is_jacquard else "PLAIN",
                width_mm=width,
                shift_name=shift_lbl,
                extra_minutes=extra,
                started_at=start_ts,
            )
        )

    readiness = assess_ml_data_readiness(samples, min_samples=30)
    assert readiness.ready is True
    assert readiness.missing_pattern_count == 0
    assert readiness.missing_width_count == 0

    eval_res, model = evaluate_and_train_duration_model(
        samples, min_samples=30, site_timezone="Europe/Istanbul"
    )
    assert eval_res.model_beats_baseline is True
    assert model is not None
    assert any(f.startswith("pattern:") for f in eval_res.feature_names)
    assert any(f.startswith("shift:") for f in eval_res.feature_names)
    assert "width_mm" in eval_res.feature_names

    # Zero leakage check: mutating test-tail width_mm / unseen pattern/shift must not alter trained weights
    mutated_samples = list(samples)
    for k in range(36, 45):
        mutated_samples[k] = replace(
            mutated_samples[k],
            pattern_code="UNSEEN-PAT",
            width_mm=9999.0,
            shift_name="UNSEEN-SHIFT",
        )
    _, model_mutated = evaluate_and_train_duration_model(
        mutated_samples,
        min_samples=30,
        site_timezone="Europe/Istanbul",
        return_unpromoted_model=True,
    )
    assert model_mutated is not None
    assert model_mutated.to_dict()["weights"] == pytest.approx(model.to_dict()["weights"])

    # Unseen categories at inference time must not crash and must stay positive
    unseen_pred = model.predict_interval(
        machine_code="L01",
        product_code="CARP-PAT",
        operation_code="WEAVE",
        quantity=100.0,
        standard_baseline_minutes=100.0,
        setup_minutes=0,
        planned_start_utc=datetime(2026, 12, 20, 20, 0, tzinfo=UTC),
        pattern_code="NEW_PATTERN",
        width_mm=None,
        shift_name="NEW_SHIFT",
    )
    assert unseen_pred.point_minutes >= 1.0
    assert unseen_pred.lower_minutes <= unseen_pred.point_minutes <= unseen_pred.upper_minutes


def test_ridge_model_json_roundtrip_and_live_drift_windows() -> None:
    samples = [
        _make_sample(
            i,
            machine_code="L01" if i % 2 == 0 else "L02",
            quantity=100.0 + float((i % 3) * 20),
            slowdown_factor=1.35 if i % 2 == 0 else 1.0,
            pattern_code="P1",
            width_mm=3000.0,
        )
        for i in range(35)
    ]
    eval_res, model = evaluate_and_train_duration_model(samples, min_samples=30)
    assert model is not None

    payload = model.to_dict()
    restored = RidgeDurationModel.from_dict(payload)
    ts = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
    p1 = model.predict_interval(
        machine_code="L01",
        product_code="CARP-1",
        operation_code="WEAVE",
        quantity=120.0,
        standard_baseline_minutes=120.0,
        setup_minutes=0,
        planned_start_utc=ts,
        pattern_code="P1",
        width_mm=3000.0,
    )
    p2 = restored.predict_interval(
        machine_code="L01",
        product_code="CARP-1",
        operation_code="WEAVE",
        quantity=120.0,
        standard_baseline_minutes=120.0,
        setup_minutes=0,
        planned_start_utc=ts,
        pattern_code="P1",
        width_mm=3000.0,
    )
    assert p1 == p2

    with pytest.raises(ValueError):
        RidgeDurationModel.from_dict({**payload, "schema_version": 99})
    with pytest.raises(TypeError):
        RidgeDurationModel.from_dict({**payload, "weights": "not-a-list"})

    # Post-training drift window triggers when newer actuals slow down dramatically
    cutoff = max(s.ended_at_utc for s in samples if s.ended_at_utc is not None)
    post_slower = [
        _make_sample(
            i,
            machine_code="L01",
            quantity=100.0,
            slowdown_factor=2.2,
            started_at=cutoff + timedelta(hours=i + 1),
        )
        for i in range(4)
    ]
    live_drift = evaluate_live_drift(
        restored,
        [*samples, *post_slower],
        validation_mae_minutes=eval_res.validation_mae_minutes,
        trained_after_utc=cutoff,
    )
    assert live_drift.evaluation_window == "post_training"
    assert live_drift.status == "drift_detected"

    insuff = evaluate_live_drift(
        restored,
        samples[:2],
        validation_mae_minutes=None,
        trained_after_utc=cutoff,
    )
    assert insuff.status == "insufficient_data"
    assert insuff.evaluation_window == "insufficient_data"


def test_cpsat_and_verify_schedule_apply_duration_overrides() -> None:
    assert resolve_processing_minutes("ORD-1", 1, "L01", 100.0, 60.0, None) == 100
    assert (
        resolve_processing_minutes("ORD-1", 1, "L01", 100.0, 60.0, {("ORD-1", 1, "L01"): 135})
        == 135
    )

    plan_start = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
    shifts = tuple(
        ShiftWindow("L01", "Day", wd, 480, 1200) for wd in range(1, 8)
    )
    dataset = PlanningDataset(
        products=(Product("CARP-1", "PAT", "COL", "m2"),),
        machine_capabilities=(
            MachineCapability("S1", "L01", "LOOM", "WEAVE", "CARP-1", 60.0, "m2", 10, "test", True),
        ),
        product_routings=(ProductRoutingStep("CARP-1", 1, "WEAVE", "LOOM", 10, 0, True),),
        setup_transitions=(),
        shifts=shifts,
        orders=(Order("ORD-ML-1", "S1", "CARP-1", 100.0, "m2", plan_start + timedelta(days=2), 2),),
        downtimes=(),
        is_demo_data=False,
        duration_overrides=(
            OperationDurationOverride(
                order_no="ORD-ML-1",
                sequence_no=1,
                machine_code="L01",
                processing_minutes=145,
            ),
        ),
    )
    cfg = ScheduleConfig(plan_start_utc=plan_start, site_timezone="Europe/Istanbul", horizon_days=7)
    res = solve_cpsat(dataset, cfg, CpSatConfig(max_time_seconds=5.0))
    assert res.status in {"OPTIMAL", "FEASIBLE"}
    assert res.plan is not None
    assert len(res.plan.operations) == 1
    assert res.plan.operations[0].processing_minutes == 145
    assert verify_schedule(dataset, res.plan, cfg) == []
