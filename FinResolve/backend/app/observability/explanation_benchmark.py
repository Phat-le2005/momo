"""Automated benchmark rubric for evaluating FinResolve Explain step quality.

Scores structured explanation outputs on faithfulness, hypothesis justification,
action rationale completeness, evidence linking, and multi-audience clarity.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ExplanationQualityScore:
    hypothesis_coverage: float
    evidence_grounding: float
    action_rationale_completeness: float
    audience_differentiation: float
    stop_reason_faithfulness: float
    overall_score: float
    verdict: str
    findings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_explanation_quality(
    explanation: dict[str, Any],
    *,
    expected_hypotheses_count: int = 0,
    expected_action: str | None = None,
    expected_stop_reason: str | None = None,
) -> ExplanationQualityScore:
    findings: list[str] = []

    # 1. Hypothesis coverage & accept/reject rationale
    hyps = explanation.get("hypotheses")
    hyps_list = hyps if isinstance(hyps, list) else []
    if expected_hypotheses_count > 0:
        if len(hyps_list) < expected_hypotheses_count:
            hyp_score = len(hyps_list) / expected_hypotheses_count
            findings.append(
                f"Missing hypotheses in explanation: {len(hyps_list)}/{expected_hypotheses_count}"
            )
        else:
            with_rationale = sum(
                1
                for h in hyps_list
                if isinstance(h, dict) and str(h.get("rationale_vi") or "").strip()
            )
            hyp_score = with_rationale / max(1, len(hyps_list))
            if hyp_score < 1.0:
                findings.append(
                    "Some hypotheses lack rationale_vi explaining accept/reject decision"
                )
    else:
        hyp_score = 1.0

    # 2. Evidence grounding & visual links
    ev_links = explanation.get("evidence_links")
    ev_links_list = ev_links if isinstance(ev_links, list) else []
    if hyps_list:
        grounded_hyps = sum(
            1
            for h in hyps_list
            if isinstance(h, dict)
            and (
                bool(h.get("supporting_evidence_refs"))
                or bool(h.get("contradicting_evidence_refs"))
                or bool(h.get("missing_facts"))
            )
        )
        ev_score = grounded_hyps / len(hyps_list)
        if ev_score < 1.0:
            findings.append(
                "Not all hypotheses cite supporting/contradicting evidence or missing facts"
            )
    else:
        ev_score = 1.0 if ev_links_list or explanation.get("summary_vi") else 0.0

    # 3. Action rationale completeness
    action_rat = explanation.get("action_rationale")
    if isinstance(action_rat, dict):
        checks = [
            bool(str(action_rat.get("selected_action") or "").strip()),
            bool(str(action_rat.get("why_selected_vi") or "").strip()),
            bool(str(action_rat.get("alternatives_considered_vi") or "").strip()),
            isinstance(action_rat.get("policy_guards"), list)
            and len(action_rat["policy_guards"]) > 0,
        ]
        if expected_action is not None:
            matched = str(action_rat.get("selected_action") or "") == expected_action
            checks.append(matched)
            if not matched:
                actual_action = action_rat.get("selected_action")
                findings.append(f"Action mismatch: got {actual_action}, expected {expected_action}")
        action_score = sum(checks) / len(checks)
    else:
        action_score = 0.0
        findings.append("Missing action_rationale object")

    # 4. Audience differentiation (customer vs merchant vs engineer)
    views = explanation.get("audience_views")
    if isinstance(views, dict):
        cust = str(views.get("customer_vi") or "").strip()
        merch = str(views.get("merchant_vi") or "").strip()
        eng = str(views.get("engineer_vi") or "").strip()
        non_empty = sum(bool(v) for v in (cust, merch, eng)) / 3.0
        distinct = 1.0 if len({cust, merch, eng}) == 3 else 0.5
        audience_score = round(non_empty * distinct, 4)
        if audience_score < 1.0:
            findings.append("Audience views must be non-empty and tailored per role")
    else:
        audience_score = 0.0
        findings.append("Missing audience_views (customer/merchant/engineer)")

    # 5. Stop reason faithfulness
    stop_reason = str(explanation.get("stop_reason") or "").strip()
    if expected_stop_reason:
        stop_score = 1.0 if stop_reason == expected_stop_reason else 0.0
        if stop_score < 1.0:
            findings.append(
                f"Stop reason mismatch: got {stop_reason}, expected {expected_stop_reason}"
            )
    else:
        stop_score = 1.0 if stop_reason else 0.0

    overall = round(
        0.25 * hyp_score
        + 0.20 * ev_score
        + 0.25 * action_score
        + 0.15 * audience_score
        + 0.15 * stop_score,
        4,
    )
    verdict = "PASS" if overall >= 0.85 else ("PARTIAL" if overall >= 0.6 else "FAIL")
    return ExplanationQualityScore(
        hypothesis_coverage=round(hyp_score, 4),
        evidence_grounding=round(ev_score, 4),
        action_rationale_completeness=round(action_score, 4),
        audience_differentiation=round(audience_score, 4),
        stop_reason_faithfulness=round(stop_score, 4),
        overall_score=overall,
        verdict=verdict,
        findings=findings,
    )
