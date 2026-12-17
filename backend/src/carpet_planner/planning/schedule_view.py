"""Enriched schedule view, plan comparison, CSV export, and draft restore services."""

from __future__ import annotations

import csv
import io
import math
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize, require_permission
from carpet_planner.db.models import (
    Machine,
    MachineGroup,
    Operation,
    OrderLine,
    OrderRow,
    PlanAssignment,
    Product,
    ProductionPlan,
    ProductOperation,
    Site,
    User,
)
from carpet_planner.planning.lifecycle import InvalidPlanTransitionError, PlanStatus
from carpet_planner.tenancy.service import NotFoundError

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_RESTORABLE_PLAN_STATUSES = frozenset(
    {PlanStatus.SUPERSEDED, PlanStatus.ARCHIVED, PlanStatus.ACTIVE}
)


@dataclass(frozen=True)
class EnrichedAssignmentItem:
    """Denormalized assignment record enriched with order, product, operation, and machine info."""

    id: uuid.UUID
    plan_id: uuid.UUID
    order_id: uuid.UUID
    order_no: str
    customer_name: str
    order_priority: int
    requested_due_at: datetime
    order_line_id: uuid.UUID
    line_no: int
    product_id: uuid.UUID
    product_code: str
    product_name: str
    product_operation_id: uuid.UUID
    sequence_no: int
    operation_code: str
    operation_name: str
    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    machine_type: str
    machine_group_code: str | None
    assigned_quantity: Decimal
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int
    setup_minutes: int
    tardiness_minutes: int
    is_late: bool
    status: str
    standard_duration_minutes: int | None = None
    predicted_duration_minutes: int | None = None
    uncertainty_half_width_minutes: float | None = None


@dataclass(frozen=True)
class PlanMachineRow:
    """Machine swimlane summary for Gantt visualization."""

    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    machine_type: str
    machine_group_code: str | None
    assignment_count: int
    total_processing_minutes: int
    total_setup_minutes: int


@dataclass(frozen=True)
class PlanKpiSummary:
    """Aggregate KPI metrics for a persisted production plan."""

    assignment_count: int
    order_count: int
    machine_count: int
    late_orders_count: int
    total_tardiness_minutes: int
    total_setup_minutes: int
    total_processing_minutes: int
    makespan_minutes: int


@dataclass(frozen=True)
class PlanMlPredictionSummary:
    """ML duration accuracy, conformal uncertainty, and drift metadata attached to a plan."""

    requested_mode: str
    effective_mode: str
    model_version_id: str | None
    model_version_tag: str | None
    baseline_mae_minutes: float | None
    ml_mae_minutes: float | None
    ml_rmse_minutes: float | None
    mae_improvement_ratio: float | None
    uncertainty_half_width_minutes: float | None
    drift_status: str | None
    drift_mae_ratio: float | None
    fallback_reason: str | None


@dataclass(frozen=True)
class PlanScheduleView:
    """Complete plan schedule payload for Gantt chart, detail panel, and transparency notes."""

    plan: ProductionPlan
    site_timezone: str
    created_by_name: str | None
    approved_by_name: str | None
    kpis: PlanKpiSummary
    machines: list[PlanMachineRow]
    assignments: list[EnrichedAssignmentItem]
    constraints_applied: list[str]
    assumptions_and_warnings: list[str]
    ml_prediction_summary: PlanMlPredictionSummary | None = None


@dataclass(frozen=True)
class PlanComparisonKpiDelta:
    """Signed KPI differences (candidate minus baseline)."""

    late_orders_delta: int
    total_tardiness_minutes_delta: int
    total_setup_minutes_delta: int
    makespan_minutes_delta: int
    assignment_count_delta: int


@dataclass(frozen=True)
class PlanComparisonDiffItem:
    """Operation-level assignment difference between baseline and candidate plans."""

    order_line_id: uuid.UUID
    product_operation_id: uuid.UUID
    order_no: str
    product_code: str
    sequence_no: int
    operation_name: str
    change_type: str
    baseline_machine_code: str | None
    candidate_machine_code: str | None
    baseline_starts_at: datetime | None
    candidate_starts_at: datetime | None
    baseline_ends_at: datetime | None
    candidate_ends_at: datetime | None
    start_delta_minutes: int | None
    end_delta_minutes: int | None


