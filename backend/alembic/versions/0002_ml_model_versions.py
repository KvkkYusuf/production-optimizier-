"""Add ml_model_versions registry table for Phase 7 model versioning and promotion.

Revision ID: 0002_ml_model_versions
Revises: 0001_initial_schema
Create Date: 2026-12-17 16:15:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_ml_model_versions"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ml_model_versions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "model_type",
            sa.String(length=40),
            server_default=sa.text("'duration_estimator'"),
            nullable=False,
        ),
        sa.Column(
            "algorithm",
            sa.String(length=40),
            server_default=sa.text("'ridge'"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("version_tag", sa.String(length=60), nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default=sa.text("'candidate'"),
            nullable=False,
        ),
        sa.Column(
            "model_beats_baseline",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("feature_names", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("training_config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("readiness_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("metrics_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("artifact_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("trained_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "trained_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("promoted_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('candidate','active','archived','rejected')",
            name="ck_ml_model_versions_ml_model_versions_status",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_ml_model_versions_company_id_companies",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_ml_model_versions_company_site",
        ),
        sa.ForeignKeyConstraint(
            ["promoted_by"],
            ["users.id"],
            name="fk_ml_model_versions_promoted_by_users",
        ),
        sa.ForeignKeyConstraint(
            ["site_id"],
            ["sites.id"],
            name="fk_ml_model_versions_site_id_sites",
        ),
        sa.ForeignKeyConstraint(
            ["trained_by"],
            ["users.id"],
            name="fk_ml_model_versions_trained_by_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ml_model_versions"),
        sa.UniqueConstraint(
            "site_id",
            "model_type",
            "version_no",
            name="uq_ml_model_versions_site_type_ver",
        ),
    )
    op.create_index(
        "uq_active_ml_model",
        "ml_model_versions",
        ["site_id", "model_type"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "idx_ml_model_versions_site_type_time",
        "ml_model_versions",
        ["site_id", "model_type", sa.text("trained_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_ml_model_versions_site_type_time", table_name="ml_model_versions")
    op.drop_index("uq_active_ml_model", table_name="ml_model_versions")
    op.drop_table("ml_model_versions")
