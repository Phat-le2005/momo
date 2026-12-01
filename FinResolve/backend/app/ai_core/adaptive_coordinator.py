"""Read-only Adaptive Coordinator for isolated simulator research scenarios."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.ai_core.adaptive_objectives import ObjectiveWorkflow, workflow_for_detector
from app.ai_core.adaptive_tasks import InvestigationContract
from app.ai_core.agents.budget import DeadlineController
from app.ai_core.agents.registry import AgentRegistry, build_default_agent_registry
from app.ai_core.agents.runtime import AgentPlannerAdapter, RetryableProviderError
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
        self.planner = planner
        self.agents = agents or build_default_agent_registry()

    recovery_receipt = staticmethod(RecoveryReceipt)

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
        workflow: ObjectiveWorkflow | None = None,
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
                workflow or workflow_for_detector(anomaly.detector_code),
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
    def acquire(
        access: ShadowAccess,
        report: ShadowReport,
        role: ShadowRole,
        *reads: ShadowRead,
    ) -> dict[ShadowRead, ToolResult]:
        return AdaptiveShadowCoordinator.record_batch(
            access, report, role, access.read(role, *reads)
        )

    @staticmethod
    def record_batch(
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
        workflow: ObjectiveWorkflow,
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
        workflow(
            self,
            access,
            report,
            triage.requires_llm,
            delegate_operations,
            planner_agent,
            on_read_plan,
        )
