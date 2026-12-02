"""Server-registered objectives for the adaptive simulator worker."""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any

from app.ai_core.adaptive_obligations import (
    Capability,
    Evaluation,
    evaluate_payment,
    payment_capabilities,
)
from app.ai_core.adaptive_tasks import CooperativeRead
from app.ai_core.agents.budget import BudgetLimits, BudgetNode
from app.ai_core.agents.finance.evidence import extract_financial_bundle
from app.ai_core.agents.finance.reconciliation import reconcile_financial_state
from app.ai_core.agents.finance.schemas import FinancialDiagnosisType
from app.ai_core.agents.state import AgentEvidenceKind, AuthoritativeObservation
from app.ai_core.commerce_investigation import evaluate_commerce
from app.ai_core.context_packet import DecisionObligation
from app.ai_core.egcr_contracts import ResidualQuestion
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole
from app.ai_core.task_graph import ValidatedTaskGraph
from app.connectors.read_tools import ToolResult
from app.models import Case
from app.monitoring.detectors import DetectedAnomaly

if TYPE_CHECKING:
    from app.ai_core.adaptive_coordinator import AdaptiveShadowCoordinator, ShadowReport

ObjectiveWorkflow = Callable[
    [
        "AdaptiveShadowCoordinator",
        ShadowAccess,
        "ShadowReport",
        bool,
        bool,
        str | None,
        Callable[[ValidatedTaskGraph], None] | None,
    ],
    None,
]


@dataclass(frozen=True)
class Objective:
    code: str
    version: int
    detector: str
    kind: str
    severity: str
    planner_agent: str | None = None
    workflow: ObjectiveWorkflow | None = None
    recovery_skill: str | None = "LOCAL_MOCK_ORDER_SYNC_V1"
    task_generator: Callable[[Case, dict[str, Any]], tuple[CooperativeRead, ...]] | None = None
    evaluate_tasks: Callable[[dict[str, str]], str] | None = None
    allow_order_only: bool = False
    reasoning_tasks: tuple[CooperativeRead, ...] = ()
    evaluator: Callable[[dict[ShadowRead, ToolResult]], Evaluation] | None = None
    capabilities: tuple[Capability, ...] = ()
    residual_question: ResidualQuestion | None = None

    def signal(self, order_id: str, payment_id: str | None) -> DetectedAnomaly:
        return DetectedAnomaly(
            self.detector,
            self.kind,
            "persisted-case",
            self.severity,
            order_id,
            payment_id,
            {},
            [],
            "",
        )


@dataclass(frozen=True)
class ObjectiveRule:
    objective: Objective
    supports: Callable[[Case, dict[str, Any]], bool]


class ObjectiveRegistry:
    def __init__(self, rules: Iterable[ObjectiveRule]) -> None:
        self._rules = tuple(rules)
        if any(
            bool(rule.objective.task_generator) != bool(rule.objective.evaluate_tasks)
            for rule in self._rules
        ):
            raise ValueError("INCOMPLETE_COOPERATIVE_OBJECTIVE")
        for rule in self._rules:
            caps = rule.objective.capabilities
            if rule.objective.residual_question and rule.objective.evaluator is None:
                raise ValueError("RESIDUAL_OBJECTIVE_REQUIRES_READ_ONLY_EVALUATOR")
            if caps and rule.objective.evaluator is None:
                raise ValueError("CAPABILITIES_REQUIRE_EVALUATOR")
            if len({cap.id for cap in caps}) != len(caps):
                raise ValueError("DUPLICATE_ADAPTIVE_CAPABILITY")
        codes = [rule.objective.code for rule in self._rules]
        if len(set(codes)) != len(codes):
            raise ValueError("DUPLICATE_ADAPTIVE_OBJECTIVE")

    def lookup(self, code: str, version: int) -> Objective | None:
        return next(
            (
                r.objective
                for r in self._rules
                if r.objective.code == code and r.objective.version == version
            ),
            None,
        )

    def resolve(self, case: Case, targets: dict[str, Any]) -> Objective | None:
        matched = [rule.objective for rule in self._rules if rule.supports(case, targets)]
        return matched[0] if len(matched) == 1 else None


_REFUND_NEGATION_RE = re.compile(
    r"(không\s+(?:muốn\s+|cần\s+)?hoàn|khong\s+(?:muon\s+|can\s+)?hoan|"
    r"đừng\s+hoàn|dung\s+hoan|hủy\s+(?:yêu\s+cầu\s+)?hoàn|huy\s+(?:yeu\s+cau\s+)?hoan|"
    r"do\s+not\s+refund|don't\s+refund|cancel\s+refund|no\s+refund)",
    re.IGNORECASE,
)


