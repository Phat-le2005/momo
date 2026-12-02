"""Deterministic-first evidence sufficiency and admission on the existing EGCR frontier."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai_core.adaptive_objectives import Objective
from app.ai_core.adaptive_obligations import Evaluation, select_frontier
from app.ai_core.adaptive_tasks import CooperativeRead, InvestigationContract
from app.ai_core.egcr_knowledge import Knowledge
from app.ai_core.egcr_reasoning import (
    delivery_finding,
    diagnostic_capability,
    discrimination,
    hypothesis_state,
    update_state,
)
from app.ai_core.shadow_safety import ShadowRead, ShadowRole, permits_shadow_read
from app.ai_core.shared_reads import digest
from app.core.config import get_settings
from app.models import AgentTask, SharedReadConsumer
from app.models.gemini import GeminiAttempt


class ResolutionMode(StrEnum):
    REUSE = "REUSE"
    RULE = "RULE"
    READ = "READ"
    REASON = "REASON"
    PROPOSE = "PROPOSE"
    WAIT = "WAIT"
    REVIEW = "REVIEW"
    NO_ACTION = "NO_ACTION"


@dataclass(frozen=True)
class DiagnosticQuestion:
    key: str
    state: str
    refs: tuple[str, ...] = ()
    reason: str | None = None


@dataclass(frozen=True)
class Resolution:
    mode: ResolutionMode
    reason: str
    questions: tuple[DiagnosticQuestion, ...]
    action_readiness: str
    diagnostic_disposition: str
    nodes: tuple[CooperativeRead, ...] = ()
    choices: frozenset[str] = frozenset()
    discrimination_score: int = 0

    def trace(self) -> dict[str, Any]:
        return {
            "mode": self.mode.value,
            "reason": self.reason,
            "questions": [
                {"key": q.key, "state": q.state, "support_refs": list(q.refs), "reason": q.reason}
                for q in self.questions
            ],
            "action_readiness": self.action_readiness,
            "diagnostic_disposition": self.diagnostic_disposition,
            "candidate_tasks": [node.name for node in self.nodes],
            "eligible_alternatives": sorted(self.choices),
            "discrimination_score": self.discrimination_score,
            "admission_id": next(
                (node.admission_id for node in self.nodes if node.admission_id), None
            ),
        }


def _refs(knowledge: Knowledge, *tools: ShadowRead) -> tuple[str, ...]:
    return tuple(
        item.ref
        for item in knowledge.observations
        if item.tool in tools and item.tool not in knowledge.conflicts
    )


def _rule(code: str, refs: tuple[str, ...], **fields: Any) -> dict[str, Any]:
    return {
        "method": "DETERMINISTIC",
        "rule_id": code,
        "rule_version": 1,
        "refs": list(refs),
        **fields,
    }


def _mismatch(state: dict[str, Any]) -> bool:
    finance = state.get("finance") or {}
    return finance.get("linked") is True and (
        finance.get("amount_equal") is False or finance.get("currency_equal") is False
    )


def close_knowledge(
    knowledge: Knowledge,
    children: dict[str, AgentTask],
    previous: dict[str, Any],
    contract: InvestigationContract,
) -> dict[str, Any]:
    state = update_state(knowledge, children, {})
    for finding in state["findings"].values():
        finding["method"] = "MODEL_VALIDATED"
    for hypothesis in state["hypotheses"].values():
        hypothesis["method"] = "MODEL_VALIDATED"
    for task in children.values():
        receipt = task.adaptive_receipt or {}
        delta = receipt.get("egcr_delta") or {}
        for code in delta.get("findings", {}):
            if code in state["findings"]:
                state["findings"][code]["model_turn"] = receipt.get("run_id")
    pair = _refs(knowledge, ShadowRead.ORDER, ShadowRead.PAYMENT)
    if _mismatch(state):
        state["findings"]["AMOUNT_OR_CURRENCY_CONFLICT"] = _rule(
            "FINANCE_CONSISTENCY", pair, verification="RULE_VALIDATED"
        )
    delivery_refs = _refs(knowledge, ShadowRead.OPERATIONS)
    observed = state["delivery_outcome"]
    if contract.objective_code == "PAYMENT_DELIVERY" and state["finance"] is not None:
        for code in ("CALLBACK_RECORDED", "CALLBACK_NOT_RECORDED"):
            assessed = hypothesis_state(code, observed)
            state["hypotheses"][code] = _rule(
                "CALLBACK_HYPOTHESES",
                pair,
                state=assessed,
                assessment_refs=list(delivery_refs) if assessed != "OPEN" else [],
                assessment_rule="CALLBACK_COVERAGE" if assessed != "OPEN" else None,
            )
    conclusion = delivery_finding(observed)
    if conclusion is not None:
        state["findings"][conclusion] = _rule(
            "CALLBACK_COVERAGE", delivery_refs, verification="RULE_VALIDATED"
        )
    refunds = knowledge.facts.get(ShadowRead.REFUNDS)
    refund_history = refunds.data.get("refunds") if refunds else None
    state["refund_exposure"] = _rule(
        "REFUND_EXPOSURE",
        _refs(knowledge, ShadowRead.REFUNDS),
        state="UNKNOWN"
        if not isinstance(refund_history, list)
        else "PRESENT"
        if refund_history
        else "EMPTY",
    )
    state["rule_scope"] = {
        "objective": contract.objective_code,
        "version": contract.objective_revision,
        "case_revision": contract.case_revision,
        "source_revision": contract.source_revision,
        "world_epoch": contract.world_epoch,
    }
    state["discriminated_pairs"] = discrimination(set(state["hypotheses"]))
    state["digest"] = digest(
        (
            state["digest"],
            sorted((k, v["state"]) for k, v in state["hypotheses"].items()),
            sorted(state["findings"]),
            state["refund_exposure"]["state"],
        )
    )
    state["revision"] = int(previous.get("revision", 0)) + (
        previous.get("digest") != state["digest"]
    )
    return state


def _read_node(code: str) -> CooperativeRead:
    cap = diagnostic_capability(code)
    return cap.task.model_copy(
        update={"obligation": cap.predicate, "capability_version": cap.version}
    )


def assess_resolution(
    objective: Objective,
    contract: InvestigationContract,
    assessment: Evaluation,
    knowledge: Knowledge,
    state: dict[str, Any],
    children: dict[str, AgentTask],
    *,
    model_available: bool,
    read_capacity: bool = True,
    dispatching: str | None = None,
) -> Resolution:
    hard_conflict = any(obligation.state == "CONFLICT" for obligation in assessment.obligations)
    hard_block = hard_conflict or assessment.disposition == "REVIEW_REQUIRED"
    action = (
        "NOT_APPLICABLE"
        if assessment.disposition == "NO_ACTION" or not objective.recovery_skill
        else "BLOCKED_CONFLICT_OR_POLICY"
        if hard_block
        else "READY_TO_PROPOSE"
        if assessment.action_ready
        else "MISSING_REQUIRED_FACTS"
    )
    questions = [
        DiagnosticQuestion(
            item.predicate, item.state, item.conflict_refs or item.support_refs, item.reason_code
        )
        for item in assessment.obligations
    ]
    seen = set(children)
    delivery_read = _read_node("INSPECT_DELIVERY_HISTORY")
    delivery_seen = bool({"delivery", delivery_read.name} & seen)
    outcome = state["delivery_outcome"]
    if objective.code == "PAYMENT_DELIVERY" and state["finance"] is not None:
        state_name = (
            "RESOLVED"
            if outcome != "UNKNOWN"
            else "CONFLICT"
            if ShadowRead.OPERATIONS in knowledge.conflicts
            else "UNAVAILABLE"
            if delivery_seen
            else "OPEN"
        )
        questions.extend(
            (
                DiagnosticQuestion(
                    "callback_receipt_in_covered_history",
                    state_name,
                    _refs(knowledge, ShadowRead.OPERATIONS),
                    outcome,
                ),
                DiagnosticQuestion(
                    "processing_after_callback",
                    "UNAVAILABLE",
                    reason="NO_AUTHORIZED_PROCESSING_SOURCE",
                ),
            )
        )

    def decision(
        mode: ResolutionMode,
        reason: str,
        nodes: tuple[CooperativeRead, ...] = (),
        *,
        choices: frozenset[str] = frozenset(),
        score: int = 0,
    ) -> Resolution:
        diagnostic = (
            "IN_PROGRESS"
            if nodes
            else (
                "SUFFICIENT_FOR_DECISION"
                if mode in {ResolutionMode.PROPOSE, ResolutionMode.NO_ACTION}
                else "REVIEW_REQUIRED"
                if mode in {ResolutionMode.REVIEW, ResolutionMode.REUSE}
                else "INCONCLUSIVE"
            )
        )
        return Resolution(mode, reason, tuple(questions), action, diagnostic, nodes, choices, score)

    if assessment.disposition == "NO_ACTION":
        return decision(ResolutionMode.NO_ACTION, "SUFFICIENT_FOR_DECISION")
    if assessment.action_ready and not hard_block and objective.recovery_skill:
        return decision(ResolutionMode.PROPOSE, "SUFFICIENT_FOR_EXISTING_SKILL")
    if knowledge.conflicts:
        return decision(ResolutionMode.REVIEW, "COMPARABLE_OBSERVATIONS_CONFLICT")
    mandatory = select_frontier(assessment, objective.capabilities, seen, reasoning=False)
    if mandatory:
        return decision(ResolutionMode.READ, "MANDATORY_PREDICATE", mandatory)
    if (
        objective.code == "PAYMENT_DELIVERY"
        and _mismatch(state)
        and not delivery_seen
        and outcome == "UNKNOWN"
    ):
        return decision(
            ResolutionMode.READ,
            "KNOWN_TEST_FOR_CALLBACK_QUESTION",
            (delivery_read,),
            score=discrimination(set(state["hypotheses"])),
        )
    question = objective.residual_question
    if question is not None and state["finance"] is not None:
        registered = {code: _read_node(code) for code in question.choices}
        completed = any(node.tool in knowledge.facts for node in registered.values())
        questions.append(DiagnosticQuestion(question.key, "RESOLVED" if completed else "OPEN"))
        if completed:
            return decision(ResolutionMode.REUSE, "FOLLOWUP_EVIDENCE_ACQUIRED")
        if state["requests"]:
            requested = tuple(
                registered[code]
                for code in registered.keys() & state["requests"].keys()
                if registered[code].name not in seen
            )
            if len(requested) == 1:
                return decision(ResolutionMode.READ, "VALIDATED_DIAGNOSTIC_HANDOFF", requested)
            return decision(ResolutionMode.REVIEW, "DIAGNOSTIC_TEST_ALREADY_ATTEMPTED")
        if question.key in seen and dispatching != question.key:
            return decision(ResolutionMode.REVIEW, "SEMANTIC_QUESTION_ALREADY_ATTEMPTED")
        authorized = frozenset(
            code
            for code, node in registered.items()
            if node.name not in seen
            and permits_shadow_read(ShadowRole(node.role), ShadowRead(node.tool))
        )
        if not read_capacity:
            return decision(ResolutionMode.REVIEW, "NO_G2_CAPACITY_FOR_FOLLOWUP")
        if model_available and len(authorized) == len(registered):
            admission = digest(
                (
                    contract.objective_code,
                    contract.objective_revision,
                    question.key,
                    question.version,
                    contract.source_revision,
                    state["digest"],
                    sorted(authorized),
                    [ShadowRead.ORDER, ShadowRead.PAYMENT],
                )
            )
            return decision(
                ResolutionMode.REASON,
                "UNRANKED_AUTHORIZED_DIAGNOSTIC_CHOICE",
                (
                    CooperativeRead(
                        name=question.key,
                        role=ShadowRole.LEAD,
                        kind="REASON",
                        tool=ShadowRead.ORDER,
                        alternative=ShadowRead.PAYMENT,
                        admission_id=admission,
                        obligation=question.key,
                        capability_version=question.version,
                    ),
                ),
                choices=authorized,
            )
        return decision(ResolutionMode.REVIEW, "RESIDUAL_CAPABILITY_UNAVAILABLE")

    # Prompt 22.0 Phase 2 & 5: Generalized Evidence-Driven Reasoning Admission & Bounded Replanning.
    # Triggered strictly by unresolved knowledge state + unexplored authorized capabilities + budget,
    # NEVER on clear deterministic cases (NO_ACTION / action_ready) and NEVER by task_id/ground truth.
    settings = get_settings()
    if settings.agent_generalized_reasoning_enabled and state["finance"] is not None:
        diag_codes = ("INSPECT_DELIVERY_HISTORY", "INSPECT_REFUND_EXPOSURE")
        registered = {code: _read_node(code) for code in diag_codes}
        unexplored = {
            code: node
            for code, node in registered.items()
            if node.name not in seen
            and node.tool not in knowledge.facts
            and permits_shadow_read(ShadowRole(node.role), ShadowRead(node.tool))
        }
        # First, if a validated Gemini reasoning turn already proposed an unexplored authorized read, dispatch it!
        if state["requests"]:
            requested = tuple(
                unexplored[code]
                for code in sorted(unexplored.keys() & state["requests"].keys())
            )
            if requested:
                return decision(
                    ResolutionMode.READ,
                    "VALIDATED_DIAGNOSTIC_HANDOFF",
                    (requested[0],),
                )
        # Only admit generalized reasoning for RESOLVABLE conflicts/ambiguities — NEVER for
        # already-proven business violations (NO_VERIFIED_SUCCESS, MERCHANT_MISMATCH, refund cap/hold).
        proven_violation_reasons = {
            "NO_VERIFIED_SUCCESS",
            "MERCHANT_MISMATCH",
            "REFUND_EXCEEDS_REMAINING_CAP",
            "REFUND_PENDING_IN_FLIGHT",
            "REFUND_REQUEST_KEY_CONFLICT",
            "REFUND_UNKNOWN_OUTCOME",
        }
        has_proven_violation = any(
            o.reason_code in proven_violation_reasons for o in assessment.obligations
        )
        resolvable_conflict = (
            not has_proven_violation
            and (
                hard_block
                or any(
                    o.predicate == "delivery_event" and o.state == "UNAVAILABLE"
                    for o in assessment.obligations
                )
            )
        )
        if resolvable_conflict and unexplored and read_capacity:
            gen_tasks = [
                (name, t) for name, t in children.items() if name.startswith("generalized_reason_r")
            ]
            gen_rounds = len(gen_tasks)
            max_rounds = (
                settings.agent_max_reasoning_rounds
                if settings.agent_dynamic_replanning_enabled
                else 1
            )
            prior_digests = {
                str(
                    (t.adaptive_receipt or {}).get("state_digest")
                    or ((t.adaptive_receipt or {}).get("egcr_delta") or {}).get("state_digest")
                    or ""
                )
                for name, t in gen_tasks
                if name != dispatching
            }
            already_reasoned_this_state = state["digest"] in prior_digests
            authorized = frozenset(unexplored.keys())
            if model_available and gen_rounds < max_rounds and not already_reasoned_this_state:
                round_idx = gen_rounds + 1 if not dispatching else gen_rounds
                node_name = dispatching or f"generalized_reason_r{round_idx}"
                admission = digest(
                    (
                        "generalized-v22",
                        contract.objective_code,
                        contract.objective_revision,
                        node_name,
                        contract.source_revision,
                        state["digest"],
                        sorted(authorized),
                    )
                )
                return decision(
                    ResolutionMode.REASON,
                    "GENERALIZED_EVIDENCE_DRIVEN_ADMISSION",
                    (
                        CooperativeRead(
                            name=node_name,
                            role=ShadowRole.LEAD,
                            kind="REASON",
                            tool=ShadowRead.ORDER,
                            alternative=ShadowRead.PAYMENT,
                            admission_id=admission,
                            obligation=node_name,
                            capability_version=1,
                        ),
                    ),
                    choices=authorized,
                    score=len(authorized),
                )
            if not model_available:
                return decision(
                    ResolutionMode.REVIEW if hard_block else ResolutionMode.WAIT,
                    "GENERALIZED_REASONING_MODEL_UNAVAILABLE",
                )

    if hard_block:
        return decision(
            ResolutionMode.REVIEW, "KNOWN_CONFLICT_REVIEW" if hard_conflict else "REVIEW_REQUIRED"
        )
    return decision(ResolutionMode.WAIT, "NO_USEFUL_CAPABILITY")


def can_afford_followup(db: Session, root: AgentTask, contract: InvestigationContract) -> bool:
    """Conservative readiness hint. G2 still makes the atomic admission decision."""
    from app.ai_core.adaptive_tasks import read_subject

    subject = read_subject(
        root.session_id, contract.world_epoch, root.incident_id, contract.commerce_source
    )
    charged = (
        db.scalar(
            select(func.count())
            .select_from(SharedReadConsumer)
            .where(
                SharedReadConsumer.subject_key == subject,
                SharedReadConsumer.use_kind != "REFUNDED_NOT_STARTED",
            )
        )
        or 0
    )
    return charged < get_settings().agent_max_total_read_tools


def resource_counts(db: Session, root: AgentTask, children: dict[str, AgentTask]) -> dict[str, Any]:
    runs = {
        value
        for task in children.values()
        for value in (
            (task.adaptive_receipt or {}).get("run_id"),
            task.handoff_json.get("read_run_id"),
            task.handoff_json.get("model_run_id"),
        )
        if isinstance(value, str)
    }
    consumers = Counter(
        db.scalars(
            select(SharedReadConsumer.use_kind).where(
                SharedReadConsumer.case_id == root.case_id, SharedReadConsumer.run_id.in_(runs)
            )
        )
    )
    attempts = list(
        db.scalars(
            select(GeminiAttempt).where(
                GeminiAttempt.budget_session_id == root.session_id,
                GeminiAttempt.budget_subject == root.incident_id,
                GeminiAttempt.budget_task_id.in_(runs),
            )
        )
    )
    model = Counter((row.kind, row.status) for row in attempts)
    usage = [row.total_tokens for row in attempts if row.kind == "GENERATE"]
    return {
        "physical_reads": consumers["PHYSICAL"],
        "logical_admissions": sum(consumers.values()),
        "logical_charged": sum(consumers.values()) - consumers["REFUNDED_NOT_STARTED"],
        "logical_refunded": consumers["REFUNDED_NOT_STARTED"],
        "logical_denials": sum(
            (task.adaptive_receipt or {}).get("read_denied") is True for task in children.values()
        ),
        "generate_attempts": sum(count for (kind, _), count in model.items() if kind == "GENERATE"),
        "count_tokens_attempts": sum(
            count for (kind, _), count in model.items() if kind == "COUNT"
        ),
        "gateway_statuses": {
            f"{kind}:{status}": count for (kind, status), count in sorted(model.items())
        },
        "usage_tokens": None
        if any(item is None for item in usage)
        else sum(item for item in usage if item is not None),
    }
