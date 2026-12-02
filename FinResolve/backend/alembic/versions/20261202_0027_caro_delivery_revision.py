"""Preserve the full scoped event-delivery revision in command history."""

import sqlalchemy as sa

from alembic import op

revision = "0027_caro_delivery_revision"
down_revision = "0026_caro_workspace"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("recovery_commands", "expected_version", type_=sa.BigInteger())


def downgrade() -> None:
    op.alter_column("recovery_commands", "expected_version", type_=sa.Integer())
