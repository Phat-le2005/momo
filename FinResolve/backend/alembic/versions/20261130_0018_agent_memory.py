"""Versioned agent checkpoints and verified experience provenance."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_agent_memory"
down_revision: str | None = "0017_agent_console_cursor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_memory_runs",
        sa.Column("session_id", sa.String(64), primary_key=True),
        sa.Column("case_id", sa.String(64), primary_key=True),
        sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column("world_epoch", sa.Integer(), nullable=False),
        sa.Column("input_revision", sa.String(64), nullable=False),
        sa.Column("execution_mode", sa.String(16), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("entries", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["demo_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="CASCADE"),
    )
    with op.batch_alter_table("incident_experiences") as table:
        table.add_column(sa.Column("proof_ref", sa.String(64), nullable=True))
        table.add_column(sa.Column("proof_version", sa.Integer(), nullable=True))
        table.add_column(sa.Column("incident_type", sa.String(64), nullable=True))
        table.add_column(sa.Column("source_mode", sa.String(32), nullable=True))
        table.add_column(sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True))
        table.create_unique_constraint("uq_incident_experiences_proof_ref", ["proof_ref"])
        table.create_index(
            "ix_verified_experience_scope",
            ["session_id", "merchant_id", "source_mode", "incident_type"],
        )


def downgrade() -> None:
    with op.batch_alter_table("incident_experiences") as table:
        table.drop_index("ix_verified_experience_scope")
        table.drop_constraint("uq_incident_experiences_proof_ref", type_="unique")
        for name in ("invalidated_at", "source_mode", "incident_type", "proof_version", "proof_ref"):
            table.drop_column(name)
    op.drop_table("agent_memory_runs")
