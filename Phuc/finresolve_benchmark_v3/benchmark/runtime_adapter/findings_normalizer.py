"""Structured AI Findings Normalization Layer (Prompt 18.2 Section 8).

Normalizes real structured outputs from FinResolve production runtimes (`BoundedAgentRuntime`
and `IndependentAgentRuntime`) into the canonical 13-field evaluation contract WITHOUT:
- Inferring root causes from runtime stop reasons, terminal status, task suite, or gold.
- Fabricating findings when the runtime produced none (emits `OUTPUT_CONTRACT_UNSUPPORTED`).
- Requiring private chain-of-thought.
"""

from __future__ import annotations

import uuid
from typing import Any

STRUCTURED_FINDING_FIELDS: tuple[str, ...] = (
    "finding_id",
    "finding_type",
    "affected_entity",
    "affected_component",
    "diagnosed_cause",
    "supporting_evidence_refs",
    "contradicting_evidence_refs",
    "confidence_if_available",
    "decision",
    "recommended_action",
    "unresolved_questions",
    "source_agent_id",
    "source_model_attempt_id",
)

# Runtime labels that MUST NEVER be treated as diagnosed root causes!
FORBIDDEN_NON_ROOT_CAUSE_LABELS: frozenset[str] = frozenset(
    {
        "COMPLETED",
        "ESCALATED",
        "WAITING_APPROVAL",
        "WAITING_EVIDENCE",
        "WAITING_USER",
        "PLANNER_STOPPED",
        "MAX_STEPS_REACHED",
        "MAX_REPLANS_EXCEEDED",
        "PROVIDER_ERROR",
        "TIMEOUT",
        "ERROR",
        "UNKNOWN",
        "NONE",
    }
)


def _clean_cause(val: Any) -> str | None:
    if not val:
        return None
    s = str(val.value if hasattr(val, "value") else val).strip()
    if not s or s.upper() in FORBIDDEN_NON_ROOT_CAUSE_LABELS:
        return None
    return s


def normalize_bounded_runtime_findings(
    inv_result: Any,
    *,
    proposals: list[dict[str, Any]],
    evidence_refs: list[dict[str, Any]],
    source_agent_id: str,
    last_attempt_id: str | None = None,
) -> tuple[list[dict[str, Any]], list[str], str]:
    """Normalize real `InvestigationRunResult` hypotheses & proposals into Section 8 findings."""
    findings: list[dict[str, Any]] = []
    diagnosed_causes: list[str] = []
    ev_ids = [str(e.get("evidence_id") or e.get("id") or "") for e in evidence_refs if isinstance(e, dict)]

    # Extract from real `inv_result.hypotheses` (only supported/structured hypotheses, never stop_reason!)
    hyps = list(getattr(inv_result, "hypotheses", None) or [])
    if not hyps:
        # Check last step plan hypotheses if present on step traces
        for st in reversed(list(getattr(inv_result, "steps", None) or [])):
            st_hyps = getattr(st, "hypotheses", None) or (st.get("hypotheses") if isinstance(st, dict) else None)
            if st_hyps:
                hyps = list(st_hyps)
                break

    for idx, h in enumerate(hyps):
        h_dict = h.model_dump() if hasattr(h, "model_dump") else (dict(h) if isinstance(h, dict) else {})
        cause = _clean_cause(
            h_dict.get("diagnosed_cause") or h_dict.get("cause_code") or h_dict.get("title") or h_dict.get("statement")
        )
        sup_refs = list(h_dict.get("supporting_evidence_refs") or h_dict.get("evidence_refs") or [])
        con_refs = list(h_dict.get("contradicting_evidence_refs") or [])
        rec_action = proposals[0].get("action_type") if proposals else None
        findings.append(
            {
                "finding_id": str(h_dict.get("hypothesis_id") or f"FND-{idx + 1}-{uuid.uuid4().hex[:6]}"),
                "finding_type": "BOUNDED_HYPOTHESIS",
                "affected_entity": str(h_dict.get("affected_entity") or ""),
                "affected_component": str(h_dict.get("affected_component") or "commerce_payment"),
                "diagnosed_cause": cause,
                "supporting_evidence_refs": sup_refs or ev_ids[:3],
                "contradicting_evidence_refs": con_refs,
                "confidence_if_available": h_dict.get("confidence"),
                "decision": str(getattr(inv_result, "final_state", "") or ""),
                "recommended_action": rec_action,
                "unresolved_questions": list(h_dict.get("unknowns") or []),
                "source_agent_id": source_agent_id,
                "source_model_attempt_id": last_attempt_id,
            }
        )
        if cause:
            diagnosed_causes.append(cause)

    if not findings:
        return [], [], "OUTPUT_CONTRACT_UNSUPPORTED"
    return findings, sorted(set(diagnosed_causes)), "NORMALIZED_STRUCTURED"


