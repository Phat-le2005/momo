"""Preserve the full scoped event-delivery revision in command history."""

import sqlalchemy as sa

from alembic import op

revision = "9b905da51e14"
down_revision = "0be2b6131290"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("received_recovery_commands", "expected_version", type_=sa.BigInteger())


def downgrade() -> None:
    op.alter_column("received_recovery_commands", "expected_version", type_=sa.Integer())
