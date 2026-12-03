"""Store service ownership, durable grant and non-financial audit.

Revision ID: 0029_product_workspace
Revises: 0028_caro_gemini_merge
"""

import sqlalchemy as sa
from alembic import op

revision = "0029_product_workspace"
down_revision = "0028_caro_gemini_merge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "demo_sessions",
        sa.Column("managed_workspace", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "merchant_workspaces",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("merchant_id", sa.String(64), nullable=False),
        sa.Column("commerce_session_id", sa.String(64), nullable=False),
        sa.Column(
            "binding_id",
            sa.String(64),
            sa.ForeignKey("commerce_source_bindings.id", ondelete="RESTRICT"),
            unique=True,
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.UniqueConstraint(
            "merchant_id", "commerce_session_id", name="uq_merchant_workspace_scope"
        ),
    )
    op.create_table(
        "merchant_workspace_audit",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("merchant_workspaces.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("operation", sa.String(24), nullable=False),
        sa.Column("actor_account", sa.String(64), nullable=False),
        sa.Column("actor_session", sa.String(64), nullable=False),
        sa.Column("actor_operator", sa.String(64), nullable=False),
        sa.Column("target", sa.String(64), nullable=False),
        sa.Column("scope_revision", sa.Integer(), nullable=False),
        sa.Column("previous_version", sa.Integer(), nullable=False),
        sa.Column("new_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_merchant_workspace_audit_workspace_id", "merchant_workspace_audit", ["workspace_id"]
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT EXISTS (SELECT 1 FROM demo_sessions WHERE managed_workspace)"))
        .scalar()
    ):
        raise RuntimeError(
            "Managed workspace history exists. Use feature-off rollback on the upgraded schema."
        )
    op.drop_table("merchant_workspace_audit")
    op.drop_table("merchant_workspaces")
    op.drop_column("demo_sessions", "managed_workspace")
