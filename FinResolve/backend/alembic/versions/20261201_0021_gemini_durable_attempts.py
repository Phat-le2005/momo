"""Add durable reservation and sanitized receipt fields to Gemini attempts."""

import sqlalchemy as sa

from alembic import op

revision = "0021_gemini_durable_attempts"
down_revision = "0020_gemini_env_pool"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = (
        sa.Column("logical_turn_id", sa.String(36)),
        sa.Column("budget_session_id", sa.String(64)),
        sa.Column("budget_subject", sa.String(128)),
        sa.Column("budget_task_id", sa.String(64)),
        sa.Column("budget_epoch", sa.Integer()),
        sa.Column("job_id", sa.String(64)),
        sa.Column("reserved_output", sa.Integer()),
        sa.Column("accounted_input", sa.Integer()),
        sa.Column("accounted_output", sa.Integer()),
        sa.Column("accounted_cost_usd", sa.Numeric(20, 10)),
        sa.Column("price_snapshot", sa.JSON()),
        sa.Column("outcome_metadata", sa.JSON()),
    )
    for col in columns:
        op.add_column("gemini_attempts", col)
    for name in ("budget_session_id", "budget_subject", "budget_task_id"):
        op.create_index(f"ix_gemini_attempts_{name}", "gemini_attempts", [name])


def downgrade() -> None:
    for name in ("budget_session_id", "budget_subject", "budget_task_id"):
        op.drop_index(f"ix_gemini_attempts_{name}", table_name="gemini_attempts")
    for name in (
        "outcome_metadata",
        "price_snapshot",
        "accounted_cost_usd",
        "accounted_output",
        "accounted_input",
        "reserved_output",
        "job_id",
        "budget_epoch",
        "budget_task_id",
        "budget_subject",
        "budget_session_id",
        "logical_turn_id",
    ):
        op.drop_column("gemini_attempts", name)
