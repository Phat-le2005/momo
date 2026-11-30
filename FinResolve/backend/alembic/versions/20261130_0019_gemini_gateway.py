"""Gemini account pool, shared quota admission and usage ledger."""

from alembic import op
import sqlalchemy as sa

revision = "0019_gemini_gateway"
down_revision = "0018_agent_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gemini_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("project", sa.String(24), nullable=False),
        sa.Column("key_resource", sa.String(180), nullable=False, unique=True),
        sa.Column("ciphertext", sa.String(1024)),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("failover", sa.Boolean(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("models", sa.JSON(), nullable=False),
        sa.Column("checked_at", sa.Float(), nullable=False),
        sa.Column("health", sa.String(32), nullable=False),
    )
    op.create_index("ix_gemini_accounts_project", "gemini_accounts", ["project"])
    op.create_table(
        "gemini_limits",
        sa.Column("project", sa.String(24), primary_key=True),
        sa.Column("model", sa.String(100), primary_key=True),
        sa.Column("provider_rpm", sa.Integer(), nullable=False),
        sa.Column("provider_tpm", sa.BigInteger(), nullable=False),
        sa.Column("provider_rpd", sa.Integer()),
        sa.Column("rpm", sa.Integer(), nullable=False),
        sa.Column("tpm", sa.BigInteger(), nullable=False),
        sa.Column("rpd", sa.Integer(), nullable=False),
        sa.Column("tasks", sa.JSON(), nullable=False),
        sa.Column("max_difficulty", sa.Integer(), nullable=False),
        sa.Column("evidence_ref", sa.String(120), nullable=False),
        sa.Column("observed_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("cooldown_until", sa.Float(), nullable=False),
        sa.Column("cooldown_reason", sa.String(32)),
        sa.Column("input_rate", sa.Numeric(14, 6)),
        sa.Column("cached_rate", sa.Numeric(14, 6)),
        sa.Column("output_rate", sa.Numeric(14, 6)),
    )
    op.create_table(
        "gemini_attempts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("project", sa.String(24), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("task", sa.String(24), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("queued_at", sa.Float(), nullable=False),
        sa.Column("deadline", sa.Float(), nullable=False),
        sa.Column("started_at", sa.Float()),
        sa.Column("reserved_input", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("cached_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("thinking_tokens", sa.Integer()),
        sa.Column("total_tokens", sa.Integer()),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("provider_status", sa.Integer()),
        sa.Column("error", sa.String(32)),
        sa.Column("paid_estimate_usd", sa.Numeric(20, 10)),
    )
    op.create_index("ix_gemini_attempts_account_id", "gemini_attempts", ["account_id"])
    op.create_index("ix_gemini_attempts_started_at", "gemini_attempts", ["started_at"])
    op.create_index(
        "ix_gemini_attempt_window", "gemini_attempts", ["project", "kind", "model", "started_at"]
    )
    op.create_index(
        "ix_gemini_attempt_queue", "gemini_attempts", ["project", "model", "status", "queued_at"]
    )
    op.create_table(
        "gemini_billing",
        sa.Column("project", sa.String(24), primary_key=True),
        sa.Column("invoice_month", sa.Date(), primary_key=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("net_cost", sa.Numeric(20, 6), nullable=False),
        sa.Column("evidence_ref", sa.String(120), nullable=False),
        sa.Column("imported_at", sa.Float(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("gemini_billing")
    op.drop_table("gemini_attempts")
    op.drop_table("gemini_limits")
    op.drop_table("gemini_accounts")
