"""Durable grant and audit tables for service-owned store workspaces."""

from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MerchantWorkspace(Base):
    __tablename__ = "merchant_workspaces"
    __table_args__ = (
        UniqueConstraint("merchant_id", "commerce_session_id", name="uq_merchant_workspace_scope"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    merchant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    commerce_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    binding_id: Mapped[str] = mapped_column(
        ForeignKey("commerce_source_bindings.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")


class MerchantWorkspaceAudit(Base):
    __tablename__ = "merchant_workspace_audit"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("merchant_workspaces.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    operation: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_account: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_session: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_operator: Mapped[str] = mapped_column(String(64), nullable=False)
    target: Mapped[str] = mapped_column(String(64), nullable=False)
    scope_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_version: Mapped[int] = mapped_column(Integer, nullable=False)
    new_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
