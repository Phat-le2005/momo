"""Persist discovered capabilities and model-attempt attribution."""

import sqlalchemy as sa

from alembic import op

revision = "0025_gemini_routing"
down_revision = "0024_adaptive_task_contract"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("gemini_accounts", sa.Column("model_catalog", sa.JSON(), nullable=True))
    op.add_column("gemini_attempts", sa.Column("budget_case_id", sa.String(64), nullable=True))
    op.add_column("gemini_attempts", sa.Column("agent_id", sa.String(64), nullable=True))
    op.create_index("ix_gemini_attempt_case", "gemini_attempts", ["budget_session_id", "budget_case_id"])


def downgrade() -> None:
    op.drop_index("ix_gemini_attempt_case", table_name="gemini_attempts")
    op.drop_column("gemini_attempts", "agent_id")
    op.drop_column("gemini_attempts", "budget_case_id")
    op.drop_column("gemini_accounts", "model_catalog")
