"""Add pilot_feedback_entries and pilot_kpi_baselines tables for Phase 10 pilot evaluation.

Revision ID: 0004_pilot_feedback_and_baselines
Revises: 0003_reschedule_events
Create Date: 2026-12-17 17:30:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004_pilot_feedback_baselines"
down_revision: str | None = "0003_reschedule_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pilot_feedback_entries",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("author_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("author_role", sa.String(length=30), nullable=False),
        sa.Column("category", sa.String(length=30), nullable=False),
        sa.Column("workflow_area", sa.String(length=60), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=True),
        sa.Column("summary", sa.String(length=300), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ('plan_review','operator_feedback','uat_check',"
            "'data_quality','usability','incident')",
            name="pilot_feedback_category",
        ),
        sa.CheckConstraint(
            "outcome IN ('approved','needs_adjustment','blocked','note')",
            name="pilot_feedback_outcome",
        ),
        sa.CheckConstraint(
            "rating IS NULL OR (rating >= 1 AND rating <= 5)",
            name="pilot_feedback_rating",
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"],
            ["users.id"],
            name="fk_pilot_feedback_entries_author_user_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_pilot_feedback_entries_company_id_companies",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_pilot_feedback_company_site",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["production_plans.id"],
            ondelete="SET NULL",
            name="fk_pilot_feedback_entries_plan_id_production_plans",
        ),
        sa.ForeignKeyConstraint(
            ["site_id"],
            ["sites.id"],
            name="fk_pilot_feedback_entries_site_id_sites",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_pilot_feedback_entries"),
    )
    op.create_index(
        "idx_pilot_feedback_site_time",
        "pilot_feedback_entries",
        ["site_id", sa.text("created_at DESC")],
        unique=False,
    )

    op.create_table(
        "pilot_kpi_baselines",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("period_type", sa.String(length=20), nullable=False),
        sa.Column("data_source", sa.String(length=30), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("measurement_method", sa.String(length=400), nullable=False),
        sa.Column("on_time_delivery_ratio", sa.Numeric(precision=6, scale=4), nullable=True),
        sa.Column("machine_utilization_ratio", sa.Numeric(precision=6, scale=4), nullable=True),
        sa.Column("makespan_minutes", sa.Integer(), nullable=True),
        sa.Column("overtime_minutes", sa.Integer(), nullable=True),
        sa.Column("schedule_adherence_ratio", sa.Numeric(precision=6, scale=4), nullable=True),
        sa.Column("scrap_rate_ratio", sa.Numeric(precision=6, scale=4), nullable=True),
        sa.Column("energy_per_unit_kwh", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("data_quality_notes", sa.String(length=500), nullable=True),
        sa.Column("recorded_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "period_type IN ('baseline','pilot')",
            name="pilot_kpi_period_type",
        ),
        sa.CheckConstraint(
            "data_source IN ('measured_factory','synthetic_demo')",
            name="pilot_kpi_data_source",
        ),
        sa.CheckConstraint(
            "period_end > period_start",
            name="pilot_kpi_period_range",
        ),
        sa.CheckConstraint(
            "(on_time_delivery_ratio IS NULL OR (on_time_delivery_ratio >= 0 AND on_time_delivery_ratio <= 1)) "
            "AND (machine_utilization_ratio IS NULL OR (machine_utilization_ratio >= 0 AND machine_utilization_ratio <= 1)) "
            "AND (schedule_adherence_ratio IS NULL OR (schedule_adherence_ratio >= 0 AND schedule_adherence_ratio <= 1)) "
            "AND (scrap_rate_ratio IS NULL OR (scrap_rate_ratio >= 0 AND scrap_rate_ratio <= 1))",
            name="pilot_kpi_ratios",
        ),
        sa.CheckConstraint(
            "(makespan_minutes IS NULL OR makespan_minutes >= 0) "
            "AND (overtime_minutes IS NULL OR overtime_minutes >= 0) "
            "AND (energy_per_unit_kwh IS NULL OR energy_per_unit_kwh >= 0)",
            name="pilot_kpi_nonneg",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_pilot_kpi_baselines_company_id_companies",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_pilot_kpi_baselines_company_site",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"],
            ["users.id"],
            name="fk_pilot_kpi_baselines_recorded_by_users",
        ),
        sa.ForeignKeyConstraint(
            ["site_id"],
            ["sites.id"],
            name="fk_pilot_kpi_baselines_site_id_sites",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_pilot_kpi_baselines"),
    )
    op.create_index(
        "idx_pilot_kpi_baselines_site_period",
        "pilot_kpi_baselines",
        ["site_id", "period_type", sa.text("created_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_pilot_kpi_baselines_site_period", table_name="pilot_kpi_baselines")
    op.drop_table("pilot_kpi_baselines")
    op.drop_index("idx_pilot_feedback_site_time", table_name="pilot_feedback_entries")
    op.drop_table("pilot_feedback_entries")
