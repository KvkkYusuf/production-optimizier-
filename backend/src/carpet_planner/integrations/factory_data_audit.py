"""Phase 1 factory discovery data-quality and verification auditor (pure domain/integrations)."""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from carpet_planner.integrations.demo_csv_loader import load_demo_dataset
from carpet_planner.planning.models import ValidationIssue

_TRACKED_FILES = (
    "products.csv",
    "machine-capabilities.csv",
    "product-routing.csv",
    "setup-transitions.csv",
    "shifts.csv",
    "sample-orders.csv",
    "downtime.csv",
)

_DISALLOWED_OWNERS = frozenset(
    {"", "demo", "synthetic", "placeholder", "test", "unknown", "tbd"}
)


@dataclass(frozen=True)
class Phase1CriterionResult:
    """Evaluation of a single Phase 1 acceptance criterion."""

    code: str
    title: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class FactoryDataAuditReport:
    """Structured Phase 1 data-quality and factory verification audit output."""

    data_dir: str
    passed: bool
    criteria: tuple[Phase1CriterionResult, ...]
    file_row_counts: dict[str, int]
    unverified_counts: dict[str, int]
    missing_data_owners: int
    errors: tuple[ValidationIssue, ...]
    warnings: tuple[ValidationIssue, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize report into a JSON-safe dictionary."""
        return {
            "data_dir": self.data_dir,
            "passed": self.passed,
            "criteria": [
                {
                    "code": c.code,
                    "title": c.title,
                    "passed": c.passed,
                    "detail": c.detail,
                }
                for c in self.criteria
            ],
            "file_row_counts": dict(self.file_row_counts),
            "unverified_counts": dict(self.unverified_counts),
            "missing_data_owners": self.missing_data_owners,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "errors": [e.format_line() for e in self.errors],
            "warnings": [w.format_line() for w in self.warnings],
        }


def _count_nonblank_data_rows(root: Path, filename: str) -> int:
    path = root / filename
    if not path.is_file():
        return 0
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return 0
    rows = list(csv.reader(text.splitlines()))
    if len(rows) <= 1:
        return 0
    return sum(1 for row in rows[1:] if any(cell.strip() != "" for cell in row))


def audit_factory_data_dir(
    data_dir: Path | str,
    *,
    require_verified: bool = True,
) -> FactoryDataAuditReport:
    """Validate factory CSV directory against Phase 1 acceptance and verified=true gates."""
    root = Path(data_dir)
    row_counts = {fname: _count_nonblank_data_rows(root, fname) for fname in _TRACKED_FILES}
    load_result = load_demo_dataset(root)
    dataset = load_result.dataset

    unverified_counts = {
        "machine-capabilities.csv": 0,
        "product-routing.csv": 0,
        "setup-transitions.csv": 0,
    }
    missing_owners = 0

    if dataset is not None:
        unverified_counts["machine-capabilities.csv"] = sum(
            1 for cap in dataset.machine_capabilities if not cap.verified
        )
        unverified_counts["product-routing.csv"] = sum(
            1 for step in dataset.product_routings if not step.verified
        )
        unverified_counts["setup-transitions.csv"] = sum(
            1 for tr in dataset.setup_transitions if not tr.verified
        )
        missing_owners = sum(
            1
            for cap in dataset.machine_capabilities
            if cap.data_owner.strip().lower() in _DISALLOWED_OWNERS
        )

    # Criterion 1: At least one product family/product route verified
    if dataset is None or not dataset.product_routings:
        c1_pass = False
        c1_detail = "Doğrulanmış ürün rotası bulunamadı veya doğrulama hataları mevcut."
    else:
        steps_by_product: dict[str, list[bool]] = defaultdict(list)
        for step in dataset.product_routings:
            steps_by_product[step.product_code].append(step.verified)
        verified_products = [
            p_code
            for p_code, flags in steps_by_product.items()
            if flags and (not require_verified or all(flags))
        ]
        c1_pass = len(verified_products) > 0
        if not c1_pass:
            c1_detail = "En az bir ürünün tüm rota adımları verified=true olmalıdır."
        elif require_verified or unverified_counts["product-routing.csv"] == 0:
            c1_detail = f"{len(verified_products)} ürünün rotası doğrulandı."
        else:
            c1_detail = (
                f"{len(verified_products)} ürünün rotası şema olarak tutarlı "
                "ancak verified=false kayıtlar var (--allow-unverified)."
            )

    # Criterion 2: Pilot machine capacities, compatibility, shifts, and non-synthetic data_owner
    if dataset is None or not dataset.machine_capabilities:
        c2_pass = False
        c2_detail = "Makine yetkinlik verisi eksik veya hatalı."
    else:
        shift_machines = {s.machine_code for s in dataset.shifts}
        cap_machines = {c.machine_code for c in dataset.machine_capabilities}
        unshifted = sorted(cap_machines - shift_machines)
        unverified_caps = unverified_counts["machine-capabilities.csv"]
        c2_pass = (
            not unshifted
            and missing_owners == 0
            and (not require_verified or unverified_caps == 0)
        )
        if unshifted:
            c2_detail = f"Vardiyası tanımlanmamış makineler: {', '.join(unshifted)}"
        elif missing_owners > 0:
            c2_detail = f"{missing_owners} satırda geçerli fabrika veri sahibi (data_owner) eksik."
        elif require_verified and unverified_caps > 0:
            c2_detail = f"{unverified_caps} makine yetkinliği satırı verified=false."
        elif unverified_caps > 0:
            c2_detail = (
                f"{len(cap_machines)} makine şema olarak tutarlı ancak "
                f"{unverified_caps} yetkinlik satırı verified=false (--allow-unverified)."
            )
        else:
            c2_detail = f"{len(cap_machines)} makine ve {len(dataset.machine_capabilities)} yetkinlik doğrulandı."

    # Criterion 3: Unit consistency (m2/adet/m/kg)
    uom_errors = [e for e in load_result.errors if e.code == "UOM_MISMATCH"]
    if dataset is None or uom_errors:
        c3_pass = False
        c3_detail = (
            f"{len(uom_errors)} adet birim (UOM) uyuşmazlığı bulundu."
            if uom_errors
            else "Ürün/sipariş/kapasite birimleri tam veri yüklenemediği için doğrulanamadı."
        )
    elif not dataset.products or not dataset.machine_capabilities or not dataset.orders:
        c3_pass = False
        c3_detail = "Ürün, makine hızı veya sipariş satırı boş olduğu için birim tutarlılığı doğrulanamadı."
    else:
        product_uoms = {p.product_code: p.uom for p in dataset.products}
        bad_caps = sum(
            1 for c in dataset.machine_capabilities if product_uoms.get(c.product_code) != c.rate_uom
        )
        bad_orders = sum(
            1 for o in dataset.orders if product_uoms.get(o.product_code) != o.uom
        )
        c3_pass = bad_caps == 0 and bad_orders == 0
        c3_detail = (
            "Ürün, makine hızı ve sipariş birimleri tutarlı."
            if c3_pass
            else f"Birim uyuşmazlığı tespit edildi (kapasite={bad_caps}, sipariş={bad_orders})."
        )

    # Criterion 4: Zero errors, non-empty required datasets, no unverified rows
    total_unverified = sum(unverified_counts.values())
    if dataset is None or load_result.errors:
        c4_pass = False
        c4_detail = f"{len(load_result.errors)} adet veri doğrulama hatası var."
    elif not dataset.orders or not dataset.shifts:
        c4_pass = False
        c4_detail = "Sipariş veya vardiya verisi boş."
    elif require_verified and (total_unverified > 0 or dataset.is_demo_data or missing_owners > 0):
        c4_pass = False
        c4_detail = (
            f"Henüz fabrika onayı olmayan kayıtlar var (verified=false toplam={total_unverified}, "
            f"geçersiz data_owner={missing_owners}, is_demo_data={dataset.is_demo_data})."
        )
    elif total_unverified > 0 or dataset.is_demo_data or missing_owners > 0:
        c4_pass = True
        c4_detail = (
            f"Şema ve referans doğrulaması hatasız ancak fabrika onayı eksik "
            f"(verified=false={total_unverified}, geçersiz data_owner={missing_owners}, "
            f"is_demo_data={dataset.is_demo_data}; --allow-unverified)."
        )
    else:
        c4_pass = True
        c4_detail = "Tüm dosyalar hatasız ve fabrika onaylı (verified=true)."

    criteria = (
        Phase1CriterionResult(
            code="VERIFIED_PRODUCT_ROUTE",
            title="En az bir ürün ailesinin rotası doğrulanmış",
            passed=c1_pass,
            detail=c1_detail,
        ),
        Phase1CriterionResult(
            code="VERIFIED_MACHINE_CAPABILITIES",
            title="Makine kapasite, uyumluluk ve vardiya verileri teyitli",
            passed=c2_pass,
            detail=c2_detail,
        ),
        Phase1CriterionResult(
            code="CONSISTENT_UNITS",
            title="Birimler (m2 / adet / m / kg) tutarlı",
            passed=c3_pass,
            detail=c3_detail,
        ),
        Phase1CriterionResult(
            code="NO_VALIDATION_ERRORS_AND_VERIFIED",
            title="Eksik/hatalı ve onaysız (verified=false) veri yok",
            passed=c4_pass,
            detail=c4_detail,
        ),
    )

    overall_passed = all(c.passed for c in criteria)
    return FactoryDataAuditReport(
        data_dir=root.as_posix(),
        passed=overall_passed,
        criteria=criteria,
        file_row_counts=row_counts,
        unverified_counts=unverified_counts,
        missing_data_owners=missing_owners,
        errors=load_result.errors,
        warnings=load_result.warnings,
    )


def render_markdown_report(report: FactoryDataAuditReport) -> str:
    """Render a Turkish Phase 1 Data Quality & Verification report in Markdown."""
    status_label = "GEÇTİ (FAZ 1 ONAYA HAZIR)" if report.passed else "REDDEDİLDİ / EKSİK"
    lines: list[str] = [
        "# Faz 1 Veri Kalitesi ve Doğrulama Raporu",
        "",
        f"- **Veri Klasörü**: `{report.data_dir}`",
        f"- **Genel Sonuç**: **{status_label}**",
        f"- **Geçersiz / Demo Veri Sahibi Satırı**: {report.missing_data_owners}",
        "",
        "## Faz 1 Kabul Kriterleri",
        "",
        "| Kriter | Durum | Açıklama |",
        "|---|---|---|",
    ]
    for crit in report.criteria:
        badge = "GEÇTİ" if crit.passed else "KALDI"
        lines.append(f"| `{crit.code}` ({crit.title}) | **{badge}** | {crit.detail} |")

    lines.extend(["", "## Dosya Satır Sayıları ve Onaysız (`verified=false`) Kayıtlar", ""])
    lines.append("| Dosya | Veri Satırı | `verified=false` Satırı |")
    lines.append("|---|---|---|")
    for fname, count in report.file_row_counts.items():
        unv = report.unverified_counts.get(fname)
        unv_str = str(unv) if unv is not None else "—"
        lines.append(f"| `{fname}` | {count} | {unv_str} |")

    if report.errors:
        lines.extend(["", f"## Doğrulama Hataları ({len(report.errors)})", ""])
        for err in report.errors:
            lines.append(f"- {err.format_line()}")

    if report.warnings:
        lines.extend(["", f"## Uyarılar ({len(report.warnings)})", ""])
        for warn in report.warnings:
            lines.append(f"- {warn.format_line()}")

    return "\n".join(lines) + "\n"
