"""Persist hosted sandbox attempts and evidence methods without backfilling authority."""

import sqlalchemy as sa

from alembic import op

revision = "a1d4b032ea09"
down_revision = "e9b2f4c8a105"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("provider_binding_id", sa.String(64), nullable=True))
    op.add_column("payments", sa.Column("remote_checkout_ref", sa.String(128), nullable=True))
    op.add_column("payments", sa.Column("hosted_create", sa.JSON(), nullable=True))
    op.add_column("payments", sa.Column("verification_method", sa.String(40), nullable=True))
    op.create_unique_constraint(
        "uq_payment_hosted_checkout", "payments", ["provider_binding_id", "remote_checkout_ref"]
    )
    op.create_unique_constraint(
        "uq_payment_hosted_transaction", "payments", ["provider_binding_id", "provider_txn_no"]
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT 1 FROM payments WHERE provider_binding_id IS NOT NULL LIMIT 1"))
        .scalar()
    ):
        raise RuntimeError("Hosted payment records must be preserved. Use an isolated database.")
    op.drop_constraint("uq_payment_hosted_transaction", "payments", type_="unique")
    op.drop_constraint("uq_payment_hosted_checkout", "payments", type_="unique")
    for column in (
        "verification_method",
        "hosted_create",
        "remote_checkout_ref",
        "provider_binding_id",
    ):
        op.drop_column("payments", column)