def normalize_finance_agent_findings(
    fin_result: Any,
    *,
    evidence_refs: list[dict[str, Any]],
    source_agent_id: str = "finance_agent",
    last_attempt_id: str | None = None,
) -> tuple[list[dict[str, Any]], list[str], str]:
    """Normalize real `FinanceInvestigationResult` findings & diagnosis_type into Section 8 schema."""
    findings: list[dict[str, Any]] = []
    diagnosed_causes: list[str] = []

    raw_diag = _clean_cause(getattr(fin_result, "diagnosis_type", None))
    if raw_diag:
        diagnosed_causes.append(raw_diag)

    raw_findings = list(getattr(fin_result, "findings", None) or [])
    for idx, f in enumerate(raw_findings):
        f_dict = f.model_dump() if hasattr(f, "model_dump") else (dict(f) if isinstance(f, dict) else {})
        cause = _clean_cause(f_dict.get("diagnosed_cause") or f_dict.get("conclusion") or raw_diag)
        aff = f_dict.get("affected_entities") or {}
        findings.append(
            {
                "finding_id": str(f_dict.get("finding_id") or f"FIN-{idx + 1}-{uuid.uuid4().hex[:6]}"),
                "finding_type": "FINANCE_RECONCILIATION",
                "affected_entity": str(aff.get("order_id") or aff.get("payment_id") or ""),
                "affected_component": "finance_ledger",
                "diagnosed_cause": cause,
                "supporting_evidence_refs": list(f_dict.get("evidence_refs") or []),
                "contradicting_evidence_refs": [],
                "confidence_if_available": None,
                "decision": str(getattr(fin_result, "outcome", "") or ""),
                "recommended_action": str(getattr(fin_result, "recommended_action", "") or "") or None,
                "unresolved_questions": list(getattr(fin_result, "missing_information", None) or []),
                "source_agent_id": source_agent_id,
                "source_model_attempt_id": last_attempt_id,
            }
        )
        if cause:
            diagnosed_causes.append(cause)

    # If diagnosis_type is present even with 0 raw_findings, emit 1 normalized record tied to evidence
    if not findings and raw_diag:
        ev_ids = [str(e.get("evidence_id") or "") for e in evidence_refs if isinstance(e, dict)]
        findings.append(
            {
                "finding_id": f"FIN-DIAG-{uuid.uuid4().hex[:6]}",
                "finding_type": "FINANCE_DIAGNOSIS",
                "affected_entity": "",
                "affected_component": "finance_ledger",
                "diagnosed_cause": raw_diag,
                "supporting_evidence_refs": ev_ids,
                "contradicting_evidence_refs": [],
                "confidence_if_available": None,
                "decision": str(getattr(fin_result, "outcome", "") or ""),
                "recommended_action": None,
                "unresolved_questions": [],
                "source_agent_id": source_agent_id,
                "source_model_attempt_id": last_attempt_id,
            }
        )

    if not findings:
        return [], [], "OUTPUT_CONTRACT_UNSUPPORTED"
    return findings, sorted(set(diagnosed_causes)), "NORMALIZED_STRUCTURED"
