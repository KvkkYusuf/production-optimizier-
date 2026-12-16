"""Database-backed ML duration evaluation and guarded inference service (Phase 7)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import (
    Machine,
    MachineCapabilityRow,
    Operation,
    OrderLine,
    PlanAssignment,
    Product,
    ProductionActual,
    Site,
)
from carpet_planner.ml.duration_estimator import (
    DurationModelEvaluation,
    DurationPrediction,
    HistoricalActualSample,
    _standard_baseline_minutes,
    evaluate_and_train_duration_model,
)
from carpet_planner.tenancy.service import NotFoundError


class MlValidationError(ValueError):
    """Raised when ML readiness or prediction parameters are invalid."""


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


def _load_site_historical_samples(
    db: Session,
    *,
    site: Site,
) -> tuple[
    list[HistoricalActualSample],
    dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID], float],
]:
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
    for actual, machine_code, op_code, product_id, product_code, setup_min in rows:
        qty = float(actual.good_quantity + actual.scrap_quantity)
        rate = _lookup_rate(cap_lookup, actual.machine_id, product_id, actual.operation_id)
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
            )
        )
    return samples, cap_lookup


def evaluate_site_duration_model(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    min_samples: int = 30,
    min_improvement_ratio: float = 0.05,
) -> DurationModelEvaluation:
    """Assess historical actuals for ML readiness and evaluate baseline vs. Ridge estimator."""
    if min_samples < 10 or min_samples > 1000:
        raise MlValidationError("min_samples must be between 10 and 1000.")
    if min_improvement_ratio < 0.0 or min_improvement_ratio > 0.9:
        raise MlValidationError("min_improvement_ratio must be between 0.0 and 0.9.")

    site = db.get(Site, site_id)
    if site is None:
        raise NotFoundError()
    authorize(principal, Permission.PLANS_READ, company_id=site.company_id, site_id=site.id)

    samples, _ = _load_site_historical_samples(db, site=site)
    evaluation, _ = evaluate_and_train_duration_model(
        samples,
        min_samples=min_samples,
        min_improvement_ratio=min_improvement_ratio,
    )
    return evaluation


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
    """Predict duration using ML only when promoted over baseline; else fall back cleanly."""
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

    samples, cap_lookup = _load_site_historical_samples(db, site=site)
    rate_per_hour = _lookup_rate(cap_lookup, machine.id, product.id, operation.id)
    if rate_per_hour is None:
        raise MlValidationError(
            "No machine capability rate configured for this machine, product, and operation."
        )

    qty_float = float(quantity)
    baseline_min = _standard_baseline_minutes(qty_float, rate_per_hour, setup_minutes)
    assert baseline_min is not None
    rounded_baseline = round(baseline_min, 2)

    evaluation, model = evaluate_and_train_duration_model(samples, min_samples=min_samples)
    if evaluation.recommended_mode == "ml_duration_model" and model is not None:
        prediction = model.predict_interval(
            machine_code=machine.code,
            product_code=product.code,
            operation_code=operation.code,
            quantity=qty_float,
            standard_baseline_minutes=baseline_min,
            setup_minutes=setup_minutes,
            planned_start_utc=planned_start_utc,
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
