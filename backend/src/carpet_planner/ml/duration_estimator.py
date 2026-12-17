"""Pure-domain ML duration readiness gate, leak-free Ridge estimator, uncertainty & drift."""

from __future__ import annotations

import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True)
class HistoricalActualSample:
    """Historical completed production actual paired with pre-execution standard rate."""

    actual_id: uuid.UUID
    machine_code: str
    product_code: str
    operation_code: str
    quantity: float
    standard_rate_per_hour: float | None
    setup_minutes: int
    started_at_utc: datetime | None
    ended_at_utc: datetime | None
    downtime_minutes: int
    pattern_code: str | None = None
    width_mm: float | None = None
    shift_name: str | None = None


@dataclass(frozen=True)
class DataReadinessAssessment:
    """Explicit ML data-sufficiency and quality gate before any model training runs."""

    ready: bool
    total_records: int
    usable_records: int
    missing_timestamp_count: int
    invalid_duration_count: int
    missing_rate_count: int
    distinct_machines: int
    distinct_products: int
    span_days: float
    blocking_reasons: tuple[str, ...]
    missing_pattern_count: int = 0
    missing_width_count: int = 0


@dataclass(frozen=True)
class ErrorMetrics:
    """Regression accuracy metrics evaluated on a chronological holdout split."""

    sample_count: int
    mae_minutes: float
    rmse_minutes: float
    bias_minutes: float


@dataclass(frozen=True)
class DriftSummary:
    """Comparison of recent prediction residuals against validation calibration errors."""

    status: Literal["healthy", "warning", "drift_detected", "insufficient_data"]
    recent_sample_count: int
    validation_mae_minutes: float | None
    recent_mae_minutes: float | None
    mae_ratio: float | None
    mean_bias_minutes: float | None
    evaluation_window: Literal["holdout_test", "post_training", "insufficient_data"] = (
        "holdout_test"
    )


@dataclass(frozen=True)
class DurationPrediction:
    """Operation duration estimate with uncertainty interval or standard-rate fallback."""

    source: Literal["ml_ridge_v1", "standard_rate_fallback"]
    point_minutes: float
    lower_minutes: float
    upper_minutes: float
    standard_baseline_minutes: float
    fallback_reason: str | None


@dataclass(frozen=True)
class DurationModelEvaluation:
    """Full readiness, chronological validation, baseline comparison, and drift report."""

    model_version: str
    ready: bool
    model_beats_baseline: bool
    recommended_mode: Literal["ml_duration_model", "standard_rates"]
    readiness: DataReadinessAssessment
    train_count: int
    validation_count: int
    test_count: int
    baseline_test_metrics: ErrorMetrics | None
    ml_test_metrics: ErrorMetrics | None
    mae_improvement_ratio: float | None
    uncertainty_half_width_minutes: float | None
    drift: DriftSummary
    feature_names: tuple[str, ...] = ()
    validation_mae_minutes: float | None = None


