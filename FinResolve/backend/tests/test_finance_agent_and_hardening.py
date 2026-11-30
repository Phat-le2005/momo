"""Prompt 17.2 Runtime Hardening & Specialized Finance Agent test suite."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.ai_core.agents import (
    AgentEvidenceKind,
    AgentFinding,
    AgentOutcome,
    AgentStepActionKind,
    AgentStepDecision,
    AgentTerminationReason,
    BudgetLimits,
    BudgetNode,
    DeadlineController,
    FindingVerificationStatus,
    InMemoryEvidenceCache,
    ModelAgentPlannerAdapter,
    PlannerTurnResult,
    PricingRegistry,
    ScopeMismatchError,
    ToolCallRequest,
    build_default_agent_registry,
)
from app.ai_core.agents.finance import (
    FinanceInvestigationResult,
    FinancialDiagnosisType,
    build_finance_agent_definition,
    extract_financial_bundle,
    reconcile_financial_state,
)
from app.ai_core.model_adapter import LLMModelAdapter
from app.ai_core.telemetry import BudgetExhaustedError
from app.connectors.read_tools import ToolResult
from app.core.config import Settings


class _ScopedFakeBackend:
    """Controlled read-tool backend carrying explicit scope metadata."""

    def __init__(
        self,
        *,
        session_id: str = "SESS-1",
        merchant_id: str = "MRC-1",
        world_epoch: int = 1,
        responses: dict[str, ToolResult | dict[str, Any]] | None = None,
    ) -> None:
        self.session_id = session_id
        self.merchant_id = merchant_id
        self.world_epoch = world_epoch
        self._responses = responses or {}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def execute(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        simulate_timeout: bool = False,
    ) -> ToolResult:
        self.calls.append((tool_name, dict(args)))
        if simulate_timeout:
            return ToolResult(
                tool_name=tool_name,
                status="TIMEOUT",
                source="MOCK_BACKEND",
                source_ref=f"mock:{tool_name}:timeout",
                observed_at=datetime.now(UTC),
                data={"error": "timeout"},
            )
        raw = self._responses.get(tool_name)
        if isinstance(raw, ToolResult):
            return raw
        return ToolResult(
            tool_name=tool_name,
            status="OK",
            source="MOCK_BACKEND",
            source_ref=f"mock:{tool_name}:1",
            observed_at=datetime.now(UTC),
            data=dict(raw or {}),
        )


class _ScriptedFinancePlanner:
    def __init__(
        self, turns: list[AgentStepDecision], *, capture: list[tuple[str, str]] | None = None
    ) -> None:
        self._turns = list(turns)
        self._idx = 0
        self._capture = capture

    def decide_next_step(
        self,
        *,
        system_prompt: str,
        user_message: str,
        state: Any,
        definition: Any,
        budget: BudgetNode,
        deadline: DeadlineController,
    ) -> PlannerTurnResult:
        if self._capture is not None:
            self._capture.append((system_prompt, user_message))
        decision = self._turns[min(self._idx, len(self._turns) - 1)]
        self._idx += 1
        if state.known_evidence_refs and decision.findings:
            latest = state.known_evidence_refs[-1]
            patched = []
            for f in decision.findings:
                refs = [latest if r == "__LATEST_EVD__" else r for r in f.evidence_refs]
                patched.append(f.model_copy(update={"evidence_refs": refs}))
            decision = decision.model_copy(update={"findings": patched})
        return PlannerTurnResult(decision=decision, is_deterministic=True)


def _make_llm_settings(
    *,
    provider: str = "openai",
    model_name: str = "gpt-4o-mini",
    fallback: str = "",
    max_retries: int = 1,
    timeout: float = 10.0,
) -> Settings:
    return Settings(
        database_url="sqlite:///./p172_dummy.db",
        model_provider=provider,
        model_name=model_name,
        model_fallback_name=fallback,
        model_api_key=SecretStr("sk-test-fake-key-not-real"),
        model_max_retries=max_retries,
        model_timeout_seconds=timeout,
    )


def test_real_llm_adapter_deadline_clamping_unified_retry_and_fallback_accounting() -> None:
    """Tests #1-5 & #11: Real LLMModelAdapter + httpx.MockTransport verifies no nested retries,
    exact HTTP timeout clamping, retry/fallback accounting, and late-response rejection."""
    seen_timeouts: list[float] = []
    http_calls = {"count": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        http_calls["count"] += 1
        t_ext = request.extensions.get("timeout") or {}
        if isinstance(t_ext, dict) and t_ext.get("read") is not None:
            seen_timeouts.append(float(t_ext["read"]))
        if http_calls["count"] == 1:
            return httpx.Response(503, json={"error": "transient"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"action_kind": "STOP", "missing_information": ["done"]}
                            )
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 400, "completion_tokens": 80, "total_tokens": 480},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    adapter = LLMModelAdapter(
        _make_llm_settings(model_name="gpt-4o-mini", max_retries=1, timeout=15.0),
        http_client=client,
    )
    planner = ModelAgentPlannerAdapter(adapter, per_request_timeout_seconds=15.0)
    registry = build_default_agent_registry()
    rt = registry.create_runtime(
        "finance_agent",
        planner=planner,
        tool_backend=_ScopedFakeBackend(),
        allow_experimental=True,
    )
    st = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective="Test HTTP timeout clamping and unified retry",
    )
    # Parent deadline is 2.0s (< adapter's 15.0s) -> HTTP timeout MUST be clamped <= 2.0s!
    dl = DeadlineController(max_wall_time_seconds=2.0)
    res = rt.run(st, parent_deadline=dl)

    assert isinstance(res, FinanceInvestigationResult)
    assert http_calls["count"] == 2  # 1 initial + 1 retry (NO nested retries!)
    assert len(seen_timeouts) == 2
    assert all(t <= 2.05 for t in seen_timeouts)
    assert res.execution_metrics.llm_api_requests == 2
    assert res.execution_metrics.retry_requests == 1
    assert res.execution_metrics.prompt_tokens == 400

    # Late response arriving after deadline MUST be rejected as TIMED_OUT!
    def _slow_handler(request: httpx.Request) -> httpx.Response:
        time.sleep(0.18)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps({"action_kind": "STOP"})}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            },
        )

    slow_client = httpx.Client(transport=httpx.MockTransport(_slow_handler))
    slow_adapter = LLMModelAdapter(
        _make_llm_settings(max_retries=0, timeout=5.0), http_client=slow_client
    )
    slow_rt = registry.create_runtime(
        "finance_agent",
        planner=ModelAgentPlannerAdapter(slow_adapter, per_request_timeout_seconds=5.0),
        tool_backend=_ScopedFakeBackend(),
        allow_experimental=True,
    )
    st_late = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective="Reject late response",
    )
    res_late = slow_rt.run(st_late, parent_deadline=DeadlineController(max_wall_time_seconds=0.12))
    assert res_late.outcome == AgentOutcome.TIMED_OUT
    assert res_late.termination_reason == AgentTerminationReason.DEADLINE_EXCEEDED


def test_pricing_input_output_budget_scope_cache_and_immutability_hardening() -> None:
    """Tests #6-9, #12-15: input/output token limits, model-specific pricing, scope mismatch,
    error non-fact classification, cache TTL expiry, immutable evidence, and model override."""
    # 1. Model-specific pricing (not hardcoded 0.15/0.60)
    pricing = PricingRegistry()
    c_flash = pricing.calculate_cost(
        provider="gemini",
        model_name="gemini-3.6-flash",
        prompt_tokens=1_000_000,
        completion_tokens=1_000_000,
        cached_input_tokens=0,
        thinking_tokens=0,
        as_of=datetime(2026, 12, 31, tzinfo=UTC),
    )
    c_pro = pricing.calculate_cost(
        provider="gemini",
        model_name="gemini-2.5-pro",
        prompt_tokens=1_000_000,
        completion_tokens=1_000_000,
        cached_input_tokens=0,
        thinking_tokens=0,
        as_of=datetime(2026, 12, 31, tzinfo=UTC),
    )
    c_unknown = pricing.calculate_cost(
        provider="custom", model_name="unknown-model-x", prompt_tokens=1000, completion_tokens=200
    )
    assert c_flash.calculated_cost_usd == pytest.approx(4.50)
    assert c_pro.calculated_cost_usd == pytest.approx(11.25)
    assert c_unknown.calculated_cost_usd is None
    assert c_unknown.pricing_available is False

    # 2. Input & output token budgets enforced independently
    node = BudgetNode(
        scope_name="agent:test",
        limits=BudgetLimits(max_input_tokens=500, max_output_tokens=200, max_total_tokens=1000),
    )
    with pytest.raises(BudgetExhaustedError, match="INPUT_TOKEN_BUDGET_EXHAUSTED"):
        node.reserve_provider_invocation(estimated_input_tokens=600, estimated_output_tokens=100)
    with pytest.raises(BudgetExhaustedError, match="OUTPUT_TOKEN_BUDGET_EXHAUSTED"):
        node.reserve_provider_invocation(estimated_input_tokens=100, estimated_output_tokens=300)

    # 3. Scope mismatch rejected BEFORE tool execution
    registry = build_default_agent_registry()
    wrong_backend = _ScopedFakeBackend(session_id="SESS-OTHER", merchant_id="MRC-1")
    rt_bad = registry.create_runtime(
        "finance_agent",
        planner=_ScriptedFinancePlanner([AgentStepDecision(action_kind=AgentStepActionKind.STOP)]),
        tool_backend=wrong_backend,
        allow_experimental=True,
    )
    st_good = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective="Check scope mismatch",
    )
    with pytest.raises(ScopeMismatchError, match="SESSION_SCOPE_MISMATCH"):
        rt_bad.run(st_good)
    assert wrong_backend.calls == []

    # 4. Payload merchant leak rejected on return
    leak_backend = _ScopedFakeBackend(
        session_id="SESS-1",
        merchant_id="MRC-1",
        responses={
            "get_payment_record": {
                "payment_id": "PAY-9",
                "merchant_id": "MRC-OTHER",
                "status": "SUCCESS",
                "amount": 100000,
            }
        },
    )
    rt_leak = registry.create_runtime(
        "finance_agent",
        planner=_ScriptedFinancePlanner(
            [
                AgentStepDecision(
                    action_kind=AgentStepActionKind.READ_TOOL,
                    tool_calls=[
                        ToolCallRequest(
                            tool_name="get_payment_record", args={"payment_id": "PAY-9"}
                        )
                    ],
                ),
                AgentStepDecision(action_kind=AgentStepActionKind.STOP),
            ]
        ),
        tool_backend=leak_backend,
        allow_experimental=True,
    )
    res_leak = rt_leak.run(st_good)
    assert res_leak.outcome == AgentOutcome.FAILED

    # 5. Tool ERROR/TIMEOUT never becomes authoritative observation
    err_backend = _ScopedFakeBackend(
        responses={
            "get_payment_record": ToolResult(
                tool_name="get_payment_record",
                status="ERROR",
                source="MOCK",
                source_ref="err:1",
                observed_at=datetime.now(UTC),
                data={"error": "db down"},
            )
        }
    )
    st_err = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective="Verify tool error not treated as fact",
    )
    rt_err = registry.create_runtime(
        "finance_agent",
        planner=_ScriptedFinancePlanner(
            [
                AgentStepDecision(
                    action_kind=AgentStepActionKind.READ_TOOL,
                    tool_calls=[
                        ToolCallRequest(
                            tool_name="get_payment_record", args={"payment_id": "PAY-1"}
                        )
                    ],
                ),
                AgentStepDecision(action_kind=AgentStepActionKind.STOP),
            ]
        ),
        tool_backend=err_backend,
        allow_experimental=True,
    )
    rt_err.run(st_err)
    assert st_err.authoritative_observations == []
    assert len(st_err.tool_errors) == 1
    assert st_err.tool_errors[0].evidence_kind == AgentEvidenceKind.TOOL_ERROR

    # 6. Expired cache entry is NOT reused; world_epoch change invalidates cache
    fake_clock = {"ns": 1_000_000_000}
    cache = InMemoryEvidenceCache(clock_ns=lambda: fake_clock["ns"])
    ok_backend = _ScopedFakeBackend(
        responses={"get_order": {"id": "ORD-1", "status": "PENDING_PAYMENT", "version": 1}}
    )
    rt_cache = registry.create_runtime(
        "finance_agent",
        planner=_ScriptedFinancePlanner(
            [
                AgentStepDecision(
                    action_kind=AgentStepActionKind.READ_TOOL,
                    tool_calls=[ToolCallRequest(tool_name="get_order", args={"order_id": "ORD-1"})],
                ),
                AgentStepDecision(action_kind=AgentStepActionKind.STOP),
            ]
        ),
        tool_backend=ok_backend,
        allow_experimental=True,
    )
    st_c1 = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective="Cache test",
    )
    rt_cache.run(st_c1, evidence_cache=cache)
    obs_stored = st_c1.authoritative_observations[0]
    # External mutation of payload_copy cannot alter stored observation
    copy_p = obs_stored.payload_copy()
    copy_p["status"] = "HACKED"
    assert obs_stored.payload["status"] == "PENDING_PAYMENT"
    # Advance clock past 30s TTL -> cache must return None
    fake_clock["ns"] += 35_000_000_000
    assert (
        cache.get(
            f"SESS-1:MRC-1:1:{st_c1.agent_run_id}", obs_stored.canonical_args_key, world_epoch=1
        )
        is None
    )

    # 7. Agent-specific model override honored by AgentRegistry.resolve_model_adapter
    custom_def = build_finance_agent_definition(
        model_provider="gemini", model_name="gemini-2.5-pro"
    )
    registry.register(custom_def, validate_prompt=True)
    resolved_adapter = registry.resolve_model_adapter(
        "finance_agent", settings=_make_llm_settings(provider="openai", model_name="gpt-4o-mini")
    )
    assert isinstance(resolved_adapter, LLMModelAdapter)
    assert "gemini:gemini-2.5-pro" in resolved_adapter.adapter_name


@pytest.mark.parametrize(
    ("name", "responses", "objective", "expected_diag", "expected_handoff_target"),
    [
        (
            "payment_sync_mismatch",
            {
                "get_order": {
                    "id": "ORD-1",
                    "status": "PENDING_PAYMENT",
                    "grand_total": 200000,
                    "currency": "VND",
                    "version": 1,
                },
                "get_payment_record": {
                    "payment_id": "PAY-1",
                    "order_id": "ORD-1",
                    "status": "SUCCESS",
                    "amount": 200000,
                    "currency": "VND",
                    "is_synced_to_order": False,
                },
            },
            "Investigate unsynced payment for ORD-1",
            FinancialDiagnosisType.PAYMENT_SYNC_MISMATCH,
            "operations_agent",
        ),
        (
            "payment_pending",
            {
                "get_order": {
                    "id": "ORD-2",
                    "status": "PENDING_PAYMENT",
                    "grand_total": 150000,
                    "currency": "VND",
                },
                "get_payment_record": {
                    "payment_id": "PAY-2",
                    "order_id": "ORD-2",
                    "status": "PENDING",
                    "amount": 150000,
                    "currency": "VND",
                },
            },
            "Check pending payment for ORD-2",
            FinancialDiagnosisType.PAYMENT_NOT_CONFIRMED,
            None,
        ),
        (
            "payment_failed",
            {
                "get_order": {
                    "id": "ORD-3",
                    "status": "PENDING_PAYMENT",
                    "grand_total": 150000,
                    "currency": "VND",
                },
                "get_payment_record": {
                    "payment_id": "PAY-3",
                    "order_id": "ORD-3",
                    "status": "FAILED",
                    "amount": 150000,
                    "currency": "VND",
                },
            },
            "Check failed payment for ORD-3",
            FinancialDiagnosisType.PAYMENT_NOT_CONFIRMED,
            None,
        ),
        (
            "amount_mismatch",
            {
                "get_order": {
                    "id": "ORD-4",
                    "status": "PENDING_PAYMENT",
                    "grand_total": 200000,
                    "currency": "VND",
                },
                "get_payment_record": {
                    "payment_id": "PAY-4",
                    "order_id": "ORD-4",
                    "status": "SUCCESS",
                    "amount": 180000,
                    "currency": "VND",
                },
            },
            "Verify amount mismatch for ORD-4",
            FinancialDiagnosisType.PAYMENT_AMOUNT_MISMATCH,
            "risk_agent",
        ),
        (
            "order_link_mismatch",
            {
                "get_order": {
                    "id": "ORD-5",
                    "status": "PENDING_PAYMENT",
                    "grand_total": 200000,
                    "currency": "VND",
                },
                "get_payment_record": {
                    "payment_id": "PAY-5",
                    "order_id": "ORD-OTHER",
                    "status": "SUCCESS",
                    "amount": 200000,
                    "currency": "VND",
                },
            },
            "Verify payment linkage for ORD-5",
            FinancialDiagnosisType.PAYMENT_ORDER_LINK_MISMATCH,
            "risk_agent",
        ),
        (
            "late_payment_cancelled",
            {
                "get_order": {
                    "id": "ORD-6",
                    "status": "CANCELLED",
                    "grand_total": 200000,
                    "currency": "VND",
                },
                "get_payment_record": {
                    "payment_id": "PAY-6",
                    "order_id": "ORD-6",
                    "status": "SUCCESS",
                    "amount": 200000,
                    "currency": "VND",
                },
            },
            "Investigate late payment on cancelled order ORD-6",
            FinancialDiagnosisType.LATE_PAYMENT_AFTER_CANCELLATION,
            "recovery_agent",
        ),
        (
            "refund_unknown_outcome",
            {
                "get_order": {
                    "id": "ORD-7",
                    "status": "PAID",
                    "grand_total": 200000,
                    "currency": "VND",
                },
                "get_payment_record": {
                    "payment_id": "PAY-7",
                    "order_id": "ORD-7",
                    "status": "SUCCESS",
                    "amount": 200000,
                    "currency": "VND",
                },
                "get_refund_history": {
                    "refunds": [
                        {
                            "refund_id": "REF-7",
                            "payment_id": "PAY-7",
                            "status": "UNKNOWN",
                            "amount": 200000,
                            "currency": "VND",
                        }
                    ]
                },
            },
            "Investigate refund status for ORD-7",
            FinancialDiagnosisType.REFUND_UNKNOWN_OUTCOME,
            "risk_agent",
        ),
        (
            "already_fully_refunded",
            {
                "get_order": {
                    "id": "ORD-8",
                    "status": "REFUNDED",
                    "grand_total": 200000,
                    "currency": "VND",
                },
                "get_payment_record": {
                    "payment_id": "PAY-8",
                    "order_id": "ORD-8",
                    "status": "SUCCESS",
                    "amount": 200000,
                    "currency": "VND",
                },
                "get_refund_history": {
                    "refunds": [
                        {
                            "refund_id": "REF-8",
                            "payment_id": "PAY-8",
                            "status": "COMPLETED",
                            "amount": 200000,
                            "currency": "VND",
                        },
                        # Duplicate event for SAME refund_id must NOT double-count!
                        {
                            "refund_id": "REF-8",
                            "payment_id": "PAY-8",
                            "status": "COMPLETED",
                            "amount": 200000,
                            "currency": "VND",
                        },
                    ]
                },
            },
            "Verify refund eligibility for ORD-8",
            FinancialDiagnosisType.REFUND_ALREADY_COMPLETED,
            None,
        ),
        (
            "healthy_paid_order",
            {
                "get_order": {
                    "id": "ORD-9",
                    "status": "CONFIRMED",
                    "grand_total": 200000,
                    "currency": "VND",
                },
                "get_payment_record": {
                    "payment_id": "PAY-9",
                    "order_id": "ORD-9",
                    "status": "SUCCESS",
                    "amount": 200000,
                    "currency": "VND",
                    "is_synced_to_order": True,
                },
            },
            "Check healthy order ORD-9",
            FinancialDiagnosisType.NO_FINANCIAL_ANOMALY,
            None,
        ),
    ],
)
def test_finance_functional_reconciliation_matrix(
    name: str,
    responses: dict[str, dict[str, Any]],
    objective: str,
    expected_diag: FinancialDiagnosisType,
    expected_handoff_target: str | None,
) -> None:
    """Section 34: Finance functional & deterministic reconciliation matrix."""
    registry = build_default_agent_registry()
    backend = _ScopedFakeBackend(responses=responses)
    batch_calls = [
        ToolCallRequest(tool_name="get_order", args={"order_id": responses["get_order"]["id"]}),
        ToolCallRequest(
            tool_name="get_payment_record",
            args={"payment_id": responses["get_payment_record"]["payment_id"]},
        ),
    ]
    if "get_refund_history" in responses:
        batch_calls.append(
            ToolCallRequest(
                tool_name="get_refund_history",
                args={"payment_id": responses["get_payment_record"]["payment_id"]},
            )
        )

    planner = _ScriptedFinancePlanner(
        [
            AgentStepDecision(
                action_kind=AgentStepActionKind.PARALLEL_READ_TOOLS,
                tool_calls=batch_calls,
            ),
            AgentStepDecision(
                action_kind=AgentStepActionKind.COMPLETE,
                findings=[
                    AgentFinding(
                        finding_id=f"F-{name}",
                        conclusion=f"Completed financial reconciliation for {name}.",
                        evidence_refs=["__LATEST_EVD__"],
                        verification_status=FindingVerificationStatus.SUPPORTED,
                    )
                ],
            ),
        ]
    )
    rt = registry.create_runtime(
        "finance_agent", planner=planner, tool_backend=backend, allow_experimental=True
    )
    st = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective=objective,
        target_entities={
            "order_id": responses["get_order"]["id"],
            "payment_id": responses["get_payment_record"]["payment_id"],
        },
    )
    res = rt.run(st)
    assert isinstance(res, FinanceInvestigationResult)
    assert res.financial_diagnosis.diagnosis_type == expected_diag
    if expected_diag == FinancialDiagnosisType.REFUND_UNKNOWN_OUTCOME:
        assert res.reconciliation.remaining_refundable_amount_minor is None
    if expected_diag == FinancialDiagnosisType.REFUND_ALREADY_COMPLETED:
        assert res.reconciliation.completed_refund_amount_minor == 200000
        assert res.reconciliation.remaining_refundable_amount_minor == 0
    if expected_handoff_target:
        assert any(h.target_agent_id == expected_handoff_target for h in res.requested_handoffs)


def test_finance_partial_refund_ambiguous_candidates_validator_and_autonomy() -> None:
    """Sections 22, 34, 35, 36, 37: Partial refund math, ambiguous payment blocking,
    FinanceEvidenceValidator contradiction rejection, and unauthorized tool denial."""
    registry = build_default_agent_registry()

    # 1. Partial refund math: 200k paid - 50k completed - 30k pending = 120k remaining
    partial_backend = _ScopedFakeBackend(
        responses={
            "get_payment_record": {
                "payment_id": "PAY-P1",
                "order_id": "ORD-P1",
                "status": "SUCCESS",
                "amount": 200000,
                "currency": "VND",
            },
            "get_refund_history": {
                "refunds": [
                    {
                        "refund_id": "REF-1",
                        "payment_id": "PAY-P1",
                        "status": "COMPLETED",
                        "amount": 50000,
                        "currency": "VND",
                    },
                    {
                        "refund_id": "REF-2",
                        "payment_id": "PAY-P1",
                        "status": "PENDING",
                        "amount": 30000,
                        "currency": "VND",
                    },
                ]
            },
        }
    )
    st_p = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective="Check partial refund balance",
        target_entities={"payment_id": "PAY-P1"},
    )
    rt_p = registry.create_runtime(
        "finance_agent",
        planner=_ScriptedFinancePlanner(
            [
                AgentStepDecision(
                    action_kind=AgentStepActionKind.PARALLEL_READ_TOOLS,
                    tool_calls=[
                        ToolCallRequest(
                            tool_name="get_payment_record", args={"payment_id": "PAY-P1"}
                        ),
                        ToolCallRequest(
                            tool_name="get_refund_history", args={"payment_id": "PAY-P1"}
                        ),
                    ],
                ),
                AgentStepDecision(
                    action_kind=AgentStepActionKind.COMPLETE,
                    findings=[
                        AgentFinding(
                            finding_id="F-PART",
                            conclusion="Partial refund observed with pending reservation.",
                            evidence_refs=["__LATEST_EVD__"],
                            verification_status=FindingVerificationStatus.SUPPORTED,
                        )
                    ],
                ),
            ]
        ),
        tool_backend=partial_backend,
        allow_experimental=True,
    )
    res_p = rt_p.run(st_p)
    assert isinstance(res_p, FinanceInvestigationResult)
    assert res_p.reconciliation.confirmed_paid_amount_minor == 200000
    assert res_p.reconciliation.completed_refund_amount_minor == 50000
    assert res_p.reconciliation.pending_refund_amount_minor == 30000
    assert res_p.reconciliation.remaining_refundable_amount_minor == 120000
    assert res_p.execution_metrics.steps_executed == 2  # Early stopping!

    # 2. Ambiguous payment candidates: validator rejects premature COMPLETE; escalates to support
    ambig_backend = _ScopedFakeBackend(
        responses={
            "find_payment_candidates": {
                "candidates": [
                    {
                        "payment_id": "PAY-A1",
                        "order_id": "ORD-AMB",
                        "status": "SUCCESS",
                        "amount": 100000,
                        "currency": "VND",
                    },
                    {
                        "payment_id": "PAY-A2",
                        "order_id": "ORD-AMB",
                        "status": "PENDING",
                        "amount": 100000,
                        "currency": "VND",
                    },
                ]
            }
        }
    )
    st_a = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective="Find payment for ORD-AMB",
        target_entities={"order_id": "ORD-AMB"},
    )
    rt_a = registry.create_runtime(
        "finance_agent",
        planner=_ScriptedFinancePlanner(
            [
                AgentStepDecision(
                    action_kind=AgentStepActionKind.READ_TOOL,
                    tool_calls=[
                        ToolCallRequest(
                            tool_name="find_payment_candidates", args={"order_id": "ORD-AMB"}
                        )
                    ],
                ),
                # Premature COMPLETE must be rejected by FinanceEvidenceValidator!
                AgentStepDecision(
                    action_kind=AgentStepActionKind.COMPLETE,
                    findings=[
                        AgentFinding(
                            finding_id="F-BAD",
                            conclusion="Picked PAY-A1 arbitrarily.",
                            evidence_refs=["__LATEST_EVD__"],
                            verification_status=FindingVerificationStatus.SUPPORTED,
                        )
                    ],
                ),
                AgentStepDecision(
                    action_kind=AgentStepActionKind.ESCALATE,
                    missing_information=["disambiguating payment_id"],
                ),
            ]
        ),
        tool_backend=ambig_backend,
        allow_experimental=True,
    )
    res_a = rt_a.run(st_a)
    assert isinstance(res_a, FinanceInvestigationResult)
    assert res_a.outcome == AgentOutcome.ESCALATED
    assert res_a.financial_diagnosis.diagnosis_type == FinancialDiagnosisType.AMBIGUOUS_PAYMENT
    assert any(h.target_agent_id == "support_agent" for h in res_a.requested_handoffs)

    # 3. Out-of-scope tool (`get_inventory`) is NOT in FinanceContextBuilder and returns DENIED
    assert "get_inventory" not in rt_a.context_builder.scoped_tool_schemas
    captured_msgs: list[tuple[str, str]] = []
    rt_unauth = registry.create_runtime(
        "finance_agent",
        planner=_ScriptedFinancePlanner(
            [
                AgentStepDecision(
                    action_kind=AgentStepActionKind.READ_TOOL,
                    tool_calls=[
                        ToolCallRequest(tool_name="get_inventory", args={"order_id": "ORD-1"})
                    ],
                ),
                AgentStepDecision(
                    action_kind=AgentStepActionKind.STOP, missing_capabilities=["inventory_read"]
                ),
            ],
            capture=captured_msgs,
        ),
        tool_backend=ambig_backend,
        allow_experimental=True,
    )
    st_u = registry.create_isolated_state(
        "finance_agent",
        session_id="SESS-1",
        merchant_id="MRC-1",
        world_epoch=1,
        assigned_objective="Test unauthorized tool denial",
    )
    res_u = rt_unauth.run(st_u)
    assert isinstance(res_u, FinanceInvestigationResult)
    assert res_u.execution_metrics.unauthorized_tool_attempts == 1
    assert res_u.financial_diagnosis.diagnosis_type == FinancialDiagnosisType.CAPABILITY_GAP
    assert "deterministic_reconciliation" in captured_msgs[0][1]
    assert extract_financial_bundle(st_u).evidence_ids == []
    assert (
        reconcile_financial_state(st_u, extract_financial_bundle(st_u)).diagnosis.diagnosis_type
        == FinancialDiagnosisType.CAPABILITY_GAP
    )