def _is_refund_case(case: Case) -> bool:
    """Classify refund intent using the existing Vietnamese understanding module.

    Distinguishes genuine refund requests / disputes from explicit refund negations
    or cancellations without relying on benchmark metadata.
    """
    if case.source_system != "SIMULATOR":
        return False
    if case.type == "REFUND_REQUEST":
        return True
    if case.type == "GENERAL_INQUIRY":
        goal = str(case.goal or "")
        if _REFUND_NEGATION_RE.search(goal):
            return False
        from app.ai_core.schemas import IntentCategory
        from app.ai_core.understanding import analyze_vietnamese_complaint

        parsed = analyze_vietnamese_complaint(goal, case_type=case.type)
        return parsed.intent == IntentCategory.REFUND_DISPUTE or parsed.claimed_refund_requested
    return False


def _payment_case(case: Case) -> bool:
    if case.source_system != "SIMULATOR":
        return False
    if case.type in {"PAYMENT_DISPUTE", "PAYMENT_SYNC_MISMATCH"}:
        return True
    return case.type == "GENERAL_INQUIRY" and not _is_refund_case(case)


def _delivery(targets: dict[str, Any]) -> bool:
    return targets.get("error_code") == "ERR_DROPPED_WEBHOOK_SYNC"


@dataclass(frozen=True)
class PaymentWorkflow:
    planner_role: ShadowRole | None
    exposure_role: ShadowRole = ShadowRole.FINANCE
    require_planner: bool = False
    require_delivery: bool = False
    can_propose_sync: bool = False


_PAYMENT_WORKFLOWS = {
    "D01": PaymentWorkflow(ShadowRole.FINANCE, require_planner=True, can_propose_sync=True),
    "D02": PaymentWorkflow(None, exposure_role=ShadowRole.RISK),
    "D08": PaymentWorkflow(ShadowRole.FINANCE, require_delivery=True, can_propose_sync=True),
}


def workflow_for_detector(detector: str) -> ObjectiveWorkflow:
    profile = _PAYMENT_WORKFLOWS.get(
        detector, PaymentWorkflow(ShadowRole.LEAD, require_planner=True)
    )
    return partial(_payment_workflow, profile)


