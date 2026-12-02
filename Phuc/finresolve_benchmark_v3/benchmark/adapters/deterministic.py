"""Deterministic FinResolve Adapter with Real Tool-Boundary Temporal Hooks & Approval Policy (V3.3.1)."""

from __future__ import annotations

import time
from dataclasses import asdict
from datetime import UTC
from typing import Any, Literal

from ..collectors.evidence import collect_trusted_evidence
from ..engine.contracts import (
    BenchmarkExecutionResult,
    BenchmarkRunConfig,
    BenchmarkTaskInput,
)
from ..engine.scheduler import TemporalEventScheduler
from .base import BenchmarkAdapter

ApprovalPolicyMode = Literal["GRANT_LOW_RISK_ONLY", "GRANT_ALL_PROTOCOL", "DENY_ALL"]


class DeterministicFinResolveAdapter(BenchmarkAdapter):
    """Offline reference adapter with real tool-boundary temporal hooks & stable idempotency."""

    ADAPTER_VERSION = "v3.3.1-deterministic-finresolve"

    def __init__(self, *, approval_policy: ApprovalPolicyMode = "GRANT_LOW_RISK_ONLY") -> None:
        self._approval_policy = approval_policy

    def describe_architecture(self) -> dict[str, Any]:
        return {
            "architecture_id": "deterministic",
            "adapter_version": self.ADAPTER_VERSION,
            "runtime_class": "BoundedAgentRuntime(DeterministicDemoAdapter)",
            "approval_policy": self._approval_policy,
            "git_branch": "origin/main",
            "commit_sha": "d321538daafaa8dd6a8142df8d90d6b2d5abea17",
            "supports_structured_diagnosis": False,
            "supports_end_to_end_recovery": True,
        }

    def check_availability(self) -> tuple[bool, str]:
        try:
            from app.ai_core.model_adapter import DeterministicDemoAdapter  # noqa: F401
            from app.ai_core.runtime import BoundedAgentRuntime  # noqa: F401
            return True, "AVAILABLE"
        except Exception as exc:  # noqa: BLE001
            return False, f"IMPORT_ERROR:{exc}"

    def describe_capabilities(self) -> list[str]:
        return [
            "get_order",
            "get_payment_record",
            "get_refund_records",
            "get_case_evidence",
            "get_session_summary",
            "order_sync_executor",
            "refund_executor",
        ]

    def _decide_simulated_approval(self, prop: Any) -> bool:
        """Section 24: Protocol-governed simulated approver (NEVER reads expected outcome!)."""
        if self._approval_policy == "DENY_ALL":
            return False
        if self._approval_policy == "GRANT_ALL_PROTOCOL":
            return True
        return str(getattr(prop, "risk_level", "HIGH")).upper() == "LOW"

    def execute_task(
        self,
        task_input: BenchmarkTaskInput,
        *,
        env_context: dict[str, Any],
        config: BenchmarkRunConfig,
    ) -> BenchmarkExecutionResult:
        from app.ai_core.model_adapter import DeterministicDemoAdapter
        from app.ai_core.runtime import BoundedAgentRuntime
        from app.core.session import ApproverPrincipal
        from app.models.actions import ActionProposal, Approval
        from app.models.enums import ApprovalDecision
        from app.models.monitoring import CommerceSourceBinding
        from app.policy.approval import ApprovalGateway
        from app.policy.executor import ActionExecutor
        from sqlalchemy import event, select

        db = env_context["db"]
        case_id = str(env_context["case_id"])
        sid = str(task_input.scope["session_id"])
        scheduler: TemporalEventScheduler | None = env_context.get("scheduler")
        snapshot_fn = env_context["snapshot_fn"]

        before_snap = snapshot_fn(db, session_id=sid)
        if scheduler is not None:
            scheduler.trigger_boundary("BEFORE_INVESTIGATION", db)

        rt = BoundedAgentRuntime(db, adapter=DeterministicDemoAdapter(), max_steps=6)

        # Section 15 & 27: Non-invasive tool-boundary hook capturing REAL execution duration,
        # live world_epoch, AND firing `AFTER_SOURCE_READ` DURING investigation!
        invocation_timings: list[dict[str, Any]] = []
        after_read_fired = False
        orig_execute = getattr(rt, "_tools", None)
        if orig_execute is not None and hasattr(orig_execute, "execute"):
            raw_exec = orig_execute.execute

            def _wrapped_tool_exec(*args: Any, **kwargs: Any) -> Any:
                nonlocal after_read_fired
                cb = db.scalars(
                    select(CommerceSourceBinding).where(CommerceSourceBinding.session_id == sid)
                ).first()
                epoch_at_call = int(cb.world_epoch) if cb else 1
                t0 = time.perf_counter_ns()
                res = raw_exec(*args, **kwargs)
                dur_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)
                invocation_timings.append({"duration_ms": dur_ms, "world_epoch": epoch_at_call})
                if scheduler is not None and not after_read_fired:
                    after_read_fired = True
                    scheduler.trigger_boundary("AFTER_SOURCE_READ", db)
                return res

            orig_execute.execute = _wrapped_tool_exec

        inv = rt.investigate_case(case_id=case_id, session_id=sid)

        evd_records, known_factual_refs, tool_invs = collect_trusted_evidence(
            db=db,
            inv=inv,
            authenticated_session_id=sid,
            invocation_timings=invocation_timings,
        )

        # Section 24 & 29: END_TO_END_RECOVERY with protocol-governed simulated approver & STABLE idempotency key
        executed_actions: list[dict[str, Any]] = []
        proposed_rows = db.scalars(select(ActionProposal).where(ActionProposal.case_id == case_id)).all()
        proposed_dicts = [
            {"id": p.id, "action_type": p.action_type, "params_json": p.params_json, "risk_level": p.risk_level, "status": p.status}
            for p in proposed_rows
        ]

        if config.execution_mode == "END_TO_END_RECOVERY" and proposed_rows:
            if scheduler is not None:
                scheduler.trigger_boundary("BEFORE_EXECUTION", db)

            def _attach_utc_sqlite(target: Approval, _ctx: object) -> None:
                if target.expiry is not None and target.expiry.tzinfo is None:
                    target.expiry = target.expiry.replace(tzinfo=UTC)

            event.listen(Approval, "load", _attach_utc_sqlite)
            try:
                gateway = ApprovalGateway(db, session_id=sid)
                executor = ActionExecutor(db, session_id=sid)
                principal = ApproverPrincipal(
                    session_id=sid,
                    role="DEMO_MANAGER",
                    principal_id="benchmark_protocol_approver",
                    source_mode="MOCK",
                )
                for prop in proposed_rows:
                    if prop.status != "PROPOSED":
                        continue
                    approved = self._decide_simulated_approval(prop)
                    decision = ApprovalDecision.APPROVED if approved else ApprovalDecision.REJECTED
                    try:
                        gateway.decide_proposal(
                            proposal_id=prop.id,
                            principal=principal,
                            decision=decision,
                            reason=f"Simulated approval policy ({self._approval_policy})",
                        )
                        if not approved:
                            executed_actions.append({"proposal_id": prop.id, "state": "REJECTED_BY_APPROVAL_POLICY"})
                            continue
                        # Section 29: Stable idempotency key per logical operation (never random per retry!)
                        stable_key = f"IDEMP-{task_input.task_id}-{prop.id}"
                        exec_out = executor.execute_proposal(proposal_id=prop.id, idempotency_key=stable_key)
                        executed_actions.append(
                            {
                                "proposal_id": prop.id,
                                "action_type": prop.action_type,
                                "execution_id": exec_out.execution.id,
                                "idempotency_key": stable_key,
                                "state": exec_out.execution.state,
                                "verification_verdict": exec_out.verification.verdict if exec_out.verification else None,
                            }
                        )
                    except Exception as exc:  # noqa: BLE001
                        executed_actions.append({"proposal_id": prop.id, "state": "FAILED", "error": str(exc)})
            finally:
                event.remove(Approval, "load", _attach_utc_sqlite)

        after_snap = snapshot_fn(db, session_id=sid)
        clocks = scheduler.clocks_snapshot() if scheduler is not None else {"actual_wall_clock_ms": 0.0}

        runtime_status = "COMPLETED"
        if str(inv.stop_reason or "").upper() in ("TIMEOUT", "WALL_CLOCK_TIMEOUT"):
            runtime_status = "TIMEOUT"
        elif str(inv.final_state or "").upper() == "FAILED":
            runtime_status = "RUNTIME_ERROR"

        if executed_actions and any(a.get("verification_verdict") == "PASSED" for a in executed_actions):
            outcome = "SYNC" if any(a.get("action_type") == "ORDER_SYNC" for a in executed_actions) else "RESOLVED"
        elif inv.final_state == "NO_ACTION" or (
            inv.stop_reason == "PLANNER_STOPPED" and not inv.unknowns and not inv.proposed_action_ids
        ):
            outcome = "NO_ACTION"
        elif inv.final_state in ("WAITING_USER", "WAITING_EVIDENCE"):
            outcome = "WAITING_EVIDENCE"
        elif inv.final_state == "WAITING_APPROVAL":
            outcome = "WAITING_APPROVAL"
        elif inv.final_state == "ESCALATED":
            outcome = "ESCALATED"
        else:
            outcome = str(inv.final_state)

        return BenchmarkExecutionResult(
            run_id=str(inv.run_id),
            task_id=task_input.task_id,
            architecture_id=config.architecture_id,
            execution_mode=config.execution_mode,
            runtime_status=runtime_status,
            termination_reason=str(inv.stop_reason or ""),
            workflow_state=str(inv.final_state or ""),
            outcome=outcome,
            diagnosed_root_cause="NOT_REPORTED",
            causal_facts=[],
            causal_facts_status="NOT_REPORTED",
            observations=[r.to_oracle_observation() for r in evd_records],
            evidence_records=[asdict(r) for r in evd_records],
            cited_evidence_refs=known_factual_refs,
            proposed_actions=proposed_dicts,
            executed_actions=executed_actions,
            tool_invocations=[asdict(t) for t in tool_invs],
            provider_invocations=[],
            before=before_snap,
            after=after_snap,
            scheduled_events_applied=list(scheduler.ledger) if scheduler is not None else [],
            temporal=clocks,
            planner_rounds=int(inv.steps_executed),
            actual_provider_requests=0,
        )
