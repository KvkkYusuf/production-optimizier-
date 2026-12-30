"""Pydantic schemas for asynchronous optimization runs and plan assignments."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from carpet_planner.optimization.cpsat_scheduler import VALID_OBJECTIVE_MODES

_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class OptimizationRunCreateRequest(BaseModel):
    """Validated input boundary for enqueueing an asynchronous CP-SAT optimization run."""

    model_config = ConfigDict(extra="forbid")

    site_id: uuid.UUID
    plan_name: str = Field(min_length=1, max_length=150)
    horizon_start: datetime
    horizon_end: datetime
    order_ids: list[uuid.UUID] | None = Field(default=None, max_length=500)
    max_time_seconds: float = Field(default=15.0, ge=1.0, le=300.0)
    include_downtime: bool = True
    random_seed: int | None = Field(default=None, ge=0, le=2_147_483_647)
    objective_config: dict[str, Any] = Field(default_factory=dict)
    duration_source: Literal["standard_rates", "ml_if_available"] = "standard_rates"
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def _validate_request(self) -> OptimizationRunCreateRequest:
        if not self.plan_name.strip():
            raise ValueError("plan_name must not be blank")
        if self.idempotency_key is not None and not _IDEMPOTENCY_KEY_RE.fullmatch(
            self.idempotency_key
        ):
            raise ValueError("idempotency_key contains unsupported characters")
        if self.horizon_start.tzinfo is None or self.horizon_start.utcoffset() is None:
            raise ValueError("horizon_start must include timezone")
        if self.horizon_end.tzinfo is None or self.horizon_end.utcoffset() is None:
            raise ValueError("horizon_end must include timezone")
        if self.horizon_end <= self.horizon_start:
            raise ValueError("horizon_end must be strictly after horizon_start")
        objective_mode = self.objective_config.get("objective_mode")
        if objective_mode is not None and (
            not isinstance(objective_mode, str) or objective_mode not in VALID_OBJECTIVE_MODES
        ):
            raise ValueError(
                f"objective_config.objective_mode must be one of {sorted(VALID_OBJECTIVE_MODES)}"
            )
        return self


class OptimizationRunResponse(BaseModel):
    """Explicit DTO for optimization run status, parameters, and solver diagnostics."""

    id: uuid.UUID
    plan_id: uuid.UUID | None
    site_id: uuid.UUID
    requested_by: uuid.UUID | None
    solver_name: str
    solver_version: str | None
    model_version: str | None
    random_seed: int | None
    input_snapshot: dict[str, Any]
    parameters: dict[str, Any]
    status: str
    runtime_seconds: Decimal | None
    objective_value: Decimal | None
    lower_bound: Decimal | None
    gap_percent: Decimal | None
    infeasibility_report: dict[str, Any] | None
    created_at: datetime
    completed_at: datetime | None


class PlanAssignmentResponse(BaseModel):
    """Explicit DTO for persisted operation assignments of a production plan."""

    id: uuid.UUID
    plan_id: uuid.UUID
    order_line_id: uuid.UUID
    product_operation_id: uuid.UUID
    machine_id: uuid.UUID
    assigned_quantity: Decimal
    starts_at: datetime
    ends_at: datetime
    setup_minutes: int
    status: str
