"""Add scoped merchant work, audit events and statement imports."""

import sqlalchemy as sa

from alembic import op

revision = "0026_caro_workspace"
down_revision = "0025_incident_routing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    def scope():
        return (
            sa.Column(
                "source_binding_id",
                sa.String(64),
                sa.ForeignKey("commerce_source_bindings.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("world_epoch", sa.Integer(), nullable=False),
        )

    op.create_table(
        "merchant_work_items",
        sa.Column("id", sa.String(64), primary_key=True),
        *scope(),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("target_ref", sa.String(64), nullable=False),
        sa.Column(
            "anomaly_id",
            sa.String(64),
            sa.ForeignKey("anomaly_observations.id", ondelete="CASCADE"),
        ),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_merchant_work_scope",
        "merchant_work_items",
        ["source_binding_id", "world_epoch", "state"],
    )
    op.create_table(
        "merchant_work_events",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "work_id",
            sa.String(64),
            sa.ForeignKey("merchant_work_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("actor_session", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("previous", sa.String(32), nullable=False),
        sa.Column("current", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("work_id", "version"),
    )
    op.create_table(
        "settlement_imports",
        sa.Column("id", sa.String(64), primary_key=True),
        *scope(),
        sa.Column("statement_ref", sa.String(64), nullable=False),
        sa.Column("batch_ref", sa.String(64), nullable=False),
        sa.Column("source_kind", sa.String(48), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("actor_session", sa.String(64), nullable=False),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_binding_id", "world_epoch", "statement_ref"),
    )
    op.create_index(
        "ix_settlement_import_batch",
        "settlement_imports",
        ["source_binding_id", "world_epoch", "batch_ref"],
    )


def downgrade() -> None:
    op.drop_table("settlement_imports")
    op.drop_table("merchant_work_events")
    op.drop_table("merchant_work_items")
