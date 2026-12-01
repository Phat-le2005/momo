"""Specialized Finance Agent schemas extending AgentInvestigationResult (Prompt 17.2 Section 23)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai_core.agents.schemas import AgentInvestigationResult, FindingVerificationStatus


class FinancialDiagnosisType(StrEnum):
    PAYMENT_SYNC_MISMATCH = "PAYMENT_SYNC_MISMATCH"
    PAYMENT_NOT_CONFIRMED = "PAYMENT_NOT_CONFIRMED"
    PAYMENT_AMOUNT_MISMATCH = "PAYMENT_AMOUNT_MISMATCH"
    PAYMENT_ORDER_LINK_MISMATCH = "PAYMENT_ORDER_LINK_MISMATCH"
    LATE_PAYMENT_AFTER_CANCELLATION = "LATE_PAYMENT_AFTER_CANCELLATION"
    DUPLICATE_PAYMENT_SUSPECTED = "DUPLICATE_PAYMENT_SUSPECTED"
    REFUND_PENDING = "REFUND_PENDING"
    REFUND_UNKNOWN_OUTCOME = "REFUND_UNKNOWN_OUTCOME"
    REFUND_ALREADY_COMPLETED = "REFUND_ALREADY_COMPLETED"
    REFUND_AMOUNT_CONFLICT = "REFUND_AMOUNT_CONFLICT"
    REFUND_LIMIT_REACHED = "REFUND_LIMIT_REACHED"
    AMBIGUOUS_PAYMENT = "AMBIGUOUS_PAYMENT"
    INSUFFICIENT_FINANCIAL_EVIDENCE = "INSUFFICIENT_FINANCIAL_EVIDENCE"
    CAPABILITY_GAP = "CAPABILITY_GAP"
    NO_FINANCIAL_ANOMALY = "NO_FINANCIAL_ANOMALY"
    OTHER_FINANCIAL_ANOMALY = "OTHER_FINANCIAL_ANOMALY"


class FinancialDiagnosis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diagnosis_type: FinancialDiagnosisType
    explanation: str = Field(..., min_length=3, max_length=1200)
    affected_entity_ids: dict[str, str] = Field(default_factory=dict)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    verification_status: FindingVerificationStatus = FindingVerificationStatus.UNKNOWN


class VerifiedFinancialFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_type: Literal["ORDER", "PAYMENT", "REFUND", "PAYMENT_CANDIDATES", "POLICY"]
    entity_id: str
    status: str
    amount_minor: int | None = None
    currency: str | None = None
    source: str
    evidence_id: str
    data_version: int | None = None


class FinancialReconciliationSummary(BaseModel):
    """Deterministic integer-minor-unit reconciliation result (never uses float, never fakes 0)."""

    model_config = ConfigDict(extra="forbid")

    currency: str | None = None
    order_amount_minor: int | None = None
    confirmed_paid_amount_minor: int | None = None
    completed_refund_amount_minor: int | None = None
    pending_refund_amount_minor: int | None = None
    unknown_refund_amount_minor: int | None = None
    blocked_due_to_uncertainty_minor: int | None = None
    remaining_refundable_amount_minor: int | None = None
    payment_order_linked: bool | None = None
    merchant_consistent: bool | None = None
    currency_consistent: bool | None = None
    amount_consistent: bool | None = None
    ambiguous_candidate_count: int = 0
    duplicate_payment_suspected: bool = False
    completeness_status: Literal["COMPLETE", "PARTIAL", "UNKNOWN", "INCOMPLETE"] = "INCOMPLETE"
    evidence_references: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)


class FinanceInvestigationResult(AgentInvestigationResult):
    """Structured financial investigation output contract (Prompt 17.2 Section 23)."""

    financial_diagnosis: FinancialDiagnosis
    affected_orders: list[str] = Field(default_factory=list)
    affected_payments: list[str] = Field(default_factory=list)
    affected_refunds: list[str] = Field(default_factory=list)
    verified_financial_facts: list[VerifiedFinancialFact] = Field(default_factory=list)
    reconciliation: FinancialReconciliationSummary = Field(
        default_factory=FinancialReconciliationSummary
    )
    unknown_financial_states: list[str] = Field(default_factory=list)
    policy_considerations: list[str] = Field(default_factory=list)
    financial_risk_indicators: list[str] = Field(default_factory=list)