@dataclass(frozen=True)
class PlanComparisonView:
    """Side-by-side KPI and operation diff comparing a candidate plan against a baseline."""

    baseline_plan: ProductionPlan
    candidate_plan: ProductionPlan
    site_timezone: str
    baseline_kpis: PlanKpiSummary
    candidate_kpis: PlanKpiSummary
    kpi_delta: PlanComparisonKpiDelta
    changed_count: int
    unchanged_count: int
    diffs: list[PlanComparisonDiffItem]


def sanitize_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula triggers while formatting plain CSV cell text."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    stripped = text.lstrip()
    if text[0] in _CSV_FORMULA_PREFIXES or (stripped and stripped[0] in _CSV_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def render_plan_schedule_csv(view: PlanScheduleView) -> str:
    """Render an enriched plan schedule into UTF-8 BOM CSV with formula neutralization."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(
        [
            "Plan",
            "Surum",
            "Makine Kodu",
            "Makine Adi",
            "Siparis No",
            "Musteri",
            "Urun Kodu",
            "Urun Adi",
            "Sira",
            "Operasyon",
            "Miktar",
            "Baslangic (UTC)",
            "Bitis (UTC)",
            "Sure (dk)",
            "Hazirlik (dk)",
            "Teslim Tarihi (UTC)",
            "Gecikme (dk)",
            "Durum",
        ]
    )
    for item in view.assignments:
        writer.writerow(
            [
                sanitize_csv_cell(view.plan.plan_name),
                f"v{view.plan.version_no}",
                sanitize_csv_cell(item.machine_code),
                sanitize_csv_cell(item.machine_name),
                sanitize_csv_cell(item.order_no),
                sanitize_csv_cell(item.customer_name),
                sanitize_csv_cell(item.product_code),
                sanitize_csv_cell(item.product_name),
                item.sequence_no,
                sanitize_csv_cell(item.operation_name),
                str(item.assigned_quantity),
                item.starts_at.isoformat(),
                item.ends_at.isoformat(),
                item.duration_minutes,
                item.setup_minutes,
                item.requested_due_at.isoformat(),
                item.tardiness_minutes,
                sanitize_csv_cell(item.status),
            ]
        )
    return "\ufeff" + buf.getvalue()


def _load_scoped_plan_and_site(
    db: Session,
    principal: Principal,
    *,
    plan_id: uuid.UUID,
) -> tuple[ProductionPlan, Site]:
    if not principal.allowed_site_ids:
        raise NotFoundError()

    row = db.execute(
        select(ProductionPlan, Site)
        .join(Site, Site.id == ProductionPlan.site_id)
        .where(
            ProductionPlan.id == plan_id,
            Site.company_id == principal.company_id,
            ProductionPlan.site_id.in_(principal.allowed_site_ids),
        )
    ).first()
    if row is None:
        raise NotFoundError()
    return row[0], row[1]


def _resolve_plan_user_names(db: Session, plan: ProductionPlan) -> tuple[str | None, str | None]:
    user_ids = {uid for uid in (plan.created_by, plan.approved_by) if uid is not None}
    if not user_ids:
        return None, None
    rows = db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).all()
    name_by_id = {row[0]: row[1] for row in rows}
    return (
        name_by_id.get(plan.created_by) if plan.created_by is not None else None,
        name_by_id.get(plan.approved_by) if plan.approved_by is not None else None,
    )


def _parse_ml_prediction_summary(plan: ProductionPlan) -> tuple[PlanMlPredictionSummary, dict[str, dict[str, float]]]:
    obj_cfg = dict(plan.objective_config or {})
    raw_ml = obj_cfg.get("ml_duration")
    if not isinstance(raw_ml, dict):
        return (
            PlanMlPredictionSummary(
                requested_mode="standard_rates",
                effective_mode="standard_rates",
                model_version_id=None,
                model_version_tag=None,
                baseline_mae_minutes=None,
                ml_mae_minutes=None,
                ml_rmse_minutes=None,
                mae_improvement_ratio=None,
                uncertainty_half_width_minutes=None,
                drift_status=None,
                drift_mae_ratio=None,
                fallback_reason=None,
            ),
            {},
        )

    def _opt_float(key: str) -> float | None:
        val = raw_ml.get(key)
        return float(val) if isinstance(val, int | float) and not isinstance(val, bool) else None

    def _opt_str(key: str) -> str | None:
        val = raw_ml.get(key)
        return str(val) if isinstance(val, str) and val else None

    raw_estimates = raw_ml.get("assignment_estimates")
    estimates: dict[str, dict[str, float]] = {}
    if isinstance(raw_estimates, dict):
        for k, v in raw_estimates.items():
            if isinstance(k, str) and isinstance(v, dict):
                estimates[k] = {
                    str(ek): float(ev)
                    for ek, ev in v.items()
                    if isinstance(ev, int | float) and not isinstance(ev, bool)
                }

    summary = PlanMlPredictionSummary(
        requested_mode=str(raw_ml.get("requested_mode") or "standard_rates"),
        effective_mode=str(raw_ml.get("effective_mode") or "standard_rates"),
        model_version_id=_opt_str("model_version_id"),
        model_version_tag=_opt_str("model_version_tag"),
        baseline_mae_minutes=_opt_float("baseline_mae_minutes"),
        ml_mae_minutes=_opt_float("ml_mae_minutes"),
        ml_rmse_minutes=_opt_float("ml_rmse_minutes"),
        mae_improvement_ratio=_opt_float("mae_improvement_ratio"),
        uncertainty_half_width_minutes=_opt_float("uncertainty_half_width_minutes"),
        drift_status=_opt_str("drift_status"),
        drift_mae_ratio=_opt_float("drift_mae_ratio"),
        fallback_reason=_opt_str("fallback_reason"),
    )
    return summary, estimates


def _describe_constraints_and_warnings(
    plan: ProductionPlan,
    *,
    assignment_count: int,
    ml_summary: PlanMlPredictionSummary,
) -> tuple[list[str], list[str]]:
    obj_cfg = dict(plan.objective_config or {})
    mode = str(obj_cfg.get("objective_mode") or "tardiness_first")
    mode_labels = {
        "tardiness_first": "Hedef Önceliği: Önce teslim gecikmesi (ağırlıklı gecikme + makespan)",
        "balanced": "Hedef Önceliği: Dengeli (gecikme ve toplam tamamlanma süresi dengesi)",
        "makespan_first": "Hedef Önceliği: Önce toplam tamamlanma süresi (makespan)",
    }
    constraints = [
        "Vardiya ve çalışma takvimi kuralları uygulandı.",
        "Makine-ürün/operasyon yetkinlik ve hız sınırları gözetildi.",
        "Tekil makine çakışmama (NoOverlap) kısıtı korundu.",
        "Ürün rota operasyon öncelik sırası korundu.",
        mode_labels.get(mode, mode_labels["tardiness_first"]),
    ]

    warnings: list[str] = []
    if ml_summary.effective_mode == "ml_duration_model":
        tag = ml_summary.model_version_tag or "ridge"
        ml_mae = (
            f"{ml_summary.ml_mae_minutes:.2f} dk"
            if ml_summary.ml_mae_minutes is not None
            else "—"
        )
        base_mae = (
            f"{ml_summary.baseline_mae_minutes:.2f} dk"
            if ml_summary.baseline_mae_minutes is not None
            else "—"
        )
        hw = (
            f"±{ml_summary.uncertainty_half_width_minutes:.2f} dk"
            if ml_summary.uncertainty_half_width_minutes is not None
            else "—"
        )
        warnings.append(
            f"İşlem süreleri aktif ML modeli ({tag}) ile tahmin edildi "
            f"(Holdout MAE: {ml_mae}, Baz MAE: {base_mae}, Konformal belirsizlik: {hw})."
        )
        if ml_summary.drift_status in ("warning", "drift_detected"):
            warnings.append(
                f"ML model drift uyarısı ({ml_summary.drift_status}); "
                "gerçekleşen süre sapması yeniden eğitim gerektirebilir."
            )
    else:
        warnings.append(
            "Plan süreleri ana veri standart makine hızları ve geçiş süreleri ile deterministik olarak hesaplanır."
        )
        if ml_summary.fallback_reason:
            warnings.append(f"ML fallback bilgisi: {ml_summary.fallback_reason}")

    if plan.status == PlanStatus.DRAFT.value:
        warnings.append(
            "Bu plan henüz Taslak durumundadır; üretim müdürü onayı ve aktivasyon olmadan sahada aktif plan olmaz."
        )
    if obj_cfg.get("restored_from_version_no") is not None:
        warnings.append(
            f"Geçmiş v{obj_cfg['restored_from_version_no']} sürümünden yeni taslak olarak geri yüklendi."
        )
    if assignment_count == 0:
        warnings.append("Bu plan için kayıtlı operasyon ataması bulunmuyor.")
    return constraints, warnings


@dataclass
class _MachineBucket:
    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    machine_type: str
    machine_group_code: str | None
    assignment_count: int = 0
    total_processing_minutes: int = 0
    total_setup_minutes: int = 0


def build_plan_schedule_view(
    db: Session,
    principal: Principal,
    *,
    plan_id: uuid.UUID,
) -> PlanScheduleView:
    """Load an enriched plan schedule with KPIs, machine swimlanes, and transparency notes."""
    authorize(principal, Permission.PLANS_READ, company_id=principal.company_id)
    plan, site = _load_scoped_plan_and_site(db, principal, plan_id=plan_id)
    created_by_name, approved_by_name = _resolve_plan_user_names(db, plan)

    stmt = (
        select(
            PlanAssignment,
            Machine,
            MachineGroup.code,
            OrderLine,
            OrderRow,
            Product,
            ProductOperation,
            Operation,
        )
        .join(Machine, Machine.id == PlanAssignment.machine_id)
        .outerjoin(MachineGroup, MachineGroup.id == Machine.group_id)
        .join(OrderLine, OrderLine.id == PlanAssignment.order_line_id)
        .join(OrderRow, OrderRow.id == OrderLine.order_id)
        .join(Product, Product.id == OrderLine.product_id)
        .join(ProductOperation, ProductOperation.id == PlanAssignment.product_operation_id)
        .join(Operation, Operation.id == ProductOperation.operation_id)
        .where(PlanAssignment.plan_id == plan.id)
        .order_by(Machine.code.asc(), PlanAssignment.starts_at.asc(), ProductOperation.sequence_no.asc())
    )
    rows = db.execute(stmt).all()

    order_completion: dict[uuid.UUID, datetime] = {}
    order_due: dict[uuid.UUID, datetime] = {}
    for assignment, _machine, _group_code, _line, order, _prod, _po, _op in rows:
        order_due[order.id] = order.requested_due_at
        prev_max = order_completion.get(order.id)
        if prev_max is None or assignment.ends_at > prev_max:
            order_completion[order.id] = assignment.ends_at

    order_tardiness: dict[uuid.UUID, int] = {}
    for oid, completed_at in order_completion.items():
        due_at = order_due[oid]
        tardiness = max(0, math.ceil((completed_at - due_at).total_seconds() / 60))
        order_tardiness[oid] = tardiness

    ml_summary, assignment_estimates = _parse_ml_prediction_summary(plan)
    assignments: list[EnrichedAssignmentItem] = []
    machine_buckets: dict[uuid.UUID, _MachineBucket] = {}
    total_setup_minutes = 0
    total_processing_minutes = 0
    max_end_at: datetime | None = None

    for assignment, machine, group_code, line, order, product, prod_op, operation in rows:
        duration_minutes = max(
            1, math.ceil((assignment.ends_at - assignment.starts_at).total_seconds() / 60)
        )
        tardiness_minutes = order_tardiness[order.id]
        is_late = tardiness_minutes > 0
        total_setup_minutes += assignment.setup_minutes
        total_processing_minutes += max(0, duration_minutes - assignment.setup_minutes)
        if max_end_at is None or assignment.ends_at > max_end_at:
            max_end_at = assignment.ends_at

        est = assignment_estimates.get(str(assignment.id))
        std_dur = round(est["standard_minutes"]) if est and "standard_minutes" in est else None
        pred_dur = round(est["predicted_minutes"]) if est and "predicted_minutes" in est else None
        unc_hw = (
            float(est["uncertainty_half_width_minutes"])
            if est and "uncertainty_half_width_minutes" in est
            else None
        )

        assignments.append(
            EnrichedAssignmentItem(
                id=assignment.id,
                plan_id=assignment.plan_id,
                order_id=order.id,
                order_no=order.order_no,
                customer_name=order.customer_name,
                order_priority=order.priority,
                requested_due_at=order.requested_due_at,
                order_line_id=line.id,
                line_no=line.line_no,
                product_id=product.id,
                product_code=product.code,
                product_name=product.name,
                product_operation_id=prod_op.id,
                sequence_no=prod_op.sequence_no,
                operation_code=operation.code,
                operation_name=operation.name,
                machine_id=machine.id,
                machine_code=machine.code,
                machine_name=machine.name,
                machine_type=machine.machine_type,
                machine_group_code=group_code,
                assigned_quantity=assignment.assigned_quantity,
                starts_at=assignment.starts_at,
                ends_at=assignment.ends_at,
                duration_minutes=duration_minutes,
                setup_minutes=assignment.setup_minutes,
                tardiness_minutes=tardiness_minutes,
                is_late=is_late,
                status=assignment.status,
                standard_duration_minutes=std_dur,
                predicted_duration_minutes=pred_dur,
                uncertainty_half_width_minutes=unc_hw,
            )
        )

        proc_minutes = max(0, duration_minutes - assignment.setup_minutes)
        bucket = machine_buckets.get(machine.id)
        if bucket is None:
            machine_buckets[machine.id] = _MachineBucket(
                machine_id=machine.id,
                machine_code=machine.code,
                machine_name=machine.name,
                machine_type=machine.machine_type,
                machine_group_code=group_code,
                assignment_count=1,
                total_processing_minutes=proc_minutes,
                total_setup_minutes=assignment.setup_minutes,
            )
        else:
            bucket.assignment_count += 1
            bucket.total_processing_minutes += proc_minutes
            bucket.total_setup_minutes += assignment.setup_minutes

    machine_rows = [
        PlanMachineRow(
            machine_id=b.machine_id,
            machine_code=b.machine_code,
            machine_name=b.machine_name,
            machine_type=b.machine_type,
            machine_group_code=b.machine_group_code,
            assignment_count=b.assignment_count,
            total_processing_minutes=b.total_processing_minutes,
            total_setup_minutes=b.total_setup_minutes,
        )
        for b in sorted(machine_buckets.values(), key=lambda x: x.machine_code)
    ]

    makespan_minutes = (
        max(0, math.ceil((max_end_at - plan.horizon_start).total_seconds() / 60))
        if max_end_at is not None
        else 0
    )
    late_orders_count = sum(1 for t in order_tardiness.values() if t > 0)
    total_tardiness_minutes = sum(order_tardiness.values())

    kpis = PlanKpiSummary(
        assignment_count=len(assignments),
        order_count=len(order_completion),
        machine_count=len(machine_rows),
        late_orders_count=late_orders_count,
        total_tardiness_minutes=total_tardiness_minutes,
        total_setup_minutes=total_setup_minutes,
        total_processing_minutes=total_processing_minutes,
        makespan_minutes=makespan_minutes,
    )
    constraints, warnings = _describe_constraints_and_warnings(
        plan, assignment_count=len(assignments), ml_summary=ml_summary
    )

    return PlanScheduleView(
        plan=plan,
        site_timezone=site.timezone,
        created_by_name=created_by_name,
        approved_by_name=approved_by_name,
        kpis=kpis,
        machines=machine_rows,
        assignments=assignments,
        constraints_applied=constraints,
        assumptions_and_warnings=warnings,
        ml_prediction_summary=ml_summary,
    )


def compare_plans(
    db: Session,
    principal: Principal,
    *,
    candidate_plan_id: uuid.UUID,
    baseline_plan_id: uuid.UUID | None = None,
) -> PlanComparisonView:
    """Compare a candidate plan against a baseline plan (defaults to site's active plan)."""
    candidate_view = build_plan_schedule_view(db, principal, plan_id=candidate_plan_id)

    resolved_baseline_id = baseline_plan_id
    if resolved_baseline_id is None:
        resolved_baseline_id = db.scalar(
            select(ProductionPlan.id).where(
                ProductionPlan.site_id == candidate_view.plan.site_id,
                ProductionPlan.status == PlanStatus.ACTIVE.value,
            )
        )
    if resolved_baseline_id is None or resolved_baseline_id == candidate_view.plan.id:
        raise ValueError("Karşılaştırma için farklı bir baz (aktif) plan bulunamadı.")

    baseline_view = build_plan_schedule_view(db, principal, plan_id=resolved_baseline_id)
    if baseline_view.plan.site_id != candidate_view.plan.site_id:
        raise ValueError("Yalnızca aynı tesisteki planlar karşılaştırılabilir.")

    baseline_by_key = {
        (item.order_line_id, item.product_operation_id): item for item in baseline_view.assignments
    }
    candidate_by_key = {
        (item.order_line_id, item.product_operation_id): item for item in candidate_view.assignments
    }

    diffs: list[PlanComparisonDiffItem] = []
    changed_count = 0
    unchanged_count = 0

    all_keys = sorted(
        set(baseline_by_key) | set(candidate_by_key),
        key=lambda k: (
            (candidate_by_key.get(k) or baseline_by_key[k]).order_no,
            (candidate_by_key.get(k) or baseline_by_key[k]).sequence_no,
        ),
    )

    for key in all_keys:
        base_item = baseline_by_key.get(key)
        cand_item = candidate_by_key.get(key)
        ref = cand_item or base_item
        assert ref is not None

        if base_item is None and cand_item is not None:
            change_type = "added"
            start_delta: int | None = None
            end_delta: int | None = None
            changed_count += 1
        elif cand_item is None and base_item is not None:
            change_type = "removed"
            start_delta = None
            end_delta = None
            changed_count += 1
        else:
            assert base_item is not None and cand_item is not None
            start_delta = round((cand_item.starts_at - base_item.starts_at).total_seconds() / 60)
            end_delta = round((cand_item.ends_at - base_item.ends_at).total_seconds() / 60)
            if cand_item.machine_id != base_item.machine_id:
                change_type = "machine_changed"
                changed_count += 1
            elif start_delta != 0 or end_delta != 0:
                change_type = "time_shifted"
                changed_count += 1
            else:
                change_type = "unchanged"
                unchanged_count += 1

        diffs.append(
            PlanComparisonDiffItem(
                order_line_id=key[0],
                product_operation_id=key[1],
                order_no=ref.order_no,
                product_code=ref.product_code,
                sequence_no=ref.sequence_no,
                operation_name=ref.operation_name,
                change_type=change_type,
                baseline_machine_code=base_item.machine_code if base_item is not None else None,
                candidate_machine_code=cand_item.machine_code if cand_item is not None else None,
                baseline_starts_at=base_item.starts_at if base_item is not None else None,
                candidate_starts_at=cand_item.starts_at if cand_item is not None else None,
                baseline_ends_at=base_item.ends_at if base_item is not None else None,
                candidate_ends_at=cand_item.ends_at if cand_item is not None else None,
                start_delta_minutes=start_delta,
                end_delta_minutes=end_delta,
            )
        )

    kpi_delta = PlanComparisonKpiDelta(
        late_orders_delta=candidate_view.kpis.late_orders_count - baseline_view.kpis.late_orders_count,
        total_tardiness_minutes_delta=(
            candidate_view.kpis.total_tardiness_minutes
            - baseline_view.kpis.total_tardiness_minutes
        ),
        total_setup_minutes_delta=(
            candidate_view.kpis.total_setup_minutes - baseline_view.kpis.total_setup_minutes
        ),
        makespan_minutes_delta=candidate_view.kpis.makespan_minutes - baseline_view.kpis.makespan_minutes,
        assignment_count_delta=candidate_view.kpis.assignment_count - baseline_view.kpis.assignment_count,
    )

    return PlanComparisonView(
        baseline_plan=baseline_view.plan,
        candidate_plan=candidate_view.plan,
        site_timezone=candidate_view.site_timezone,
        baseline_kpis=baseline_view.kpis,
        candidate_kpis=candidate_view.kpis,
        kpi_delta=kpi_delta,
        changed_count=changed_count,
        unchanged_count=unchanged_count,
        diffs=diffs,
    )


def restore_plan_as_draft(
    db: Session,
    principal: Principal,
    *,
    source_plan_id: uuid.UUID,
    plan_name: str | None = None,
) -> ProductionPlan:
    """Clone a historical or active plan's assignments into a fresh draft version."""
    require_permission(principal, Permission.PLANS_CREATE)
    source_plan, _site = _load_scoped_plan_and_site(db, principal, plan_id=source_plan_id)

    current_status = PlanStatus(source_plan.status)
    if current_status not in _RESTORABLE_PLAN_STATUSES:
        raise InvalidPlanTransitionError(current_status, PlanStatus.DRAFT)

    target_name = plan_name.strip() if plan_name and plan_name.strip() else source_plan.plan_name

    # Lock site row so concurrent version allocation stays monotonic.
    db.scalar(
        select(Site)
        .where(Site.id == source_plan.site_id, Site.company_id == principal.company_id)
        .with_for_update()
    )
    current_max = db.scalar(
        select(func.coalesce(func.max(ProductionPlan.version_no), 0)).where(
            ProductionPlan.site_id == source_plan.site_id,
            ProductionPlan.plan_name == target_name,
        )
    )
    next_version = int(current_max or 0) + 1

    restored_config = dict(source_plan.objective_config or {})
    restored_config["restored_from_plan_id"] = str(source_plan.id)
    restored_config["restored_from_version_no"] = source_plan.version_no

    new_draft = ProductionPlan(
        site_id=source_plan.site_id,
        plan_name=target_name,
        version_no=next_version,
        horizon_start=source_plan.horizon_start,
        horizon_end=source_plan.horizon_end,
        status=PlanStatus.DRAFT.value,
        row_version=1,
        objective_config=restored_config,
        solver_status=source_plan.solver_status,
        objective_value=source_plan.objective_value,
        created_by=principal.user_id,
        approved_by=None,
        approved_at=None,
    )
    db.add(new_draft)
    db.flush()

    source_assignments = list(
        db.scalars(
            select(PlanAssignment)
            .where(PlanAssignment.plan_id == source_plan.id)
            .order_by(PlanAssignment.starts_at.asc())
        )
    )
    cloned_pairs: list[tuple[uuid.UUID, PlanAssignment]] = []
    for row in source_assignments:
        cloned_row = PlanAssignment(
            plan_id=new_draft.id,
            order_line_id=row.order_line_id,
            product_operation_id=row.product_operation_id,
            machine_id=row.machine_id,
            assigned_quantity=row.assigned_quantity,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            setup_minutes=row.setup_minutes,
            status="planned",
        )
        db.add(cloned_row)
        cloned_pairs.append((row.id, cloned_row))

    raw_ml = restored_config.get("ml_duration")
    if isinstance(raw_ml, dict) and isinstance(raw_ml.get("assignment_estimates"), dict):
        db.flush()
        old_est = raw_ml["assignment_estimates"]
        rekeyed_est = {
            str(cloned_row.id): old_est[str(old_id)]
            for old_id, cloned_row in cloned_pairs
            if str(old_id) in old_est
        }
        restored_config["ml_duration"] = {**raw_ml, "assignment_estimates": rekeyed_est}
        new_draft.objective_config = restored_config

    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="production_plan",
        entity_id=new_draft.id,
        action="restore_draft",
        new_values={
            "source_plan_id": source_plan.id,
            "source_version_no": source_plan.version_no,
            "plan_name": target_name,
            "version_no": next_version,
            "assignment_count": len(source_assignments),
        },
    )
    db.commit()
    return new_draft
