"""Pydantic schemas for Master Data, Shift Calendar, Product Routing, and Order Lines."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProductFamilyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=500)


class ProductFamilyUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=500)


class ProductFamilyResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    name: str
    description: str | None


class ProductCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    base_uom: str = Field(min_length=1, max_length=20)
    family_id: uuid.UUID | None = None
    width_mm: Decimal | None = Field(default=None, gt=0)
    length_mm: Decimal | None = Field(default=None, gt=0)
    pattern_code: str | None = Field(default=None, max_length=80)
    color_code: str | None = Field(default=None, max_length=80)


class ProductUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    family_id: uuid.UUID | None = None
    base_uom: str | None = Field(default=None, min_length=1, max_length=20)
    width_mm: Decimal | None = Field(default=None, gt=0)
    length_mm: Decimal | None = Field(default=None, gt=0)
    pattern_code: str | None = Field(default=None, max_length=80)
    color_code: str | None = Field(default=None, max_length=80)
    is_active: bool | None = None


class ProductResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    family_id: uuid.UUID | None
    code: str
    name: str
    base_uom: str
    width_mm: Decimal | None
    length_mm: Decimal | None
    pattern_code: str | None
    color_code: str | None
    is_active: bool


class OperationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=500)


class OperationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=500)


class OperationResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    code: str
    name: str
    description: str | None


class MachineCapabilityCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    machine_id: uuid.UUID
    product_id: uuid.UUID | None = None
    operation_id: uuid.UUID | None = None
    rate_per_hour: Decimal = Field(gt=0)
    rate_uom: str = Field(min_length=1, max_length=20)
    setup_time_minutes: int = Field(default=0, ge=0)
    efficiency_factor: Decimal = Field(default=Decimal("1.0"), gt=0, le=Decimal("1.5"))
    valid_from: date | None = None
    valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_target(self) -> MachineCapabilityCreateRequest:
        if self.product_id is None and self.operation_id is None:
            raise ValueError("Either product_id or operation_id must be provided")
        return self


class MachineCapabilityResponse(BaseModel):
    id: uuid.UUID
    machine_id: uuid.UUID
    machine_code: str
    machine_name: str
    product_id: uuid.UUID | None
    product_code: str | None
    product_name: str | None
    operation_id: uuid.UUID | None
    operation_code: str | None
    operation_name: str | None
    rate_per_hour: Decimal
    rate_uom: str
    setup_time_minutes: int
    efficiency_factor: Decimal
    valid_from: date | None
    valid_to: date | None


class ShiftCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    start_time: time
    end_time: time
    crosses_midnight: bool = False


class ShiftResponse(BaseModel):
    id: uuid.UUID
    site_id: uuid.UUID
    name: str
    start_time: time
    end_time: time
    crosses_midnight: bool


class MachineShiftCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    machine_id: uuid.UUID
    shift_id: uuid.UUID
    weekday: int = Field(ge=1, le=7)


class MachineShiftResponse(BaseModel):
    machine_id: uuid.UUID
    machine_code: str
    shift_id: uuid.UUID
    shift_name: str
    weekday: int
    start_time: time
    end_time: time
    crosses_midnight: bool


class HolidayCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date


class HolidayResponse(BaseModel):
    site_id: uuid.UUID
    day: date


class ProductOperationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: uuid.UUID
    sequence_no: int = Field(gt=0)
    machine_group_code: str | None = Field(default=None, max_length=80)
    standard_rate_per_hour: Decimal | None = Field(default=None, gt=0)
    rate_uom: str | None = Field(default=None, max_length=20)
    fixed_setup_minutes: int = Field(default=0, ge=0)
    min_wait_minutes: int = Field(default=0, ge=0)


class ProductOperationResponse(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    operation_id: uuid.UUID
    operation_code: str
    operation_name: str
    sequence_no: int
    machine_group_code: str | None
    standard_rate_per_hour: Decimal | None
    rate_uom: str | None
    fixed_setup_minutes: int
    min_wait_minutes: int


class OrderLineCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_no: int = Field(gt=0)
    product_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    completed_quantity: Decimal = Field(default=Decimal(0), ge=0)
    unit_price: Decimal | None = Field(default=None, ge=0)
    special_instructions: str | None = Field(default=None, max_length=500)


class OrderLineUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: Decimal | None = Field(default=None, gt=0)
    completed_quantity: Decimal | None = Field(default=None, ge=0)
    special_instructions: str | None = Field(default=None, max_length=500)


class OrderLineResponse(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    line_no: int
    product_id: uuid.UUID
    quantity: Decimal
    completed_quantity: Decimal
    unit_price: Decimal | None
    special_instructions: str | None


class OrderRoutingStepResponse(BaseModel):
    sequence_no: int
    operation_code: str
    operation_name: str
    machine_group_code: str | None
    fixed_setup_minutes: int
    min_wait_minutes: int
    compatible_machine_codes: list[str]


class OrderBomMaterialResponse(BaseModel):
    material_code: str
    material_name: str
    base_uom: str
    quantity_per_base_unit: Decimal
    scrap_factor: Decimal


class OrderLineOverviewResponse(BaseModel):
    id: uuid.UUID
    line_no: int
    product_id: uuid.UUID
    product_code: str
    product_name: str
    base_uom: str
    quantity: Decimal
    completed_quantity: Decimal
    remaining_quantity: Decimal
    special_instructions: str | None
    routing_steps: list[OrderRoutingStepResponse]
    compatible_machines: list[str]
    bom_materials: list[OrderBomMaterialResponse]
    compatibility_warnings: list[str]


class OrderChangeHistoryItemResponse(BaseModel):
    id: int
    action: str
    user_id: uuid.UUID | None
    old_values: dict[str, Any] | None
    new_values: dict[str, Any] | None
    created_at: datetime


class OrderOverviewResponse(BaseModel):
    id: uuid.UUID
    site_id: uuid.UUID
    order_no: str
    customer_name: str
    order_date: date
    requested_due_at: datetime
    priority: int
    status: str
    row_version: int
    lines: list[OrderLineOverviewResponse]
    change_history: list[OrderChangeHistoryItemResponse]