def _payment_workflow(
    profile: PaymentWorkflow,
    runtime: AdaptiveShadowCoordinator,
    access: ShadowAccess,
    report: ShadowReport,
    requires_reasoning: bool,
    delegate_operations: bool,
    planner_agent: str | None,
    on_read_plan: Callable[[ValidatedTaskGraph], None] | None,
) -> None:
    if access.scope.payment_id is None:
        batch = access.discover_payment()
        runtime.record_batch(access, report, ShadowRole.LEAD, batch)
        candidate = batch.task_outcomes[0].tool_result
        matches = batch.task_outcomes[1].tool_result
        if candidate is not None and candidate.data.get("is_ambiguous") is True:
            report.obligations.append(DecisionObligation("exact_payment", "AMBIGUOUS"))
        elif matches is not None and matches.data.get("order_id") == access.scope.order_id:
            report.outcome = "REVIEW_REQUIRED"
            report.obligations.append(DecisionObligation("case_payment_binding", "MISSING"))
        else:
            report.obligations.append(DecisionObligation("exact_payment", "MISSING"))
        return

    pair = runtime.acquire(access, report, ShadowRole.LEAD, ShadowRead.ORDER, ShadowRead.PAYMENT)
    order, payment = pair.get(ShadowRead.ORDER), pair.get(ShadowRead.PAYMENT)
    if order is None or payment is None:
        report.obligations.append(DecisionObligation("exact_payment_and_order", "UNAVAILABLE"))
        return

    state = runtime.agents.create_isolated_state(
        "finance_agent",
        session_id=access.scope.session_id,
        merchant_id="MERCHANT_MOCK_01",
        world_epoch=access.scope.world_epoch,
        assigned_objective="Check simulator payment",
        target_entities={
            "order_id": access.scope.order_id,
            "payment_id": access.scope.payment_id,
        },
    )
    for result in (order, payment):
        state.authoritative_observations.append(
            AuthoritativeObservation(
                evidence_id=result.shared_attempt_id or "",
                source=result.source,
                source_ref=result.source_ref,
                tool_name=result.tool_name,
                status=result.status,
                observed_at_iso=result.observed_at.isoformat(),
                payload=result.data,
                evidence_kind=AgentEvidenceKind.OBSERVED_FACT,
                scope_attested=True,
            )
        )
    finance = reconcile_financial_state(state, extract_financial_bundle(state))
    same_identity_and_amount = (
        payment.data.get("order_id") == order.data.get("order_id")
        and finance.summary.confirmed_paid_amount_minor is not None
        and payment.data.get("amount") == order.data.get("grand_total")
        and payment.data.get("currency") == order.data.get("currency")
        and payment.data.get("authoritative_success") is True
    )
    if not same_identity_and_amount or not access.current_pair(order, payment):
        report.obligations.append(DecisionObligation("exact_payment_and_order", "UNAVAILABLE"))
        return
    refs = tuple(ref for ref in (order.shared_attempt_id, payment.shared_attempt_id) if ref)
    report.obligations.append(DecisionObligation("exact_payment_and_order", "SATISFIED", refs))
    if finance.diagnosis.diagnosis_type == FinancialDiagnosisType.NO_FINANCIAL_ANOMALY:
        report.outcome = "NO_ACTION"
        return

    if requires_reasoning and runtime.planner is None and profile.require_planner:
        report.obligations.append(DecisionObligation("reasoning_capability", "UNAVAILABLE"))
        return
    if requires_reasoning and runtime.planner is not None and profile.planner_role is not None:
        role = profile.planner_role
        offered = ShadowRead.REFUNDS if role is ShadowRole.FINANCE else ShadowRead.PAYMENT
        began = time.perf_counter()
        try:
            decision = access.reason(
                role=role,
                offered=offered,
                alternative=ShadowRead.PAYMENT if role is ShadowRole.FINANCE else ShadowRead.ORDER,
                payment_verified=True,
                planner=runtime.planner,
                registry=runtime.agents,
                agent_id=planner_agent,
                budget=BudgetNode(
                    scope_name="shadow-incident", limits=BudgetLimits(max_llm_requests=1)
                ),
            )
        finally:
            report.trace.append(
                {
                    "stage": "reason",
                    "role": role.value,
                    "duration_ms": round((time.perf_counter() - began) * 1000, 3),
                }
            )
        if not access.current_pair(order, payment):
            raise PermissionError("SHADOW_STALE_AFTER_REASONING")
        alternative = ShadowRead.PAYMENT if role is ShadowRole.FINANCE else ShadowRead.ORDER
        if decision.read_tasks:
            batch = access.read_model_graph(
                decision, offered=frozenset({offered, alternative}), on_plan=on_read_plan
            )
            runtime.record_batch(access, report, role, batch)
            report.outcome = "REVIEW_REQUIRED"
            report.obligations.append(DecisionObligation("dependent_read_review", "UNAVAILABLE"))
            return
        if access.accepts(decision, alternative):
            runtime.acquire(access, report, role, alternative)
            report.outcome = "REVIEW_REQUIRED"
            report.obligations.append(DecisionObligation("additional_review", "UNAVAILABLE"))
            return
        if not access.accepts(decision, offered):
            report.obligations.append(DecisionObligation("validated_next_read", "UNAVAILABLE"))
            return
        if role is ShadowRole.LEAD:
            runtime.acquire(access, report, role, offered)
            report.outcome = "REVIEW_REQUIRED"
            return

    refund_role = profile.exposure_role
    refunds = runtime.acquire(access, report, refund_role, ShadowRead.REFUNDS).get(
        ShadowRead.REFUNDS
    )
    if (
        refunds is None
        or refunds.data.get("payment_found") is not True
        or refunds.data.get("refunds") != []
    ):
        report.obligations.append(DecisionObligation("clear_refund_exposure", "UNAVAILABLE"))
        return
    refund_ref = (refunds.shared_attempt_id,) if refunds.shared_attempt_id else ()
    report.obligations.append(DecisionObligation("clear_refund_exposure", "SATISFIED", refund_ref))

    webhook = None
    if profile.require_delivery:
        if not delegate_operations:
            report.obligations.append(DecisionObligation("operational_delivery", "UNAVAILABLE"))
            return
        ops = runtime.acquire(access, report, ShadowRole.OPERATIONS, ShadowRead.OPERATIONS).get(
            ShadowRead.OPERATIONS
        )
        if ops is not None:
            webhook = next(
                (
                    e["id"]
                    for e in ops.data.get("payment_events", [])
                    if isinstance(e, dict)
                    and isinstance(e.get("id"), str)
                    and e.get("event_type") == "WEBHOOK_RECEIVED"
                    and e.get("payment_id") == access.scope.payment_id
                ),
                None,
            )
        if webhook is None or ops is None:
            report.obligations.append(DecisionObligation("operational_delivery", "MISSING"))
            return
        ops_ref = (ops.shared_attempt_id,) if ops.shared_attempt_id else ()
        report.obligations.append(DecisionObligation("operational_delivery", "SATISFIED", ops_ref))

    if not access.current_pair(order, payment, require_empty_refunds=True, webhook_event=webhook):
        report.outcome = "FENCED_OR_UNAVAILABLE"
        report.obligations.clear()
        return
    report.outcome = "REVIEW_REQUIRED"
    if (
        finance.diagnosis.diagnosis_type == FinancialDiagnosisType.PAYMENT_SYNC_MISMATCH
        and order.data.get("status") == "PENDING"
        and order.data.get("payment_status") == "UNPAID"
        and profile.can_propose_sync
    ):
        report.recommendation = "REVIEW_ORDER_SYNC"
        report.recovery = runtime.recovery_receipt(access, order, payment, refunds, webhook)


