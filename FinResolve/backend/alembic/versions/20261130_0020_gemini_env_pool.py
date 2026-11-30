"""Allow a local Gemini pool to report unknown provider limits."""

import sqlalchemy as sa
from alembic import op

revision = "0020_gemini_env_pool"
down_revision = "0019_gemini_gateway"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("gemini_limits", "provider_rpm", existing_type=sa.Integer(), nullable=True)
    op.alter_column("gemini_limits", "provider_tpm", existing_type=sa.BigInteger(), nullable=True)


def downgrade() -> None:
    op.execute("UPDATE gemini_limits SET provider_rpm = rpm WHERE provider_rpm IS NULL")
    op.execute("UPDATE gemini_limits SET provider_tpm = tpm WHERE provider_tpm IS NULL")
    op.alter_column("gemini_limits", "provider_tpm", existing_type=sa.BigInteger(), nullable=False)
    op.alter_column("gemini_limits", "provider_rpm", existing_type=sa.Integer(), nullable=False)
