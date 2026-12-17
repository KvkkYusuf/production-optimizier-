"""SQLAlchemy 2.x ORM models matching docs/02_DATABASE_SCHEMA.md + docs/02a_schema_fixes.sql."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from carpet_planner.db.base import Base

_UUID_PK_DEFAULT = text("gen_random_uuid()")
_NOW_DEFAULT = text("now()")


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class Site(Base):
    __tablename__ = "sites"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_sites_company_name"),
        UniqueConstraint("company_id", "id", name="uq_sites_company_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    timezone: Mapped[str] = mapped_column(
        String(80), nullable=False, server_default=text("'Europe/Istanbul'")
    )
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("company_id", "email", name="uq_users_company_email"),
        UniqueConstraint("company_id", "id", name="uq_users_company_id"),
        CheckConstraint(
            "role IN ('admin','production_manager','planner',"
            "'warehouse','operator','maintenance','viewer')",
            name="users_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(40), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class UserSite(Base):
    __tablename__ = "user_sites"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "user_id"],
            ["users.company_id", "users.id"],
            ondelete="CASCADE",
            name="fk_user_sites_company_user",
        ),
        ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            ondelete="CASCADE",
            name="fk_user_sites_company_site",
        ),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    site_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)


class UserSession(Base):
    __tablename__ = "sessions"
    __table_args__ = (Index("idx_sessions_user", "user_id"),)

    token_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProductFamily(Base):
    __tablename__ = "product_families"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_product_families_company_name"),)

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_products_company_code"),)

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    family_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_families.id"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    base_uom: Mapped[str] = mapped_column(String(20), nullable=False)
    width_mm: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    length_mm: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    pattern_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    color_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )


class Operation(Base):
    __tablename__ = "operations"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_operations_company_code"),)

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class MachineGroup(Base):
    __tablename__ = "machine_groups"
    __table_args__ = (UniqueConstraint("site_id", "code", name="uq_machine_groups_site_code"),)

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)


class Machine(Base):
    __tablename__ = "machines"
    __table_args__ = (
        UniqueConstraint("site_id", "code", name="uq_machines_site_code"),
        CheckConstraint(
            "status IN ('available','running','maintenance','down','inactive')",
            name="machines_status",
        ),
        ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_machines_company_site",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machine_groups.id"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    machine_type: Mapped[str] = mapped_column(String(100), nullable=False)
    capacity_per_hour: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    capacity_uom: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'available'")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )


class MachineCapabilityRow(Base):
    __tablename__ = "machine_capabilities"
    __table_args__ = (
        CheckConstraint("rate_per_hour > 0", name="machine_capabilities_rate_positive"),
        CheckConstraint("setup_time_minutes >= 0", name="machine_capabilities_setup_nonneg"),
        CheckConstraint(
            "efficiency_factor > 0 AND efficiency_factor <= 1.5",
            name="machine_capabilities_efficiency_range",
        ),
        CheckConstraint(
            "product_id IS NOT NULL OR operation_id IS NOT NULL",
            name="machine_capabilities_target_present",
        ),
        Index(
            "uq_capability",
            "machine_id",
            "product_id",
            "operation_id",
            "valid_from",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    machine_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machines.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id"), nullable=True
    )
    operation_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("operations.id"), nullable=True
    )
    rate_per_hour: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    rate_uom: Mapped[str] = mapped_column(String(20), nullable=False)
    setup_time_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    efficiency_factor: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), nullable=False, server_default=text("1.0")
    )
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)


class ProductOperation(Base):
    __tablename__ = "product_operations"
    __table_args__ = (
        UniqueConstraint("product_id", "sequence_no", name="uq_product_operations_seq"),
        CheckConstraint("sequence_no > 0", name="product_operations_seq_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    operation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("operations.id"), nullable=False
    )
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    machine_group_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    standard_rate_per_hour: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    rate_uom: Mapped[str | None] = mapped_column(String(20), nullable=True)
    fixed_setup_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    min_wait_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )


class SetupTransitionRow(Base):
    __tablename__ = "setup_transitions"
    __table_args__ = (CheckConstraint("minutes >= 0", name="setup_transitions_minutes_nonneg"),)

    machine_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True
    )
    from_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    to_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)


class Material(Base):
    __tablename__ = "materials"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_materials_company_code"),)

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    base_uom: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )


class ProductMaterial(Base):
    __tablename__ = "product_materials"
    __table_args__ = (
        CheckConstraint("quantity_per_base_unit >= 0", name="product_materials_qty_nonneg"),
        CheckConstraint("scrap_factor >= 0", name="product_materials_scrap_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    material_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("materials.id"), nullable=False
    )
    quantity_per_base_unit: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False)
    scrap_factor: Mapped[Decimal] = mapped_column(
        Numeric(8, 5), nullable=False, server_default=text("0")
    )


class InventoryBalance(Base):
    __tablename__ = "inventory_balances"
    __table_args__ = (
        UniqueConstraint("site_id", "material_id", name="uq_inventory_balances_site_material"),
        CheckConstraint("on_hand >= 0", name="inventory_balances_on_hand_nonneg"),
        CheckConstraint(
            "reserved >= 0 AND reserved <= on_hand", name="inventory_balances_reserved_range"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    material_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("materials.id"), nullable=False
    )
    on_hand: Mapped[Decimal] = mapped_column(
        Numeric(16, 4), nullable=False, server_default=text("0")
    )
    reserved: Mapped[Decimal] = mapped_column(
        Numeric(16, 4), nullable=False, server_default=text("0")
    )
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class InventoryTransaction(Base):
    __tablename__ = "inventory_transactions"
    __table_args__ = (
        CheckConstraint(
            "transaction_type IN ('receipt','issue','adjustment','reservation','release')",
            name="inventory_transactions_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    material_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("materials.id"), nullable=False
    )
    transaction_type: Mapped[str] = mapped_column(String(30), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'manual'")
    )
    reference_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class Shift(Base):
    __tablename__ = "shifts"
    __table_args__ = (UniqueConstraint("site_id", "name", name="uq_shifts_site_name"),)

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    crosses_midnight: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class MachineShift(Base):
    __tablename__ = "machine_shifts"
    __table_args__ = (CheckConstraint("weekday BETWEEN 1 AND 7", name="machine_shifts_weekday"),)

    machine_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True
    )
    shift_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("shifts.id"), primary_key=True
    )
    weekday: Mapped[int] = mapped_column(SmallInteger, primary_key=True)


class Holiday(Base):
    __tablename__ = "holidays"

    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)


class MachineCalendarEvent(Base):
    __tablename__ = "machine_calendar_events"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="machine_calendar_events_range"),
        CheckConstraint(
            "event_type IN ('maintenance','planned_stop','breakdown','blocked')",
            name="machine_calendar_events_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    machine_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machines.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class OrderRow(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("site_id", "order_no", name="uq_orders_site_order_no"),
        CheckConstraint("priority BETWEEN 1 AND 5", name="orders_priority_range"),
        CheckConstraint(
            "status IN ('draft','open','in_progress','completed','cancelled','on_hold')",
            name="orders_status",
        ),
        ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_orders_company_site",
        ),
        Index("idx_orders_site_due", "site_id", "requested_due_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    order_no: Mapped[str] = mapped_column(String(100), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    requested_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'open'")
    )
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class OrderLine(Base):
    __tablename__ = "order_lines"
    __table_args__ = (
        UniqueConstraint("order_id", "line_no", name="uq_order_lines_order_line"),
        CheckConstraint("quantity > 0", name="order_lines_quantity_positive"),
        CheckConstraint(
            "completed_quantity >= 0 AND completed_quantity <= quantity",
            name="order_lines_completed_range",
        ),
        Index("idx_order_lines_order", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id"), nullable=False
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    completed_quantity: Mapped[Decimal] = mapped_column(
        Numeric(16, 4), nullable=False, server_default=text("0")
    )
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    special_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)


class ProductionPlan(Base):
    __tablename__ = "production_plans"
    __table_args__ = (
        UniqueConstraint(
            "site_id", "plan_name", "version_no", name="uq_production_plans_site_name_ver"
        ),
        CheckConstraint("horizon_end > horizon_start", name="production_plans_horizon"),
        CheckConstraint(
            "status IN ('draft','approved','active','superseded','archived')",
            name="production_plans_status",
        ),
        Index(
            "uq_active_plan",
            "site_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    plan_name: Mapped[str] = mapped_column(String(150), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    horizon_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    horizon_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'draft'")
    )
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    objective_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    solver_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    objective_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class PlanAssignment(Base):
    __tablename__ = "plan_assignments"
    __table_args__ = (
        CheckConstraint("assigned_quantity > 0", name="plan_assignments_qty_positive"),
        CheckConstraint("ends_at > starts_at", name="plan_assignments_range"),
        CheckConstraint(
            "status IN ('planned','released','started','completed','cancelled')",
            name="plan_assignments_status",
        ),
        Index("idx_assignments_plan_time", "plan_id", "starts_at", "ends_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    order_line_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("order_lines.id"), nullable=False
    )
    product_operation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_operations.id"), nullable=False
    )
    machine_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False
    )
    assigned_quantity: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    setup_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'planned'")
    )


class ProductionActual(Base):
    __tablename__ = "production_actuals"
    __table_args__ = (
        CheckConstraint(
            "good_quantity >= 0 AND scrap_quantity >= 0", name="production_actuals_qty_nonneg"
        ),
        CheckConstraint("downtime_minutes >= 0", name="production_actuals_downtime_nonneg"),
        Index("idx_actuals_machine_time", "machine_id", "started_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    plan_assignment_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("plan_assignments.id"), nullable=True
    )
    order_line_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("order_lines.id"), nullable=False
    )
    machine_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False
    )
    operation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("operations.id"), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    good_quantity: Mapped[Decimal] = mapped_column(
        Numeric(16, 4), nullable=False, server_default=text("0")
    )
    scrap_quantity: Mapped[Decimal] = mapped_column(
        Numeric(16, 4), nullable=False, server_default=text("0")
    )
    energy_kwh: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    downtime_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    downtime_reason: Mapped[str | None] = mapped_column(String(150), nullable=True)
    source_type: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'manual'")
    )
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class MachineEvent(Base):
    __tablename__ = "machine_events"
    __table_args__ = (
        Index("idx_machine_events_machine_time", "machine_id", text("occurred_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    machine_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    event_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(30), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    quality_code: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'good'")
    )
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class OptimizationRun(Base):
    __tablename__ = "optimization_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','optimal','feasible','infeasible',"
            "'unknown','model_invalid','cancelled','failed')",
            name="optimization_runs_status",
        ),
        Index("idx_optimization_runs_site_time", "site_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("production_plans.id"), nullable=True
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    solver_name: Mapped[str] = mapped_column(String(80), nullable=False)
    solver_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    random_seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    runtime_seconds: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    objective_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    lower_bound: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    gap_percent: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    infeasibility_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ImportJob(Base):
    __tablename__ = "import_jobs"
    __table_args__ = (
        UniqueConstraint("site_id", "idempotency_key", name="uq_import_jobs_site_key"),
        CheckConstraint("status IN ('preview','committed','failed')", name="import_jobs_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'preview'")
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_company_time", "company_id", text("created_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    old_values: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    new_values: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class MlModelVersion(Base):
    __tablename__ = "ml_model_versions"
    __table_args__ = (
        UniqueConstraint(
            "site_id",
            "model_type",
            "version_no",
            name="uq_ml_model_versions_site_type_ver",
        ),
        CheckConstraint(
            "status IN ('candidate','active','archived','rejected')",
            name="ml_model_versions_status",
        ),
        ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_ml_model_versions_company_site",
        ),
        Index(
            "uq_active_ml_model",
            "site_id",
            "model_type",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "idx_ml_model_versions_site_type_time",
            "site_id",
            "model_type",
            text("trained_at DESC"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    model_type: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default=text("'duration_estimator'")
    )
    algorithm: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default=text("'ridge'")
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    version_tag: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'candidate'")
    )
    model_beats_baseline: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    feature_names: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    training_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    readiness_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    metrics_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    artifact_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    trained_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    trained_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )
    promoted_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RescheduleEvent(Base):
    __tablename__ = "reschedule_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_reschedule_events_company_site",
        ),
        CheckConstraint(
            "event_type IN ('breakdown','maintenance','planned_stop','blocked',"
            "'urgent_order','material_delay','shift_change','speed_deviation')",
            name="reschedule_events_type",
        ),
        CheckConstraint(
            "severity IN ('low','medium','high','critical')",
            name="reschedule_events_severity",
        ),
        CheckConstraint(
            "status IN ('open','rescheduled','dismissed')",
            name="reschedule_events_status",
        ),
        CheckConstraint(
            "ends_at IS NULL OR ends_at > occurred_at",
            name="reschedule_events_range",
        ),
        Index("idx_reschedule_events_site_time", "site_id", text("occurred_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("machines.id", ondelete="SET NULL"), nullable=True
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    base_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production_plans.id", ondelete="SET NULL"),
        nullable=True,
    )
    draft_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production_plans.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    severity: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'medium'")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'open'")
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary: Mapped[str] = mapped_column(String(300), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class PilotFeedbackEntry(Base):
    __tablename__ = "pilot_feedback_entries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_pilot_feedback_company_site",
        ),
        CheckConstraint(
            "category IN ('plan_review','operator_feedback','uat_check',"
            "'data_quality','usability','incident')",
            name="pilot_feedback_category",
        ),
        CheckConstraint(
            "outcome IN ('approved','needs_adjustment','blocked','note')",
            name="pilot_feedback_outcome",
        ),
        CheckConstraint(
            "rating IS NULL OR (rating >= 1 AND rating <= 5)",
            name="pilot_feedback_rating",
        ),
        Index("idx_pilot_feedback_site_time", "site_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production_plans.id", ondelete="SET NULL"),
        nullable=True,
    )
    author_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    author_role: Mapped[str] = mapped_column(String(30), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    workflow_area: Mapped[str] = mapped_column(String(60), nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    rating: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    summary: Mapped[str] = mapped_column(String(300), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )


class PilotKpiBaseline(Base):
    __tablename__ = "pilot_kpi_baselines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_pilot_kpi_baselines_company_site",
        ),
        CheckConstraint(
            "period_type IN ('baseline','pilot')",
            name="pilot_kpi_period_type",
        ),
        CheckConstraint(
            "data_source IN ('measured_factory','synthetic_demo')",
            name="pilot_kpi_data_source",
        ),
        CheckConstraint(
            "period_end > period_start",
            name="pilot_kpi_period_range",
        ),
        CheckConstraint(
            "(on_time_delivery_ratio IS NULL OR (on_time_delivery_ratio >= 0 AND on_time_delivery_ratio <= 1)) "
            "AND (machine_utilization_ratio IS NULL OR (machine_utilization_ratio >= 0 AND machine_utilization_ratio <= 1)) "
            "AND (schedule_adherence_ratio IS NULL OR (schedule_adherence_ratio >= 0 AND schedule_adherence_ratio <= 1)) "
            "AND (scrap_rate_ratio IS NULL OR (scrap_rate_ratio >= 0 AND scrap_rate_ratio <= 1))",
            name="pilot_kpi_ratios",
        ),
        CheckConstraint(
            "(makespan_minutes IS NULL OR makespan_minutes >= 0) "
            "AND (overtime_minutes IS NULL OR overtime_minutes >= 0) "
            "AND (energy_per_unit_kwh IS NULL OR energy_per_unit_kwh >= 0)",
            name="pilot_kpi_nonneg",
        ),
        Index(
            "idx_pilot_kpi_baselines_site_period",
            "site_id",
            "period_type",
            text("created_at DESC"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK_DEFAULT
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False
    )
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    period_type: Mapped[str] = mapped_column(String(20), nullable=False)
    data_source: Mapped[str] = mapped_column(String(30), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    measurement_method: Mapped[str] = mapped_column(String(400), nullable=False)
    on_time_delivery_ratio: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    machine_utilization_ratio: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    makespan_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    schedule_adherence_ratio: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    scrap_rate_ratio: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    energy_per_unit_kwh: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    data_quality_notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recorded_by: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=_NOW_DEFAULT
    )
