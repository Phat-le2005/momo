"""Join the Incident and Gemini heads and persist manual credential binding."""

import sqlalchemy as sa

from alembic import op

revision = "0026_gemini_manual_project"
down_revision = ("0025_incident_routing", "0025_gemini_routing")
branch_labels = None
depends_on = None

PROJECT_TABLES = ("gemini_accounts", "gemini_limits", "gemini_attempts", "gemini_billing")


def upgrade() -> None:
    for table in PROJECT_TABLES:
        op.alter_column(table, "project", existing_type=sa.String(24), type_=sa.String(30))
    op.add_column(
        "gemini_accounts",
        sa.Column("project_binding", sa.String(16), nullable=False, server_default="GOOGLE_IAM"),
    )
    op.add_column(
        "gemini_accounts", sa.Column("credential_fingerprint", sa.String(64), nullable=True)
    )
    op.create_unique_constraint(
        "uq_gemini_account_credential", "gemini_accounts", ["credential_fingerprint"]
    )


def downgrade() -> None:
    connection = op.get_bind()
    for table in PROJECT_TABLES:
        # The table names are fixed above; keep old project IDs and audit rows intact.
        if connection.scalar(sa.text(f"SELECT 1 FROM {table} WHERE length(project) > 24 LIMIT 1")):
            raise RuntimeError("Keep the wider schema while long Gemini project IDs exist")
    if connection.scalar(
        sa.text("SELECT 1 FROM gemini_accounts WHERE project_binding = 'MANUAL' LIMIT 1")
    ):
        raise RuntimeError("Keep the manual binding provenance while such accounts exist")
    op.drop_constraint("uq_gemini_account_credential", "gemini_accounts", type_="unique")
    op.drop_column("gemini_accounts", "credential_fingerprint")
    op.drop_column("gemini_accounts", "project_binding")
    for table in PROJECT_TABLES:
        op.alter_column(table, "project", existing_type=sa.String(30), type_=sa.String(24))
