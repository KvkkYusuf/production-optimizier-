"""Transactional CSV/XLSX import preview, atomic commit, idempotency, and audit service."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal, cast

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rbac import Permission, Principal, authorize
from carpet_planner.db.models import ImportJob, Machine, OrderLine, OrderRow, Product
from carpet_planner.integrations.import_validator import (
    ImportEntityType,
    ImportRowError,
    ValidatedMachineRow,
    ValidatedOrderLineRow,
    ValidatedProductRow,
    ValidationOutcome,
    validate_machines_table,
    validate_orders_table,
    validate_products_table,
)
from carpet_planner.integrations.tabular_parser import ParsedTable, parse_uploaded_tabular_file
from carpet_planner.tenancy.service import ConflictError

MAX_PREVIEW_ROWS = 50
MAX_RETURNED_ERRORS = 200


@dataclass(frozen=True)
class ImportPreviewResult:
    """Result returned by import preview validation."""

    job_id: uuid.UUID
    site_id: uuid.UUID
    entity_type: ImportEntityType
    idempotency_key: str
    status: Literal["preview", "committed", "failed"]
    file_format: Literal["csv", "xlsx"] | None
    total_rows: int
    valid_rows: int
    error_rows: int
    can_commit: bool
    already_committed: bool
    preview_rows: tuple[dict[str, Any], ...]
    errors: tuple[ImportRowError, ...]
    errors_truncated: bool


@dataclass(frozen=True)
class ImportCommitResult:
    """Result returned by an atomic import commit (or idempotent replay)."""

    job_id: uuid.UUID
    site_id: uuid.UUID
    entity_type: ImportEntityType
    idempotency_key: str
    status: Literal["committed"]
    idempotent_replay: bool
    inserted_count: int
    inserted_lines: int


class ImportValidationFailedError(ValueError):
    """Raised during commit when row-level errors or zero valid rows prevent insertion."""

    def __init__(self, preview: ImportPreviewResult) -> None:
        self.preview = preview
        super().__init__(
            f"Import validation failed: {preview.error_rows} error row(s), "
            f"{preview.valid_rows} valid row(s)."
        )


def _validate_table_against_db(
    db: Session,
    *,
    company_id: uuid.UUID,
    site_id: uuid.UUID,
    entity_type: ImportEntityType,
    table: ParsedTable,
) -> ValidationOutcome[Any]:
    if entity_type == ImportEntityType.PRODUCTS:
        existing_codes = set(
            db.scalars(select(Product.code).where(Product.company_id == company_id))
        )
        return validate_products_table(table, existing_product_codes=existing_codes)

    if entity_type == ImportEntityType.MACHINES:
        existing_machine_codes = set(
            db.scalars(
                select(Machine.code).where(
                    Machine.company_id == company_id,
                    Machine.site_id == site_id,
                )
            )
        )
        return validate_machines_table(table, existing_machine_codes=existing_machine_codes)

    product_pairs = db.execute(
        select(Product.code, Product.base_uom).where(Product.company_id == company_id)
    ).all()
    products_by_code = {code: base_uom for code, base_uom in product_pairs}
    existing_order_nos = set(
        db.scalars(
            select(OrderRow.order_no).where(
                OrderRow.company_id == company_id,
                OrderRow.site_id == site_id,
            )
        )
    )
    return validate_orders_table(
        table,
        existing_order_nos=existing_order_nos,
        company_products_by_code=products_by_code,
    )


def _build_preview_result(
    *,
    job_id: uuid.UUID,
    site_id: uuid.UUID,
    entity_type: ImportEntityType,
    idempotency_key: str,
    status: Literal["preview", "committed", "failed"],
    file_format: Literal["csv", "xlsx"],
    outcome: ValidationOutcome[Any],
) -> ImportPreviewResult:
    can_commit = outcome.error_rows == 0 and outcome.valid_rows > 0
    return ImportPreviewResult(
        job_id=job_id,
        site_id=site_id,
        entity_type=entity_type,
        idempotency_key=idempotency_key,
        status=status,
        file_format=file_format,
        total_rows=outcome.total_rows,
        valid_rows=outcome.valid_rows,
        error_rows=outcome.error_rows,
        can_commit=can_commit,
        already_committed=False,
        preview_rows=outcome.preview_rows[:MAX_PREVIEW_ROWS],
        errors=outcome.errors[:MAX_RETURNED_ERRORS],
        errors_truncated=len(outcome.errors) > MAX_RETURNED_ERRORS,
    )


def _get_or_create_job(
    db: Session,
    *,
    site_id: uuid.UUID,
    idempotency_key: str,
    lock_for_update: bool,
) -> ImportJob:
    stmt = select(ImportJob).where(
        ImportJob.site_id == site_id,
        ImportJob.idempotency_key == idempotency_key,
    )
    if lock_for_update:
        stmt = stmt.with_for_update()

    job = db.scalar(stmt)
    if job is not None:
        return job

    new_job = ImportJob(site_id=site_id, idempotency_key=idempotency_key, status="preview")
    db.add(new_job)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(stmt)
        if existing is not None:
            return existing
        raise
    return new_job


def preview_import(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    entity_type: ImportEntityType,
    idempotency_key: str,
    filename: str,
    content_type: str | None,
    content: bytes,
) -> ImportPreviewResult:
    """Validate an uploaded CSV/XLSX against security guards and DB state without committing data."""
    authorize(
        principal,
        Permission.IMPORTS_EXECUTE,
        company_id=principal.company_id,
        site_id=site_id,
    )

    existing_job = db.scalar(
        select(ImportJob).where(
            ImportJob.site_id == site_id,
            ImportJob.idempotency_key == idempotency_key,
        )
    )
    if existing_job is not None and existing_job.status == "committed":
        return ImportPreviewResult(
            job_id=existing_job.id,
            site_id=site_id,
            entity_type=entity_type,
            idempotency_key=idempotency_key,
            status="committed",
            file_format=None,
            total_rows=0,
            valid_rows=0,
            error_rows=0,
            can_commit=False,
            already_committed=True,
            preview_rows=(),
            errors=(),
            errors_truncated=False,
        )

    table = parse_uploaded_tabular_file(
        filename=filename,
        content_type=content_type,
        content=content,
    )
    outcome = _validate_table_against_db(
        db,
        company_id=principal.company_id,
        site_id=site_id,
        entity_type=entity_type,
        table=table,
    )

    job = _get_or_create_job(
        db,
        site_id=site_id,
        idempotency_key=idempotency_key,
        lock_for_update=False,
    )
    job.status = "preview"
    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="import_job",
        entity_id=job.id,
        action="preview",
        new_values={
            "site_id": site_id,
            "entity_type": str(entity_type),
            "file_format": table.file_format,
            "total_rows": outcome.total_rows,
            "valid_rows": outcome.valid_rows,
            "error_rows": outcome.error_rows,
        },
    )
    db.commit()

    return _build_preview_result(
        job_id=job.id,
        site_id=site_id,
        entity_type=entity_type,
        idempotency_key=idempotency_key,
        status="preview",
        file_format=table.file_format,
        outcome=outcome,
    )


def commit_import(
    db: Session,
    *,
    principal: Principal,
    site_id: uuid.UUID,
    entity_type: ImportEntityType,
    idempotency_key: str,
    filename: str,
    content_type: str | None,
    content: bytes,
) -> ImportCommitResult:
    """Atomically commit a validated upload under an idempotent (site_id, key) lock."""
    authorize(
        principal,
        Permission.IMPORTS_EXECUTE,
        company_id=principal.company_id,
        site_id=site_id,
    )

    job = _get_or_create_job(
        db,
        site_id=site_id,
        idempotency_key=idempotency_key,
        lock_for_update=True,
    )
    if job.status == "committed":
        db.commit()
        return ImportCommitResult(
            job_id=job.id,
            site_id=site_id,
            entity_type=entity_type,
            idempotency_key=idempotency_key,
            status="committed",
            idempotent_replay=True,
            inserted_count=0,
            inserted_lines=0,
        )

    table = parse_uploaded_tabular_file(
        filename=filename,
        content_type=content_type,
        content=content,
    )
    outcome = _validate_table_against_db(
        db,
        company_id=principal.company_id,
        site_id=site_id,
        entity_type=entity_type,
        table=table,
    )

    if outcome.error_rows > 0 or outcome.valid_rows == 0:
        job.status = "failed"
        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type="import_job",
            entity_id=job.id,
            action="commit_rejected",
            new_values={
                "site_id": site_id,
                "entity_type": str(entity_type),
                "total_rows": outcome.total_rows,
                "valid_rows": outcome.valid_rows,
                "error_rows": outcome.error_rows,
            },
        )
        db.commit()
        preview = _build_preview_result(
            job_id=job.id,
            site_id=site_id,
            entity_type=entity_type,
            idempotency_key=idempotency_key,
            status="failed",
            file_format=table.file_format,
            outcome=outcome,
        )
        raise ImportValidationFailedError(preview)

    inserted_count = 0
    inserted_lines = 0
    if entity_type == ImportEntityType.PRODUCTS:
        product_items = cast(tuple[ValidatedProductRow, ...], outcome.items)
        for p_item in product_items:
            db.add(
                Product(
                    company_id=principal.company_id,
                    code=p_item.code,
                    name=p_item.name,
                    base_uom=p_item.base_uom,
                    pattern_code=p_item.pattern_code,
                    color_code=p_item.color_code,
                    width_mm=p_item.width_mm,
                    length_mm=p_item.length_mm,
                )
            )
        inserted_count = len(product_items)
    elif entity_type == ImportEntityType.MACHINES:
        machine_items = cast(tuple[ValidatedMachineRow, ...], outcome.items)
        for m_item in machine_items:
            db.add(
                Machine(
                    company_id=principal.company_id,
                    site_id=site_id,
                    code=m_item.code,
                    name=m_item.name,
                    machine_type=m_item.machine_type,
                    capacity_per_hour=m_item.capacity_per_hour,
                    capacity_uom=m_item.capacity_uom,
                    status=m_item.status,
                )
            )
        inserted_count = len(machine_items)
    else:
        order_items = cast(tuple[ValidatedOrderLineRow, ...], outcome.items)
        grouped: dict[str, list[ValidatedOrderLineRow]] = defaultdict(list)
        product_codes: set[str] = set()
        for o_item in order_items:
            grouped[o_item.order_no].append(o_item)
            product_codes.add(o_item.product_code)

        product_id_rows = db.execute(
            select(Product.code, Product.id).where(
                Product.company_id == principal.company_id,
                Product.code.in_(product_codes),
            )
        ).all()
        product_ids_by_code = {code: pid for code, pid in product_id_rows}

        for order_no, lines in grouped.items():
            head = lines[0]
            order_row = OrderRow(
                company_id=principal.company_id,
                site_id=site_id,
                order_no=order_no,
                customer_name=head.customer_name,
                order_date=head.order_date,
                requested_due_at=head.requested_due_at,
                priority=head.priority,
            )
            db.add(order_row)
            db.flush()
            for line_no, line in enumerate(lines, start=1):
                db.add(
                    OrderLine(
                        order_id=order_row.id,
                        line_no=line_no,
                        product_id=product_ids_by_code[line.product_code],
                        quantity=line.quantity,
                    )
                )
        inserted_count = len(grouped)
        inserted_lines = len(order_items)

    job.status = "committed"
    record_audit_event(
        db,
        company_id=principal.company_id,
        user_id=principal.user_id,
        entity_type="import_job",
        entity_id=job.id,
        action="commit",
        new_values={
            "site_id": site_id,
            "entity_type": str(entity_type),
            "file_format": table.file_format,
            "inserted_count": inserted_count,
            "inserted_lines": inserted_lines,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        failed_job = db.scalar(
            select(ImportJob).where(
                ImportJob.site_id == site_id,
                ImportJob.idempotency_key == idempotency_key,
            )
        )
        if failed_job is not None and failed_job.status != "committed":
            failed_job.status = "failed"
            db.commit()
        raise ConflictError() from exc

    return ImportCommitResult(
        job_id=job.id,
        site_id=site_id,
        entity_type=entity_type,
        idempotency_key=idempotency_key,
        status="committed",
        idempotent_replay=False,
        inserted_count=inserted_count,
        inserted_lines=inserted_lines,
    )
