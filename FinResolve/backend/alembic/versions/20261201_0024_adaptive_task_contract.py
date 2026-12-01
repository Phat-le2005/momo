"""Add optional adaptive task contracts and receipts without promoting legacy tasks."""

import sqlalchemy as sa

from alembic import op

revision = "0024_adaptive_task_contract"
down_revision = "0023_shared_read_reservations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_tasks", sa.Column("adaptive_contract", sa.JSON(), nullable=True))
    op.add_column("agent_tasks", sa.Column("adaptive_receipt", sa.JSON(), nullable=True))


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(
        sa.text("SELECT 1 FROM agent_tasks WHERE adaptive_contract IS NOT NULL LIMIT 1")
    ):
        raise RuntimeError(
            "Disable the adaptive route and retain its durable audit before downgrade"
        )
    op.drop_column("agent_tasks", "adaptive_receipt")
    op.drop_column("agent_tasks", "adaptive_contract")
