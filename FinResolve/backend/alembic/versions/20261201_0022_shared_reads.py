"""Shared read attempts and consumer links."""

import sqlalchemy as sa

from alembic import op

revision = "0022"
down_revision = "0021_gemini_durable_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shared_read_attempts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "session_id",
            sa.String(64),
            sa.ForeignKey("demo_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("subject_key", sa.String(64), nullable=False),
        sa.Column("read_key", sa.String(64), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("result_json", sa.JSON()),
    )
    for name in ("session_id", "subject_key", "read_key"):
        op.create_index(f"ix_shared_read_attempts_{name}", "shared_read_attempts", [name])
    op.create_table(
        "shared_read_consumers",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "case_id", sa.String(64), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("subject_key", sa.String(64), nullable=False),
        sa.Column("run_id", sa.String(96), nullable=False),
        sa.Column(
            "attempt_id",
            sa.String(64),
            sa.ForeignKey("shared_read_attempts.id", ondelete="SET NULL"),
        ),
        sa.Column("use_kind", sa.String(32), nullable=False),
    )
    for name in ("case_id", "subject_key"):
        op.create_index(f"ix_shared_read_consumers_{name}", "shared_read_consumers", [name])

    op.create_table(
        "shared_read_refreshes",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "case_id", sa.String(64), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("scope_digest", sa.String(64), nullable=False),
        sa.Column("args_digest", sa.String(64), nullable=False),
        sa.Column("required_version", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_shared_read_refreshes_case_id", "shared_read_refreshes", ["case_id"])


def downgrade() -> None:
    op.drop_table("shared_read_refreshes")
    op.drop_table("shared_read_consumers")
    op.drop_table("shared_read_attempts")
