"""Merchant work and immutable settlement evidence; no payment ledger writes."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MerchantWorkItem(Base):
    __tablename__ = "merchant_work_items"
    __table_args__ = (Index("ix_merchant_work_scope", "source_binding_id", "world_epoch", "state"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_binding_id: Mapped[str] = mapped_column(
        ForeignKey("commerce_source_bindings.id", ondelete="CASCADE")
    )
    world_epoch: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(40))
    state: Mapped[str] = mapped_column(String(32))
    version: Mapped[int] = mapped_column(Integer, default=1)
    target_ref: Mapped[str] = mapped_column(String(64))
    anomaly_id: Mapped[str | None] = mapped_column(
        ForeignKey("anomaly_observations.id", ondelete="CASCADE")
    )
    priority: Mapped[int] = mapped_column(Integer)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    details: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class MerchantWorkEvent(Base):
    __tablename__ = "merchant_work_events"
    __table_args__ = (UniqueConstraint("work_id", "version"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    work_id: Mapped[str] = mapped_column(ForeignKey("merchant_work_items.id", ondelete="CASCADE"))
    actor_session: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    previous: Mapped[str] = mapped_column(String(32))
    current: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class SettlementImport(Base):
    __tablename__ = "settlement_imports"
    __table_args__ = (
        UniqueConstraint("source_binding_id", "world_epoch", "statement_ref"),
        Index("ix_settlement_import_batch", "source_binding_id", "world_epoch", "batch_ref"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_binding_id: Mapped[str] = mapped_column(
        ForeignKey("commerce_source_bindings.id", ondelete="CASCADE")
    )
    world_epoch: Mapped[int] = mapped_column(Integer)
    statement_ref: Mapped[str] = mapped_column(String(64))
    batch_ref: Mapped[str] = mapped_column(String(64))
    source_kind: Mapped[str] = mapped_column(String(48))
    content_hash: Mapped[str] = mapped_column(String(64))
    actor_session: Mapped[str] = mapped_column(String(64))
    document: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
