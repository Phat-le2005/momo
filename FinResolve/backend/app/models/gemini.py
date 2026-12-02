"""Shared gateway configuration and per-attempt usage. No prompt bodies are persisted."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    Float,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GeminiAccount(Base):
    __tablename__ = "gemini_accounts"
    __table_args__ = (
        UniqueConstraint("credential_fingerprint", name="uq_gemini_account_credential"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    label: Mapped[str] = mapped_column(String(64))
    project: Mapped[str] = mapped_column(String(30), index=True)
    project_binding: Mapped[str] = mapped_column(String(16), server_default="GOOGLE_IAM")
    key_resource: Mapped[str] = mapped_column(String(180), unique=True)
    credential_fingerprint: Mapped[str | None] = mapped_column(String(64))
    ciphertext: Mapped[str | None] = mapped_column(String(1024), nullable=True, deferred=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    failover: Mapped[bool] = mapped_column(Boolean)
    priority: Mapped[int] = mapped_column(Integer)
    models: Mapped[list[str]] = mapped_column(JSON)
    model_catalog: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    checked_at: Mapped[float] = mapped_column(Float)
    health: Mapped[str] = mapped_column(String(32))


class GeminiLimit(Base):
    __tablename__ = "gemini_limits"

    project: Mapped[str] = mapped_column(String(30), primary_key=True)
    model: Mapped[str] = mapped_column(String(100), primary_key=True)
    provider_rpm: Mapped[int | None] = mapped_column(Integer)
    provider_tpm: Mapped[int | None] = mapped_column(BigInteger)
    provider_rpd: Mapped[int | None] = mapped_column(Integer)
    rpm: Mapped[int] = mapped_column(Integer)
    tpm: Mapped[int] = mapped_column(BigInteger)
    rpd: Mapped[int] = mapped_column(Integer)
    tasks: Mapped[list[str]] = mapped_column(JSON)
    max_difficulty: Mapped[int] = mapped_column(Integer)
    evidence_ref: Mapped[str] = mapped_column(String(120))
    observed_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float)
    cooldown_until: Mapped[float] = mapped_column(Float)
    cooldown_reason: Mapped[str | None] = mapped_column(String(32))
    input_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))
    cached_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))
    output_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))


class GeminiAttempt(Base):
    __tablename__ = "gemini_attempts"
    __table_args__ = (
        Index("ix_gemini_attempt_window", "project", "kind", "model", "started_at"),
        Index("ix_gemini_attempt_queue", "project", "model", "status", "queued_at"),
        Index("ix_gemini_attempt_case", "budget_session_id", "budget_case_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), index=True)
    project: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(100))
    task: Mapped[str] = mapped_column(String(24))
    kind: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(16))
    queued_at: Mapped[float] = mapped_column(Float)
    deadline: Mapped[float] = mapped_column(Float)
    started_at: Mapped[float | None] = mapped_column(Float, index=True)
    reserved_input: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    cached_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    thinking_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    provider_status: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(32))
    paid_estimate_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    logical_turn_id: Mapped[str | None] = mapped_column(String(36))
    budget_session_id: Mapped[str | None] = mapped_column(String(64), index=True)
    budget_subject: Mapped[str | None] = mapped_column(String(128), index=True)
    budget_task_id: Mapped[str | None] = mapped_column(String(64), index=True)
    budget_case_id: Mapped[str | None] = mapped_column(String(64))
    agent_id: Mapped[str | None] = mapped_column(String(64))
    budget_epoch: Mapped[int | None] = mapped_column(Integer)
    job_id: Mapped[str | None] = mapped_column(String(64))
    reserved_output: Mapped[int | None] = mapped_column(Integer)
    accounted_input: Mapped[int | None] = mapped_column(Integer)
    accounted_output: Mapped[int | None] = mapped_column(Integer)
    accounted_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    price_snapshot: Mapped[dict[str, str | None] | None] = mapped_column(JSON)
    outcome_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class GeminiBilling(Base):
    __tablename__ = "gemini_billing"

    project: Mapped[str] = mapped_column(String(30), primary_key=True)
    invoice_month: Mapped[date] = mapped_column(Date, primary_key=True)
    currency: Mapped[str] = mapped_column(String(3))
    net_cost: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    evidence_ref: Mapped[str] = mapped_column(String(120))
    imported_at: Mapped[float] = mapped_column(Float)
