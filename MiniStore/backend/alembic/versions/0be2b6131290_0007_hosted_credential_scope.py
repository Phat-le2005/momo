"""Separate demo credential scope from the existing hosted binding."""

import sqlalchemy as sa

from alembic import op

revision = "0be2b6131290"
down_revision = "a1d4b032ea09"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("credential_scope", sa.String(20), nullable=True))
    op.create_check_constraint(
        "ck_payments_hosted_credential_scope",
        "payments",
        "(credential_scope IS NULL OR "
        "(provider_binding_id IS NOT NULL AND "
        "((credential_scope = 'OWNED_SANDBOX' AND provider IN ('STRIPE_SANDBOX', 'ZALOPAY_SANDBOX')) "
        "OR (credential_scope = 'SHARED_SANDBOX' AND provider = 'ZALOPAY_SANDBOX'))))",
    )
    op.execute("""
        CREATE FUNCTION protect_hosted_scope() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.credential_scope IS DISTINCT FROM OLD.credential_scope THEN
                RAISE EXCEPTION 'Hosted payment credential scope is immutable';
            END IF;
            RETURN NEW;
        END;
        $$
        """)
    op.execute("""
        CREATE TRIGGER trg_payment_credential_scope
        BEFORE UPDATE OF credential_scope ON payments
        FOR EACH ROW EXECUTE FUNCTION protect_hosted_scope()
        """)


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT 1 FROM payments WHERE credential_scope IS NOT NULL LIMIT 1"))
        .scalar()
    ):
        raise RuntimeError("Hosted payment scope must be preserved. Disable the feature instead.")
    op.execute("DROP TRIGGER trg_payment_credential_scope ON payments")
    op.execute("DROP FUNCTION protect_hosted_scope()")
    op.drop_constraint("ck_payments_hosted_credential_scope", "payments", type_="check")
    op.drop_column("payments", "credential_scope")
