"""Bounded operational history and stable page indexes."""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005_paging_indexes"
down_revision: str | None = "0004_pilot_feedback_baselines"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Ordinary transactional indexes; run in maintenance window on large databases.
_INDEXES = (
    ("ix_orders_company_site_due_page", "orders", ["company_id", "site_id", "requested_due_at", "order_no", "id"]),
    ("ix_plans_site_created_page", "production_plans", ["site_id", "created_at", "version_no", "id"]),
    ("ix_assignments_plan_start_page", "plan_assignments", ["plan_id", "starts_at", "ends_at", "id"]),
    ("ix_audit_entity_history_page", "audit_logs", ["company_id", "entity_type", "entity_id", "created_at", "id"]),
)


def upgrade() -> None:
    for name, table, columns in _INDEXES:
        op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table, _ in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
