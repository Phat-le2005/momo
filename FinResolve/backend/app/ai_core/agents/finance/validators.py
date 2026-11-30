"""Domain-Specific Evidence Validator for Specialized Finance Agent (Prompt 17.2 Section 22 & 24).

Hard Domain Invariants:
- Validates financial conclusions using deterministic reconciliation facts (NEVER keyword-only).
- Blocks unsupported sync claims when payment is unconfirmed, mismatched, or mislinked.
- Blocks refund-completed claims unless refund history was observed and covers paid amount.
- Blocks unsafe duplicate-refund conclusions when UNKNOWN refund exposure exists.
- Does NOT require calling every tool in allowlist (objective-aware completion).
"""

from __future__ import annotations

from app.ai_core.agents.definitions import AgentDefinition
from app.ai_core.agents.finance.evidence import extract_financial_bundle
from app.ai_core.agents.finance.reconciliation import reconcile_financial_state
from app.ai_core.agents.finance.schemas import FinancialDiagnosisType
from app.ai_core.agents.schemas import AgentStepDecision, FindingVerificationStatus
from app.ai_core.agents.state import AgentEvidenceKind, AgentRunState


class FinanceEvidenceValidator:
    """Deterministic validator enforcing financial evidence and reconciliation invariants."""

    def validate_completion(
        self,
        *,
        decision: AgentStepDecision,
        state: AgentRunState,
        definition: AgentDefinition,
    ) -> tuple[bool, str | None]:
        bundle = extract_financial_bundle(state)
        rec = reconcile_financial_state(state, bundle)
        summary = rec.summary
        diag = rec.diagnosis

        # 1. Must have at least one factual financial observation (not just policy or errors)
        factual_obs = [
            o
            for o in state.authoritative_observations
            if o.evidence_kind
            in (AgentEvidenceKind.OBSERVED_FACT, AgentEvidenceKind.OBSERVED_ABSENCE)
        ]
        if not factual_obs:
            return (
                False,
                "FINANCE_NO_FACTUAL_EVIDENCE: cannot COMPLETE without factual financial evidence",
            )

        # 2. If objective involves refund, require refund history observation before COMPLETE
        obj_lower = state.assigned_objective.lower()
        if (
            any(k in obj_lower for k in ("refund", "hoàn tiền", "hoan tien"))
            and not bundle.has_refund_history_observation
        ):
            return (
                False,
                "FINANCE_MISSING_REFUND_HISTORY: refund-related objective requires "
                "`get_refund_history` observation before COMPLETE",
            )

        # 3. Validate each SUPPORTED finding against deterministic reconciliation
        for finding in decision.findings:
            if finding.verification_status != FindingVerificationStatus.SUPPORTED:
                continue
            text = finding.conclusion.lower()

            # Reject claiming sync mismatch when payment is unconfirmed or contradicted
            if any(k in text for k in ("sync mismatch", "chưa đồng bộ", "order sync")):
                if diag.diagnosis_type != FinancialDiagnosisType.PAYMENT_SYNC_MISMATCH:
                    return (
                        False,
                        "FINANCE_RECONCILIATION_CONTRADICTION: finding claims payment sync "
                        f"mismatch but deterministic reconciliation is {diag.diagnosis_type.value}",
                    )

            # Reject claiming payment confirmed/succeeded when payment is NOT confirmed
            if any(
                k in text
                for k in ("payment verified", "thanh toán thành công", "payment is confirmed")
            ):
                if summary.confirmed_paid_amount_minor is None:
                    return (
                        False,
                        "FINANCE_UNCONFIRMED_PAYMENT: finding claims confirmed payment, "
                        "but no confirmed payment amount exists in authoritative observations",
                    )

            # Reject claiming safe refund when UNKNOWN refund exposure exists
            if any(
                k in text for k in ("safe to refund", "có thể hoàn tiền", "proceed with refund")
            ):
                if diag.diagnosis_type == FinancialDiagnosisType.REFUND_UNKNOWN_OUTCOME:
                    return (
                        False,
                        "FINANCE_UNKNOWN_REFUND_BLOCK: cannot conclude safe refund while "
                        "an UNKNOWN refund outcome is unresolved",
                    )
                if (
                    summary.remaining_refundable_amount_minor is not None
                    and summary.remaining_refundable_amount_minor <= 0
                ):
                    return (
                        False,
                        "FINANCE_REFUND_LIMIT_BLOCK: remaining refundable balance is 0",
                    )

            # Reject claiming already fully refunded without refund history verification
            if any(k in text for k in ("already refunded", "đã hoàn đủ", "fully refunded")):
                if diag.diagnosis_type != FinancialDiagnosisType.REFUND_ALREADY_COMPLETED:
                    return (
                        False,
                        "FINANCE_REFUND_NOT_COMPLETED: deterministic reconciliation does not "
                        "confirm full refund completion",
                    )

        # 4. Reject COMPLETE when ambiguous payment candidates remain unresolved
        if summary.ambiguous_candidate_count >= 2:
            return (
                False,
                "FINANCE_AMBIGUOUS_PAYMENT: cannot COMPLETE with ambiguous payment candidates; "
                "use ESCALATE or REQUEST_HANDOFF for disambiguation",
            )

        return True, None
