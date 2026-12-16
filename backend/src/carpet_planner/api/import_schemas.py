"""Pydantic response schemas for CSV/XLSX import templates, preview, and commit."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel

from carpet_planner.integrations.import_validator import ImportEntityType


class ImportRowErrorResponse(BaseModel):
    """Structured row-level validation error."""

    row_number: int | None
    field: str | None
    code: str
    message: str


class ImportPreviewResponse(BaseModel):
    """Preview summary, sample valid rows, and structured row errors."""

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
    preview_rows: list[dict[str, Any]]
    errors: list[ImportRowErrorResponse]
    errors_truncated: bool


class ImportCommitResponse(BaseModel):
    """Atomic import commit confirmation (or idempotent replay indicator)."""

    job_id: uuid.UUID
    site_id: uuid.UUID
    entity_type: ImportEntityType
    idempotency_key: str
    status: Literal["committed"]
    idempotent_replay: bool
    inserted_count: int
    inserted_lines: int


class ImportErrorEnvelope(BaseModel):
    """Structured error envelope for file-security rejections."""

    code: str
    detail: str
