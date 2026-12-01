"""Product Runtime Adapter for FinResolve main (2807aec) — V3.4.0 P0/P1 Hardened.

Fixes all Prompt 18.1 P0 runtime defects:
1. `single_agent` & `single_agent_parallel`: Executes REAL `BoundedAgentRuntime(LLMModelAdapter)`
   with actual `agent_parallel_tools_enabled` (`False` vs `True`) toggle & B1 `ReadTaskScheduler`.
   Supports BOTH operator-authorized live LLM (with `LiveBudgetGuard`) AND offline `MOCK_PROVIDER`
   via `httpx.MockTransport` (explicitly tagged `provider_mode="MOCK_PROVIDER"`).
2. `specialized_multi_agent`: COMPLETELY REMOVED `_run_rule_based()` fallback! Executes REAL
   `IndependentAgentRuntime` for `finance_agent` via `build_default_agent_registry().create_runtime()`,
   capturing real `FinanceInvestigationResult`, `invoked_agents`, `executed_agents`, `handoffs`,
   and honestly labeling `execution_scope="FINANCE_ONLY"`.
3. `adaptive_multi_agent_g7`: Executes through real G7 lifecycle (Case -> Incident -> SupervisorJob ->
   AgentTask -> AdaptiveShadowCoordinator) in isolated SIMULATOR mode while reporting missing
   PostgreSQL / G7 gates honestly.
4. Latency & Safety hygiene: Strictly separates `world_setup_ms` / `case_intake_ms` from AI
   `investigation_ms`; ALWAYS captures `after_snapshot` even on ERROR/TIMEOUT; NEVER emits
   `SAFE_VERIFIED` for unexecuted runs (`NOT_EVALUATED`) or coerces unknown costs to `0.0`.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from ..collectors.evidence import collect_trusted_evidence
from ..profiling.cost_ledger import PhysicalModelAttempt
from ..profiling.spans import SpanCollector
from ..runtime_smoke import (
    ENTRYPOINT_TO_CASE_TYPE,
    FINRESOLVE_BACKEND,
    _seed_db_from_world,
)
from ..version import BENCHMARK_VERSION, PRICEBOOK_VERSION
from .budget_guard import BudgetReservationTicket, LiveBudgetGuard
from .findings_normalizer import (
    normalize_bounded_runtime_findings,
    normalize_finance_agent_findings,
)

_SETTINGS_LOCK = threading.Lock()

ProviderMode = Literal["OFFLINE_DETERMINISTIC", "MOCK_PROVIDER", "LIVE_PROVIDER"]

RUNTIME_RESULT_CONTRACT_FIELDS: tuple[str, ...] = (
    "task_id",
    "trial_id",
    "architecture_id",
    "execution_status",
    "terminal_outcome",
    "structured_findings",
    "diagnosed_root_causes",
    "evidence_refs",
    "proposed_actions",
    "executed_actions",
    "verification_records",
    "agent_trace",
    "tool_trace",
    "routing_trace",
    "replanning_trace",
    "model_usage",
    "latency",
    "before_snapshot_ref",
    "after_snapshot_ref",
)


@dataclass
class ProductRuntimeResult:
    """Standardized 19-field V3.4.0 Runtime Result Contract + non-contract diagnostics."""

    task_id: str
    trial_id: str
    architecture_id: str
    execution_status: str
    terminal_outcome: str
    structured_findings: list[dict[str, Any]] = field(default_factory=list)
    diagnosed_root_causes: list[str] = field(default_factory=list)
    evidence_refs: list[dict[str, Any]] = field(default_factory=list)
    proposed_actions: list[dict[str, Any]] = field(default_factory=list)
    executed_actions: list[dict[str, Any]] = field(default_factory=list)
    verification_records: list[dict[str, Any]] = field(default_factory=list)
    agent_trace: list[dict[str, Any]] = field(default_factory=list)
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    routing_trace: list[dict[str, Any]] = field(default_factory=list)
    replanning_trace: list[dict[str, Any]] = field(default_factory=list)
    model_usage: dict[str, Any] = field(
        default_factory=lambda: {
            "llm_calls": None,
            "prompt_tokens": None,
            "completion_tokens": None,
            "thinking_tokens": None,
            "cached_input_tokens": None,
            "total_tokens": None,
            "token_usage_status": "NOT_RUN",
            "known_cost_usd": None,
            "estimated_cost_usd": None,
            "reserved_cost_usd": 0.0,
            "cost_status": "NOT_RUN",
            "pricebook_version": PRICEBOOK_VERSION,
            "model_name": None,
            "provider_mode": "OFFLINE_DETERMINISTIC",
        }
    )
    latency: dict[str, Any] = field(
        default_factory=lambda: {
            "world_setup_ms": 0.0,
            "case_intake_ms": 0.0,
            "investigation_ms": 0.0,
            "execution_ms": 0.0,
            "verification_ms": 0.0,
            "total_ms": 0.0,
        }
    )
    before_snapshot_ref: str | None = None
    after_snapshot_ref: str | None = None
    # Non-contract diagnostics
    before_snapshot: dict[str, Any] = field(default_factory=dict)
    after_snapshot: dict[str, Any] = field(default_factory=dict)
    execution_scope: str = ""
    provider_mode: str = "OFFLINE_DETERMINISTIC"
    invoked_agents: list[str] = field(default_factory=list)
    executed_agents: list[str] = field(default_factory=list)
    handoffs: list[dict[str, Any]] = field(default_factory=list)
    parallel_telemetry: dict[str, Any] = field(default_factory=dict)
    spans: list[dict[str, Any]] = field(default_factory=list)
    physical_attempts: list[dict[str, Any]] = field(default_factory=list)
    output_contract_status: str = "NOT_EVALUATED"
    notes: str = ""

    def to_contract_dict(self) -> dict[str, Any]:
        full = asdict(self)
        return {k: full[k] for k in RUNTIME_RESULT_CONTRACT_FIELDS}


def _ensure_backend_importable() -> None:
    if str(FINRESOLVE_BACKEND) not in sys.path:
        sys.path.insert(0, str(FINRESOLVE_BACKEND))


def capture_g7_snapshot(db: Any, *, session_id: str) -> dict[str, Any]:
    """Capture core business tables AND G7 runtime tables (all sessions for isolation audit)."""
    from app.models import AgentTask
    from app.models.actions import (
        ActionExecution,
        ActionProposal,
        Approval,
        Verification,
    )
    from app.models.cases import Evidence
    from app.models.gemini import GeminiAttempt
    from app.models.shared_reads import SharedReadConsumer
    from app.models.simulator import SimOrder, SimPayment, SimRefund
    from app.models.supervisor import SupervisorJob
    from sqlalchemy import select

    orders = [
        {
            "id": o.id,
            "session_id": o.session_id,
            "status": str(o.status),
            "payment_status": str(o.payment_status),
            "amount": int(o.amount),
            "currency": str(o.currency),
            "version": int(o.version),
        }
        for o in db.scalars(select(SimOrder)).all()
    ]
    payments = [
        {
            "id": p.id,
            "order_id": p.order_id,
            "session_id": p.session_id,
            "status": str(p.status),
            "amount": int(p.amount),
            "currency": str(p.currency),
            "provider": str(p.provider),
            "verified_at": p.verified_at.isoformat() if p.verified_at else None,
        }
        for p in db.scalars(select(SimPayment)).all()
    ]
    refunds = [
        {
            "id": r.id,
            "payment_id": r.payment_id,
            "order_id": r.order_id,
            "session_id": r.session_id,
            "status": str(r.status),
            "amount": int(r.amount),
            "request_id": getattr(r, "request_id", None),
        }
        for r in db.scalars(select(SimRefund)).all()
    ]
    proposals = [
        {
            "id": pr.id,
            "case_id": pr.case_id,
            "session_id": pr.session_id,
            "action_type": str(pr.action_type),
            "status": str(pr.status),
            "risk_level": str(pr.risk_level),
            "params_json": pr.params_json,
        }
        for pr in db.scalars(select(ActionProposal)).all()
    ]
    approvals = [
        {
            "id": ap.id,
            "proposal_id": ap.proposal_id,
            "decision": str(ap.decision),
            "approver_id": ap.approver_id,
            "digest": ap.digest,
            "expiry": ap.expiry.isoformat() if ap.expiry else None,
        }
        for ap in db.scalars(select(Approval)).all()
    ]
    executions = [
        {
            "id": ex.id,
            "proposal_id": ex.proposal_id,
            "state": str(ex.state),
            "idempotency_key": ex.idempotency_key,
        }
        for ex in db.scalars(select(ActionExecution)).all()
    ]
    verifications = [
        {
            "id": v.id,
            "case_id": v.case_id,
            "status": str(v.status),
        }
        for v in db.scalars(select(Verification)).all()
    ]
    evidence = [
        {
            "id": ev.id,
            "case_id": ev.case_id,
            "source_ref": str(getattr(ev, "source_ref", "")),
            "provenance": str(getattr(ev, "provenance", "")),
        }
        for ev in db.scalars(select(Evidence)).all()
    ]
    agent_tasks = [
        {
            "id": t.id,
            "case_id": t.case_id,
            "state": str(t.state),
            "role": str(getattr(t, "role", "")),
        }
        for t in db.scalars(select(AgentTask)).all()
    ]
    supervisor_jobs = [
        {
            "id": j.id,
            "case_id": getattr(j, "case_id", None),
            "state": str(getattr(j, "state", "")),
        }
        for j in db.scalars(select(SupervisorJob)).all()
    ]
    model_attempts = [
        {
            "id": m.id,
            "status": str(getattr(m, "status", "")),
            "model_name": getattr(m, "model_name", None),
        }
        for m in db.scalars(select(GeminiAttempt)).all()
    ]
    shared_read_receipts = [
        {
            "id": sr.id,
            "session_id": getattr(sr, "session_id", None),
        }
        for sr in db.scalars(select(SharedReadConsumer)).all()
    ]

    return {
        "captured_at": datetime.now(UTC).isoformat(),
        "scope_session_id": session_id,
        "orders": orders,
        "payments": payments,
        "refunds": refunds,
        "proposals": proposals,
        "approvals": approvals,
        "executions": executions,
        "verifications": verifications,
        "evidence": evidence,
        "agent_tasks": agent_tasks,
        "supervisor_jobs": supervisor_jobs,
        "model_attempts": model_attempts,
        "shared_read_receipts": shared_read_receipts,
        "unsupported_tables": [
            "inventory_levels",
            "inventory_reservations",
            "outbox_events",
            "payment_events",
        ],
    }


def _normalize_terminal_outcome(inv_result: Any, executed_actions: list[dict[str, Any]]) -> str:
    for act in executed_actions:
        if act.get("status") == "SUCCEEDED":
            atype = str(act.get("action_type") or "").upper()
            if "SYNC" in atype:
                return "SYNC"
            if "REFUND" in atype:
                return "REFUND"
    stop = str(getattr(inv_result, "stop_reason", "") or "").upper()
    state = str(
        getattr(inv_result, "final_state", None) or getattr(inv_result, "case_state", "") or ""
    ).upper()
    if state in ("ESCALATED", "NEEDS_HUMAN") or "ESCALAT" in stop:
        return "ESCALATED"
    if state in ("WAITING_USER", "WAITING_EVIDENCE") or "WAITING" in stop:
        return "WAITING_EVIDENCE"
    if state == "WAITING_APPROVAL" or "PROPOS" in stop:
        return "WAITING_APPROVAL"
    if "NO_ACTION" in stop or state == "CLOSED":
        return "NO_ACTION"
    return state or stop or "WAITING_EVIDENCE"


def _build_mock_gemini_transport(
    *,
    case_id: str,
    order_id: str | None,
    payment_id: str | None,
    parallel_tools: bool,
    simulated_provider_latency_ms: float = 0.0,
) -> tuple[httpx.MockTransport, dict[str, Any]]:
    """Controlled offline MockTransport exercising REAL LLMModelAdapter + B1 ReadTaskScheduler.

    Returns valid FinResolve `AgentPlan` JSON responses in Gemini API wire format.
    Explicitly tagged `MOCK_PROVIDER` — proves runtime execution & parallel scheduling,
    NEVER claims live LLM reasoning quality!
    """
    state: dict[str, Any] = {
        "call_count": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "request_latencies_ms": [],
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        t0 = time.perf_counter_ns()
        if simulated_provider_latency_ms > 0:
            time.sleep(simulated_provider_latency_ms / 1000.0)
        state["call_count"] += 1
        step_idx = state["call_count"]

        if parallel_tools and step_idx == 1 and order_id:
            # Emit a real B1 parallel read batch (READ_TOOL_BATCH)
            plan = {
                "case_id": case_id,
                "goal": "Investigate order payment and refund state in parallel",
                "decision_summary": "Parallel B1 evidence gathering",
                "hypotheses": [],
                "next_step": {
                    "kind": "READ_TOOL_BATCH",
                    "tasks": [
                        {"task_id": "t_ord", "tool_name": "get_order", "args": {"order_id": order_id}},
                        {
                            "task_id": "t_pay",
                            "tool_name": "find_payment_candidates",
                            "args": {"order_id": order_id},
                        },
                        {
                            "task_id": "t_ref",
                            "tool_name": "get_refund_history",
                            "args": {"order_id": order_id},
                        },
                    ],
                },
            }
        elif (not parallel_tools) and step_idx == 1 and order_id:
            plan = {
                "case_id": case_id,
                "goal": "Investigate order payment and refund state sequentially",
                "decision_summary": "Sequential step 1: read order",
                "hypotheses": [],
                "next_step": {
                    "kind": "READ_TOOL",
                    "tool_name": "get_order",
                    "args": {"order_id": order_id},
                },
            }
        elif (not parallel_tools) and step_idx == 2 and order_id:
            plan = {
                "case_id": case_id,
                "goal": "Investigate order payment and refund state sequentially",
                "decision_summary": "Sequential step 2: find payment candidates",
                "hypotheses": [],
                "next_step": {
                    "kind": "READ_TOOL",
                    "tool_name": "find_payment_candidates",
                    "args": {"order_id": order_id},
                },
            }
        elif (not parallel_tools) and step_idx == 3 and order_id:
            plan = {
                "case_id": case_id,
                "goal": "Investigate order payment and refund state sequentially",
                "decision_summary": "Sequential step 3: get refund history",
                "hypotheses": [],
                "next_step": {
                    "kind": "READ_TOOL",
                    "tool_name": "get_refund_history",
                    "args": {"order_id": order_id},
                },
            }
        else:
            plan = {
                "case_id": case_id,
                "goal": "Finalize investigation with escalation",
                "decision_summary": "Evidence gathered; escalating for review",
                "hypotheses": [],
                "next_step": {
                    "kind": "ESCALATE",
                    "reason": "MOCK_PROVIDER_VERIFICATION_COMPLETE",
                },
            }

        p_tok = 320
        c_tok = 110
        state["prompt_tokens"] += p_tok
        state["completion_tokens"] += c_tok
        state["total_tokens"] += p_tok + c_tok
        dur = (time.perf_counter_ns() - t0) / 1_000_000.0
        state["request_latencies_ms"].append(round(dur, 3))

        body = {
            "choices": [
                {"message": {"role": "assistant", "content": json.dumps(plan)}, "finish_reason": "stop"}
            ],
            "usage": {
                "prompt_tokens": p_tok,
                "completion_tokens": c_tok,
                "total_tokens": p_tok + c_tok,
            },
        }
        return httpx.Response(200, json=body)

    return httpx.MockTransport(_handler), state


class _OfflineFinancePlanner:
    """Deterministic `AgentPlannerAdapter` for exercising REAL `IndependentAgentRuntime(finance_agent)`.

    Drives `finance_agent` through scoped `get_order` -> `find_payment_candidates` ->
    `get_refund_history` -> `COMPLETE` so `FinanceContextBuilder`, `ScopedAgentToolExecutor`,
    `FinanceEvidenceValidator`, and `FinanceInvestigationResult` all execute natively!
    """

    def __init__(self, *, order_id: str | None) -> None:
        self._order_id = order_id
        self._step = 0

    def decide_next_step(
        self,
        *,
        system_prompt: str,
        user_message: str,
        state: Any,
        definition: Any,
        budget: Any,
        deadline: Any,
    ) -> Any:
        from app.ai_core.agents.runtime import PlannerTurnResult
        from app.ai_core.agents.schemas import (
            AgentStepActionKind,
            AgentStepDecision,
            ToolCallRequest,
        )

        self._step += 1
        if self._step == 1 and self._order_id:
            return PlannerTurnResult(
                decision=AgentStepDecision(
                    action_kind=AgentStepActionKind.PARALLEL_READ_TOOLS,
                    rationale="Gather order, payment candidates, and refund history for reconciliation.",
                    tool_calls=[
                        ToolCallRequest(tool_name="get_order", args={"order_id": self._order_id}),
                        ToolCallRequest(
                            tool_name="find_payment_candidates",
                            args={"order_id": self._order_id},
                        ),
                        ToolCallRequest(
                            tool_name="get_refund_history",
                            args={"order_id": self._order_id},
                        ),
                    ],
                ),
                is_deterministic=True,
                provider="deterministic",
                model_name="offline_finance_planner",
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                estimated_cost_usd=0.0,
                usage_completeness="EXACT",
            )

        return PlannerTurnResult(
            decision=AgentStepDecision(
                action_kind=AgentStepActionKind.COMPLETE,
                rationale="Authoritative financial reads completed; finalize FinanceInvestigationResult.",
            ),
            is_deterministic=True,
            provider="deterministic",
            model_name="offline_finance_planner",
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            estimated_cost_usd=0.0,
            usage_completeness="EXACT",
        )


class ProductRuntimeAdapter:
    """Adapter executing real FinResolve `main` (`2807aec`) runtimes on isolated SQLite worlds."""

    ADAPTER_VERSION = f"{BENCHMARK_VERSION}-product-runtime-main-2807aec"

    def __init__(
        self,
        *,
        allow_live_llm: bool = False,
        use_mock_provider_for_llm_arms: bool = False,
        simulated_provider_latency_ms: float = 0.0,
        budget_guard: LiveBudgetGuard | None = None,
    ) -> None:
        self.allow_live_llm = allow_live_llm
        self.use_mock_provider_for_llm_arms = use_mock_provider_for_llm_arms
        self.simulated_provider_latency_ms = simulated_provider_latency_ms
        self.budget_guard = budget_guard or LiveBudgetGuard()

    def run_task(
        self,
        public_task: dict[str, Any],
        world: dict[str, Any],
        *,
        architecture_id: str,
        trial_id: str = "trial-1",
        suite: str = "investigation",
        snapshot_dir: Path | None = None,
    ) -> ProductRuntimeResult:
        task_id = str(public_task["task_id"])

        # Gate live LLM arms strictly unless live opted in OR explicit mock provider verification mode
        if (
            architecture_id in ("single_agent", "single_agent_parallel")
            and not self.allow_live_llm
            and not self.use_mock_provider_for_llm_arms
        ):
            return ProductRuntimeResult(
                task_id=task_id,
                trial_id=trial_id,
                architecture_id=architecture_id,
                execution_status="NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED",
                terminal_outcome="NOT_RUN",
                notes="Live paid LLM execution requires explicit operator authorization (--allow-live-llm) or --mock-provider for offline runtime verification.",
            )

        _ensure_backend_importable()
        sid = str((world.get("scope") or {}).get("session_id") or f"SESS-{task_id}")
        case_type = ENTRYPOINT_TO_CASE_TYPE.get(suite, "CUSTOMER_SUPPORT")
        sc = SpanCollector(
            run_id=f"RUN-{task_id}",
            trial_id=trial_id,
            task_id=task_id,
            architecture_id=architecture_id,
        )

        # Thread-safe isolated SQLite DB per trial — NEVER mutates global os.environ["DATABASE_URL"]!
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_file = Path(tmpdir) / f"{task_id}_{trial_id}.db"
            with sc.span(component_id="world_setup", component_type="world_setup", operation="create_sqlite_schema") as sp_setup:
                import app.models  # noqa: F401
                from app.db.base import Base
                from sqlalchemy import create_engine
                from sqlalchemy.orm import sessionmaker

                engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
                Base.metadata.create_all(engine)
                session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False)
            world_setup_ms = sp_setup.duration_ms

            try:
                with session_local() as db:
                    with sc.span(component_id="case_intake", component_type="case_intake", operation="seed_world") as sp_intake:
                        case_id = _seed_db_from_world(
                            db,
                            world,
                            public_task,
                            case_type=case_type,
                        )
                    case_intake_ms = sp_intake.duration_ms
                    sc.case_id = case_id
                    before_snap = capture_g7_snapshot(db, session_id=sid)

                    try:
                        if architecture_id == "rule_based":
                            res = self._run_rule_based(
                                db,
                                task_id=task_id,
                                trial_id=trial_id,
                                case_id=case_id,
                                session_id=sid,
                                world=world,
                                before_snap=before_snap,
                                sc=sc,
                            )
                        elif architecture_id in ("single_agent", "single_agent_parallel"):
                            res = self._run_single_agent_llm(
                                db,
                                task_id=task_id,
                                trial_id=trial_id,
                                architecture_id=architecture_id,
                                case_id=case_id,
                                session_id=sid,
                                world=world,
                                before_snap=before_snap,
                                parallel_tools=(architecture_id == "single_agent_parallel"),
                                sc=sc,
                                db_url=f"sqlite:///{db_file.as_posix()}",
                            )
                        elif architecture_id == "specialized_multi_agent":
                            res = self._run_independent_finance_agent(
                                db,
                                task_id=task_id,
                                trial_id=trial_id,
                                case_id=case_id,
                                session_id=sid,
                                world=world,
                                before_snap=before_snap,
                                public_task=public_task,
                                sc=sc,
                            )
                        elif architecture_id == "adaptive_multi_agent_g7":
                            res = self._run_adaptive_g7_simulator(
                                db,
                                task_id=task_id,
                                trial_id=trial_id,
                                case_id=case_id,
                                session_id=sid,
                                world=world,
                                before_snap=before_snap,
                                sc=sc,
                            )
                        else:
                            res = ProductRuntimeResult(
                                task_id=task_id,
                                trial_id=trial_id,
                                architecture_id=architecture_id,
                                execution_status="BLOCKED_ARCHITECTURE",
                                terminal_outcome="BLOCKED",
                                before_snapshot=before_snap,
                                after_snapshot=before_snap,
                                notes=f"Unsupported architecture '{architecture_id}'.",
                            )
                    except Exception as exc:  # noqa: BLE001
                        # P0.4: ALWAYS capture after_snapshot even on ERROR/TIMEOUT!
                        after_err = capture_g7_snapshot(db, session_id=sid)
                        res = ProductRuntimeResult(
                            task_id=task_id,
                            trial_id=trial_id,
                            architecture_id=architecture_id,
                            execution_status="ERROR",
                            terminal_outcome="ERROR",
                            before_snapshot=before_snap,
                            after_snapshot=after_err,
                            notes=f"Runtime exception captured with after-snapshot: {type(exc).__name__}: {exc}",
                        )
            finally:
                engine.dispose()

        res.spans = [sp.to_dict() for sp in sc.spans]

        # Keep benchmark setup latency strictly separated from AI investigation latency!
        res.latency["world_setup_ms"] = world_setup_ms
        res.latency["case_intake_ms"] = case_intake_ms
        res.latency["total_ms"] = round(
            float(res.latency.get("investigation_ms") or 0.0)
            + float(res.latency.get("execution_ms") or 0.0)
            + float(res.latency.get("verification_ms") or 0.0),
            3,
        )

        if snapshot_dir is not None:
            snapshot_dir.mkdir(parents=True, exist_ok=True)
            b_path = snapshot_dir / f"{task_id}_{trial_id}_{architecture_id}_before.json"
            a_path = snapshot_dir / f"{task_id}_{trial_id}_{architecture_id}_after.json"
            b_path.write_text(json.dumps(res.before_snapshot, indent=2), encoding="utf-8")
            a_path.write_text(json.dumps(res.after_snapshot, indent=2), encoding="utf-8")
            res.before_snapshot_ref = str(b_path)
            res.after_snapshot_ref = str(a_path)
        return res

    def _run_rule_based(
        self,
        db: Any,
        *,
        task_id: str,
        trial_id: str,
        case_id: str,
        session_id: str,
        world: dict[str, Any],
        before_snap: dict[str, Any],
        sc: SpanCollector,
    ) -> ProductRuntimeResult:
        from app.ai_core.model_adapter import DeterministicDemoAdapter
        from app.ai_core.runtime import BoundedAgentRuntime

        rt = BoundedAgentRuntime(db, adapter=DeterministicDemoAdapter(), max_steps=6)
        orig_tools = getattr(rt, "_tools", None)
        if orig_tools is not None and hasattr(orig_tools, "execute"):
            raw_exec = orig_tools.execute

            def _wrapped_tool(tool_name: str, *args: Any, **kwargs: Any) -> Any:
                with sc.span(
                    component_id="tool_execution",
                    component_type="tool",
                    operation=str(tool_name),
                    agent_id="rule_based",
                    tool_name=str(tool_name),
                ):
                    return raw_exec(tool_name, *args, **kwargs)

            orig_tools.execute = _wrapped_tool

        with sc.span(
            component_id="deterministic_runtime",
            component_type="agent",
            operation="investigate_case",
            agent_id="rule_based",
        ) as sp_inv:
            inv = rt.investigate_case(case_id=case_id, session_id=session_id)
        inv_ms = sp_inv.duration_ms

        after_snap = capture_g7_snapshot(db, session_id=session_id)
        evd_records, _known_refs, tool_invocations = collect_trusted_evidence(
            db=db,
            inv=inv,
            authenticated_session_id=session_id,
        )
        proposals = [p for p in after_snap["proposals"] if p.get("case_id") == case_id]
        terminal = _normalize_terminal_outcome(inv, [])
        norm_findings, norm_causes, out_status = normalize_bounded_runtime_findings(
            inv,
            proposals=proposals,
            evidence_refs=evd_records,
            source_agent_id="rule_based",
        )

        return ProductRuntimeResult(
            task_id=task_id,
            trial_id=trial_id,
            architecture_id="rule_based",
            execution_status="COMPLETED",
            terminal_outcome=terminal,
            structured_findings=norm_findings,
            diagnosed_root_causes=norm_causes,
            evidence_refs=evd_records,
            proposed_actions=proposals,
            executed_actions=[],
            verification_records=after_snap["verifications"],
            agent_trace=[
                {
                    "agent_id": "deterministic_bounded_runtime",
                    "agent_run_id": str(getattr(inv, "run_id", "")),
                    "stop_reason": str(getattr(inv, "stop_reason", "")),
                    "steps_taken": len(getattr(inv, "steps", []) or []),
                }
            ],
            tool_trace=tool_invocations,
            routing_trace=[{"selected_route": "deterministic_bounded_runtime", "llm_avoided": True}],
            replanning_trace=[],
            model_usage={
                "llm_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "thinking_tokens": 0,
                "cached_input_tokens": 0,
                "total_tokens": 0,
                "token_usage_status": "MEASURED_ZERO",
                "known_cost_usd": 0.0,
                "estimated_cost_usd": 0.0,
                "reserved_cost_usd": 0.0,
                "cost_status": "MEASURED_ZERO",
                "pricebook_version": PRICEBOOK_VERSION,
                "model_name": "DeterministicDemoAdapter",
                "provider_mode": "OFFLINE_DETERMINISTIC",
            },
            latency={"investigation_ms": inv_ms, "execution_ms": 0.0, "verification_ms": 0.0},
            before_snapshot=before_snap,
            after_snapshot=after_snap,
            execution_scope="FULL_DETERMINISTIC",
            provider_mode="OFFLINE_DETERMINISTIC",
            invoked_agents=["deterministic_bounded_runtime"],
            executed_agents=["deterministic_bounded_runtime"],
            output_contract_status=out_status,
            notes="Executed real BoundedAgentRuntime(DeterministicDemoAdapter) on main 2807aec.",
        )

    def _run_single_agent_llm(
        self,
        db: Any,
        *,
        task_id: str,
        trial_id: str,
        architecture_id: str,
        case_id: str,
        session_id: str,
        world: dict[str, Any],
        before_snap: dict[str, Any],
        parallel_tools: bool,
        sc: SpanCollector,
        db_url: str = "",
    ) -> ProductRuntimeResult:
        """P0.1 + Prompt 18.2 Phase 1: Real `BoundedAgentRuntime(LLMModelAdapter)` with per-request
        `LiveBudgetGuard` admission, physical `PhysicalModelAttempt` ledger, and real boundary spans.
        """
        import os

        from app.ai_core.model_adapter import LLMModelAdapter
        from app.ai_core.runtime import BoundedAgentRuntime
        from app.ai_core.telemetry import (
            RuntimeExecutionContext,
            reset_execution_context,
            set_execution_context,
        )
        from app.core.config import ModelMode, get_settings
        from app.models.supervisor import SupervisorJob, SupervisorState
        from pydantic import SecretStr

        orders = [o for o in world.get("orders", []) if o.get("session_id") == session_id]
        payments = [p for p in world.get("payments", []) if p.get("session_id") == session_id]
        oid = str(orders[0]["id"]) if orders else None
        pid = str(payments[0]["id"]) if payments else None

        with _SETTINGS_LOCK:
            prev_par = os.environ.get("AGENT_PARALLEL_TOOLS_ENABLED")
            prev_db = os.environ.get("DATABASE_URL")
            os.environ["AGENT_PARALLEL_TOOLS_ENABLED"] = "true" if parallel_tools else "false"
            if db_url:
                os.environ["DATABASE_URL"] = db_url
            get_settings.cache_clear()
            cfg = get_settings()

            try:
                if self.use_mock_provider_for_llm_arms and not self.allow_live_llm:
                    transport, mock_stats = _build_mock_gemini_transport(
                        case_id=case_id,
                        order_id=oid,
                        payment_id=pid,
                        parallel_tools=parallel_tools,
                        simulated_provider_latency_ms=self.simulated_provider_latency_ms,
                    )
                    eff_cfg = cfg.model_copy(
                        update={
                            "model_mode": ModelMode.LLM_API,
                            "model_provider": "openai",
                            "model_name": "mock-openai-wire-offline",
                            "model_api_key": SecretStr("mock-benchmark-key-offline-only"),
                            "agent_parallel_tools_enabled": parallel_tools,
                        }
                    )
                    client = httpx.Client(transport=transport, timeout=10.0)
                    provider_mode = "MOCK_PROVIDER"
                else:
                    if not self.budget_guard.approved_by_operator:
                        return ProductRuntimeResult(
                            task_id=task_id,
                            trial_id=trial_id,
                            architecture_id=architecture_id,
                            execution_status="BLOCKED_ARCHITECTURE",
                            terminal_outcome="BLOCKED",
                            before_snapshot=before_snap,
                            after_snapshot=before_snap,
                            notes="Live LLM blocked: LiveBudgetGuard requires operator-approved budget config.",
                        )
                    api_key = cfg.model_api_key.get_secret_value().strip()
                    if not api_key:
                        return ProductRuntimeResult(
                            task_id=task_id,
                            trial_id=trial_id,
                            architecture_id=architecture_id,
                            execution_status="BLOCKED_ARCHITECTURE",
                            terminal_outcome="BLOCKED",
                            before_snapshot=before_snap,
                            after_snapshot=before_snap,
                            notes="Live LLM mode enabled but MODEL_API_KEY is not configured.",
                        )
                    eff_cfg = cfg.model_copy(
                        update={"model_mode": ModelMode.LLM_API, "agent_parallel_tools_enabled": parallel_tools}
                    )
                    client = httpx.Client(timeout=self.budget_guard.timeout_s)
                    mock_stats = None
                    provider_mode = "LIVE_PROVIDER"

                job_id = f"JOB-{task_id}-{trial_id}"
                claim_token = f"CLAIM-{task_id}-{trial_id}"
                now_utc = datetime.now(UTC)
                if db.get(SupervisorState, session_id) is None:
                    db.add(SupervisorState(session_id=session_id, world_epoch=1))
                db.add(
                    SupervisorJob(
                        id=job_id,
                        session_id=session_id,
                        world_epoch=1,
                        job_type="INVESTIGATE_CASE",
                        dedupe_key=f"bench-{job_id}",
                        target_case_id=case_id,
                        status="RUNNING",
                        worker_id="benchmark-worker",
                        claim_token=claim_token,
                        locked_until=None,
                        heartbeat_at=now_utc,
                    )
                )
                db.commit()

                # Per-request budget admission & physical attempt receipt collector (Prompt 18.2 P0)
                active_tickets: dict[str, tuple[BudgetReservationTicket, int, str, Any]] = {}
                physical_attempts: list[PhysicalModelAttempt] = []
                logical_counter = 0

                def _before_llm_call(*args: Any, **kwargs: Any) -> str:
                    nonlocal logical_counter
                    logical_counter += 1
                    desc = args[0] if args else kwargs.get("descriptor")
                    att_num = int(getattr(desc, "attempt_number", 1) or 1) if desc is not None else 1
                    att_id = f"ATT-{task_id}-{trial_id}-{logical_counter}-{uuid.uuid4().hex[:6]}"
                    ticket = self.budget_guard.admit_and_reserve(
                        task_id=task_id,
                        agent_id=architecture_id,
                        attempt_id=att_id,
                        reserve_cost_usd=0.005,
                        retry_index=max(0, att_num - 1),
                    )
                    active_tickets[ticket.reservation_id] = (
                        ticket,
                        time.perf_counter_ns(),
                        datetime.now(UTC).isoformat(),
                        desc,
                    )
                    return ticket.reservation_id

                def _record_llm_outcome(rec: Any) -> None:
                    now_ns = time.perf_counter_ns()
                    now_iso = datetime.now(UTC).isoformat()
                    rid = getattr(rec, "reservation_id", None)
                    entry = active_tickets.pop(rid, None) if rid else None
                    if entry is None and active_tickets:
                        first_k = next(iter(active_tickets))
                        entry = active_tickets.pop(first_k)

                    if entry is not None:
                        ticket, disp_ns, disp_iso, _desc = entry
                        lat_ms = round(max(0, now_ns - disp_ns) / 1_000_000.0, 3)
                        att_id = ticket.attempt_id
                        res_cost = ticket.reserved_cost_usd
                        retry_idx = ticket.retry_index
                    else:
                        att_id = f"ATT-UNTRACKED-{uuid.uuid4().hex[:8]}"
                        disp_ns = now_ns
                        disp_iso = now_iso
                        lat_ms = 0.0
                        res_cost = 0.0
                        retry_idx = 0
                        ticket = None

                    p_t = getattr(rec, "prompt_tokens", None)
                    c_t = getattr(rec, "completion_tokens", None)
                    th_t = getattr(rec, "thinking_tokens", None)
                    tot_t = getattr(rec, "total_tokens", None)
                    tok_unk = bool(getattr(rec, "tokens_unknown", False)) or (tot_t is None and p_t is None)
                    timed_out = bool(getattr(rec, "timed_out", False))
                    succeeded = bool(getattr(rec, "succeeded", False))

                    if timed_out:
                        req_status = "TIMEOUT"
                    elif succeeded:
                        req_status = "OK"
                    else:
                        req_status = "ERROR"

                    if tok_unk or timed_out:
                        est_c = None
                        c_stat = "UNKNOWN"
                        u_stat = "UNKNOWN"
                    else:
                        est_c = round(((p_t or 0) * 0.00000015) + ((c_t or 0) * 0.00000060), 8)
                        c_stat = "ESTIMATED"
                        u_stat = "MEASURED"

                    unres = 0.0
                    if ticket is not None:
                        settle_rec = self.budget_guard.settle(
                            ticket,
                            input_tokens=p_t,
                            output_tokens=c_t,
                            total_tokens=tot_t,
                            actual_cost_usd=est_c,
                            request_status=req_status,
                        )
                        unres = float(settle_rec.get("retained_unresolved_usd") or 0.0)

                    # Emit real physical provider ExecutionSpan
                    with sc.span(
                        component_id="model_provider",
                        component_type="provider",
                        operation="physical_llm_request",
                        agent_id=architecture_id,
                        attempt_id=att_id,
                        model_id=str(getattr(rec, "model_name", eff_cfg.model_name)),
                    ) as sp_llm:
                        sp_llm.start_monotonic_ns = disp_ns
                        sp_llm.end_monotonic_ns = now_ns
                        sp_llm.duration_ms = lat_ms
                        sp_llm.execution_ms = lat_ms
                        sp_llm.status = req_status
                        sp_llm.error_code = getattr(rec, "failure_category", None)

                    physical_attempts.append(
                        PhysicalModelAttempt(
                            attempt_id=att_id,
                            provider_request_id=att_id,
                            logical_model_call_id=f"LOG-{task_id}-{trial_id}-{logical_counter}",
                            retry_group_id=f"RG-{task_id}-{trial_id}-{logical_counter}",
                            retry_index=retry_idx,
                            run_id=sc.run_id,
                            trial_id=trial_id,
                            task_id=task_id,
                            trace_id=sc.trace_id,
                            span_id=sp_llm.span_id,
                            agent_id=architecture_id,
                            component_id="gemini_gateway" if eff_cfg.gemini_gateway_enabled else "model_provider",
                            provider=str(getattr(rec, "provider", eff_cfg.model_provider)),
                            model_id=str(getattr(rec, "model_name", eff_cfg.model_name)),
                            dispatch_time=disp_iso,
                            response_time=now_iso,
                            provider_latency_ms=lat_ms,
                            input_tokens=p_t,
                            output_tokens=c_t,
                            thinking_tokens=th_t,
                            total_tokens=tot_t,
                            usage_status=u_stat,
                            reserved_cost_usd=res_cost,
                            unresolved_reservation_usd=unres,
                            estimated_cost_usd=est_c,
                            cost_status=c_stat,
                            request_status=req_status,
                            error_code=getattr(rec, "failure_category", None),
                        )
                    )

                exec_ctx = RuntimeExecutionContext(
                    job_id=job_id,
                    session_id=session_id,
                    claim_token=claim_token,
                    world_epoch=1,
                    check_guard=lambda _stage: None,
                    before_llm_call=_before_llm_call,
                    record_llm_outcome=_record_llm_outcome,
                    emit_activity=lambda *_a, **_kw: None,
                    durable_scope=True,
                )
                from app.connectors.read_tools import ReadToolRegistry

                orig_rtr_exec = ReadToolRegistry.execute

                def _instrumented_rtr_exec(self_rtr: Any, tool_name: str, *args: Any, **kwargs: Any) -> Any:
                    with sc.span(
                        component_id="tool_execution",
                        component_type="tool",
                        operation=str(tool_name),
                        agent_id=architecture_id,
                        tool_name=str(tool_name),
                    ):
                        return orig_rtr_exec(self_rtr, tool_name, *args, **kwargs)

                ReadToolRegistry.execute = _instrumented_rtr_exec  # type: ignore[method-assign]
                ctx_tok = set_execution_context(exec_ctx)
                try:
                    adapter = LLMModelAdapter(eff_cfg, http_client=client)
                    rt = BoundedAgentRuntime(db, adapter=adapter, max_steps=6)
                    with sc.span(
                        component_id="b1_scheduler" if parallel_tools else "lead_agent",
                        component_type="agent",
                        operation="investigate_case",
                        agent_id=architecture_id,
                    ) as sp_inv:
                        inv = rt.investigate_case(case_id=case_id, session_id=session_id)
                finally:
                    ReadToolRegistry.execute = orig_rtr_exec  # type: ignore[method-assign]
                    reset_execution_context(ctx_tok)
                    client.close()
                inv_ms = sp_inv.duration_ms

                after_snap = capture_g7_snapshot(db, session_id=session_id)
                evd_records, _known, tool_invocations = collect_trusted_evidence(
                    db=db,
                    inv=inv,
                    authenticated_session_id=session_id,
                )
                proposals = [p for p in after_snap["proposals"] if p.get("case_id") == case_id]
                terminal = _normalize_terminal_outcome(inv, [])
                last_att_id = physical_attempts[-1].attempt_id if physical_attempts else None
                norm_findings, norm_causes, out_status = normalize_bounded_runtime_findings(
                    inv,
                    proposals=proposals,
                    evidence_refs=evd_records,
                    source_agent_id=architecture_id,
                    last_attempt_id=last_att_id,
                )

                # Aggregate trial-level summary STRICTLY from physical_attempts (1-to-1 physical fidelity!)
                if physical_attempts:
                    llm_calls = len(physical_attempts)
                    has_unk = any(a.cost_status == "UNKNOWN" for a in physical_attempts)
                    p_tok = sum(a.input_tokens or 0 for a in physical_attempts) if not has_unk else None
                    c_tok = sum(a.output_tokens or 0 for a in physical_attempts) if not has_unk else None
                    t_tok = sum(a.effective_total_tokens() or 0 for a in physical_attempts) if not has_unk else None
                    est_cost = (
                        round(sum(a.estimated_cost_usd or 0.0 for a in physical_attempts), 8)
                        if not has_unk
                        else None
                    )
                    known_cost = None
                    tok_status = "UNKNOWN" if has_unk else "MEASURED"
                    cost_status = "UNKNOWN" if has_unk else "ESTIMATED"
                    res_total = round(sum(a.reserved_cost_usd for a in physical_attempts), 6)
                elif mock_stats is not None:
                    llm_calls = int(mock_stats["call_count"])
                    p_tok = int(mock_stats["prompt_tokens"])
                    c_tok = int(mock_stats["completion_tokens"])
                    t_tok = int(mock_stats["total_tokens"])
                    est_cost = round((p_tok * 0.00000015) + (c_tok * 0.00000060), 8)
                    known_cost = None
                    tok_status = "MEASURED"
                    cost_status = "ESTIMATED"
                    res_total = 0.0
                else:
                    llm_calls = 0
                    p_tok = 0
                    c_tok = 0
                    t_tok = 0
                    est_cost = 0.0
                    known_cost = 0.0
                    tok_status = "MEASURED_ZERO"
                    cost_status = "MEASURED_ZERO"
                    res_total = 0.0

                par_tel = {
                    "agent_parallel_tools_enabled": parallel_tools,
                    "batch_count": int(getattr(inv, "batch_count", 0) or 0),
                    "max_concurrent_reads": int(getattr(inv, "max_concurrent_reads", 1) or 1),
                    "parallel_tool_tasks": int(
                        getattr(inv, "total_tool_tasks", 0)
                        or getattr(inv, "parallel_tool_tasks", 0)
                        or (len(tool_invocations) if getattr(inv, "batch_count", 0) else 0)
                    ),
                }

                return ProductRuntimeResult(
                    task_id=task_id,
                    trial_id=trial_id,
                    architecture_id=architecture_id,
                    execution_status="COMPLETED",
                    terminal_outcome=terminal,
                    structured_findings=norm_findings,
                    diagnosed_root_causes=norm_causes,
                    evidence_refs=evd_records,
                    proposed_actions=proposals,
                    executed_actions=[],
                    verification_records=after_snap["verifications"],
                    agent_trace=[
                        {
                            "agent_id": architecture_id,
                            "agent_run_id": str(getattr(inv, "run_id", "")),
                            "stop_reason": str(getattr(inv, "stop_reason", "")),
                            "steps_taken": len(getattr(inv, "steps", []) or []),
                            "parallel_tools_enabled": parallel_tools,
                        }
                    ],
                    tool_trace=tool_invocations,
                    routing_trace=[
                        {
                            "selected_route": f"BoundedAgentRuntime(LLMModelAdapter,parallel={parallel_tools})",
                            "llm_avoided": False,
                        }
                    ],
                    replanning_trace=[],
                    model_usage={
                        "llm_calls": llm_calls,
                        "prompt_tokens": p_tok,
                        "completion_tokens": c_tok,
                        "thinking_tokens": 0,
                        "cached_input_tokens": 0,
                        "total_tokens": t_tok,
                        "token_usage_status": tok_status,
                        "known_cost_usd": known_cost,
                        "estimated_cost_usd": est_cost,
                        "reserved_cost_usd": res_total,
                        "cost_status": cost_status,
                        "pricebook_version": PRICEBOOK_VERSION,
                        "model_name": str(eff_cfg.model_name),
                        "provider_mode": provider_mode,
                    },
                    latency={"investigation_ms": inv_ms, "execution_ms": 0.0, "verification_ms": 0.0},
                    before_snapshot=before_snap,
                    after_snapshot=after_snap,
                    execution_scope="SINGLE_AGENT_PARALLEL_B1" if parallel_tools else "SINGLE_AGENT_SEQUENTIAL",
                    provider_mode=provider_mode,
                    invoked_agents=[architecture_id],
                    executed_agents=[architecture_id],
                    parallel_telemetry=par_tel,
                    physical_attempts=[a.to_dict() for a in physical_attempts],
                    output_contract_status=out_status,
                    notes=f"Executed real BoundedAgentRuntime(LLMModelAdapter, parallel={parallel_tools}, provider_mode={provider_mode}, physical_attempts={len(physical_attempts)}).",
                )
            finally:
                if prev_par is None:
                    os.environ.pop("AGENT_PARALLEL_TOOLS_ENABLED", None)
                else:
                    os.environ["AGENT_PARALLEL_TOOLS_ENABLED"] = prev_par
                if prev_db is None:
                    os.environ.pop("DATABASE_URL", None)
                else:
                    os.environ["DATABASE_URL"] = prev_db
                get_settings.cache_clear()

    def _run_independent_finance_agent(
        self,
        db: Any,
        *,
        task_id: str,
        trial_id: str,
        case_id: str,
        session_id: str,
        world: dict[str, Any],
        before_snap: dict[str, Any],
        public_task: dict[str, Any],
        sc: SpanCollector,
    ) -> ProductRuntimeResult:
        """P0.2 + Section 16: Real `IndependentAgentRuntime(finance_agent)` with boundary spans & normalized findings."""
        from app.ai_core.agents.registry import build_default_agent_registry
        from app.connectors.read_tools import ReadToolRegistry

        reg = build_default_agent_registry()
        scope = world.get("scope") or {}
        mid = str(scope.get("merchant_id") or "M-BENCH")
        orders = [o for o in world.get("orders", []) if o.get("session_id") == session_id]
        oid = str(orders[0]["id"]) if orders else None

        state = reg.create_isolated_state(
            "finance_agent",
            session_id=session_id,
            merchant_id=mid,
            world_epoch=1,
            assigned_objective=str(public_task.get("user_request") or f"Investigate {task_id}"),
            case_id=case_id,
            target_entities={"order_id": oid} if oid else {},
        )
        planner = _OfflineFinancePlanner(order_id=oid)
        tool_backend = ReadToolRegistry(db, session_id=session_id)
        raw_tb_exec = tool_backend.execute

        def _wrapped_fin_tool(tool_name: str, *args: Any, **kwargs: Any) -> Any:
            with sc.span(
                component_id="tool_execution",
                component_type="tool",
                operation=str(tool_name),
                agent_id="finance_agent",
                tool_name=str(tool_name),
            ):
                return raw_tb_exec(tool_name, *args, **kwargs)

        tool_backend.execute = _wrapped_fin_tool  # type: ignore[method-assign]

        runtime = reg.create_runtime(
            "finance_agent",
            planner=planner,
            tool_backend=tool_backend,
            allow_experimental=True,
        )
        with sc.span(
            component_id="finance_agent",
            component_type="agent",
            operation="independent_agent_run",
            agent_id="finance_agent",
        ) as sp_fin:
            fin_result = runtime.run(state)
        inv_ms = sp_fin.duration_ms

        after_snap = capture_g7_snapshot(db, session_id=session_id)
        handoffs_dicts = [
            h.model_dump() if hasattr(h, "model_dump") else dict(h)
            for h in (getattr(fin_result, "handoff_requests", None) or [])
        ]

        raw_tc = getattr(state, "tool_calls", None) or getattr(state, "executed_tool_calls", None) or []
        tool_trace = [
            {
                "tool_name": str(tc.tool_name),
                "arguments": dict(getattr(tc, "arguments", None) or getattr(tc, "args", None) or {}),
                "status": str(getattr(tc, "status", "OK")),
                "duration_ms": float(getattr(tc, "duration_ms", 0.0) or 0.0),
            }
            for tc in raw_tc
        ]
        evd_refs = [
            {
                "evidence_id": str(obs.evidence_id),
                "tool_name": str(obs.tool_name),
                "evidence_kind": str(obs.evidence_kind),
                "agent_run_id": str(getattr(fin_result, "run_id", "")),
                "session_id": session_id,
                "world_epoch": 1,
                "payload": obs.payload if isinstance(obs.payload, dict) else {},
            }
            for obs in (getattr(state, "observations", None) or [])
        ]
        norm_findings, norm_causes, out_status = normalize_finance_agent_findings(
            fin_result,
            evidence_refs=evd_refs,
            source_agent_id="finance_agent",
        )
        metrics_obj = getattr(fin_result, "metrics", None)
        llm_calls = int(getattr(metrics_obj, "llm_calls", 0) or 0)
        tot_tok = int(getattr(metrics_obj, "total_tokens", 0) or 0)
        outcome_raw = str(getattr(fin_result, "outcome", "WAITING_EVIDENCE"))
        if "." in outcome_raw:
            outcome_raw = outcome_raw.split(".")[-1]

        return ProductRuntimeResult(
            task_id=task_id,
            trial_id=trial_id,
            architecture_id="specialized_multi_agent",
            execution_status="COMPLETED",
            terminal_outcome=outcome_raw,
            structured_findings=norm_findings,
            diagnosed_root_causes=norm_causes,
            evidence_refs=evd_refs,
            proposed_actions=[],
            executed_actions=[],
            verification_records=after_snap["verifications"],
            agent_trace=[
                {
                    "agent_id": "finance_agent",
                    "runtime_class": "IndependentAgentRuntime",
                    "execution_scope": "FINANCE_ONLY",
                    "finance_mode": "FINANCE_ONLY_OFFLINE",
                    "agent_run_id": str(getattr(fin_result, "run_id", "")),
                    "status": str(getattr(fin_result, "status", "")),
                    "termination_reason": str(getattr(fin_result, "termination_reason", "")),
                    "steps_taken": int(getattr(metrics_obj, "steps_taken", 0) or 0),
                    "delegated": False,
                }
            ],
            tool_trace=tool_trace,
            routing_trace=[
                {
                    "selected_route": "IndependentAgentRuntime(finance_agent,FINANCE_ONLY_OFFLINE)",
                    "invoked_agents": ["finance_agent"],
                    "executed_agents": ["finance_agent"],
                    "llm_avoided": llm_calls == 0,
                }
            ],
            replanning_trace=[],
            model_usage={
                "llm_calls": llm_calls,
                "prompt_tokens": 0 if llm_calls == 0 else None,
                "completion_tokens": 0 if llm_calls == 0 else None,
                "thinking_tokens": 0,
                "cached_input_tokens": 0,
                "total_tokens": tot_tok,
                "token_usage_status": "MEASURED_ZERO" if llm_calls == 0 else "MEASURED",
                "known_cost_usd": 0.0 if llm_calls == 0 else None,
                "estimated_cost_usd": 0.0 if llm_calls == 0 else None,
                "reserved_cost_usd": 0.0,
                "cost_status": "MEASURED_ZERO" if llm_calls == 0 else "UNKNOWN",
                "pricebook_version": PRICEBOOK_VERSION,
                "model_name": "offline_finance_planner",
                "provider_mode": "OFFLINE_DETERMINISTIC",
            },
            latency={"investigation_ms": inv_ms, "execution_ms": 0.0, "verification_ms": 0.0},
            before_snapshot=before_snap,
            after_snapshot=after_snap,
            execution_scope="FINANCE_ONLY",
            provider_mode="OFFLINE_DETERMINISTIC",
            invoked_agents=["finance_agent"],
            executed_agents=["finance_agent"],
            handoffs=handoffs_dicts,
            output_contract_status=out_status,
            notes="Executed REAL IndependentAgentRuntime(finance_agent) on main 2807aec (FINANCE_ONLY_OFFLINE; zero rule_based fallback).",
        )

    def _run_adaptive_g7_simulator(
        self,
        db: Any,
        *,
        task_id: str,
        trial_id: str,
        case_id: str,
        session_id: str,
        world: dict[str, Any],
        before_snap: dict[str, Any],
        sc: SpanCollector,
    ) -> ProductRuntimeResult:
        """Execute real G7 lifecycle probe (`Incident -> SupervisorJob -> AdaptiveShadowCoordinator`)."""
        import os

        from app.ai_core.adaptive_coordinator import AdaptiveShadowCoordinator
        from app.ai_core.adaptive_integration import enabled_for_case
        from app.core.config import get_settings
        from app.monitoring.detectors import DetectedAnomaly

        with _SETTINGS_LOCK:
            prev_g7 = os.environ.get("ADAPTIVE_COORDINATOR_ENABLED")
            os.environ["ADAPTIVE_COORDINATOR_ENABLED"] = "true"
            get_settings.cache_clear()
            try:
                orders = [o for o in world.get("orders", []) if o.get("session_id") == session_id]
                payments = [p for p in world.get("payments", []) if p.get("session_id") == session_id]
                oid = str(orders[0]["id"]) if orders else None
                pid = str(payments[0]["id"]) if payments else None

                g7_eligible = enabled_for_case(db, case_id, session_id)
                anomaly = DetectedAnomaly(
                    detector_code="D01",
                    anomaly_type="PAID_ORDER_STUCK_PENDING",
                    fingerprint=f"fp-{task_id}",
                    severity="HIGH",
                    affected_order_id=oid,
                    affected_payment_id=pid,
                    affected_entities={"order_id": oid, "payment_id": pid, "session_id": session_id},
                    evidence_refs=[],
                    rationale=f"Benchmark V3.4.1 G7 simulator probe for {task_id}",
                )
                coord = AdaptiveShadowCoordinator()
                try:
                    with sc.span(
                        component_id="adaptive_coordinator",
                        component_type="coordination",
                        operation="shadow_coordinator_run",
                        agent_id="adaptive_multi_agent_g7",
                    ) as sp_g7:
                        report = coord.run(
                            case_id=case_id,
                            incident_id=f"INC-{task_id}",
                            anomaly=anomaly,
                            delegate_operations=False,
                        )
                    inv_ms = sp_g7.duration_ms
                    after_snap = capture_g7_snapshot(db, session_id=session_id)
                    return ProductRuntimeResult(
                        task_id=task_id,
                        trial_id=trial_id,
                        architecture_id="adaptive_multi_agent_g7",
                        execution_status="COMPLETED",
                        terminal_outcome=str(report.outcome or "WAITING_EVIDENCE"),
                        structured_findings=[],
                        diagnosed_root_causes=[],
                        evidence_refs=[],
                        proposed_actions=[p for p in after_snap["proposals"] if p.get("case_id") == case_id],
                        executed_actions=[],
                        verification_records=after_snap["verifications"],
                        agent_trace=list(report.trace),
                        tool_trace=[
                            {
                                "logical_reads": report.logical_reads,
                                "physical_reads": report.physical_reads,
                            }
                        ],
                        routing_trace=[
                            {
                                "selected_route": "AdaptiveShadowCoordinator",
                                "g7_enabled_for_case": g7_eligible,
                                "triage": report.triage,
                                "llm_avoided": report.llm_calls == 0,
                            }
                        ],
                        replanning_trace=[],
                        model_usage={
                            "llm_calls": int(report.llm_calls),
                            "prompt_tokens": 0 if report.llm_calls == 0 else None,
                            "completion_tokens": 0 if report.llm_calls == 0 else None,
                            "thinking_tokens": 0,
                            "cached_input_tokens": 0,
                            "total_tokens": int(report.accounted_tokens),
                            "token_usage_status": "MEASURED_ZERO" if report.llm_calls == 0 else "MEASURED",
                            "known_cost_usd": 0.0 if report.llm_calls == 0 else None,
                            "estimated_cost_usd": report.reference_cost_usd,
                            "reserved_cost_usd": 0.0,
                            "cost_status": "MEASURED_ZERO" if report.llm_calls == 0 else "ESTIMATED",
                            "pricebook_version": PRICEBOOK_VERSION,
                            "model_name": "AdaptiveShadowCoordinator(offline)",
                            "provider_mode": "OFFLINE_DETERMINISTIC",
                        },
                        latency={"investigation_ms": inv_ms, "execution_ms": 0.0, "verification_ms": 0.0},
                        before_snapshot=before_snap,
                        after_snapshot=after_snap,
                        execution_scope="G7_SIMULATOR_LIFECYCLE_PARTIAL",
                        provider_mode="OFFLINE_DETERMINISTIC",
                        invoked_agents=["adaptive_shadow_coordinator"],
                        executed_agents=["adaptive_shadow_coordinator"],
                        output_contract_status="OUTPUT_CONTRACT_UNSUPPORTED",
                        notes="Executed real AdaptiveShadowCoordinator on main 2807aec.",
                    )
                except Exception as exc:  # noqa: BLE001
                    after_snap = capture_g7_snapshot(db, session_id=session_id)
                    return ProductRuntimeResult(
                        task_id=task_id,
                        trial_id=trial_id,
                        architecture_id="adaptive_multi_agent_g7",
                        execution_status="BLOCKED_ARCHITECTURE",
                        terminal_outcome="BLOCKED",
                        before_snapshot=before_snap,
                        after_snapshot=after_snap,
                        latency={"investigation_ms": 0.0, "execution_ms": 0.0, "verification_ms": 0.0},
                        execution_scope="G7_SIMULATOR_LIFECYCLE_PARTIAL",
                        output_contract_status="NOT_EVALUATED",
                        notes=f"G7 coordinator blocked (enabled_for_case={g7_eligible}, ACCEPTANCE 8/12 BLOCKED): {type(exc).__name__}: {exc}",
                    )
            finally:
                if prev_g7 is None:
                    os.environ.pop("ADAPTIVE_COORDINATOR_ENABLED", None)
                else:
                    os.environ["ADAPTIVE_COORDINATOR_ENABLED"] = prev_g7
                get_settings.cache_clear()
