"""Preserve charged read audit when cases are deleted and fence unstarted reservations."""

import sqlalchemy as sa

from alembic import op

revision = "0023_shared_read_reservations"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shared_read_consumers", sa.Column("reserved_until", sa.DateTime(timezone=True)))
    op.execute(
        "UPDATE shared_read_consumers SET use_kind='REFUNDED_NOT_STARTED' "
        "WHERE use_kind='REQUESTED' AND attempt_id IS NULL"
    )
    op.drop_constraint(
        "fk_shared_read_consumers_case_id_cases", "shared_read_consumers", type_="foreignkey"
    )
    op.alter_column("shared_read_consumers", "case_id", nullable=True)
    op.create_foreign_key(
        "fk_shared_read_consumers_case_id_cases",
        "shared_read_consumers",
        "cases",
        ["case_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.execute("DELETE FROM shared_read_consumers WHERE case_id IS NULL")
    op.drop_constraint(
        "fk_shared_read_consumers_case_id_cases", "shared_read_consumers", type_="foreignkey"
    )
    op.alter_column("shared_read_consumers", "case_id", nullable=False)
    op.create_foreign_key(
        "fk_shared_read_consumers_case_id_cases",
        "shared_read_consumers",
        "cases",
        ["case_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_column("shared_read_consumers", "reserved_until")
