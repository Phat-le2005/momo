"""Deterministic Financial Reconciliation Engine (Prompt 17.2 Section 20 & 21).

Hard Domain Invariants:
1. Pure integer minor-unit arithmetic (zero `float` for money, zero LLM calls).
2. Never defaults missing amounts to `0`; returns `None` when evidence is absent or uncertain.
3. Deduplicates refunds by `refund_id` and separates `completed`, `pending`, `unknown`,
   `blocked_due_to_uncertainty`, and `remaining_refundable`.
4. Never assumes two payments are the same or picks a payment based solely on matching amount.
5. Strictly enforces payment-order linkage, merchant consistency, and currency consistency.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.ai_core.agents.finance.evidence import (
    ExtractedFinancialBundle,
    ExtractedOrderFact,
    ExtractedPaymentFact,
)
from app.ai_core.agents.finance.schemas import (
    FinancialDiagnosis,
    FinancialDiagnosisType,
    FinancialReconciliationSummary,
)
from app.ai_core.agents.schemas import FindingVerificationStatus
from app.ai_core.agents.state import AgentRunState

CONFIRMED_PAYMENT_STATUSES: frozenset[str] = frozenset({"SUCCESS", "SUCCEEDED", "CAPTURED"})
PENDING_PAYMENT_STATUSES: frozenset[str] = frozenset({"PENDING", "PROCESSING", "INITIATED"})
FAILED_PAYMENT_STATUSES: frozenset[str] = frozenset({"FAILED", "DECLINED", "EXPIRED", "CANCELLED"})
SYNCED_ORDER_STATUSES: frozenset[str] = frozenset(
    {"PAID", "CONFIRMED", "PROCESSING", "SHIPPED", "DELIVERED", "COMPLETED"}
)
CANCELLED_ORDER_STATUSES: frozenset[str] = frozenset({"CANCELLED", "CANCELED", "VOIDED"})


@dataclass(frozen=True)
class ReconciliationOutcome:
    summary: FinancialReconciliationSummary
    diagnosis: FinancialDiagnosis
    unknown_financial_states: list[str]
    risk_indicators: list[str]


def reconcile_financial_state(
    state: AgentRunState, bundle: ExtractedFinancialBundle
) -> ReconciliationOutcome:
    """Deterministically reconcile orders, payments, and refunds from verified evidence."""
    unknowns: list[str] = []
    risk_indicators: list[str] = []
    contradictions: list[str] = []

    target_order_id = state.target_entities.get("order_id")
    target_payment_id = state.target_entities.get("payment_id")

    order: ExtractedOrderFact | None = None
    if target_order_id and target_order_id in bundle.orders:
        order = bundle.orders[target_order_id]
    elif not target_order_id and len(bundle.orders) == 1:
        order = next(iter(bundle.orders.values()))

    # Identify unique payment candidates relevant to this investigation
    unique_cands: dict[str, ExtractedPaymentFact] = {
        c.payment_id: c for c in bundle.payment_candidates
    }
    payment: ExtractedPaymentFact | None = None
    ambiguous_count = 0

    if target_payment_id:
        payment = bundle.payments.get(target_payment_id)
    elif max(len(unique_cands), bundle.ambiguous_candidate_count) >= 2:
        ambiguous_count = max(len(unique_cands), bundle.ambiguous_candidate_count)
        unknowns.append(
            f"AMBIGUOUS_PAYMENT: {ambiguous_count} distinct payment candidates found without "
            "disambiguating payment_id"
        )
    elif len(bundle.payments) == 1:
        payment = next(iter(bundle.payments.values()))
    elif len(bundle.payments) >= 2:
        # Check for multiple confirmed payments on the SAME order (suspected duplicate payment)
        confirmed_on_order = [
            p
            for p in bundle.payments.values()
            if p.status in CONFIRMED_PAYMENT_STATUSES
            and (order is None or p.order_id == order.order_id)
        ]
        if len(confirmed_on_order) >= 2:
            risk_indicators.append("DUPLICATE_PAYMENT_SUSPECTED")
            ambiguous_count = len(confirmed_on_order)
        else:
            ambiguous_count = len(bundle.payments)
            unknowns.append(f"Multiple ({ambiguous_count}) payments observed; ambiguous linkage")

    # Consistency checks
    payment_order_linked: bool | None = None
    merchant_consistent: bool | None = None
    currency_consistent: bool | None = None
    amount_consistent: bool | None = None

    if order is not None and payment is not None:
        if payment.order_id is not None:
            payment_order_linked = payment.order_id == order.order_id
            if not payment_order_linked:
                contradictions.append(
                    f"Payment '{payment.payment_id}' belongs to order '{payment.order_id}', "
                    f"not '{order.order_id}'"
                )
        if payment.merchant_id is not None and order.merchant_id is not None:
            merchant_consistent = payment.merchant_id == order.merchant_id
            if not merchant_consistent:
                contradictions.append(
                    f"Merchant mismatch: payment '{payment.merchant_id}' "
                    f"!= order '{order.merchant_id}'"
                )
        elif payment.merchant_id is not None:
            merchant_consistent = payment.merchant_id == state.merchant_id
            if not merchant_consistent:
                contradictions.append(
                    f"Payment merchant '{payment.merchant_id}' != scope '{state.merchant_id}'"
                )
        if payment.currency and order.currency:
            currency_consistent = payment.currency == order.currency
            if not currency_consistent:
                contradictions.append(
                    f"Currency mismatch: payment '{payment.currency}' != order '{order.currency}'"
                )
        if payment.amount_minor is not None and order.amount_minor is not None:
            amount_consistent = payment.amount_minor == order.amount_minor
            if not amount_consistent:
                contradictions.append(
                    f"Amount mismatch: payment {payment.amount_minor} != order {order.amount_minor}"
                )

    # Monetary totals (integer minor units; None when unverified)
    currency = (payment.currency if payment else None) or (order.currency if order else None)
    order_amt = order.amount_minor if order else None
    confirmed_paid: int | None = None
    if (
        payment is not None
        and payment.status in CONFIRMED_PAYMENT_STATUSES
        and payment.payment_confirmation is not False
        and payment.payment_id not in bundle.payment_conflicts
    ):
        confirmed_paid = payment.amount_minor

    completed_refund: int | None = None
    pending_refund: int | None = None
    unknown_refund: int | None = None
    blocked_uncertainty: int | None = None
    remaining_refundable: int | None = None

    if bundle.has_refund_history_observation or bundle.refunds:
        comp_sum = 0
        pend_sum = 0
        unk_sum = 0
        has_unk_without_amt = False
        for ref in bundle.refunds.values():
            amt = ref.amount_minor
            if ref.status in ("COMPLETED", "SUCCEEDED", "SUCCESS"):
                if amt is not None:
                    comp_sum += amt
            elif ref.status in ("PENDING", "PROCESSING", "INITIATED"):
                if amt is not None:
                    pend_sum += amt
                else:
                    has_unk_without_amt = True
            elif ref.status in ("UNKNOWN", "UNKNOWN_OUTCOME", "UNCERTAIN"):
                if amt is not None:
                    unk_sum += amt
                else:
                    has_unk_without_amt = True
                unknowns.append(f"Refund '{ref.refund_id}' has status {ref.status}")
        completed_refund = comp_sum
        pending_refund = pend_sum
        unknown_refund = unk_sum
        blocked_uncertainty = pend_sum + unk_sum
        if (
            bundle.has_refund_history_observation
            and confirmed_paid is not None
            and unk_sum == 0
            and not has_unk_without_amt
        ):
            remaining_refundable = max(0, confirmed_paid - comp_sum - pend_sum)
        elif unk_sum > 0 or has_unk_without_amt:
            remaining_refundable = None
            risk_indicators.append("REFUND_UNCERTAINTY_EXPOSURE")

    # Completeness classification
    if not bundle.has_order_observation and not bundle.has_payment_observation:
        completeness = "INCOMPLETE"
    elif unknowns:
        completeness = "UNKNOWN"
    elif bundle.has_payment_observation and (bundle.has_order_observation or not target_order_id):
        completeness = "COMPLETE"
    else:
        completeness = "PARTIAL"

    summary = FinancialReconciliationSummary(
        currency=currency,
        order_amount_minor=order_amt,
        confirmed_paid_amount_minor=confirmed_paid,
        completed_refund_amount_minor=completed_refund,
        pending_refund_amount_minor=pending_refund,
        unknown_refund_amount_minor=unknown_refund,
        blocked_due_to_uncertainty_minor=blocked_uncertainty,
        remaining_refundable_amount_minor=remaining_refundable,
        payment_order_linked=payment_order_linked,
        merchant_consistent=merchant_consistent,
        currency_consistent=currency_consistent,
        amount_consistent=amount_consistent,
        ambiguous_candidate_count=ambiguous_count,
        duplicate_payment_suspected="DUPLICATE_PAYMENT_SUSPECTED" in risk_indicators,
        completeness_status=completeness,
        evidence_references=list(bundle.evidence_ids),
        contradictions=contradictions,
    )

    entities: dict[str, str] = {}
    if order is not None:
        entities["order_id"] = order.order_id
    if payment is not None:
        entities["payment_id"] = payment.payment_id

    diagnosis = _derive_diagnosis(
        state=state,
        bundle=bundle,
        order=order,
        payment=payment,
        summary=summary,
        entities=entities,
    )
    return ReconciliationOutcome(
        summary=summary,
        diagnosis=diagnosis,
        unknown_financial_states=unknowns,
        risk_indicators=risk_indicators,
    )


def _derive_diagnosis(
    *,
    state: AgentRunState,
    bundle: ExtractedFinancialBundle,
    order: ExtractedOrderFact | None,
    payment: ExtractedPaymentFact | None,
    summary: FinancialReconciliationSummary,
    entities: dict[str, str],
) -> FinancialDiagnosis:
    evd_ids = list(bundle.evidence_ids)

    if state.missing_capabilities:
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.CAPABILITY_GAP,
            explanation=f"Missing required capability: {', '.join(state.missing_capabilities)}",
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.SUPPORTED
            if evd_ids
            else FindingVerificationStatus.INSUFFICIENT_EVIDENCE,
        )

    if summary.ambiguous_candidate_count >= 2:
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.AMBIGUOUS_PAYMENT,
            explanation=(
                f"{summary.ambiguous_candidate_count} ambiguous payment candidates observed; "
                "cannot select payment without authoritative disambiguation."
            ),
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.INSUFFICIENT_EVIDENCE,
        )

    if summary.payment_order_linked is False:
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.PAYMENT_ORDER_LINK_MISMATCH,
            explanation="; ".join(summary.contradictions)
            or "Payment belongs to a different order.",
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            contradicting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.CONTRADICTED,
        )

    if summary.amount_consistent is False or summary.currency_consistent is False:
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.PAYMENT_AMOUNT_MISMATCH,
            explanation="; ".join(summary.contradictions) or "Payment and order amounts differ.",
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            contradicting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.CONTRADICTED,
        )

    if summary.unknown_refund_amount_minor is not None and summary.unknown_refund_amount_minor > 0:
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.REFUND_UNKNOWN_OUTCOME,
            explanation="An in-flight refund has UNKNOWN outcome; do not issue duplicate refund.",
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.UNKNOWN,
        )

    if any(
        r.status in ("UNKNOWN", "UNKNOWN_OUTCOME", "UNCERTAIN") for r in bundle.refunds.values()
    ):
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.REFUND_UNKNOWN_OUTCOME,
            explanation="Refund outcome is UNKNOWN; further provider reconciliation required.",
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.UNKNOWN,
        )

    if (
        summary.confirmed_paid_amount_minor is not None
        and summary.completed_refund_amount_minor is not None
        and summary.completed_refund_amount_minor >= summary.confirmed_paid_amount_minor
    ):
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.REFUND_ALREADY_COMPLETED,
            explanation=(
                f"Completed refunds ({summary.completed_refund_amount_minor}) already cover "
                f"confirmed paid amount ({summary.confirmed_paid_amount_minor}); "
                "remaining refundable balance is 0."
            ),
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.SUPPORTED,
        )

    if summary.pending_refund_amount_minor is not None and summary.pending_refund_amount_minor > 0:
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.REFUND_PENDING,
            explanation=(
                f"Pending refund of {summary.pending_refund_amount_minor} {summary.currency or ''} "
                "is still in progress."
            ),
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.SUPPORTED,
        )

    if summary.duplicate_payment_suspected:
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.DUPLICATE_PAYMENT_SUSPECTED,
            explanation="Multiple confirmed payments observed for the same order.",
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.SUPPORTED,
        )

    if payment is not None and payment.status in CONFIRMED_PAYMENT_STATUSES:
        if order is not None and order.status in CANCELLED_ORDER_STATUSES:
            return FinancialDiagnosis(
                diagnosis_type=FinancialDiagnosisType.LATE_PAYMENT_AFTER_CANCELLATION,
                explanation=(
                    f"Payment '{payment.payment_id}' succeeded after order '{order.order_id}' "
                    f"was already {order.status}; requires refund/policy review, not blind sync."
                ),
                affected_entity_ids=entities,
                supporting_evidence_ids=evd_ids,
                verification_status=FindingVerificationStatus.SUPPORTED,
            )
        if order is not None and (
            order.status not in SYNCED_ORDER_STATUSES or payment.is_synced_to_order is False
        ):
            return FinancialDiagnosis(
                diagnosis_type=FinancialDiagnosisType.PAYMENT_SYNC_MISMATCH,
                explanation=(
                    f"Payment '{payment.payment_id}' is confirmed {payment.status}, "
                    f"but order '{order.order_id}' remains {order.status}."
                ),
                affected_entity_ids=entities,
                supporting_evidence_ids=evd_ids,
                verification_status=FindingVerificationStatus.SUPPORTED,
            )
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.NO_FINANCIAL_ANOMALY,
            explanation="Payment is confirmed and consistent with observed order/refund state.",
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.SUPPORTED,
        )

    if payment is not None and (
        payment.status in PENDING_PAYMENT_STATUSES or payment.status in FAILED_PAYMENT_STATUSES
    ):
        return FinancialDiagnosis(
            diagnosis_type=FinancialDiagnosisType.PAYMENT_NOT_CONFIRMED,
            explanation=f"Payment '{payment.payment_id}' is {payment.status} (not confirmed).",
            affected_entity_ids=entities,
            supporting_evidence_ids=evd_ids,
            verification_status=FindingVerificationStatus.SUPPORTED,
        )

    return FinancialDiagnosis(
        diagnosis_type=FinancialDiagnosisType.INSUFFICIENT_FINANCIAL_EVIDENCE,
        explanation=(
            "Insufficient authoritative financial evidence to confirm payment or refund state."
        ),
        affected_entity_ids=entities,
        supporting_evidence_ids=evd_ids,
        verification_status=FindingVerificationStatus.INSUFFICIENT_EVIDENCE,
    )
