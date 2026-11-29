"""Stable read-model cursors for mixed Agent trace sources.

Revision ID: 0017_agent_console_cursor
Revises: 0016_proposal_provenance
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_agent_console_cursor"
down_revision: str | None = "0016_proposal_provenance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_console_event_index",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("world_epoch", sa.Integer(), nullable=False),
        sa.Column("event_key", sa.String(160), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["demo_sessions.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "session_id", "world_epoch", "event_key", name="uq_console_event_source"
        ),
    )
    op.create_index(
        "ix_agent_console_event_index_session_id", "agent_console_event_index", ["session_id"]
    )


def downgrade() -> None:
    op.drop_table("agent_console_event_index")