DELIVERY_REVIEW_TASKS = (
    CooperativeRead(
        name="lead",
        role=ShadowRole.LEAD,
        kind="REASON",
        tool=ShadowRead.PAYMENT,
        alternative=ShadowRead.ORDER,
    ),
    CooperativeRead(
        name="finance",
        role=ShadowRole.FINANCE,
        kind="REASON",
        tool=ShadowRead.REFUNDS,
        alternative=ShadowRead.PAYMENT,
        depends_on=("lead",),
        when="CONSISTENT",
    ),
    CooperativeRead(
        name="critic",
        role=ShadowRole.CRITIC,
        kind="REASON",
        tool=ShadowRead.PAYMENT,
        alternative=ShadowRead.ORDER,
        depends_on=("lead",),
        when="CONFLICT",
    ),
)


def refund_review_tasks(_case: Case, _targets: dict[str, Any]) -> tuple[CooperativeRead, ...]:
    return (
        CooperativeRead(name="order", role=ShadowRole.LEAD.value, tool=ShadowRead.ORDER.value),
        CooperativeRead(
            name="payment", role=ShadowRole.FINANCE.value, tool=ShadowRead.PAYMENT.value
        ),
        CooperativeRead(
            name="exposure",
            role=ShadowRole.RISK.value,
            tool=ShadowRead.REFUNDS.value,
            depends_on=("payment",),
        ),
    )


def review_refund_tasks(outcomes: dict[str, str]) -> str:
    # Receipt availability is insufficient for a refund decision. Expose the read
    # trace to review and preserve the original refund intent.
    return (
        "REVIEW_REQUIRED"
        if outcomes.get("exposure") == "REFUND_OBSERVED_EMPTY"
        else "WAITING_EVIDENCE"
    )


def _commerce_objective(code: str, *, sync: bool) -> ObjectiveRule:
    def supports(case: Case, targets: dict[str, Any]) -> bool:
        return case.source_system == "COMMERCE_HTTP" and targets.get("commerce_objective") == code

    return ObjectiveRule(
        Objective(
            code,
            1,
            "D01" if sync else "D07",
            "PAYMENT_SYNC_MISMATCH" if sync else "FINANCIAL_EVIDENCE_REVIEW",
            "HIGH",
            recovery_skill="COMMERCE_ORDER_SYNC_V1" if sync else None,
            evaluator=partial(evaluate_commerce, allow_sync=sync),
            capabilities=payment_capabilities(),
        ),
        supports,
    )


DEFAULT_OBJECTIVES = ObjectiveRegistry(
    (
        _commerce_objective("COMMERCE_PAYMENT_SYNC", sync=True),
        _commerce_objective("COMMERCE_PAYMENT_REVIEW", sync=False),
        ObjectiveRule(
            Objective(
                "PAYMENT_SYNC",
                1,
                "D01",
                "PAYMENT_SYNC_MISMATCH",
                "HIGH",
                workflow=workflow_for_detector("D01"),
                evaluator=evaluate_payment,
                capabilities=payment_capabilities(),
                allow_order_only=True,
            ),
            lambda case, targets: _payment_case(case) and not _delivery(targets),
        ),
        ObjectiveRule(
            Objective(
                "PAYMENT_DELIVERY",
                1,
                "D08",
                "OPERATIONAL_DEGRADATION",
                "CRITICAL",
                workflow=workflow_for_detector("D08"),
                reasoning_tasks=DELIVERY_REVIEW_TASKS,
                evaluator=partial(evaluate_payment, delivery=True),
                capabilities=payment_capabilities(diagnostic=True),
            ),
            lambda case, targets: _payment_case(case) and _delivery(targets),
        ),
        ObjectiveRule(
            Objective(
                "REFUND_REVIEW",
                1,
                "D02",
                "REFUND_REVIEW",
                "HIGH",
                workflow=workflow_for_detector("D02"),
                recovery_skill="LOCAL_MOCK_REFUND_EXECUTE_V1",
                task_generator=refund_review_tasks,
                evaluate_tasks=review_refund_tasks,
                evaluator=partial(evaluate_payment, refund_review=True),
                capabilities=payment_capabilities(),
            ),
            lambda case, _: _is_refund_case(case),
        ),
    )
)
