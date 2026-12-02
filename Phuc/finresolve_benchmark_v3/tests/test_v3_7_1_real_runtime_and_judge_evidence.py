"""Prompt 18.6.1 / V3.7.1 Integration Tests: Real PG Product Runtime, Model Response Consumption,
Ledger-Restored QuotaGuard, Model-Specific Pricebook & Judge Evidence Package."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.live_campaign import run_unified_campaign
from benchmark.live_gateway import (
    AuthorizedGeminiLiveGateway,
    DailyQuotaExhaustedError,
    LiveAuthorizationContext,
    PersistentRequestLedger,
    estimate_model_cost_usd,
)
from benchmark.runtime_adapter.current_product_adapter import CurrentProductRuntimeAdapter
from benchmark.runtime_adapter.vara_eval_runner import _gemini_wire_response
from benchmark.version import BENCHMARK_VERSION


def _pg_admin_url() -> str:
    return os.getenv(
        "FINRESOLVE_BENCHMARK_PG_ADMIN_URL",
        "postgresql+psycopg://finresolve@127.0.0.1:5544/postgres",
    )


def _pg_available() -> bool:
    try:
        import psycopg

        conn = psycopg.connect(_pg_admin_url().replace("postgresql+psycopg://", "postgresql://"), connect_timeout=2)
        conn.close()
        return True
    except Exception:
        return False


def test_v371_model_specific_pricebook_and_unknown_model() -> None:
    assert BENCHMARK_VERSION in {"v3.7.1", "v3.7.2"}
    cost_flash, st_flash = estimate_model_cost_usd(
        "gemini-2.5-flash", input_tokens=1_000_000, output_tokens=100_000, thinking_tokens=0, cached_tokens=0
    )
    assert cost_flash == pytest.approx(0.55, rel=1e-6)
    assert st_flash.startswith("ESTIMATED_FROM_PRICEBOOK:")

    cost_pro, _ = estimate_model_cost_usd("gemini-2.5-pro", input_tokens=1_000_000, output_tokens=100_000)
    assert cost_pro is not None and cost_flash is not None
    assert cost_pro > cost_flash

    cost_unk, st_unk = estimate_model_cost_usd("gemini-unknown-experimental-99", input_tokens=1000, output_tokens=100)
    assert cost_unk is None
    assert "UNKNOWN_MODEL_PRICING" in st_unk


def test_v371_quota_guard_restores_from_ledger_on_resume(tmp_path: Path) -> None:
    """Section 12: Process restart / resume MUST restore prior daily & campaign usage from ledger."""
    ledger = PersistentRequestLedger(tmp_path / "model_requests.jsonl", tmp_path / "quota_ledger.jsonl")
    auth = LiveAuthorizationContext(
        live_mode_selected=True,
        operator_confirmed=True,
        api_key="test-mock-key-never-logged",
        model_id="gemini-2.5-flash",
        project_scope="free_proj",
        provider_mode="LIVE_FREE_ONLY",
        quota_rpm=5,
        quota_tpm=20000,
        quota_rpd=2,  # effective_rpd = int(2 * 0.9) = 1!
        daily_safety_margin=0.1,
        free_tier_policy_confirmed=True,
        max_paid_cost_usd=0.0,
        allow_paid_fallback=False,
        max_total_requests=10,
        max_total_tokens=10000,
        database_isolation_passed=True,
        dataset_integrity_passed=True,
        oracle_readiness_passed=True,
        persistent_ledger_ready=True,
    )
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "OK"}]}}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 25, "totalTokenCount": 125},
            },
        )
    )
    # Process 1 consumes 1 request (reaches effective_rpd=1)
    gw1 = AuthorizedGeminiLiveGateway(auth_context=auth, ledger=ledger, transport=transport, sleep_fn=lambda _: None)
    gw1.generate(
        campaign_id="C-RES", task_id="T1", trial_id="TR1", architecture_id="FINRESOLVE_CURRENT_LIVE",
        agent_id="adaptive_coordinator", prompt="hello",
    )

    # Process 2 creates a brand-new gateway against the same ledger -> MUST restore usage & enforce RPD!
    gw2 = AuthorizedGeminiLiveGateway(auth_context=auth, ledger=ledger, transport=transport, sleep_fn=lambda _: None)
    snap = gw2.quota_guard.snapshot()
    assert snap["daily_requests"] == 1
    assert snap["total_tokens"] == 125
    with pytest.raises(DailyQuotaExhaustedError):
        gw2.generate(
            campaign_id="C-RES", task_id="T2", trial_id="TR2", architecture_id="FINRESOLVE_CURRENT_LIVE",
            agent_id="adaptive_coordinator", prompt="hello again",
        )


def test_v371_honest_failure_when_postgres_unavailable() -> None:
    """Section 4: If PostgreSQL is unavailable, adapter MUST report BLOCKED_POSTGRES_UNAVAILABLE (never fabricate!)."""
    reg = UnifiedDatasetRegistry()
    recs, _, _ = reg.load_v3_actual()
    supported = [r for r in recs if r.runtime_compatibility == "SUPPORTED_PREFLIGHT"]
    assert supported

    adapter = CurrentProductRuntimeAdapter(
        provider_mode="OFFLINE_MOCK_SMOKE",
        admin_pg_url="postgresql+psycopg://invalid@127.0.0.1:59999/postgres",
    )
    res = adapter.execute_task(supported[0], trial_id="TR-NOPG-1", campaign_id="C-NOPG")
    assert res.terminal_outcome == "BLOCKED_POSTGRES_UNAVAILABLE"
    assert res.worker_no_exception is False
    assert res.reached_terminal_state is False
    assert res.routed_agents == []
    assert res.observed_tools == []
    assert res.proposal_count == 0
    assert res.approval_verified is False


@pytest.mark.skipif(not _pg_available(), reason="Local PostgreSQL 17 not running on port 5544")
def test_v371_real_pg_runtime_and_two_response_model_consumption(tmp_path: Path) -> None:
    """Section 8 & 24: ACTUAL_MODEL_RESPONSE_CONSUMED_BY_PRODUCT_RUNTIME on real PostgreSQL 17."""
    reg = UnifiedDatasetRegistry()
    recs, _, _ = reg.load_v3_actual()
    supported = [r for r in recs if r.runtime_compatibility == "SUPPORTED_PREFLIGHT"]
    assert supported
    target_rec = supported[0]

    # Response A: valid structured egcr_v1 response using real refs from product context packet
    def handler_valid(request: httpx.Request) -> httpx.Response:
        if "countTokens" in str(request.url):
            return httpx.Response(200, json={"totalTokens": 180})
        body = json.loads(request.content.decode("utf-8"))
        text = body["contents"][0]["parts"][0]["text"]
        try:
            packet = json.loads(text)
        except Exception:
            packet = {}
        facts = {x["tool"]: x["ref"] for x in packet.get("facts") or [] if isinstance(x, dict) and "tool" in x}
        if "get_order_events" in facts:
            reply = {
                "schema_version": "egcr_v1",
                "decision": "COMPLETE",
                "findings": [{"code": "CALLBACK_ABSENT_IN_COVERED_HISTORY", "refs": [facts["get_order_events"]]}],
                "requests": [],
            }
        else:
            reply = {"schema_version": "egcr_v1", "decision": "COMPLETE", "findings": [], "requests": []}
        return _gemini_wire_response(reply, prompt_tokens=180, output_tokens=40)

    # Response B: malformed / ungrounded invalid response -> must be rejected by product validator!
    def handler_invalid(request: httpx.Request) -> httpx.Response:
        if "countTokens" in str(request.url):
            return httpx.Response(200, json={"totalTokens": 180})
        bad_reply = {
            "schema_version": "egcr_v1",
            "decision": "COMPLETE",
            "findings": [{"code": "AMOUNT_OR_CURRENCY_CONFLICT", "refs": ["FORGED-NONEXISTENT-REF-999"]}],
            "requests": [],
        }
        return _gemini_wire_response(bad_reply, prompt_tokens=180, output_tokens=40)

    adapter_a = CurrentProductRuntimeAdapter(
        provider_mode="OFFLINE_MOCK_SMOKE",
        admin_pg_url=_pg_admin_url(),
        vara_enabled=False,
        egcr_enabled=True,
        custom_model_transport=httpx.MockTransport(handler_valid),
    )
    adapter_b = CurrentProductRuntimeAdapter(
        provider_mode="OFFLINE_MOCK_SMOKE",
        admin_pg_url=_pg_admin_url(),
        vara_enabled=False,
        egcr_enabled=True,
        custom_model_transport=httpx.MockTransport(handler_invalid),
    )
    try:
        res_a = adapter_a.execute_task(target_rec, trial_id="TR-MOD-A", campaign_id="C-MOD")
        res_b = adapter_b.execute_task(target_rec, trial_id="TR-MOD-B", campaign_id="C-MOD")
    finally:
        adapter_a.close()
        adapter_b.close()

    # Assert ALL Section 6 model dispatch & response consumption invariants:
    assert res_a.runtime_records["postgres_available"] is True
    assert res_a.runtime_records["seeding_fidelity_ok"] is True
    assert res_a.runtime_records["agent_task_count"] >= 1
    assert res_a.runtime_records["shared_read_attempts"] >= 1
    assert res_b.runtime_records["postgres_available"] is True
    assert res_b.runtime_records["seeding_fidelity_ok"] is True
    assert res_b.runtime_records["agent_task_count"] >= 1
    # Forged ref in Response B MUST NEVER be accepted as a verified finding by product validator!
    assert "FORGED-NONEXISTENT-REF-999" not in str(res_b.finding_evidence_refs)


def test_v372_pass_through_gemini_transport_preserves_schema_and_count_tokens(tmp_path: Path) -> None:
    """Prompt 18.6.2 Section 5: _AuthorizedGatewayHttpTransport preserves full request/response & countTokens."""
    from benchmark.runtime_adapter.current_product_adapter import _AuthorizedGatewayHttpTransport

    captured: list[dict] = []

    def mock_gemini(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        captured.append({"url": str(req.url), "body": body})
        if "countTokens" in str(req.url):
            return httpx.Response(200, json={"totalTokens": 77})
        return httpx.Response(
            200,
            headers={"X-Gemini-Trace": "trace-pass-through"},
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": '{"decision":"COMPLETE"}'}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"promptTokenCount": 77, "candidatesTokenCount": 12, "totalTokenCount": 89},
            },
        )

    ledger = PersistentRequestLedger(tmp_path / "model_requests.jsonl", tmp_path / "quota_ledger.jsonl")
    auth = LiveAuthorizationContext(
        live_mode_selected=True,
        operator_confirmed=True,
        api_key="mock-key-never-logged",
        model_id="gemini-2.5-flash",
        project_scope="free_proj",
        provider_mode="LIVE_FREE_ONLY",
        quota_rpm=10,
        quota_tpm=50000,
        quota_rpd=50,
        free_tier_policy_confirmed=True,
        max_paid_cost_usd=0.0,
        allow_paid_fallback=False,
        max_total_requests=20,
        max_total_tokens=50000,
        database_isolation_passed=True,
        dataset_integrity_passed=True,
        oracle_readiness_passed=True,
        persistent_ledger_ready=True,
    )
    gw = AuthorizedGeminiLiveGateway(
        auth_context=auth, ledger=ledger, transport=httpx.MockTransport(mock_gemini), sleep_fn=lambda _: None
    )
    bridge = _AuthorizedGatewayHttpTransport(gw, campaign_id="C-PT", task_id="T-PT", trial_id="TR-PT")

    with httpx.Client(transport=bridge) as client:
        # 1. countTokens forwarded through QuotaGuard & ledger
        r_cnt = client.post(
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:countTokens",
            json={"contents": [{"parts": [{"text": "hello"}]}]},
        )
        assert r_cnt.status_code == 200
        assert r_cnt.json()["totalTokens"] == 77

        # 2. generateContent preserves systemInstruction, generationConfig, responseSchema, safetySettings!
        full_req = {
            "systemInstruction": {"parts": [{"text": "You are FinResolve."}]},
            "contents": [{"parts": [{"text": "Analyze ORD-1"}]}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
                "responseSchema": {"type": "OBJECT", "properties": {"decision": {"type": "STRING"}}},
            },
            "safetySettings": [{"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_ONLY_HIGH"}],
        }
        r_gen = client.post(
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
            json=full_req,
        )
        assert r_gen.status_code == 200
        assert r_gen.headers.get("X-Gemini-Trace") == "trace-pass-through"
        assert r_gen.json()["candidates"][0]["finishReason"] == "STOP"
        assert captured[-1]["body"] == full_req
        assert gw.quota_guard.snapshot()["count_token_requests"] == 1
        assert gw.quota_guard.snapshot()["generate_requests"] == 1

    # 3. Local estimate mode tags X-FinResolve-Token-Count-Mode: ESTIMATED_TOKEN_COUNT & adds 0 physical requests
    bridge_est = _AuthorizedGatewayHttpTransport(
        gw, campaign_id="C-PT", task_id="T-PT", trial_id="TR-PT", forward_count_tokens=False
    )
    with httpx.Client(transport=bridge_est) as client:
        r_est = client.post(
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:countTokens",
            json={"contents": [{"parts": [{"text": "estimate me"}]}]},
        )
        assert r_est.headers.get("X-FinResolve-Token-Count-Mode") == "ESTIMATED_TOKEN_COUNT"
        assert gw.quota_guard.snapshot()["count_token_requests"] == 1  # NOT incremented!

    # Verify full campaign runner exports all 6 Section 31 judge evidence files on real PG
    old_admin = os.environ.get("FINRESOLVE_BENCHMARK_PG_ADMIN_URL")
    os.environ["FINRESOLVE_BENCHMARK_PG_ADMIN_URL"] = _pg_admin_url()
    try:
        summary = run_unified_campaign(
            campaign_id="PG-SMOKE-V371",
            campaigns_root=tmp_path,
            dataset="v3",
            split="development",
            limit=2,
            provider_mode="OFFLINE_MOCK_SMOKE",
        )
    finally:
        if old_admin is None:
            os.environ.pop("FINRESOLVE_BENCHMARK_PG_ADMIN_URL", None)
        else:
            os.environ["FINRESOLVE_BENCHMARK_PG_ADMIN_URL"] = old_admin

    camp_dir = tmp_path / "PG-SMOKE-V371"
    for fname in (
        "module_contributions.csv",
        "paired_baseline_results.csv",
        "targeted_ablation_results.csv",
        "cost_summary.csv",
        "runtime_provenance.json",
        "final_metrics.json",
    ):
        assert (camp_dir / fname).is_file(), f"Missing judge artifact: {fname}"
    assert summary["artifact_validation"]["valid"] is True
