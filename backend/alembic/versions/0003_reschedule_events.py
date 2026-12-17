"""Add reschedule_events operational event log table for Phase 9 dynamic rescheduling.

Revision ID: 0003_reschedule_events
Revises: 0002_ml_model_versions
Create Date: 2026-12-17 17:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_reschedule_events"
down_revision: str | None = "0002_ml_model_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reschedule_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("machine_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("base_plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("draft_plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column(
            "severity",
            sa.String(length=20),
            server_default=sa.text("'medium'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'open'"),
            nullable=False,
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.String(length=300), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "event_type IN ('breakdown','maintenance','planned_stop','blocked',"
            "'urgent_order','material_delay','shift_change','speed_deviation')",
            name="reschedule_events_type",
        ),
        sa.CheckConstraint(
            "severity IN ('low','medium','high','critical')",
            name="reschedule_events_severity",
        ),
        sa.CheckConstraint(
            "status IN ('open','rescheduled','dismissed')",
            name="reschedule_events_status",
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR ends_at > occurred_at",
            name="reschedule_events_range",
        ),
        sa.ForeignKeyConstraint(
            ["base_plan_id"],
            ["production_plans.id"],
            ondelete="SET NULL",
            name="fk_reschedule_events_base_plan_id_production_plans",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_reschedule_events_company_id_companies",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_reschedule_events_company_site",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_reschedule_events_created_by_users",
        ),
        sa.ForeignKeyConstraint(
            ["draft_plan_id"],
            ["production_plans.id"],
            ondelete="SET NULL",
            name="fk_reschedule_events_draft_plan_id_production_plans",
        ),
        sa.ForeignKeyConstraint(
            ["machine_id"],
            ["machines.id"],
            ondelete="SET NULL",
            name="fk_reschedule_events_machine_id_machines",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            ondelete="SET NULL",
            name="fk_reschedule_events_order_id_orders",
        ),
        sa.ForeignKeyConstraint(
            ["site_id"],
            ["sites.id"],
            name="fk_reschedule_events_site_id_sites",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_reschedule_events"),
    )
    op.create_index(
        "idx_reschedule_events_site_time",
        "reschedule_events",
        ["site_id", sa.text("occurred_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_reschedule_events_site_time", table_name="reschedule_events")
    op.drop_table("reschedule_events")
