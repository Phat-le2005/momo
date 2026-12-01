"""Persist exclusive Incident coordination ownership."""

import sqlalchemy as sa

from alembic import op

revision = "0025_incident_routing"
down_revision = "0024_adaptive_task_contract"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("incidents", sa.Column("routing_owner", sa.String(16), nullable=True))
    op.add_column("incidents", sa.Column("routing_epoch", sa.Integer(), nullable=True))


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text("SELECT 1 FROM incidents WHERE routing_owner IS NOT NULL LIMIT 1")
    ):
        raise RuntimeError("Drain owned Incidents and retain routing audit before downgrading")
    op.drop_column("incidents", "routing_epoch")
    op.drop_column("incidents", "routing_owner")
