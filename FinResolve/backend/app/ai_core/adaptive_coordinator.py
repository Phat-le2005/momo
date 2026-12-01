"""Read-only Adaptive Coordinator for isolated simulator research scenarios."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.ai_core.adaptive_tasks import InvestigationContract
from app.ai_core.agents.budget import BudgetLimits, BudgetNode, DeadlineController
from app.ai_core.agents.finance.evidence import extract_financial_bundle
from app.ai_core.agents.finance.reconciliation import reconcile_financial_state
from app.ai_core.agents.finance.schemas import FinancialDiagnosisType
from app.ai_core.agents.registry import AgentRegistry, build_default_agent_registry
from app.ai_core.agents.runtime import AgentPlannerAdapter, RetryableProviderError
from app.ai_core.agents.state import AgentEvidenceKind, AuthoritativeObservation
from app.ai_core.context_packet import DecisionObligation
from app.ai_core.gemini_types import GatewayError
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole
from app.ai_core.task_graph import ValidatedTaskGraph
from app.ai_core.task_scheduler import BatchExecutionResult
from app.ai_core.telemetry import BudgetExhaustedError, JobCancelledError, JobSupersededError
from app.connectors.read_tools import ToolResult
from app.incidents.triage import triage_anomaly
from app.models import GeminiAttempt, SharedReadConsumer
from app.monitoring.detectors import DetectedAnomaly


@dataclass
class ShadowReport:
    outcome: str = "WAITING_EVIDENCE"
    triage: str = ""
    run_id: str = ""
    obligations: list[DecisionObligation] = field(default_factory=list)
    trace: list[dict[str, Any]] = field(default_factory=list)
    logical_reads: int = 0
    physical_reads: int = 0
    llm_calls: int = 0
    accounted_tokens: int = 0
    reference_cost_usd: float | None = 0.0
    elapsed_ms: float = 0.0
    # An advisory code only. This type has no executable action, approval or mutation payload.
    recommendation: str | None = None
    recovery: RecoveryReceipt | None = field(default=None, repr=False)


@dataclass(frozen=True)
class RecoveryReceipt:
    access: ShadowAccess
    order: ToolResult
    payment: ToolResult
    refunds: ToolResult
    webhook_event: str | None


class AdaptiveShadowCoordinator:
    def __init__(
        self, planner: AgentPlannerAdapter | None = None, *, agents: AgentRegistry | None = None
    ) -> None:
        self._planner = planner
        self._agents = agents or build_default_agent_registry()

    def run(
        self,
        case_id: str,
        incident_id: str,
        anomaly: DetectedAnomaly,
        *,
        observations: int = 1,
        delegate_operations: bool = True,
        planner_agent: str | None = None,
        checkpoint: InvestigationContract | None = None,
        on_read_plan: Callable[[ValidatedTaskGraph], None] | None = None,
    ) -> ShadowReport:
        start = time.perf_counter()
        access = ShadowAccess(case_id, incident_id, DeadlineController(20))
        report = ShadowReport(run_id=access.scope.run_id)
        try:
            if anomaly.affected_order_id != access.scope.order_id or (
                anomaly.affected_payment_id is not None
                and anomaly.affected_payment_id != access.scope.payment_id
            ):
                raise PermissionError("SHADOW_ANOMALY_SCOPE_MISMATCH")
            if checkpoint is not None and (
                checkpoint.case_revision != access.scope.case_version
                or checkpoint.link_id != access.scope.link_id
                or checkpoint.job_id != access.scope.job_id
                or checkpoint.world_epoch != access.scope.world_epoch
                or checkpoint.material_identity != access.scope.objective_input
            ):
                raise PermissionError("ADAPTIVE_CHECKPOINT_SUPERSEDED")
            self._advance(
                access,
                anomaly,
                observations,
                delegate_operations,
                report,
                planner_agent,
                on_read_plan,
            )
            access.guard("shadow_result")
        except BudgetExhaustedError:
            report.outcome = "BUDGET_EXHAUSTED"
            report.recommendation = None
        except (
            JobCancelledError,
            JobSupersededError,
            PermissionError,
            TimeoutError,
            OperationalError,
        ):
            report.outcome = "FENCED_OR_UNAVAILABLE"
            report.recommendation = None
            report.recovery = None
            report.obligations.clear()
        except (GatewayError, RetryableProviderError, ValueError):
            report.outcome = "WAITING_EVIDENCE"
            report.recommendation = None
        if report.recommendation is None and report.outcome != "NO_ACTION":
            # Incomplete or aborted runs expose diagnostics, never reusable conclusions.
            report.obligations = [item for item in report.obligations if item.state != "SATISFIED"]
        with Session(access.engine) as db:
            report.logical_reads = (
                db.scalar(
                    select(func.count())
                    .select_from(SharedReadConsumer)
                    .where(
                        SharedReadConsumer.run_id == access.scope.run_id,
                        SharedReadConsumer.use_kind.in_(
                            ("PHYSICAL", "CACHE_HIT", "FLIGHT_FOLLOWER")
                        ),
                    )
                )
                or 0
            )
            report.physical_reads = (
                db.scalar(
                    select(func.count())
                    .select_from(SharedReadConsumer)
                    .where(
                        SharedReadConsumer.run_id == access.scope.run_id,
                        SharedReadConsumer.use_kind == "PHYSICAL",
                    )
                )
                or 0
            )
            attempts = list(
                db.scalars(
                    select(GeminiAttempt).where(
                        GeminiAttempt.budget_task_id == access.scope.run_id,
                        GeminiAttempt.budget_session_id == access.scope.session_id,
                        GeminiAttempt.kind == "GENERATE",
                        GeminiAttempt.status.in_(("SUCCESS", "FAILED", "UNKNOWN")),
                    )
                )
            )
            report.llm_calls = len(attempts)
            report.accounted_tokens = sum(
                (item.accounted_input or 0) + (item.accounted_output or 0) for item in attempts
            )
            costs = [item.paid_estimate_usd for item in attempts]
            report.reference_cost_usd = (
                None
                if any(c is None for c in costs)
                else float(sum(c for c in costs if c is not None))
            )
        report.elapsed_ms = round((time.perf_counter() - start) * 1000, 3)
        return report

    @staticmethod
    def _acquire(
        access: ShadowAccess,
        report: ShadowReport,
        role: ShadowRole,
        *reads: ShadowRead,
    ) -> dict[ShadowRead, ToolResult]:
        return AdaptiveShadowCoordinator._record_batch(
            access, report, role, access.read(role, *reads)
        )

    @staticmethod
    def _record_batch(
        access: ShadowAccess,
        report: ShadowReport,
        role: ShadowRole,
        batch: BatchExecutionResult,
    ) -> dict[ShadowRead, ToolResult]:
        results = {}
        for node in batch.task_outcomes:
            read = ShadowRead(node.tool_name)
            result = node.tool_result
            report.trace.append(
                {
                    "stage": "read",
                    "role": role.value,
                    "tool": read.value,
                    "task_id": node.task_id,
                    "lifecycle": node.lifecycle_state,
                    "status": result.status if result else node.lifecycle_state,
                    "duration_ms": node.duration_ms,
                    "physical": bool(result and result.shared_use == "PHYSICAL"),
                }
            )
            if result is not None and result.data.get("error_code") == "SHARED_LOGICAL_READ_LIMIT":
                raise BudgetExhaustedError("SHADOW_INCIDENT_BUDGET")
            if result is not None and access.fact(read, result):
                results[read] = result
        return results

    def _advance(
        self,
        access: ShadowAccess,
        anomaly: DetectedAnomaly,
        observations: int,
        delegate_operations: bool,
        report: ShadowReport,
        planner_agent: str | None,
        on_read_plan: Callable[[ValidatedTaskGraph], None] | None,
    ) -> None:
        triage = triage_anomaly(
            detector_code=anomaly.detector_code,
            anomaly_type=anomaly.anomaly_type,
            severity=anomaly.severity,
            observation_count=observations,
        )
        report.triage = triage.route
        report.trace.append({"stage": "triage", "route": triage.route})
        if triage.route in {"HUMAN_REVIEW_REQUIRED", "BUSINESS_ACTION_REQUIRED"}:
            report.outcome = "REVIEW_REQUIRED"
            return
        if triage.route in {"NORMAL_ACTIVITY", "WATCH_ONLY"}:
            report.outcome = "WATCH_ONLY"
            return
        if access.scope.payment_id is None:
            report.obligations.append(DecisionObligation("exact_payment", "MISSING"))
            return

        pair = self._acquire(access, report, ShadowRole.LEAD, ShadowRead.ORDER, ShadowRead.PAYMENT)
        order, payment = pair.get(ShadowRead.ORDER), pair.get(ShadowRead.PAYMENT)
        if order is None or payment is None:
            report.obligations.append(DecisionObligation("exact_payment_and_order", "UNAVAILABLE"))
            return

        state = self._agents.create_isolated_state(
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

        if (
            triage.requires_llm
            and self._planner is None
            and anomaly.detector_code not in {"D02", "D08"}
        ):
            report.obligations.append(DecisionObligation("reasoning_capability", "UNAVAILABLE"))
            return
        if triage.requires_llm and self._planner is not None and anomaly.detector_code != "D02":
            role = (
                ShadowRole.FINANCE
                if anomaly.detector_code in {"D01", "D02", "D08"}
                else ShadowRole.LEAD
            )
            offered = ShadowRead.REFUNDS if role is ShadowRole.FINANCE else ShadowRead.PAYMENT
            began = time.perf_counter()
            try:
                decision = access.reason(
                    role=role,
                    offered=offered,
                    alternative=ShadowRead.PAYMENT
                    if role is ShadowRole.FINANCE
                    else ShadowRead.ORDER,
                    payment_verified=True,
                    planner=self._planner,
                    registry=self._agents,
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
                self._record_batch(access, report, role, batch)
                report.outcome = "REVIEW_REQUIRED"
                report.obligations.append(
                    DecisionObligation("dependent_read_review", "UNAVAILABLE")
                )
                return
            if access.accepts(decision, alternative):
                self._acquire(access, report, role, alternative)
                report.outcome = "REVIEW_REQUIRED"
                report.obligations.append(DecisionObligation("additional_review", "UNAVAILABLE"))
                return
            if not access.accepts(decision, offered):
                report.obligations.append(DecisionObligation("validated_next_read", "UNAVAILABLE"))
                return
            if role is ShadowRole.LEAD:
                self._acquire(access, report, role, offered)
                report.outcome = "REVIEW_REQUIRED"
                return

        refund_role = ShadowRole.RISK if anomaly.detector_code == "D02" else ShadowRole.FINANCE
        refunds = self._acquire(access, report, refund_role, ShadowRead.REFUNDS).get(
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
        report.obligations.append(
            DecisionObligation("clear_refund_exposure", "SATISFIED", refund_ref)
        )

        webhook = None
        if anomaly.detector_code == "D08":
            if not delegate_operations:
                report.obligations.append(DecisionObligation("operational_delivery", "UNAVAILABLE"))
                return
            ops = self._acquire(access, report, ShadowRole.OPERATIONS, ShadowRead.OPERATIONS).get(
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
            report.obligations.append(
                DecisionObligation("operational_delivery", "SATISFIED", ops_ref)
            )

        if not access.current_pair(
            order, payment, require_empty_refunds=True, webhook_event=webhook
        ):
            report.outcome = "FENCED_OR_UNAVAILABLE"
            report.obligations.clear()
            return
        report.outcome = "REVIEW_REQUIRED"
        if (
            finance.diagnosis.diagnosis_type == FinancialDiagnosisType.PAYMENT_SYNC_MISMATCH
            and order.data.get("status") == "PENDING"
            and order.data.get("payment_status") == "UNPAID"
            and anomaly.detector_code in {"D01", "D08"}
        ):
            report.recommendation = "REVIEW_ORDER_SYNC"
            report.recovery = RecoveryReceipt(access, order, payment, refunds, webhook)
