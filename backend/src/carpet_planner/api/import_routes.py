"""FastAPI sync endpoints for CSV/XLSX templates, import preview, and atomic commit."""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from carpet_planner.api.auth_deps import (
    CsrfProtectedPrincipal,
    CurrentPrincipal,
    DbSession,
    get_import_rate_limiter,
)
from carpet_planner.api.import_schemas import (
    ImportCommitResponse,
    ImportPreviewResponse,
    ImportRowErrorResponse,
)
from carpet_planner.audit.service import record_audit_event
from carpet_planner.auth.rate_limiter import RateLimitExceededError
from carpet_planner.auth.rbac import AuthorizationError, Permission, Principal, require_permission
from carpet_planner.integrations.import_service import (
    ImportCommitResult,
    ImportPreviewResult,
    ImportValidationFailedError,
    commit_import,
    preview_import,
)
from carpet_planner.integrations.import_validator import ImportEntityType, render_csv_template
from carpet_planner.integrations.tabular_parser import MAX_UPLOAD_BYTES, ImportFileSecurityError
from carpet_planner.tenancy.service import ConflictError

router = APIRouter(prefix="/api/v1/imports", tags=["imports"])


def _to_preview_response(res: ImportPreviewResult) -> ImportPreviewResponse:
    return ImportPreviewResponse(
        job_id=res.job_id,
        site_id=res.site_id,
        entity_type=res.entity_type,
        idempotency_key=res.idempotency_key,
        status=res.status,
        file_format=res.file_format,
        total_rows=res.total_rows,
        valid_rows=res.valid_rows,
        error_rows=res.error_rows,
        can_commit=res.can_commit,
        already_committed=res.already_committed,
        preview_rows=list(res.preview_rows),
        errors=[
            ImportRowErrorResponse(
                row_number=err.row_number,
                field=err.field,
                code=err.code,
                message=err.message,
            )
            for err in res.errors
        ],
        errors_truncated=res.errors_truncated,
    )


def _to_commit_response(res: ImportCommitResult) -> ImportCommitResponse:
    return ImportCommitResponse(
        job_id=res.job_id,
        site_id=res.site_id,
        entity_type=res.entity_type,
        idempotency_key=res.idempotency_key,
        status=res.status,
        idempotent_replay=res.idempotent_replay,
        inserted_count=res.inserted_count,
        inserted_lines=res.inserted_lines,
    )


def _raise_import_authz_error(
    db: Session,
    principal: Principal,
    exc: AuthorizationError,
    *,
    target_site_id: uuid.UUID | None = None,
) -> NoReturn:
    if exc.code == "SITE_SCOPE_DENIED":
        record_audit_event(
            db,
            company_id=principal.company_id,
            user_id=principal.user_id,
            entity_type="import_job",
            action="access_denied",
            entity_id=target_site_id,
            new_values={"reason": exc.code},
        )
        db.commit()
    raise HTTPException(status_code=403, detail="Forbidden") from exc


def _read_bounded_upload(upload: UploadFile) -> tuple[str, str | None, bytes]:
    filename = upload.filename or ""
    content_type = upload.content_type
    raw = upload.file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportFileSecurityError(
            "FILE_TOO_LARGE",
            f"Uploaded file exceeds maximum allowed size of {MAX_UPLOAD_BYTES} bytes.",
        )
    return filename, content_type, raw


@router.get("/templates/{entity_type}")
def download_import_template(
    entity_type: ImportEntityType,
    principal: CurrentPrincipal,
    db: DbSession,
) -> Response:
    """Download a safe UTF-8 CSV template for products, machines, or orders."""
    try:
        require_permission(principal, Permission.IMPORTS_EXECUTE)
    except AuthorizationError as exc:
        _raise_import_authz_error(db, principal, exc)

    csv_body = render_csv_template(entity_type)
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{entity_type}-template.csv"'},
    )


@router.post("/preview", response_model=ImportPreviewResponse)
def preview_uploaded_import(
    site_id: Annotated[uuid.UUID, Form()],
    entity_type: Annotated[ImportEntityType, Form()],
    idempotency_key: Annotated[str, Form(min_length=8, max_length=100)],
    file: Annotated[UploadFile, File()],
    request: Request,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ImportPreviewResponse | JSONResponse:
    """Validate an uploaded CSV/XLSX and return preview sample plus row-level errors."""
    limiter = get_import_rate_limiter(request)
    client_ip = request.client.host if request.client is not None else "unknown"
    try:
        limiter.consume(client_ip, str(principal.user_id))
    except RateLimitExceededError as exc:
        raise HTTPException(
            status_code=429,
            detail="Too many import requests",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc

    try:
        filename, content_type, content = _read_bounded_upload(file)
        result = preview_import(
            db,
            principal=principal,
            site_id=site_id,
            entity_type=entity_type,
            idempotency_key=idempotency_key,
            filename=filename,
            content_type=content_type,
            content=content,
        )
    except ImportFileSecurityError as exc:
        return JSONResponse(status_code=400, content={"code": exc.code, "detail": exc.message})
    except AuthorizationError as exc:
        _raise_import_authz_error(db, principal, exc, target_site_id=site_id)

    return _to_preview_response(result)


@router.post("/commit", response_model=ImportCommitResponse)
def commit_uploaded_import(
    site_id: Annotated[uuid.UUID, Form()],
    entity_type: Annotated[ImportEntityType, Form()],
    idempotency_key: Annotated[str, Form(min_length=8, max_length=100)],
    file: Annotated[UploadFile, File()],
    request: Request,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> ImportCommitResponse | JSONResponse:
    """Atomically commit a validated CSV/XLSX upload into PostgreSQL with idempotency."""
    limiter = get_import_rate_limiter(request)
    client_ip = request.client.host if request.client is not None else "unknown"
    try:
        limiter.consume(client_ip, str(principal.user_id))
    except RateLimitExceededError as exc:
        raise HTTPException(
            status_code=429,
            detail="Too many import requests",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc

    try:
        filename, content_type, content = _read_bounded_upload(file)
        result = commit_import(
            db,
            principal=principal,
            site_id=site_id,
            entity_type=entity_type,
            idempotency_key=idempotency_key,
            filename=filename,
            content_type=content_type,
            content=content,
        )
    except ImportFileSecurityError as exc:
        return JSONResponse(status_code=400, content={"code": exc.code, "detail": exc.message})
    except ImportValidationFailedError as exc:
        return JSONResponse(
            status_code=422,
            content={
                "detail": str(exc),
                "preview": _to_preview_response(exc.preview).model_dump(mode="json"),
            },
        )
    except AuthorizationError as exc:
        _raise_import_authz_error(db, principal, exc, target_site_id=site_id)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="Resource conflict") from exc

    return _to_commit_response(result)
