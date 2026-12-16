"""Pydantic request and response schemas for authentication, tenancy, and audit APIs."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LoginRequest(BaseModel):
    """Credentials payload for cookie-based session login."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)
    company_id: uuid.UUID | None = None


class UserSummaryResponse(BaseModel):
    """Safe public representation of the authenticated principal."""

    user_id: uuid.UUID
    company_id: uuid.UUID
    email: str
    full_name: str
    role: str
    site_ids: list[uuid.UUID]
    permissions: list[str]


class LoginResponse(BaseModel):
    """Login response DTO returning user scope and derived CSRF token."""

    user: UserSummaryResponse
    csrf_token: str
    expires_at: datetime


class MeResponse(BaseModel):
    """Current authenticated session identity, permissions, and CSRF token."""

    user: UserSummaryResponse
    csrf_token: str


class LogoutResponse(BaseModel):
    """Logout confirmation payload."""

    status: Literal["logged_out"]


class SiteResponse(BaseModel):
    """Tenant-scoped factory site summary."""

    id: uuid.UUID
    company_id: uuid.UUID
    name: str
    timezone: str


class MachineCreateRequest(BaseModel):
    """Allowlisted writable fields for creating a machine inside an authorized site."""

    model_config = ConfigDict(extra="forbid")

    site_id: uuid.UUID
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=150)
    machine_type: str = Field(min_length=1, max_length=100)
    capacity_per_hour: Decimal | None = Field(default=None, gt=0)
    capacity_uom: str | None = Field(default=None, min_length=1, max_length=20)


class MachineUpdateRequest(BaseModel):
    """Allowlisted mutable fields for updating an existing machine."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=150)
    status: Literal["available", "running", "maintenance", "down", "inactive"] | None = None
    is_active: bool | None = None
    capacity_per_hour: Decimal | None = Field(default=None, gt=0)
    capacity_uom: str | None = Field(default=None, min_length=1, max_length=20)

    @model_validator(mode="after")
    def _reject_null_non_nullable(self) -> MachineUpdateRequest:
        for field_name in ("name", "status", "is_active"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class MachineResponse(BaseModel):
    """Explicit DTO for machine resources."""

    id: uuid.UUID
    company_id: uuid.UUID
    site_id: uuid.UUID
    code: str
    name: str
    machine_type: str
    capacity_per_hour: Decimal | None
    capacity_uom: str | None
    status: str
    is_active: bool


class OrderCreateRequest(BaseModel):
    """Allowlisted writable fields for creating a production order inside an authorized site."""

    model_config = ConfigDict(extra="forbid")

    site_id: uuid.UUID
    order_no: str = Field(min_length=1, max_length=100)
    customer_name: str = Field(min_length=1, max_length=200)
    order_date: date
    requested_due_at: datetime
    priority: int = Field(default=3, ge=1, le=5)


class OrderUpdateRequest(BaseModel):
    """Allowlisted mutable fields for updating a production order."""

    model_config = ConfigDict(extra="forbid")

    priority: int | None = Field(default=None, ge=1, le=5)
    status: Literal["draft", "open", "in_progress", "completed", "cancelled", "on_hold"] | None = (
        None
    )
    requested_due_at: datetime | None = None

    @model_validator(mode="after")
    def _reject_null_non_nullable(self) -> OrderUpdateRequest:
        for field_name in ("priority", "status", "requested_due_at"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class OrderResponse(BaseModel):
    """Explicit DTO for order resources."""

    id: uuid.UUID
    company_id: uuid.UUID
    site_id: uuid.UUID
    order_no: str
    customer_name: str
    order_date: date
    requested_due_at: datetime
    priority: int
    status: str
    row_version: int


class AuditLogResponse(BaseModel):
    """Explicit DTO for append-only audit log entries."""

    id: int
    company_id: uuid.UUID
    user_id: uuid.UUID | None
    entity_type: str
    entity_id: uuid.UUID | None
    action: str
    old_values: dict[str, Any] | None
    new_values: dict[str, Any] | None
    created_at: datetime
