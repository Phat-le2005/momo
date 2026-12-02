"""Admission and outbound model boundary for the isolated simulator research lane."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.ai_core.adaptive_tasks import objective_input_digest, source_revision
from app.ai_core.agents.budget import BudgetNode, DeadlineController
from app.ai_core.agents.definitions import AgentActivationState
from app.ai_core.agents.registry import AgentRegistry
from app.ai_core.agents.runtime import AgentPlannerAdapter, reason_once
from app.ai_core.agents.schemas import AgentStepActionKind, AgentStepDecision
from app.ai_core.commerce_investigation import (
    CommercePin,
    commerce_enabled,
    snapshot_read,
    source_pin,
)
from app.ai_core.gemini_gateway import GEMINI_TASK
from app.ai_core.gemini_types import GeminiTask
from app.ai_core.observation import ObservationKind, classify_observation
from app.ai_core.schemas import ReadTaskSpec, TaskOutputRef
from app.ai_core.shared_reads import SharedReadAdmission, SharedReadScope, digest
from app.ai_core.task_graph import ValidatedTaskGraph, validate_read_task_graph
from app.ai_core.task_scheduler import BatchExecutionResult, ReadTaskScheduler
from app.ai_core.telemetry import get_execution_context
from app.connectors.read_tools import ToolResult
from app.core.config import get_settings
from app.db.session import get_engine
from app.models import (
    Case,
    IncidentCase,
    SimOrder,
    SimPayment,
    SimPaymentEvent,
    SimRefund,
    SupervisorJob,
)


class ShadowRead(StrEnum):
    ORDER = "get_order"
    PAYMENT = "get_payment_record"
    CANDIDATES = "find_payment_candidates"
    REFUNDS = "get_refund_history"
    OPERATIONS = "get_order_events"


class ShadowRole(StrEnum):
    LEAD = "lead"
    FINANCE = "finance_agent"
    OPERATIONS = "operations_agent"
    RISK = "risk_agent"
    CRITIC = "critic_agent"


_READ_GRANTS = {
    ShadowRole.LEAD: frozenset({ShadowRead.ORDER, ShadowRead.PAYMENT}),
    ShadowRole.FINANCE: frozenset({ShadowRead.ORDER, ShadowRead.PAYMENT, ShadowRead.REFUNDS}),
    ShadowRole.OPERATIONS: frozenset({ShadowRead.ORDER, ShadowRead.OPERATIONS}),
    ShadowRole.RISK: frozenset({ShadowRead.REFUNDS}),
    ShadowRole.CRITIC: frozenset({ShadowRead.ORDER, ShadowRead.PAYMENT, ShadowRead.REFUNDS}),
}


def permits_shadow_read(role: ShadowRole, read: ShadowRead) -> bool:
    return read in _READ_GRANTS[role]


_SYSTEM = (
    "You are interpreting an isolated simulator evidence gap. "
    "Return an AgentStepDecision: one offered read, a read_tasks DAG of offered tools, or STOP. "
    "Never infer payment success, change permissions, or propose a write."
)


@dataclass(frozen=True)
class PinnedShadowScope(SharedReadScope):
    """Case version, parent job and exact incident link are checked inside admission."""

    case_version: int = 0
    job_id: str = ""
    claim: str = ""
    link_id: str = ""
    order_id: str = ""
    payment_id: str | None = None
    objective_input: str = ""
    material_revision: str | None = None
    knowledge_root: str | None = None
    knowledge_task: str | None = None
    vara_pinned: bool = False
    commerce_source: CommercePin | None = None

    def diagnostic_projection(
        self, tool: str, args: dict[str, object], result: ToolResult
    ) -> dict[str, object] | None:
        if self.knowledge_root is None:
            return None
        from app.ai_core.egcr_knowledge import publish_projection

        return publish_projection(self, tool, args, result)

    def validate(self, db: Session, *, lock: bool = False) -> str:
        mode = {"read": True} if lock else None
        job = db.get(SupervisorJob, self.job_id, with_for_update=mode, populate_existing=True)
        if (
            job is None
            or job.session_id != self.session_id
            or job.target_case_id != self.case_id
            or job.world_epoch != self.world_epoch
            or job.claim_token != self.claim
            or job.status != "RUNNING"
            or job.cancel_requested_at is not None
            or job.locked_until is None
            or job.locked_until <= datetime.now(UTC)
        ):
            raise PermissionError("SHADOW_JOB_FENCED")
        if self.vara_pinned and not get_settings().agent_reasoning_admission_enabled:
            raise PermissionError("VARA_DISABLED_HOLD")
        if self.knowledge_root is not None and not get_settings().agent_egcr_enabled:
            raise PermissionError("EGCR_DISABLED_HOLD")
        subject = super().validate(db, lock=lock)
        case = db.get(Case, self.case_id, populate_existing=True)
        link = db.get(IncidentCase, self.link_id, with_for_update=mode, populate_existing=True)
        if (
            case is None
            or case.version != self.case_version
            or link is None
            or link.case_id != case.id
            or link.session_id != self.session_id
            or link.incident_id != self.incident_id
            or link.causal_factors_json.get("order_id") != self.order_id
            or link.causal_factors_json.get("payment_id") != self.payment_id
            or objective_input_digest(case, link) != self.objective_input
            or (
                self.commerce_source is None
                and self.material_revision is not None
                and source_revision(db, case, link, version=3 if self.knowledge_root else 2)
                != self.material_revision
            )
        ):
            raise PermissionError("SHADOW_CASE_CHANGED")
        if self.commerce_source:
            if (
                not commerce_enabled()
                or source_pin(db, case, self.world_epoch) != self.commerce_source
            ):
                raise PermissionError("COMMERCE_PIN_CHANGED")
            if subject != digest(
                (
                    "g2-read-v1",
                    self.session_id,
                    self.world_epoch,
                    self.incident_id,
                    self.commerce_source.partition(),
                )
            ):
                raise PermissionError("SHADOW_BUDGET_SCOPE_CHANGED")
            return subject
        if subject != digest(("g2-read-v1", self.session_id, self.world_epoch, self.incident_id)):
            raise PermissionError("SHADOW_BUDGET_SCOPE_CHANGED")
        if self.payment_id is not None:
            payment = db.scalar(
                select(SimPayment).where(
                    SimPayment.session_id == self.session_id, SimPayment.id == self.payment_id
                )
            )
            if payment is not None and payment.order_id != self.order_id:
                raise PermissionError("SHADOW_PAYMENT_LINK_MISMATCH")
        return subject


class ShadowAccess:
    """Internal research entry point. Source, targets and role grants never come from a prompt."""

    def __init__(
        self,
        case_id: str,
        incident_id: str,
        deadline: DeadlineController,
        *,
        material_revision: str | None = None,
        resume_run_id: str | None = None,
        knowledge_task: tuple[str, str] | None = None,
        vara_pinned: bool = False,
        commerce_source: CommercePin | None = None,
    ) -> None:
        ctx = get_execution_context()
        if (
            (get_settings().app_env != "test" and not get_settings().adaptive_coordinator_enabled)
            or ctx is None
            or not ctx.durable_scope
            or not ctx.job_id
        ):
            raise PermissionError("SHADOW_REQUIRES_ISOLATED_FIXTURE_AND_JOB")
        self._ctx = ctx
        self.deadline = deadline
        self.engine = get_engine()
        with Session(self.engine) as db:
            job = db.get(SupervisorJob, ctx.job_id)
            if job is None or job.session_id != ctx.session_id or job.target_case_id != case_id:
                raise PermissionError("SHADOW_JOB_FENCED")
            case = db.get(Case, case_id)
            link = db.scalar(
                select(IncidentCase).where(
                    IncidentCase.case_id == case_id,
                    IncidentCase.incident_id == incident_id,
                    IncidentCase.session_id == ctx.session_id,
                )
            )
            if case is None or link is None:
                raise PermissionError("SHADOW_SCOPE_UNAVAILABLE")
            order = link.causal_factors_json.get("order_id")
            payment = link.causal_factors_json.get("payment_id")
            if (
                not isinstance(order, str)
                or not order
                or (payment is not None and (not isinstance(payment, str) or not payment))
            ):
                raise PermissionError("SHADOW_TARGET_UNAVAILABLE")
            self.scope = PinnedShadowScope(
                ctx.session_id,
                case_id,
                ctx.world_epoch,
                resume_run_id or f"SHADOW-{uuid4().hex}",
                frozenset(),
                incident_id=incident_id,
                case_version=case.version,
                job_id=ctx.job_id,
                claim=ctx.claim_token,
                link_id=link.id,
                order_id=order,
                payment_id=payment,
                objective_input=objective_input_digest(case, link),
                material_revision=material_revision,
                knowledge_root=knowledge_task[0] if knowledge_task else None,
                knowledge_task=knowledge_task[1] if knowledge_task else None,
                vara_pinned=vara_pinned,
                commerce_source=commerce_source,
                source_system="COMMERCE_HTTP" if commerce_source else "SIMULATOR",
                source_binding_id=commerce_source.binding_id if commerce_source else None,
                merchant_id=commerce_source.merchant_id if commerce_source else None,
                commerce_session_id=commerce_source.commerce_session_id
                if commerce_source
                else None,
            )
            self.scope.validate(db)

    def guard(self, stage: str) -> None:
        self.deadline.assert_can_continue()
        self._ctx.check_guard(stage)
        with Session(self.engine) as db:
            self.scope.validate(db)

    def read(self, role: ShadowRole, *reads: ShadowRead) -> BatchExecutionResult:
        self.guard("shadow_plan")
        if not reads or len(set(reads)) != len(reads) or not set(reads) <= _READ_GRANTS[role]:
            raise PermissionError("SHADOW_READ_NOT_GRANTED")
        tasks = []
        for read in reads:
            args = {"order_id": self.scope.order_id}
            if read in {ShadowRead.PAYMENT, ShadowRead.REFUNDS}:
                if self.scope.payment_id is None:
                    raise PermissionError("SHADOW_PAYMENT_TARGET_UNAVAILABLE")
                args = {"payment_id": self.scope.payment_id}
            tasks.append(ReadTaskSpec(task_id=read.name.lower(), tool_name=read.value, args=args))
        return self._execute_tasks(tasks)

    def discover_payment(self) -> BatchExecutionResult:
        """Resolve a candidate only through B1's authoritative single-candidate contract."""
        if self.scope.payment_id is not None:
            raise PermissionError("ADAPTIVE_DISCOVERY_EXACT_PAYMENT_ALREADY_BOUND")
        return self._execute_tasks(
            [
                ReadTaskSpec(
                    task_id="candidates",
                    tool_name=ShadowRead.CANDIDATES,
                    args={"order_id": self.scope.order_id},
                ),
                ReadTaskSpec(
                    task_id="payment",
                    tool_name=ShadowRead.PAYMENT,
                    arg_refs={
                        "payment_id": TaskOutputRef(
                            from_task_id="candidates", output_field="payment_id"
                        )
                    },
                ),
            ]
        )

    def read_model_graph(
        self,
        decision: AgentStepDecision,
        *,
        offered: frozenset[ShadowRead],
        on_plan: Callable[[ValidatedTaskGraph], None] | None = None,
    ) -> BatchExecutionResult:
        """Resolve only exact aliases and typed references that preserve their bound identity."""
        if not decision.read_tasks:
            raise PermissionError("ADAPTIVE_READ_DAG_REQUIRED")
        by_id = {task.task_id: task for task in decision.read_tasks}
        tasks: list[ReadTaskSpec] = []
        for node in decision.read_tasks:
            if node.tool_name not in offered or node.fresh_read_reason is not None:
                raise PermissionError("ADAPTIVE_DAG_TOOL_NOT_GRANTED")
            read = ShadowRead(node.tool_name)
            payment = read in {ShadowRead.PAYMENT, ShadowRead.REFUNDS}
            alias = "payment" if payment else "order"
            field = f"{alias}_id"
            target = self.scope.payment_id if payment else self.scope.order_id
            if target is None:
                raise PermissionError("ADAPTIVE_DAG_ENTITY_UNAVAILABLE")
            if node.arg_refs:
                ref = node.arg_refs.get(field)
                parent = by_id.get(ref.from_task_id) if ref is not None else None
                sources = (
                    {ShadowRead.PAYMENT} if payment else {ShadowRead.ORDER, ShadowRead.PAYMENT}
                )
                if (
                    len(node.arg_refs) != 1
                    or node.args
                    or ref is None
                    or ref.output_field != field
                    or parent is None
                    or parent.tool_name not in sources
                ):
                    raise PermissionError("ADAPTIVE_DAG_REFERENCE_NOT_BOUND")
                tasks.append(node)
            elif node.args == {field: alias}:
                tasks.append(node.model_copy(update={"args": {field: target}}))
            else:
                raise PermissionError("ADAPTIVE_DAG_ALIAS_NOT_BOUND")
        graph = validate_read_task_graph(tasks)
        ids = {task_id: f"read_{index}" for index, task_id in enumerate(graph.topological_order, 1)}
        sanitized_nodes = []
        for task_id in graph.topological_order:
            task = graph.tasks_by_id[task_id]
            sanitized_nodes.append(
                task.model_copy(
                    update={
                        "task_id": ids[task_id],
                        "depends_on": [ids[dep] for dep in task.depends_on],
                        "arg_refs": {
                            name: ref.model_copy(update={"from_task_id": ids[ref.from_task_id]})
                            for name, ref in task.arg_refs.items()
                        },
                    }
                )
            )
        return self._execute_tasks(sanitized_nodes, on_plan=on_plan)

    def _execute_tasks(
        self,
        tasks: list[ReadTaskSpec],
        *,
        on_plan: Callable[[ValidatedTaskGraph], None] | None = None,
    ) -> BatchExecutionResult:
        self.guard("shadow_read_dispatch")
        graph = validate_read_task_graph(tasks)
        if on_plan is not None:
            on_plan(graph)
        admission = SharedReadAdmission(
            self.engine,
            replace(self.scope, grants=frozenset(task.tool_name for task in tasks)),
            logical_limit=get_settings().agent_max_total_read_tools,
            fresh_only=True,
        )
        # The persistent incident ledger is the only logical reservation. B1 owns scheduling,
        # and admission refunds requests that never link to a physical attempt.
        source = self.scope.commerce_source

        def execute(tool: str, args: dict[str, Any]) -> ToolResult:
            if source is None or self.scope.material_revision is None:
                raise PermissionError("COMMERCE_PIN_REQUIRED")
            return snapshot_read(
                source,
                self.scope.session_id,
                self.scope.material_revision,
                tool,
                args,
                self.deadline.remaining_seconds(),
            )

        return ReadTaskScheduler(
            source_system=self.scope.source_system,
            source_binding_id=self.scope.source_binding_id,
            scope_expectation=source.expectation() if source else None,
            tool_executor_factory=(lambda: execute) if source else None,
            session_id=self.scope.session_id,
            case_id=self.scope.case_id,
            shared_admission=admission,
            max_concurrency=get_settings().agent_max_parallel_reads,
        ).execute_graph(
            graph,
            deadline_monotonic=self.deadline.deadline_monotonic,
            check_guard=self.guard,
        )

    def fact(self, read: ShadowRead, result: ToolResult | None) -> bool:
        if result is None or result.shared_use != "PHYSICAL" or not result.shared_attempt_id:
            return False
        if self.scope.commerce_source:
            return (
                result.data.get("order_id") == self.scope.order_id
                and (
                    read is ShadowRead.ORDER
                    or result.data.get("payment_id") == self.scope.payment_id
                )
                and classify_observation(
                    read.value,
                    result,
                    expected_session=self.scope.session_id,
                    expected_source="COMMERCE_HTTP",
                    scope=self.scope.commerce_source.expectation(),
                )
                is ObservationKind.OBSERVED_FACT
            )
        expected_ref = self.scope.payment_id if read is ShadowRead.PAYMENT else self.scope.order_id
        field = "payment_id" if read is ShadowRead.PAYMENT else "order_id"
        return (
            result.data.get(field) == expected_ref
            and result.source_mode == "MOCK"
            and classify_observation(
                read.value,
                result,
                expected_session=self.scope.session_id,
                expected_source="SIMULATOR",
            )
            is ObservationKind.OBSERVED_FACT
        )

    def current_pair(
        self,
        order: ToolResult,
        payment: ToolResult,
        *,
        require_empty_refunds: bool = False,
        webhook_event: str | None = None,
    ) -> bool:
        """Final publication guard. Lock exact versioned order and scoped ledger row briefly."""
        self.guard("shadow_sufficiency")
        with Session(self.engine) as db, db.begin():
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            return self.pair_matches(
                db,
                order,
                payment,
                require_empty_refunds=require_empty_refunds,
                webhook_event=webhook_event,
            )

    def pair_matches(
        self,
        db: Session,
        order: ToolResult,
        payment: ToolResult,
        *,
        require_empty_refunds: bool,
        webhook_event: str | None,
    ) -> bool:
        self.scope.validate(db, lock=True)
        if (
            require_empty_refunds
            and db.scalar(
                select(SimRefund.id)
                .where(
                    SimRefund.session_id == self.scope.session_id,
                    or_(
                        SimRefund.payment_id == self.scope.payment_id,
                        SimRefund.order_id == self.scope.order_id,
                    ),
                )
                .limit(1)
            )
            is not None
        ):
            return False
        if (
            webhook_event is not None
            and db.scalar(
                select(SimPaymentEvent.id).where(
                    SimPaymentEvent.id == webhook_event,
                    SimPaymentEvent.session_id == self.scope.session_id,
                    SimPaymentEvent.payment_id == self.scope.payment_id,
                    SimPaymentEvent.event_type == "WEBHOOK_RECEIVED",
                    SimPaymentEvent.source_mode == "MOCK",
                )
            )
            is None
        ):
            return False
        o = db.scalar(
            select(SimOrder)
            .where(SimOrder.session_id == self.scope.session_id, SimOrder.id == self.scope.order_id)
            .with_for_update(read=True)
        )
        p = db.scalar(
            select(SimPayment)
            .where(
                SimPayment.session_id == self.scope.session_id,
                SimPayment.id == self.scope.payment_id,
            )
            .with_for_update(read=True)
        )
        return (
            o is not None
            and p is not None
            and p.order_id == o.id
            and o.source_mode == p.source_mode == "MOCK"
            and p.provider == "LOCAL_MOCK"
            and (o.version, o.status, o.payment_status, o.grand_total, o.currency)
            == (
                order.data.get("version"),
                order.data.get("status"),
                order.data.get("payment_status"),
                order.data.get("grand_total"),
                order.data.get("currency"),
            )
            and (
                p.status,
                p.amount,
                p.currency,
                p.verified_at.isoformat() if p.verified_at else None,
            )
            == (
                payment.data.get("status"),
                payment.data.get("amount"),
                payment.data.get("currency"),
                payment.data.get("verified_at"),
            )
        )

    def reason(
        self,
        *,
        role: ShadowRole,
        offered: ShadowRead,
        payment_verified: bool,
        alternative: ShadowRead | None = None,
        planner: AgentPlannerAdapter,
        registry: AgentRegistry,
        budget: BudgetNode,
        agent_id: str | None = None,
        conflict: bool = False,
        obligation_context: tuple[str, ...] = (),
    ) -> AgentStepDecision:
        self.guard("shadow_model")
        if offered not in _READ_GRANTS[role]:
            raise PermissionError("SHADOW_MODEL_READ_NOT_GRANTED")
        # Only fixed literals and typed booleans enter ANY lane of the provider request.
        # No raw IDs, context builder, claims, findings, memory, errors or tool payload.
        options = (offered,) if alternative is None else (offered, alternative)
        if not set(options) <= _READ_GRANTS[role]:
            raise PermissionError("SHADOW_MODEL_READ_NOT_GRANTED")
        offers = []
        for read in options:
            alias = "payment" if read in {ShadowRead.PAYMENT, ShadowRead.REFUNDS} else "order"
            offers.append({"tool_name": read.value, "args": {f"{alias}_id": alias}})
        message = json.dumps(
            {
                "role": role.value,
                "payment_verified": payment_verified,
                "conflicting_evidence": conflict,
                "obligation_context": obligation_context,
                "offered_tool_calls": offers,
            }
        )
        agent = agent_id or ("finance_agent" if role is ShadowRole.LEAD else role.value)
        try:
            definition = registry.resolve(agent)
        except KeyError as exc:
            raise PermissionError("ADAPTIVE_AGENT_NOT_REGISTERED") from exc
        if agent_id is not None and (
            definition.activation_state != AgentActivationState.ENABLED
            or not {read.value for read in options} <= definition.allowed_read_tools
        ):
            raise PermissionError("ADAPTIVE_AGENT_NOT_ELIGIBLE")
        state = registry.create_isolated_state(
            agent,
            session_id=self.scope.session_id,
            merchant_id="MERCHANT_MOCK_01",
            world_epoch=self.scope.world_epoch,
            case_id=self.scope.case_id,
            incident_id=self.scope.incident_id,
            assigned_objective="Check evidence gap",
            fencing_checker=lambda: self._fence(),
        )
        state.agent_run_id = self.scope.run_id
        profile = {
            ShadowRole.LEAD: GeminiTask.PLANNER,
            ShadowRole.CRITIC: GeminiTask.ROLE_SYNTHESIS,
        }.get(role, GeminiTask.ROLE_SELECTION)
        difficulty = 1
        if get_settings().gemini_dynamic_routing_enabled:
            if conflict:
                difficulty = 3
            elif len(options) > 1:
                difficulty = 2
        profile_token = GEMINI_TASK.set((profile, difficulty))
        try:
            turn = reason_once(
                planner,
                system_prompt=_SYSTEM,
                user_message=message,
                state=state,
                definition=definition,
                budget=budget,
                deadline=self.deadline,
            )
        finally:
            GEMINI_TASK.reset(profile_token)
        self.guard("shadow_model_receipt")
        return turn.decision

    def _fence(self) -> bool:
        self.guard("shadow_fence")
        return True

    @staticmethod
    def accepts(choice: AgentStepDecision, offered: ShadowRead) -> bool:
        if choice.action_kind is not AgentStepActionKind.READ_TOOL:
            return False
        call = choice.tool_calls[0]
        alias = "payment" if offered in {ShadowRead.PAYMENT, ShadowRead.REFUNDS} else "order"
        return (
            not call.force_refresh
            and call.tool_name == offered.value
            and call.args == {f"{alias}_id": alias}
        )
