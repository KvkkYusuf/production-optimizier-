"""Pydantic request and response schemas for production plan versioning and approval."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PlanCreateRequest(BaseModel):
    """Allowlisted fields for creating a new draft production plan version."""

    model_config = ConfigDict(extra="forbid")

    site_id: uuid.UUID
    plan_name: str = Field(min_length=1, max_length=150)
    horizon_start: datetime
    horizon_end: datetime
    objective_config: dict[str, Any] = Field(default_factory=dict)
    solver_status: str | None = Field(default=None, max_length=30)
    objective_value: Decimal | None = None

    @model_validator(mode="after")
    def _validate_horizon_and_name(self) -> PlanCreateRequest:
        if not self.plan_name.strip():
            raise ValueError("plan_name must not be blank")
        if self.horizon_start.tzinfo is None or self.horizon_start.utcoffset() is None:
            raise ValueError("horizon_start must include timezone")
        if self.horizon_end.tzinfo is None or self.horizon_end.utcoffset() is None:
            raise ValueError("horizon_end must include timezone")
        if self.horizon_end <= self.horizon_start:
            raise ValueError("horizon_end must be strictly after horizon_start")
        return self


class PlanActionRequest(BaseModel):
    """Optimistic-concurrency version token for approve, activate, and archive actions."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class PlanResponse(BaseModel):
    """Explicit DTO for production plan records."""

    id: uuid.UUID
    site_id: uuid.UUID
    plan_name: str
    version_no: int
    horizon_start: datetime
    horizon_end: datetime
    status: str
    row_version: int
    objective_config: dict[str, Any]
    solver_status: str | None
    objective_value: Decimal | None
    created_by: uuid.UUID | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    created_at: datetime


class PlanActivationResponse(BaseModel):
    """Response DTO for atomic plan activation and optional superseded predecessor."""

    plan: PlanResponse
    superseded_plan_id: uuid.UUID | None
