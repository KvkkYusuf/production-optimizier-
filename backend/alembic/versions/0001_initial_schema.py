"""Initial PostgreSQL schema combining docs/02_DATABASE_SCHEMA.md and docs/02a_schema_fixes.sql.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-16 10:55:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    op.create_table(
        "companies",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_companies"),
    )

    op.create_table(
        "sites",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "timezone",
            sa.String(length=80),
            server_default=sa.text("'Europe/Istanbul'"),
            nullable=False,
        ),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_sites_company_id"),
        sa.PrimaryKeyConstraint("id", name="pk_sites"),
        sa.UniqueConstraint("company_id", "id", name="uq_sites_company_id"),
        sa.UniqueConstraint("company_id", "name", name="uq_sites_company_name"),
    )

    op.create_table(
        "users",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=40), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('admin','production_manager','planner',"
            "'warehouse','operator','maintenance','viewer')",
            name="ck_users_role",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_users_company_id"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("company_id", "email", name="uq_users_company_email"),
        sa.UniqueConstraint("company_id", "id", name="uq_users_company_id"),
    )

    op.create_table(
        "user_sites",
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            ondelete="CASCADE",
            name="fk_user_sites_company_site",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "user_id"],
            ["users.company_id", "users.id"],
            ondelete="CASCADE",
            name="fk_user_sites_company_user",
        ),
        sa.PrimaryKeyConstraint("user_id", "site_id", name="pk_user_sites"),
    )

    op.create_table(
        "sessions",
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="fk_sessions_user_id"
        ),
        sa.PrimaryKeyConstraint("token_hash", name="pk_sessions"),
    )
    op.create_index("idx_sessions_user", "sessions", ["user_id"], unique=False)

    op.create_table(
        "product_families",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], name="fk_product_families_company_id"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_families"),
        sa.UniqueConstraint("company_id", "name", name="uq_product_families_company_name"),
    )

    op.create_table(
        "products",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("base_uom", sa.String(length=20), nullable=False),
        sa.Column("width_mm", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("length_mm", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("pattern_code", sa.String(length=80), nullable=True),
        sa.Column("color_code", sa.String(length=80), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_products_company_id"),
        sa.ForeignKeyConstraint(
            ["family_id"], ["product_families.id"], name="fk_products_family_id"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_products"),
        sa.UniqueConstraint("company_id", "code", name="uq_products_company_code"),
    )

    op.create_table(
        "operations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_operations_company_id"),
        sa.PrimaryKeyConstraint("id", name="pk_operations"),
        sa.UniqueConstraint("company_id", "code", name="uq_operations_company_code"),
    )

    op.create_table(
        "machine_groups",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_machine_groups_site_id"),
        sa.PrimaryKeyConstraint("id", name="pk_machine_groups"),
        sa.UniqueConstraint("site_id", "code", name="uq_machine_groups_site_code"),
    )

    op.create_table(
        "machines",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("group_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("machine_type", sa.String(length=100), nullable=False),
        sa.Column("capacity_per_hour", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("capacity_uom", sa.String(length=20), nullable=True),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'available'"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.CheckConstraint(
            "status IN ('available','running','maintenance','down','inactive')",
            name="ck_machines_status",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_machines_company_id"),
        sa.ForeignKeyConstraint(["group_id"], ["machine_groups.id"], name="fk_machines_group_id"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_machines_site_id"),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_machines_company_site",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_machines"),
        sa.UniqueConstraint("site_id", "code", name="uq_machines_site_code"),
    )

    op.create_table(
        "machine_capabilities",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("machine_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("operation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rate_per_hour", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("rate_uom", sa.String(length=20), nullable=False),
        sa.Column(
            "setup_time_minutes", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "efficiency_factor",
            sa.Numeric(precision=6, scale=4),
            server_default=sa.text("1.0"),
            nullable=False,
        ),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.CheckConstraint("rate_per_hour > 0", name="ck_machine_capabilities_rate_positive"),
        sa.CheckConstraint("setup_time_minutes >= 0", name="ck_machine_capabilities_setup_nonneg"),
        sa.CheckConstraint(
            "efficiency_factor > 0 AND efficiency_factor <= 1.5",
            name="ck_machine_capabilities_efficiency_range",
        ),
        sa.CheckConstraint(
            "product_id IS NOT NULL OR operation_id IS NOT NULL",
            name="ck_machine_capabilities_target_present",
        ),
        sa.ForeignKeyConstraint(
            ["machine_id"],
            ["machines.id"],
            ondelete="CASCADE",
            name="fk_machine_capabilities_machine_id",
        ),
        sa.ForeignKeyConstraint(
            ["operation_id"], ["operations.id"], name="fk_machine_capabilities_operation_id"
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"], name="fk_machine_capabilities_product_id"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_machine_capabilities"),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_capability ON machine_capabilities "
        "(machine_id, product_id, operation_id, valid_from) NULLS NOT DISTINCT"
    )

    op.create_table(
        "product_operations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("operation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("machine_group_code", sa.String(length=80), nullable=True),
        sa.Column("standard_rate_per_hour", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("rate_uom", sa.String(length=20), nullable=True),
        sa.Column(
            "fixed_setup_minutes", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("min_wait_minutes", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint("sequence_no > 0", name="ck_product_operations_seq_positive"),
        sa.ForeignKeyConstraint(
            ["operation_id"], ["operations.id"], name="fk_product_operations_operation_id"
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            ondelete="CASCADE",
            name="fk_product_operations_product_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_operations"),
        sa.UniqueConstraint("product_id", "sequence_no", name="uq_product_operations_seq"),
    )

    op.create_table(
        "setup_transitions",
        sa.Column("machine_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("from_key", sa.String(length=160), nullable=False),
        sa.Column("to_key", sa.String(length=160), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.CheckConstraint("minutes >= 0", name="ck_setup_transitions_minutes_nonneg"),
        sa.ForeignKeyConstraint(
            ["machine_id"],
            ["machines.id"],
            ondelete="CASCADE",
            name="fk_setup_transitions_machine_id",
        ),
        sa.PrimaryKeyConstraint("machine_id", "from_key", "to_key", name="pk_setup_transitions"),
    )

    op.create_table(
        "materials",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("base_uom", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_materials_company_id"),
        sa.PrimaryKeyConstraint("id", name="pk_materials"),
        sa.UniqueConstraint("company_id", "code", name="uq_materials_company_code"),
    )

    op.create_table(
        "product_materials",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("material_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quantity_per_base_unit", sa.Numeric(precision=16, scale=6), nullable=False),
        sa.Column(
            "scrap_factor",
            sa.Numeric(precision=8, scale=5),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.CheckConstraint("quantity_per_base_unit >= 0", name="ck_product_materials_qty_nonneg"),
        sa.CheckConstraint("scrap_factor >= 0", name="ck_product_materials_scrap_nonneg"),
        sa.ForeignKeyConstraint(
            ["material_id"], ["materials.id"], name="fk_product_materials_material_id"
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            ondelete="CASCADE",
            name="fk_product_materials_product_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_materials"),
    )

    op.create_table(
        "inventory_balances",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("material_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "on_hand", sa.Numeric(precision=16, scale=4), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "reserved",
            sa.Numeric(precision=16, scale=4),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("row_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("on_hand >= 0", name="ck_inventory_balances_on_hand_nonneg"),
        sa.CheckConstraint(
            "reserved >= 0 AND reserved <= on_hand", name="ck_inventory_balances_reserved_range"
        ),
        sa.ForeignKeyConstraint(
            ["material_id"], ["materials.id"], name="fk_inventory_balances_material_id"
        ),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_inventory_balances_site_id"),
        sa.PrimaryKeyConstraint("id", name="pk_inventory_balances"),
        sa.UniqueConstraint("site_id", "material_id", name="uq_inventory_balances_site_material"),
    )

    op.create_table(
        "inventory_transactions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("material_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("transaction_type", sa.String(length=30), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=16, scale=4), nullable=False),
        sa.Column(
            "source_type",
            sa.String(length=30),
            server_default=sa.text("'manual'"),
            nullable=False,
        ),
        sa.Column("reference_code", sa.String(length=100), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "transaction_type IN ('receipt','issue','adjustment','reservation','release')",
            name="ck_inventory_transactions_type",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_inventory_transactions_created_by"
        ),
        sa.ForeignKeyConstraint(
            ["material_id"], ["materials.id"], name="fk_inventory_transactions_material_id"
        ),
        sa.ForeignKeyConstraint(
            ["site_id"], ["sites.id"], name="fk_inventory_transactions_site_id"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_inventory_transactions"),
    )

    op.create_table(
        "shifts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("crosses_midnight", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_shifts_site_id"),
        sa.PrimaryKeyConstraint("id", name="pk_shifts"),
        sa.UniqueConstraint("site_id", "name", name="uq_shifts_site_name"),
    )

    op.create_table(
        "machine_shifts",
        sa.Column("machine_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("shift_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_machine_shifts_weekday"),
        sa.ForeignKeyConstraint(
            ["machine_id"],
            ["machines.id"],
            ondelete="CASCADE",
            name="fk_machine_shifts_machine_id",
        ),
        sa.ForeignKeyConstraint(["shift_id"], ["shifts.id"], name="fk_machine_shifts_shift_id"),
        sa.PrimaryKeyConstraint("machine_id", "shift_id", "weekday", name="pk_machine_shifts"),
    )

    op.create_table(
        "holidays",
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_holidays_site_id"),
        sa.PrimaryKeyConstraint("site_id", "day", name="pk_holidays"),
    )

    op.create_table(
        "machine_calendar_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("machine_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.CheckConstraint("ends_at > starts_at", name="ck_machine_calendar_events_range"),
        sa.CheckConstraint(
            "event_type IN ('maintenance','planned_stop','breakdown','blocked')",
            name="ck_machine_calendar_events_type",
        ),
        sa.ForeignKeyConstraint(
            ["machine_id"],
            ["machines.id"],
            ondelete="CASCADE",
            name="fk_machine_calendar_events_machine_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_machine_calendar_events"),
    )

    op.create_table(
        "orders",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_no", sa.String(length=100), nullable=False),
        sa.Column("customer_name", sa.String(length=200), nullable=False),
        sa.Column("order_date", sa.Date(), nullable=False),
        sa.Column("requested_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("priority", sa.Integer(), server_default=sa.text("3"), nullable=False),
        sa.Column(
            "status", sa.String(length=30), server_default=sa.text("'open'"), nullable=False
        ),
        sa.Column("row_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("priority BETWEEN 1 AND 5", name="ck_orders_priority_range"),
        sa.CheckConstraint(
            "status IN ('draft','open','in_progress','completed','cancelled','on_hold')",
            name="ck_orders_status",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_orders_company_id"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_orders_site_id"),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_orders_company_site",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_orders"),
        sa.UniqueConstraint("site_id", "order_no", name="uq_orders_site_order_no"),
    )
    op.create_index(
        "idx_orders_site_due", "orders", ["site_id", "requested_due_at"], unique=False
    )

    op.create_table(
        "order_lines",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=16, scale=4), nullable=False),
        sa.Column(
            "completed_quantity",
            sa.Numeric(precision=16, scale=4),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("unit_price", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("special_instructions", sa.Text(), nullable=True),
        sa.CheckConstraint("quantity > 0", name="ck_order_lines_quantity_positive"),
        sa.CheckConstraint(
            "completed_quantity >= 0 AND completed_quantity <= quantity",
            name="ck_order_lines_completed_range",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], ondelete="CASCADE", name="fk_order_lines_order_id"
        ),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name="fk_order_lines_product_id"),
        sa.PrimaryKeyConstraint("id", name="pk_order_lines"),
        sa.UniqueConstraint("order_id", "line_no", name="uq_order_lines_order_line"),
    )
    op.create_index("idx_order_lines_order", "order_lines", ["order_id"], unique=False)

    op.create_table(
        "production_plans",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_name", sa.String(length=150), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("horizon_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("horizon_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", sa.String(length=30), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("row_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "objective_config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("solver_status", sa.String(length=30), nullable=True),
        sa.Column("objective_value", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("horizon_end > horizon_start", name="ck_production_plans_horizon"),
        sa.CheckConstraint(
            "status IN ('draft','approved','active','superseded','archived')",
            name="ck_production_plans_status",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"], ["users.id"], name="fk_production_plans_approved_by"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_production_plans_created_by"
        ),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_production_plans_site_id"),
        sa.PrimaryKeyConstraint("id", name="pk_production_plans"),
        sa.UniqueConstraint(
            "site_id", "plan_name", "version_no", name="uq_production_plans_site_name_ver"
        ),
    )
    op.create_index(
        "uq_active_plan",
        "production_plans",
        ["site_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "plan_assignments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_line_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_operation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("machine_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("assigned_quantity", sa.Numeric(precision=16, scale=4), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("setup_minutes", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "status", sa.String(length=30), server_default=sa.text("'planned'"), nullable=False
        ),
        sa.CheckConstraint("assigned_quantity > 0", name="ck_plan_assignments_qty_positive"),
        sa.CheckConstraint("ends_at > starts_at", name="ck_plan_assignments_range"),
        sa.CheckConstraint(
            "status IN ('planned','released','started','completed','cancelled')",
            name="ck_plan_assignments_status",
        ),
        sa.ForeignKeyConstraint(
            ["machine_id"], ["machines.id"], name="fk_plan_assignments_machine_id"
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id"], ["order_lines.id"], name="fk_plan_assignments_order_line_id"
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["production_plans.id"],
            ondelete="CASCADE",
            name="fk_plan_assignments_plan_id",
        ),
        sa.ForeignKeyConstraint(
            ["product_operation_id"],
            ["product_operations.id"],
            name="fk_plan_assignments_product_operation_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_plan_assignments"),
    )
    op.create_index(
        "idx_assignments_plan_time",
        "plan_assignments",
        ["plan_id", "starts_at", "ends_at"],
        unique=False,
    )

    op.create_table(
        "production_actuals",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("plan_assignment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("order_line_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("machine_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("operation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "good_quantity",
            sa.Numeric(precision=16, scale=4),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "scrap_quantity",
            sa.Numeric(precision=16, scale=4),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("energy_kwh", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("downtime_minutes", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("downtime_reason", sa.String(length=150), nullable=True),
        sa.Column(
            "source_type",
            sa.String(length=30),
            server_default=sa.text("'manual'"),
            nullable=False,
        ),
        sa.Column("recorded_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "good_quantity >= 0 AND scrap_quantity >= 0",
            name="ck_production_actuals_qty_nonneg",
        ),
        sa.CheckConstraint("downtime_minutes >= 0", name="ck_production_actuals_downtime_nonneg"),
        sa.ForeignKeyConstraint(
            ["machine_id"], ["machines.id"], name="fk_production_actuals_machine_id"
        ),
        sa.ForeignKeyConstraint(
            ["operation_id"], ["operations.id"], name="fk_production_actuals_operation_id"
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id"], ["order_lines.id"], name="fk_production_actuals_order_line_id"
        ),
        sa.ForeignKeyConstraint(
            ["plan_assignment_id"],
            ["plan_assignments.id"],
            name="fk_production_actuals_plan_assignment_id",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"], ["users.id"], name="fk_production_actuals_recorded_by"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_production_actuals"),
    )
    op.create_index(
        "idx_actuals_machine_time",
        "production_actuals",
        ["machine_id", "started_at"],
        unique=False,
    )

    op.create_table(
        "machine_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("machine_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("event_value", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("unit", sa.String(length=30), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_type", sa.String(length=30), nullable=False),
        sa.Column(
            "quality_code",
            sa.String(length=30),
            server_default=sa.text("'good'"),
            nullable=False,
        ),
        sa.Column("raw_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["machine_id"], ["machines.id"], name="fk_machine_events_machine_id"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_machine_events"),
    )
    op.create_index(
        "idx_machine_events_machine_time",
        "machine_events",
        ["machine_id", sa.text("occurred_at DESC")],
        unique=False,
    )

    op.create_table(
        "optimization_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("solver_name", sa.String(length=80), nullable=False),
        sa.Column("solver_version", sa.String(length=80), nullable=True),
        sa.Column("model_version", sa.String(length=40), nullable=True),
        sa.Column("random_seed", sa.Integer(), nullable=True),
        sa.Column("input_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("parameters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("runtime_seconds", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("objective_value", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("lower_bound", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("gap_percent", sa.Numeric(precision=8, scale=4), nullable=True),
        sa.Column(
            "infeasibility_report", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued','running','optimal','feasible','infeasible',"
            "'unknown','model_invalid','cancelled','failed')",
            name="ck_optimization_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["production_plans.id"], name="fk_optimization_runs_plan_id"
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name="fk_optimization_runs_requested_by"
        ),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_optimization_runs_site_id"),
        sa.PrimaryKeyConstraint("id", name="pk_optimization_runs"),
    )
    op.create_index(
        "idx_optimization_runs_site_time",
        "optimization_runs",
        ["site_id", sa.text("created_at DESC")],
        unique=False,
    )

    op.create_table(
        "import_jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'preview'"), nullable=False
        ),
        sa.CheckConstraint("status IN ('preview','committed','failed')", name="ck_import_jobs_status"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], name="fk_import_jobs_site_id"),
        sa.PrimaryKeyConstraint("id", name="pk_import_jobs"),
        sa.UniqueConstraint("site_id", "idempotency_key", name="uq_import_jobs_site_key"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entity_type", sa.String(length=80), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("old_values", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_values", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_audit_logs_company_id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_audit_logs_user_id"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
    )
    op.create_index(
        "idx_audit_logs_company_time",
        "audit_logs",
        ["company_id", sa.text("created_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_audit_logs_company_time", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_table("import_jobs")
    op.drop_index("idx_optimization_runs_site_time", table_name="optimization_runs")
    op.drop_table("optimization_runs")
    op.drop_index("idx_machine_events_machine_time", table_name="machine_events")
    op.drop_table("machine_events")
    op.drop_index("idx_actuals_machine_time", table_name="production_actuals")
    op.drop_table("production_actuals")
    op.drop_index("idx_assignments_plan_time", table_name="plan_assignments")
    op.drop_table("plan_assignments")
    op.drop_index("uq_active_plan", table_name="production_plans")
    op.drop_table("production_plans")
    op.drop_index("idx_order_lines_order", table_name="order_lines")
    op.drop_table("order_lines")
    op.drop_index("idx_orders_site_due", table_name="orders")
    op.drop_table("orders")
    op.drop_table("machine_calendar_events")
    op.drop_table("holidays")
    op.drop_table("machine_shifts")
    op.drop_table("shifts")
    op.drop_table("inventory_transactions")
    op.drop_table("inventory_balances")
    op.drop_table("product_materials")
    op.drop_table("materials")
    op.drop_table("setup_transitions")
    op.drop_table("product_operations")
    op.drop_index("uq_capability", table_name="machine_capabilities")
    op.drop_table("machine_capabilities")
    op.drop_table("machines")
    op.drop_table("machine_groups")
    op.drop_table("operations")
    op.drop_table("products")
    op.drop_table("product_families")
    op.drop_index("idx_sessions_user", table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("user_sites")
    op.drop_table("users")
    op.drop_table("sites")
    op.drop_table("companies")