def _utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _safe_zoneinfo(site_timezone: str) -> ZoneInfo:
    try:
        return ZoneInfo(site_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def resolve_local_shift_name(
    dt_utc: datetime,
    site_timezone: str,
    shift_windows: Sequence[tuple[str, time, time, bool]] = (),
) -> str:
    """Resolve a site-local shift name from configured shift windows or 3-shift buckets."""
    local_dt = _utc(dt_utc).astimezone(_safe_zoneinfo(site_timezone))
    local_t = local_dt.time()

    for name, start_t, end_t, crosses_midnight in shift_windows:
        clean_name = name.strip()
        if not clean_name:
            continue
        if crosses_midnight:
            if local_t >= start_t or local_t < end_t:
                return clean_name
        elif end_t == time(0, 0):
            if local_t >= start_t:
                return clean_name
        elif start_t <= local_t < end_t:
            return clean_name

    if time(6, 0) <= local_t < time(14, 0):
        return "shift_morning"
    if time(14, 0) <= local_t < time(22, 0):
        return "shift_afternoon"
    return "shift_night"


def _normalize_pattern(pattern_code: str | None) -> str:
    if pattern_code is None:
        return "__UNKNOWN__"
    cleaned = pattern_code.strip()
    return cleaned if cleaned else "__UNKNOWN__"


def _valid_width(width_mm: float | None) -> float | None:
    if width_mm is None or not math.isfinite(width_mm) or width_mm <= 0.0:
        return None
    return float(width_mm)


def _effective_actual_minutes(sample: HistoricalActualSample) -> float | None:
    if sample.started_at_utc is None or sample.ended_at_utc is None:
        return None
    s_utc = _utc(sample.started_at_utc)
    e_utc = _utc(sample.ended_at_utc)
    if e_utc <= s_utc or sample.quantity <= 0 or not math.isfinite(sample.quantity):
        return None
    elapsed_min = (e_utc - s_utc).total_seconds() / 60.0
    productive_min = elapsed_min - float(max(0, sample.downtime_minutes))
    if productive_min <= 0 or not math.isfinite(productive_min):
        return None
    return productive_min


def _standard_baseline_minutes(
    quantity: float,
    rate_per_hour: float | None,
    setup_minutes: int,
) -> float | None:
    if rate_per_hour is None or rate_per_hour <= 0 or not math.isfinite(rate_per_hour):
        return None
    if quantity <= 0 or not math.isfinite(quantity):
        return None
    return (quantity / rate_per_hour) * 60.0 + float(max(0, setup_minutes))


def assess_ml_data_readiness(
    samples: Sequence[HistoricalActualSample],
    *,
    min_samples: int = 30,
    max_missing_ratio: float = 0.30,
) -> DataReadinessAssessment:
    """Check sample volume, completeness, and coverage before allowing ML training."""
    total = len(samples)
    missing_ts = 0
    invalid_dur = 0
    missing_rate = 0
    usable: list[HistoricalActualSample] = []

    for s in samples:
        if s.started_at_utc is None or s.ended_at_utc is None:
            missing_ts += 1
            continue
        actual_min = _effective_actual_minutes(s)
        if actual_min is None:
            invalid_dur += 1
            continue
        baseline = _standard_baseline_minutes(s.quantity, s.standard_rate_per_hour, s.setup_minutes)
        if baseline is None:
            missing_rate += 1
            continue
        usable.append(s)

    missing_pattern = sum(
        1 for s in usable if s.pattern_code is None or not s.pattern_code.strip()
    )
    missing_width = sum(1 for s in usable if _valid_width(s.width_mm) is None)
    distinct_machines = len({s.machine_code for s in usable})
    distinct_products = len({s.product_code for s in usable})
    if usable:
        ended_times = [_utc(s.ended_at_utc) for s in usable if s.ended_at_utc is not None]
        span_days = round((max(ended_times) - min(ended_times)).total_seconds() / 86400.0, 2)
    else:
        span_days = 0.0

    reasons: list[str] = []
    if len(usable) < min_samples:
        reasons.append(
            f"Usable historical actuals ({len(usable)}) below required minimum ({min_samples})."
        )
    if total > 0:
        unusable_ratio = (total - len(usable)) / float(total)
        if unusable_ratio > max_missing_ratio:
            reasons.append(
                f"Incomplete/invalid record ratio ({unusable_ratio:.1%}) exceeds threshold ({max_missing_ratio:.1%})."
            )
    if usable and span_days <= 0.0:
        reasons.append("Historical records lack temporal spread across distinct completion times.")

    return DataReadinessAssessment(
        ready=len(reasons) == 0,
        total_records=total,
        usable_records=len(usable),
        missing_timestamp_count=missing_ts,
        invalid_duration_count=invalid_dur,
        missing_rate_count=missing_rate,
        distinct_machines=distinct_machines,
        distinct_products=distinct_products,
        span_days=span_days,
        blocking_reasons=tuple(reasons),
        missing_pattern_count=missing_pattern,
        missing_width_count=missing_width,
    )


def time_ordered_split(
    usable_samples: Sequence[HistoricalActualSample],
    *,
    train_ratio: float = 0.60,
    val_ratio: float = 0.20,
) -> tuple[list[HistoricalActualSample], list[HistoricalActualSample], list[HistoricalActualSample]]:
    """Split samples strictly in chronological completion order without data leakage."""
    ordered = sorted(
        usable_samples,
        key=lambda s: (
            _utc(s.ended_at_utc) if s.ended_at_utc is not None else datetime.min.replace(tzinfo=UTC),
            _utc(s.started_at_utc)
            if s.started_at_utc is not None
            else datetime.min.replace(tzinfo=UTC),
            str(s.actual_id),
        ),
    )
    n = len(ordered)
    if n < 5:
        raise ValueError("At least 5 usable samples are required for chronological split.")

    train_end = max(3, round(n * train_ratio))
    val_end = min(n - 2, max(train_end + 1, round(n * (train_ratio + val_ratio))))
    if train_end >= val_end or val_end >= n:
        train_end = max(3, n - 4)
        val_end = n - 2
    return ordered[:train_end], ordered[train_end:val_end], ordered[val_end:]


def _solve_linear_system(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    """Solve dense linear system A x = b via Gaussian elimination with partial pivoting."""
    dim = len(rhs)
    aug = [list(matrix[r]) + [rhs[r]] for r in range(dim)]

    for col in range(dim):
        pivot_row = max(range(col, dim), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot_row][col]) < 1e-12:
            aug[pivot_row][col] = 1e-12
        aug[col], aug[pivot_row] = aug[pivot_row], aug[col]

        pivot = aug[col][col]
        for j in range(col, dim + 1):
            aug[col][j] /= pivot

        for r in range(dim):
            if r == col:
                continue
            factor = aug[r][col]
            if factor == 0.0:
                continue
            for j in range(col, dim + 1):
                aug[r][j] -= factor * aug[col][j]

    return [aug[r][dim] for r in range(dim)]


def _percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = (q / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return ordered[lo]
    w = rank - lo
    return ordered[lo] * (1.0 - w) + ordered[hi] * w


def _compute_metrics(actuals: Sequence[float], preds: Sequence[float]) -> ErrorMetrics:
    n = len(actuals)
    errors = [abs(p - a) for a, p in zip(actuals, preds, strict=True)]
    sq_errors = [(p - a) ** 2 for a, p in zip(actuals, preds, strict=True)]
    signed = [p - a for a, p in zip(actuals, preds, strict=True)]
    return ErrorMetrics(
        sample_count=n,
        mae_minutes=round(sum(errors) / n, 3),
        rmse_minutes=round(math.sqrt(sum(sq_errors) / n), 3),
        bias_minutes=round(sum(signed) / n, 3),
    )


def _compute_drift_from_mae(
    val_mae: float | None,
    recent_residuals: Sequence[float],
    *,
    evaluation_window: Literal["holdout_test", "post_training", "insufficient_data"],
) -> DriftSummary:
    if val_mae is None or len(recent_residuals) < 3:
        return DriftSummary(
            status="insufficient_data",
            recent_sample_count=len(recent_residuals),
            validation_mae_minutes=round(val_mae, 3) if val_mae is not None else None,
            recent_mae_minutes=None,
            mae_ratio=None,
            mean_bias_minutes=None,
            evaluation_window="insufficient_data",
        )

    recent_mae = sum(abs(r) for r in recent_residuals) / len(recent_residuals)
    mean_bias = sum(recent_residuals) / len(recent_residuals)
    mae_ratio = recent_mae / max(1.0, val_mae)

    if mae_ratio >= 1.5:
        status: Literal["healthy", "warning", "drift_detected", "insufficient_data"] = "drift_detected"
    elif mae_ratio >= 1.25:
        status = "warning"
    else:
        status = "healthy"

    return DriftSummary(
        status=status,
        recent_sample_count=len(recent_residuals),
        validation_mae_minutes=round(val_mae, 3),
        recent_mae_minutes=round(recent_mae, 3),
        mae_ratio=round(mae_ratio, 3),
        mean_bias_minutes=round(mean_bias, 3),
        evaluation_window=evaluation_window,
    )


def detect_duration_drift(
    val_abs_errors: Sequence[float],
    recent_residuals: Sequence[float],
    *,
    evaluation_window: Literal["holdout_test", "post_training"] = "holdout_test",
) -> DriftSummary:
    """Compare recent actual prediction residuals against validation MAE."""
    if len(val_abs_errors) < 3 or len(recent_residuals) < 3:
        return DriftSummary(
            status="insufficient_data",
            recent_sample_count=len(recent_residuals),
            validation_mae_minutes=None,
            recent_mae_minutes=None,
            mae_ratio=None,
            mean_bias_minutes=None,
            evaluation_window="insufficient_data",
        )

    val_mae = sum(val_abs_errors) / len(val_abs_errors)
    return _compute_drift_from_mae(
        val_mae,
        recent_residuals,
        evaluation_window=evaluation_window,
    )


_CONTINUOUS_FEATURE_NAMES: tuple[str, ...] = (
    "standard_baseline_minutes",
    "quantity",
    "setup_minutes",
    "width_mm",
    "width_missing",
    "local_hour_sin",
    "local_hour_cos",
)
_NUM_CONT = len(_CONTINUOUS_FEATURE_NAMES)


def _resolve_sample_shift(sample: HistoricalActualSample, site_timezone: str) -> str:
    if sample.shift_name is not None and sample.shift_name.strip():
        return sample.shift_name.strip()
    assert sample.started_at_utc is not None
    return resolve_local_shift_name(sample.started_at_utc, site_timezone)


def _build_feature_names(
    machines: tuple[str, ...],
    products: tuple[str, ...],
    operations: tuple[str, ...],
    patterns: tuple[str, ...],
    shifts: tuple[str, ...],
) -> tuple[str, ...]:
    return (
        *_CONTINUOUS_FEATURE_NAMES,
        *(f"machine:{m}" for m in machines),
        *(f"product:{p}" for p in products),
        *(f"operation:{o}" for o in operations),
        *(f"pattern:{pt}" for pt in patterns),
        *(f"shift:{sh}" for sh in shifts),
    )


class RidgeDurationModel:
    """Deterministic L2-regularized linear duration estimator trained on chronological features."""

    def __init__(
        self,
        *,
        machines: tuple[str, ...],
        products: tuple[str, ...],
        operations: tuple[str, ...],
        means: list[float],
        stds: list[float],
        weights: list[float],
        uncertainty_half_width: float,
        site_timezone: str = "UTC",
        patterns: tuple[str, ...] = (),
        shifts: tuple[str, ...] = (),
        width_impute_mean: float = 0.0,
        feature_names: tuple[str, ...] | None = None,
    ) -> None:
        self._site_timezone = site_timezone
        self._machine_list = tuple(machines)
        self._product_list = tuple(products)
        self._operation_list = tuple(operations)
        self._pattern_list = tuple(patterns)
        self._shift_list = tuple(shifts)
        self._machines = {code: idx for idx, code in enumerate(self._machine_list)}
        self._products = {code: idx for idx, code in enumerate(self._product_list)}
        self._operations = {code: idx for idx, code in enumerate(self._operation_list)}
        self._patterns = {code: idx for idx, code in enumerate(self._pattern_list)}
        self._shifts = {code: idx for idx, code in enumerate(self._shift_list)}
        self._width_impute_mean = float(width_impute_mean)
        self._means = list(means)
        self._stds = list(stds)
        self._weights = list(weights)
        self.uncertainty_half_width = max(1.0, float(uncertainty_half_width))
        self.feature_names = (
            tuple(feature_names)
            if feature_names is not None
            else _build_feature_names(
                self._machine_list,
                self._product_list,
                self._operation_list,
                self._pattern_list,
                self._shift_list,
            )
        )

    @staticmethod
    def _continuous_features(
        *,
        baseline_min: float,
        quantity: float,
        setup_min: int,
        width_mm: float | None,
        width_impute_mean: float,
        started_utc: datetime,
        site_timezone: str,
    ) -> list[float]:
        local_dt = _utc(started_utc).astimezone(_safe_zoneinfo(site_timezone))
        hour = float(local_dt.hour) + float(local_dt.minute) / 60.0
        angle = 2.0 * math.pi * hour / 24.0
        valid_w = _valid_width(width_mm)
        imputed_w = valid_w if valid_w is not None else width_impute_mean
        missing_w_flag = 0.0 if valid_w is not None else 1.0
        return [
            baseline_min,
            quantity,
            float(max(0, setup_min)),
            imputed_w,
            missing_w_flag,
            math.sin(angle),
            math.cos(angle),
        ]

    @classmethod
    def fit(
        cls,
        train_samples: Sequence[HistoricalActualSample],
        val_samples: Sequence[HistoricalActualSample],
        *,
        ridge_alpha: float = 1.0,
        site_timezone: str = "UTC",
    ) -> RidgeDurationModel:
        """Fit scalers, category vocabularies, weights strictly on train, and q90 on validation."""
        train_rows: list[tuple[HistoricalActualSample, float, float, str, str]] = []
        valid_widths: list[float] = []

        for s in train_samples:
            actual_min = _effective_actual_minutes(s)
            baseline_min = _standard_baseline_minutes(
                s.quantity, s.standard_rate_per_hour, s.setup_minutes
            )
            if actual_min is None or baseline_min is None or s.started_at_utc is None:
                continue
            pat = _normalize_pattern(s.pattern_code)
            sh = _resolve_sample_shift(s, site_timezone)
            valid_w = _valid_width(s.width_mm)
            if valid_w is not None:
                valid_widths.append(valid_w)
            train_rows.append((s, actual_min, baseline_min, pat, sh))

        if not train_rows:
            raise ValueError("At least 1 valid training sample is required to fit RidgeDurationModel.")

        width_impute_mean = sum(valid_widths) / float(len(valid_widths)) if valid_widths else 0.0

        machines = tuple(sorted({s.machine_code for s, _, _, _, _ in train_rows}))
        products = tuple(sorted({s.product_code for s, _, _, _, _ in train_rows}))
        operations = tuple(sorted({s.operation_code for s, _, _, _, _ in train_rows}))
        patterns = tuple(sorted({pat for _, _, _, pat, _ in train_rows}))
        shifts = tuple(sorted({sh for _, _, _, _, sh in train_rows}))

        machine_idx = {code: i for i, code in enumerate(machines)}
        product_idx = {code: i for i, code in enumerate(products)}
        op_idx = {code: i for i, code in enumerate(operations)}
        pattern_idx = {code: i for i, code in enumerate(patterns)}
        shift_idx = {code: i for i, code in enumerate(shifts)}

        cont_rows: list[list[float]] = []
        targets: list[float] = []
        cat_rows: list[tuple[str, str, str, str, str]] = []

        for s, actual_min, baseline_min, pat, sh in train_rows:
            assert s.started_at_utc is not None
            cont_rows.append(
                cls._continuous_features(
                    baseline_min=baseline_min,
                    quantity=s.quantity,
                    setup_min=s.setup_minutes,
                    width_mm=s.width_mm,
                    width_impute_mean=width_impute_mean,
                    started_utc=s.started_at_utc,
                    site_timezone=site_timezone,
                )
            )
            targets.append(actual_min)
            cat_rows.append((s.machine_code, s.product_code, s.operation_code, pat, sh))

        means = [0.0] * _NUM_CONT
        stds = [1.0] * _NUM_CONT
        n_train = len(cont_rows)
        for col in range(_NUM_CONT):
            mean_val = sum(row[col] for row in cont_rows) / float(n_train)
            var_val = sum((row[col] - mean_val) ** 2 for row in cont_rows) / float(n_train)
            means[col] = mean_val
            stds[col] = max(1.0, math.sqrt(var_val))

        num_features = (
            1
            + _NUM_CONT
            + len(machines)
            + len(products)
            + len(operations)
            + len(patterns)
            + len(shifts)
        )
        x_mat: list[list[float]] = []
        for cont, (m_code, p_code, o_code, pat_code, sh_code) in zip(
            cont_rows, cat_rows, strict=True
        ):
            vec = [0.0] * num_features
            vec[0] = 1.0  # intercept
            for col in range(_NUM_CONT):
                vec[1 + col] = (cont[col] - means[col]) / stds[col]
            offset = 1 + _NUM_CONT
            if m_code in machine_idx:
                vec[offset + machine_idx[m_code]] = 1.0
            offset += len(machines)
            if p_code in product_idx:
                vec[offset + product_idx[p_code]] = 1.0
            offset += len(products)
            if o_code in op_idx:
                vec[offset + op_idx[o_code]] = 1.0
            offset += len(operations)
            if pat_code in pattern_idx:
                vec[offset + pattern_idx[pat_code]] = 1.0
            offset += len(patterns)
            if sh_code in shift_idx:
                vec[offset + shift_idx[sh_code]] = 1.0
            x_mat.append(vec)

        xtx = [[0.0] * num_features for _ in range(num_features)]
        xty = [0.0] * num_features
        for vec, y_val in zip(x_mat, targets, strict=True):
            for i in range(num_features):
                v_i = vec[i]
                if v_i == 0.0:
                    continue
                xty[i] += v_i * y_val
                for j in range(num_features):
                    if vec[j] != 0.0:
                        xtx[i][j] += v_i * vec[j]

        for i in range(1, num_features):
            xtx[i][i] += ridge_alpha

        weights = _solve_linear_system(xtx, xty)
        model = cls(
            machines=machines,
            products=products,
            operations=operations,
            means=means,
            stds=stds,
            weights=weights,
            uncertainty_half_width=1.0,
            site_timezone=site_timezone,
            patterns=patterns,
            shifts=shifts,
            width_impute_mean=width_impute_mean,
            feature_names=_build_feature_names(
                machines, products, operations, patterns, shifts
            ),
        )

        val_abs_errors: list[float] = []
        for s in val_samples:
            actual_min = _effective_actual_minutes(s)
            baseline_min = _standard_baseline_minutes(
                s.quantity, s.standard_rate_per_hour, s.setup_minutes
            )
            if actual_min is None or baseline_min is None or s.started_at_utc is None:
                continue
            pred_val = model.predict_point(
                machine_code=s.machine_code,
                product_code=s.product_code,
                operation_code=s.operation_code,
                quantity=s.quantity,
                standard_baseline_minutes=baseline_min,
                setup_minutes=s.setup_minutes,
                planned_start_utc=s.started_at_utc,
                pattern_code=s.pattern_code,
                width_mm=s.width_mm,
                shift_name=s.shift_name,
            )
            val_abs_errors.append(abs(pred_val - actual_min))

        q90 = _percentile(val_abs_errors, 90.0) if val_abs_errors else 5.0
        model.uncertainty_half_width = round(max(1.0, q90), 2)
        return model

    def predict_point(
        self,
        *,
        machine_code: str,
        product_code: str,
        operation_code: str,
        quantity: float,
        standard_baseline_minutes: float,
        setup_minutes: int,
        planned_start_utc: datetime,
        pattern_code: str | None = None,
        width_mm: float | None = None,
        shift_name: str | None = None,
    ) -> float:
        """Predict positive duration in minutes using learned Ridge coefficients."""
        cont = self._continuous_features(
            baseline_min=standard_baseline_minutes,
            quantity=quantity,
            setup_min=setup_minutes,
            width_mm=width_mm,
            width_impute_mean=self._width_impute_mean,
            started_utc=planned_start_utc,
            site_timezone=self._site_timezone,
        )

        total = self._weights[0]
        for col in range(_NUM_CONT):
            total += self._weights[1 + col] * ((cont[col] - self._means[col]) / self._stds[col])

        offset = 1 + _NUM_CONT
        if machine_code in self._machines:
            total += self._weights[offset + self._machines[machine_code]]
        offset += len(self._machines)
        if product_code in self._products:
            total += self._weights[offset + self._products[product_code]]
        offset += len(self._products)
        if operation_code in self._operations:
            total += self._weights[offset + self._operations[operation_code]]
        offset += len(self._operations)
        pat_key = _normalize_pattern(pattern_code)
        if pat_key in self._patterns:
            total += self._weights[offset + self._patterns[pat_key]]
        offset += len(self._patterns)
        shift_key = (
            shift_name.strip()
            if shift_name is not None and shift_name.strip()
            else resolve_local_shift_name(planned_start_utc, self._site_timezone)
        )
        if shift_key in self._shifts:
            total += self._weights[offset + self._shifts[shift_key]]

        return round(max(1.0, total), 2)

    def predict_interval(
        self,
        *,
        machine_code: str,
        product_code: str,
        operation_code: str,
        quantity: float,
        standard_baseline_minutes: float,
        setup_minutes: int,
        planned_start_utc: datetime,
        pattern_code: str | None = None,
        width_mm: float | None = None,
        shift_name: str | None = None,
    ) -> DurationPrediction:
        """Return point prediction plus conformal validation-calibrated bounds."""
        point = self.predict_point(
            machine_code=machine_code,
            product_code=product_code,
            operation_code=operation_code,
            quantity=quantity,
            standard_baseline_minutes=standard_baseline_minutes,
            setup_minutes=setup_minutes,
            planned_start_utc=planned_start_utc,
            pattern_code=pattern_code,
            width_mm=width_mm,
            shift_name=shift_name,
        )
        lower = round(max(1.0, point - self.uncertainty_half_width), 2)
        upper = round(point + self.uncertainty_half_width, 2)
        return DurationPrediction(
            source="ml_ridge_v1",
            point_minutes=point,
            lower_minutes=lower,
            upper_minutes=upper,
            standard_baseline_minutes=round(standard_baseline_minutes, 2),
            fallback_reason=None,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize model coefficients and feature scalers safely to JSON-compatible dict."""
        return {
            "schema_version": 1,
            "site_timezone": self._site_timezone,
            "machines": list(self._machine_list),
            "products": list(self._product_list),
            "operations": list(self._operation_list),
            "patterns": list(self._pattern_list),
            "shifts": list(self._shift_list),
            "width_impute_mean": self._width_impute_mean,
            "means": list(self._means),
            "stds": list(self._stds),
            "weights": list(self._weights),
            "uncertainty_half_width": self.uncertainty_half_width,
            "feature_names": list(self.feature_names),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> RidgeDurationModel:
        """Deserialize a persisted JSON Ridge model artifact with strict structural validation."""
        if payload.get("schema_version") != 1:
            raise ValueError("Unsupported RidgeDurationModel schema_version.")

        def _str_tuple(key: str) -> tuple[str, ...]:
            raw = payload.get(key)
            if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
                raise ValueError(f"Invalid '{key}' vocabulary in model artifact.")
            return tuple(raw)

        def _float_list(key: str) -> list[float]:
            raw = payload.get(key)
            if not isinstance(raw, list):
                raise TypeError(f"Invalid '{key}' array in model artifact.")
            out: list[float] = []
            for val in raw:
                if not isinstance(val, int | float) or isinstance(val, bool) or not math.isfinite(val):
                    raise ValueError(f"Non-numeric value in '{key}'.")
                out.append(float(val))
            return out

        machines = _str_tuple("machines")
        products = _str_tuple("products")
        operations = _str_tuple("operations")
        patterns = _str_tuple("patterns")
        shifts = _str_tuple("shifts")
        feature_names = _str_tuple("feature_names")

        means = _float_list("means")
        stds = _float_list("stds")
        weights = _float_list("weights")

        if len(means) != _NUM_CONT or len(stds) != _NUM_CONT:
            raise ValueError("Continuous scaler dimensions mismatch in model artifact.")
        if any(s <= 0.0 for s in stds):
            raise ValueError("Standard deviations must be positive in model artifact.")

        expected_weights = (
            1
            + _NUM_CONT
            + len(machines)
            + len(products)
            + len(operations)
            + len(patterns)
            + len(shifts)
        )
        if len(weights) != expected_weights:
            raise ValueError("Weight vector length mismatch in model artifact.")

        width_impute = payload.get("width_impute_mean", 0.0)
        if (
            not isinstance(width_impute, int | float)
            or isinstance(width_impute, bool)
            or not math.isfinite(width_impute)
        ):
            raise ValueError("Invalid width_impute_mean in model artifact.")

        half_width = payload.get("uncertainty_half_width")
        if (
            not isinstance(half_width, int | float)
            or isinstance(half_width, bool)
            or not math.isfinite(half_width)
            or float(half_width) < 1.0
        ):
            raise ValueError("Invalid uncertainty_half_width in model artifact.")

        site_tz = payload.get("site_timezone", "UTC")
        if not isinstance(site_tz, str) or not site_tz.strip():
            raise ValueError("Invalid site_timezone in model artifact.")

        return cls(
            machines=machines,
            products=products,
            operations=operations,
            means=means,
            stds=stds,
            weights=weights,
            uncertainty_half_width=float(half_width),
            site_timezone=site_tz,
            patterns=patterns,
            shifts=shifts,
            width_impute_mean=float(width_impute),
            feature_names=feature_names,
        )


def evaluate_live_drift(
    model: RidgeDurationModel,
    samples: Sequence[HistoricalActualSample],
    *,
    validation_mae_minutes: float | None,
    trained_after_utc: datetime | None = None,
    recent_limit: int = 20,
) -> DriftSummary:
    """Evaluate drift on post-training actuals if >= 3 exist, else recent holdout window."""
    if validation_mae_minutes is None:
        return DriftSummary(
            status="insufficient_data",
            recent_sample_count=0,
            validation_mae_minutes=None,
            recent_mae_minutes=None,
            mae_ratio=None,
            mean_bias_minutes=None,
            evaluation_window="insufficient_data",
        )

    usable = sorted(
        (
            s
            for s in samples
            if _effective_actual_minutes(s) is not None
            and _standard_baseline_minutes(s.quantity, s.standard_rate_per_hour, s.setup_minutes)
            is not None
            and s.started_at_utc is not None
            and s.ended_at_utc is not None
        ),
        key=lambda s: _utc(s.ended_at_utc) if s.ended_at_utc is not None else datetime.min.replace(tzinfo=UTC),
    )

    window: Literal["holdout_test", "post_training"] = "holdout_test"
    selected = usable[-recent_limit:]
    if trained_after_utc is not None:
        cutoff = _utc(trained_after_utc)
        post_samples = [
            s for s in usable if s.ended_at_utc is not None and _utc(s.ended_at_utc) > cutoff
        ]
        if len(post_samples) >= 3:
            selected = post_samples[-recent_limit:]
            window = "post_training"

    residuals: list[float] = []
    for s in selected:
        actual_min = _effective_actual_minutes(s)
        baseline_min = _standard_baseline_minutes(
            s.quantity, s.standard_rate_per_hour, s.setup_minutes
        )
        if actual_min is None or baseline_min is None or s.started_at_utc is None:
            continue
        pred = model.predict_point(
            machine_code=s.machine_code,
            product_code=s.product_code,
            operation_code=s.operation_code,
            quantity=s.quantity,
            standard_baseline_minutes=baseline_min,
            setup_minutes=s.setup_minutes,
            planned_start_utc=s.started_at_utc,
            pattern_code=s.pattern_code,
            width_mm=s.width_mm,
            shift_name=s.shift_name,
        )
        residuals.append(pred - actual_min)

    return _compute_drift_from_mae(
        validation_mae_minutes,
        residuals,
        evaluation_window=window,
    )


def evaluate_and_train_duration_model(
    samples: Sequence[HistoricalActualSample],
    *,
    min_samples: int = 30,
    min_improvement_ratio: float = 0.05,
    site_timezone: str = "UTC",
    return_unpromoted_model: bool = False,
) -> tuple[DurationModelEvaluation, RidgeDurationModel | None]:
    """Assess data readiness, train chronologically, and promote ML only if it beats baseline."""
    readiness = assess_ml_data_readiness(samples, min_samples=min_samples)
    if not readiness.ready:
        return (
            DurationModelEvaluation(
                model_version="ridge_v1",
                ready=False,
                model_beats_baseline=False,
                recommended_mode="standard_rates",
                readiness=readiness,
                train_count=0,
                validation_count=0,
                test_count=0,
                baseline_test_metrics=None,
                ml_test_metrics=None,
                mae_improvement_ratio=None,
                uncertainty_half_width_minutes=None,
                drift=DriftSummary(
                    status="insufficient_data",
                    recent_sample_count=0,
                    validation_mae_minutes=None,
                    recent_mae_minutes=None,
                    mae_ratio=None,
                    mean_bias_minutes=None,
                    evaluation_window="insufficient_data",
                ),
                feature_names=(),
                validation_mae_minutes=None,
            ),
            None,
        )

    usable = [
        s
        for s in samples
        if _effective_actual_minutes(s) is not None
        and _standard_baseline_minutes(s.quantity, s.standard_rate_per_hour, s.setup_minutes)
        is not None
    ]
    train_s, val_s, test_s = time_ordered_split(usable)
    model = RidgeDurationModel.fit(train_s, val_s, site_timezone=site_timezone)

    val_abs_errors: list[float] = []
    for s in val_s:
        actual_min = _effective_actual_minutes(s)
        baseline_min = _standard_baseline_minutes(
            s.quantity, s.standard_rate_per_hour, s.setup_minutes
        )
        if actual_min is not None and baseline_min is not None and s.started_at_utc is not None:
            pred = model.predict_point(
                machine_code=s.machine_code,
                product_code=s.product_code,
                operation_code=s.operation_code,
                quantity=s.quantity,
                standard_baseline_minutes=baseline_min,
                setup_minutes=s.setup_minutes,
                planned_start_utc=s.started_at_utc,
                pattern_code=s.pattern_code,
                width_mm=s.width_mm,
                shift_name=s.shift_name,
            )
            val_abs_errors.append(abs(pred - actual_min))

    test_actuals: list[float] = []
    test_baseline_preds: list[float] = []
    test_ml_preds: list[float] = []
    recent_residuals: list[float] = []
    for s in test_s:
        actual_min = _effective_actual_minutes(s)
        baseline_min = _standard_baseline_minutes(
            s.quantity, s.standard_rate_per_hour, s.setup_minutes
        )
        if actual_min is None or baseline_min is None or s.started_at_utc is None:
            continue
        ml_pred = model.predict_point(
            machine_code=s.machine_code,
            product_code=s.product_code,
            operation_code=s.operation_code,
            quantity=s.quantity,
            standard_baseline_minutes=baseline_min,
            setup_minutes=s.setup_minutes,
            planned_start_utc=s.started_at_utc,
            pattern_code=s.pattern_code,
            width_mm=s.width_mm,
            shift_name=s.shift_name,
        )
        test_actuals.append(actual_min)
        test_baseline_preds.append(baseline_min)
        test_ml_preds.append(ml_pred)
        recent_residuals.append(ml_pred - actual_min)

    baseline_metrics = _compute_metrics(test_actuals, test_baseline_preds)
    ml_metrics = _compute_metrics(test_actuals, test_ml_preds)
    improvement_ratio = (
        (baseline_metrics.mae_minutes - ml_metrics.mae_minutes) / baseline_metrics.mae_minutes
        if baseline_metrics.mae_minutes > 0.0
        else 0.0
    )
    beats_baseline = improvement_ratio >= min_improvement_ratio
    val_mae = round(sum(val_abs_errors) / len(val_abs_errors), 3) if val_abs_errors else None
    drift = detect_duration_drift(val_abs_errors, recent_residuals, evaluation_window="holdout_test")

    evaluation = DurationModelEvaluation(
        model_version="ridge_v1",
        ready=True,
        model_beats_baseline=beats_baseline,
        recommended_mode="ml_duration_model" if beats_baseline else "standard_rates",
        readiness=readiness,
        train_count=len(train_s),
        validation_count=len(val_s),
        test_count=len(test_s),
        baseline_test_metrics=baseline_metrics,
        ml_test_metrics=ml_metrics,
        mae_improvement_ratio=round(improvement_ratio, 4),
        uncertainty_half_width_minutes=model.uncertainty_half_width,
        drift=drift,
        feature_names=model.feature_names,
        validation_mae_minutes=val_mae,
    )
    returned_model = model if (beats_baseline or return_unpromoted_model) else None
    return evaluation, returned_model
