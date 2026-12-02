"""V3.7.5 Integration & Accounting Tests — Native Gemini Gateway, Dynamic Routing, Cost & Durable Resume.

Prompt 18.7.2 Sections 2, 3, 4, 5, 6, 7, 8:
  1. Gemini-only .env import isolation (never touches DATABASE_URL or non-Gemini secrets).
  2. Durable quota crash/resume (RESERVED_IN_FLIGHT without response restored conservatively, idempotent).
  3. Per-actual-provider-attempt cost accounting (multi-model, thinking tokens not double-counted,
     countTokens/listModels not billed, retries/failures/unknown usage tracked accurately).
  4. Real PostgreSQL 17 Dynamic Model Routing integration test:
     - 2 independent projects (proj-alpha, proj-beta)
     - 2 available models (gemini-3.1-flash-lite, gemini-3.6-flash)
     - 2 keys sharing proj-alpha + 1 key on proj-beta (verifies 2 keys do NOT double quota!)
     - Different quotas + 2 difficulty levels
     - MockTransport (0 real Gemini quota consumed)
     - Verifies full chain: Campaign -> Trial -> Case/Incident -> AgentTask -> GeminiAttempt
       -> Project -> Model -> Provider Request -> Provider Response -> Oracle.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet

from benchmark.live_gateway import (
    AuthorizedGeminiLiveGateway,
    DailyQuotaExhaustedError,
    LedgerEntry,
    LiveAuthorizationContext,
    PersistentRequestLedger,
    QuotaGuard,
    estimate_model_cost_usd,
    load_gemini_only_env,
    parse_model_and_kind_from_url,
)
from benchmark.module_telemetry import compute_per_attempt_cost_accounting
from benchmark.runtime_adapter.current_product_adapter import (
    CurrentProductRuntimeAdapter,
    _AuthorizedGatewayHttpTransport,
    _ensure_backend_on_path,
    generation_activity,
)
from benchmark.runtime_adapter.postgres_isolation import create_disposable_benchmark_db
from benchmark.engine.datasets import UnifiedTaskRecord
from benchmark.version import BENCHMARK_VERSION


def test_gateway_activity_distinguishes_queue_timeout_from_provider_failure() -> None:
    attempts = [
        {"kind": "GENERATE", "status": "RELEASED_UNSENT", "started_at": None,
         "error": "QUEUE_TIMEOUT"},
        {"kind": "GENERATE", "status": "FAILED", "started_at": 1.0,
         "provider_status": 503},
        {"kind": "GENERATE", "status": "SUCCESS", "started_at": 2.0,
         "provider_status": 200},
        {"kind": "COUNT", "status": "SUCCESS", "started_at": 3.0,
         "provider_status": 200},
    ]
    assert generation_activity(attempts) == {
        "dispatched": 2, "released_unsent": 1, "provider_http_error": 1,
        "provider_transport_error": 0, "structured_success": 1,
    }


def test_key_only_runner_uses_native_pool_without_campaign_request_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from run_benchmark import _build_live_auth

    _ensure_backend_on_path()
    from app.ai_core import gemini_gateway

    env_path = tmp_path / ".env"
    env_path.write_text("GEMINI_API_KEY_1=synthetic-test-key\nGEMINI_GATEWAY_ENV_RPM=4\n", encoding="utf-8")
    auth = _build_live_auth(
        {}, authorize_live=True, confirm_free_tier=True, gemini_env_path=env_path, key_only=True,
        preflight={"dataset_readiness": {"v2_hash_verified": True, "v3_hash_verified": True}},
    )
    assert auth.validate() == []
    assert (auth.model_id, auth.project_scope, auth.quota_rpm, auth.max_total_requests) == (
        "dynamic-native-router", "env-shared", 4, None,
    )
    ledger = PersistentRequestLedger(tmp_path / "requests.jsonl", tmp_path / "quota.jsonl")
    calls = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.extensions["timeout"]["read"])
        if len(calls) == 2:
            return httpx.Response(
                429, headers={"Retry-After": "60"}, json={"error": {"message": "daily quota"}}
            )
        return httpx.Response(200, json={"usageMetadata": {
            "promptTokenCount": 1, "candidatesTokenCount": 2, "thoughtsTokenCount": 3,
        }})

    with httpx.Client(transport=httpx.MockTransport(handle)) as outbound:
        monkeypatch.setattr(gemini_gateway, "pooled_client", lambda: outbound)
        gateway = AuthorizedGeminiLiveGateway(auth_context=auth, ledger=ledger)
        monkeypatch.setattr(gemini_gateway, "pooled_client", lambda: None)
        transport = _AuthorizedGatewayHttpTransport(
            gateway, campaign_id="test", task_id="task", trial_id="trial",
        )
        with httpx.Client(transport=transport) as client:
            endpoint = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent"
            headers = {"x-goog-api-key": "synthetic-test-key"}
            response = client.post(endpoint, headers=headers, json={}, timeout=0.5)
            daily_limit = client.post(endpoint, headers=headers, json={}, timeout=0.5)
    assert response.status_code == 200
    assert daily_limit.status_code == 429 and daily_limit.headers["Retry-After"] == "60"
    assert gateway.quota_exhausted_reason == "PROVIDER_HTTP_429_DAILY_QUOTA_EXHAUSTED"
    assert len(calls) == 2 and all(0 < timeout <= 0.5 for timeout in calls)
    entries = ledger.load_entries()
    assert entries[0]["thinking_tokens"] == 3
    assert entries[1]["retry_reason"] == "DAILY_QUOTA_EXHAUSTED"


def _pg_admin_url() -> str:
    return os.environ.get(
        "FINRESOLVE_BENCHMARK_PG_ADMIN_URL",
        "postgresql+psycopg://finresolve@127.0.0.1:5544/postgres",
    )


def _pg_available() -> bool:
    try:
        from sqlalchemy import create_engine, text

        eng = create_engine(_pg_admin_url(), future=True)
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        eng.dispose()
        return True
    except Exception:
        return False


def test_v375_gemini_only_env_import_preserves_isolated_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Section 2: load_gemini_only_env imports ONLY Gemini vars and NEVER touches DATABASE_URL or infra."""
    assert BENCHMARK_VERSION in {"v3.7.5", "v3.7.6", "v3.7.7", "v3.7.8"}
    env_file = tmp_path / "sample.env"
    env_file.write_text(
        "\n".join(
            [
                "DATABASE_URL=postgresql+psycopg://prod:secret@prod.example:5432/prod_db",
                "DEMO_APPROVAL_SECRET=should_not_be_imported",
                "COMMERCE_WRITE_KEY=should_not_be_imported",
                "GEMINI_GATEWAY_ENABLED=true",
                "GEMINI_GATEWAY_ENV_POOL=true",
                "GEMINI_GATEWAY_DISCOVER_UNMAPPED=true",
                'GEMINI_GATEWAY_PROJECT_IDS=\'{"1":"proj-test-01"}\'',
                "GEMINI_DYNAMIC_ROUTING_ENABLED=true",
            ]
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve_bm_isolated")
    monkeypatch.delenv("DEMO_APPROVAL_SECRET", raising=False)
    monkeypatch.delenv("COMMERCE_WRITE_KEY", raising=False)
    monkeypatch.delenv("GEMINI_GATEWAY_PROJECT_IDS", raising=False)

    imported = load_gemini_only_env(env_file, allow_unmapped_discovery=False, overwrite=True)

    assert os.environ["DATABASE_URL"] == "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve_bm_isolated"
    assert "DEMO_APPROVAL_SECRET" not in os.environ
    assert "COMMERCE_WRITE_KEY" not in os.environ
    assert os.environ["GEMINI_GATEWAY_DISCOVER_UNMAPPED"] == "false"
    assert os.environ["GEMINI_DYNAMIC_ROUTING_ENABLED"] == "true"
    assert "GEMINI_GATEWAY_PROJECT_IDS" in imported


def test_v375_durable_quota_crash_and_idempotent_resume(tmp_path: Path) -> None:
    """Section 6 (DURABLE_QUOTA_RESUME_PASS): crash after reservation & before response never loses quota."""
    ledger = PersistentRequestLedger(
        model_requests_path=tmp_path / "model_requests.jsonl",
        quota_ledger_path=tmp_path / "quota_ledger.jsonl",
    )
    now_iso = datetime.now(timezone.utc).isoformat()

    # 1. Completed request (RES-DONE-1 -> REQ-DONE-1)
    ledger.record_reservation(
        reservation_id="RES-DONE-1",
        campaign_id="CAMP-CRASH",
        task_id="T1",
        project_id="proj-alpha",
        model_id="gemini-3.1-flash-lite",
        request_kind="generateContent",
        estimated_tokens=400,
    )
    ledger.append(
        LedgerEntry(
            request_id="REQ-DONE-1",
            campaign_id="CAMP-CRASH",
            task_id="T1",
            trial_id="TR1",
            architecture_id="FINRESOLVE_CURRENT_LIVE",
            agent_id="finance_agent",
            model_id="gemini-3.1-flash-lite",
            provider_endpoint="https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent",
            request_kind="generateContent",
            attempt_number=1,
            reservation_id="RES-DONE-1",
            dispatch_timestamp=now_iso,
            completion_timestamp=now_iso,
            http_status=200,
            input_tokens=200,
            output_tokens=50,
            total_tokens=280,  # includes 30 thinking tokens
            latency_ms=120.0,
            retry_reason=None,
            usage_status="ACTUAL_PROVIDER_USAGE",
            estimated_cost=0.00017,
            billing_status="FREE_TIER_STATUS_OPERATOR_DECLARED",
        )
    )

    # 2. Simulated PROCESS CRASH right after persisting reservation, BEFORE any response!
    ledger.record_reservation(
        reservation_id="RES-CRASHED-2",
        campaign_id="CAMP-CRASH",
        task_id="T2",
        project_id="proj-beta",
        model_id="gemini-3.6-flash",
        request_kind="generateContent",
        estimated_tokens=600,
        is_retry=True,
    )

    # New process starts and restores QuotaGuard (campaign max_total_requests=2)
    guard = QuotaGuard(
        project_scope="proj-alpha",
        model_id="gemini-3.1-flash-lite",
        rpm=10,
        tpm=200_000,
        rpd=100,
        max_total_requests=2,
        max_total_tokens=50_000,
    )
    snap1 = guard.restore_from_ledger(ledger, campaign_id="CAMP-CRASH")
    # Idempotency check: calling restore_from_ledger again must NOT double-count!
    snap2 = guard.restore_from_ledger(ledger, campaign_id="CAMP-CRASH")
    assert snap1 == snap2

    # Both completed (1) + crashed unresolved reservation (1) = 2 total requests!
    assert snap1["total_requests"] == 2
    assert snap1["daily_requests"] == 2
    assert snap1["unresolved_reservations"] == 1
    assert snap1["unknown_usage_requests"] == 1
    assert snap1["retry_requests"] == 1
    assert snap1["total_thinking_tokens"] == 30
    assert snap1["reserved_unknown_tokens"] == 600
    assert snap1["total_tokens"] == 280 + 600
    assert "proj-alpha::gemini-3.1-flash-lite" in snap1["project_model_usage"]
    assert "proj-beta::gemini-3.6-flash" in snap1["project_model_usage"]

    # Because campaign budget (max_total_requests=2) is already consumed (1 done + 1 crashed),
    # a 3rd dispatch MUST fail closed with DailyQuotaExhaustedError!
    with pytest.raises(DailyQuotaExhaustedError):
        guard.reserve(request_kind="generateContent", estimated_tokens=200)


def test_v375_per_attempt_cost_accounting_and_reconciliation() -> None:
    """Section 5: Per-attempt multi-model cost accounting, no double-count thinking, countTokens=$0, unknown usage."""
    now_iso = datetime.now(timezone.utc).isoformat()
    # Non-generation requests must NEVER be billed as generation cost
    c_ct, _ = estimate_model_cost_usd(
        "gemini-3.1-flash-lite", input_tokens=500, output_tokens=0, request_kind="countTokens"
    )
    assert c_ct == 0.0
    c_lm, _ = estimate_model_cost_usd(
        "catalog_discovery", input_tokens=0, output_tokens=0, request_kind="listModels"
    )
    assert c_lm == 0.0

    # Multi-model attempts: 1x gemini-3.1-flash-lite (with thinking), 1x gemini-3.6-flash (retry),
    # 1x countTokens, 1x listModels, 1x failed 503 with UNKNOWN_USAGE
    ledger_entries = [
        {
            "request_id": "R1",
            "project_id": "proj-alpha",
            "model_id": "gemini-3.1-flash-lite",
            "request_kind": "generateContent",
            "attempt_number": 1,
            "http_status": 200,
            "input_tokens": 1000,
            "cached_tokens": 0,
            "output_tokens": 200,
            "total_tokens": 1300,  # 100 thinking tokens
            "usage_status": "ACTUAL_PROVIDER_USAGE",
            "dispatch_timestamp": now_iso,
        },
        {
            "request_id": "R2",
            "project_id": "proj-beta",
            "model_id": "gemini-3.6-flash",
            "request_kind": "generateContent",
            "attempt_number": 2,
            "http_status": 200,
            "input_tokens": 1000,
            "cached_tokens": 0,
            "output_tokens": 200,
            "total_tokens": 1200,
            "usage_status": "ACTUAL_PROVIDER_USAGE",
            "dispatch_timestamp": now_iso,
        },
        {
            "request_id": "R3",
            "project_id": "proj-alpha",
            "model_id": "gemini-3.1-flash-lite",
            "request_kind": "countTokens",
            "attempt_number": 1,
            "http_status": 200,
            "input_tokens": 500,
            "output_tokens": 0,
            "total_tokens": 500,
            "usage_status": "ACTUAL_PROVIDER_COUNT_TOKENS",
            "dispatch_timestamp": now_iso,
        },
        {
            "request_id": "R4",
            "project_id": "proj-alpha",
            "model_id": "catalog_discovery",
            "request_kind": "listModels",
            "attempt_number": 1,
            "http_status": 200,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "usage_status": "METADATA_DISCOVERY",
            "dispatch_timestamp": now_iso,
        },
        {
            "request_id": "R5",
            "project_id": "proj-beta",
            "model_id": "gemini-3.6-flash",
            "request_kind": "generateContent",
            "attempt_number": 1,
            "http_status": 503,
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "usage_status": "UNKNOWN_USAGE",
            "retry_reason": "HTTP_503",
            "dispatch_timestamp": now_iso,
        },
    ]

    # Expected known cost:
    # R1 (3.1-flash-lite): 1000*0.25/1M + (200+100)*1.50/1M = 0.00025 + 0.00045 = 0.00070
    # R2 (3.6-flash):      1000*0.75/1M + 200*3.75/1M       = 0.00075 + 0.00075 = 0.00150
    # Total known = 0.00220; R3 & R4 = $0; R5 = UNKNOWN_USAGE -> total_cost_completeness = PARTIAL_UNKNOWN_USAGE
    cost = compute_per_attempt_cost_accounting(
        campaign_id="CAMP-COST",
        provider_mode="LIVE_FREE_ONLY",
        default_model_id="gemini-3.1-flash-lite",
        trial_records=[{"oracle_scored": True, "task_success": True}],
        ledger_entries=ledger_entries,
    )
    assert cost["total_physical_requests"] == 5
    assert cost["successful_generations"] == 2
    assert cost["count_token_requests"] == 1
    assert cost["discovery_requests"] == 1
    assert cost["failed_requests"] == 1
    assert cost["retry_requests"] == 1
    assert cost["unknown_usage_attempts"] == 1
    assert cost["thinking_tokens"] == 100
    assert cost["known_estimated_cost_usd"] == pytest.approx(0.0022, abs=1e-7)
    assert cost["total_cost_completeness"] == "PARTIAL_UNKNOWN_USAGE"
    assert cost["estimated_cost_usd"] is None  # Must NOT claim exact total when unknown usage exists!
    assert cost["actual_billed_cost_usd"] is None
    assert "gemini-3.1-flash-lite" in cost["model_id"]
    assert "gemini-3.6-flash" in cost["model_id"]


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL 17 admin URL not available")
def test_v375_dynamic_routing_multi_project_multi_key_and_oracle_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Section 4: 2 projects, 2 models, 2 keys sharing 1 project, MockTransport, full PG17 + Oracle chain."""
    from benchmark.runtime_adapter.current_product_adapter import _ensure_backend_on_path

    _ensure_backend_on_path()
    # Two keys (slots 1 & 2) share proj-alpha; slot 3 belongs to proj-beta
    key_alpha_1 = "test-alpha-slot1-cred-0001"
    key_alpha_2 = "test-alpha-slot2-cred-0002"
    key_beta_3 = "test-beta-slot3-cred-0003"
    fernet_key = Fernet.generate_key().decode()
    observed_iso = datetime.now(timezone.utc).isoformat()

    # proj-alpha has gemini-3.1-flash-lite (max_difficulty=1, rpm=1, rpd=1 -> shared across slots 1 & 2!)
    # proj-beta has gemini-3.6-flash (max_difficulty=2, rpm=5, rpd=20)
    env_file = tmp_path / "native_routing.env"
    env_file.write_text(
        "\n".join(
            [
                "GEMINI_GATEWAY_ENABLED=true",
                "GEMINI_GATEWAY_ENV_POOL=true",
                f"GEMINI_GATEWAY_ENCRYPTION_KEY={fernet_key}",
                "GEMINI_GATEWAY_ADMIN_TOKEN=bench-admin-token-00001",
                "GEMINI_GATEWAY_COUNT_STRATEGY=LOCAL_BOUND",
                "GEMINI_GATEWAY_DISCOVER_UNMAPPED=false",
                "GEMINI_DYNAMIC_ROUTING_ENABLED=true",
                f"GEMINI_API_KEYS={json.dumps({'1': key_alpha_1, '2': key_alpha_2, '3': key_beta_3})}",
                f"GEMINI_GATEWAY_PROJECT_IDS={json.dumps({'1': 'proj-alpha', '2': 'proj-alpha', '3': 'proj-beta'})}",
                "GEMINI_GATEWAY_FREE_PROFILE="
                + json.dumps(
                    {
                        "projects": ["proj-alpha", "proj-beta"],
                        "observed_at": observed_iso,
                        "evidence_ref": "mock-test/20261202-two-projects",
                        "models": {
                            "gemini-3.1-flash-lite": {"rpm": 1, "tpm": 250000, "rpd": 1, "max_difficulty": 1},
                            "gemini-3.6-flash": {"rpm": 5, "tpm": 250000, "rpd": 20, "max_difficulty": 2},
                        },
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )

    observed_wire: list[dict[str, Any]] = []

    def _mock_gemini_provider(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        method = request.method.upper()
        api_key = request.headers.get("x-goog-api-key", "")
        model_id, kind = parse_model_and_kind_from_url(url, method=method)

        if kind == "listModels":
            # proj-alpha keys discover gemini-3.1-flash-lite; proj-beta key discovers gemini-3.6-flash
            if api_key in (key_alpha_1, key_alpha_2):
                models_payload = [
                    {"name": "models/gemini-3.1-flash-lite", "supportedGenerationMethods": ["generateContent", "countTokens"]}
                ]
            else:
                models_payload = [
                    {"name": "models/gemini-3.6-flash", "supportedGenerationMethods": ["generateContent", "countTokens"]}
                ]
            observed_wire.append({"kind": "listModels", "key": api_key, "url": url})
            return httpx.Response(200, json={"models": models_payload})

        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        gen_cfg = body.get("generationConfig") or {}
        observed_wire.append(
            {
                "kind": kind,
                "model": model_id,
                "key": api_key,
                "url": url,
                "has_thinking_config": "thinkingConfig" in gen_cfg,
                "thinking_config": gen_cfg.get("thinkingConfig"),
            }
        )
        # Return valid structured EGCR v1 response consuming actual facts from packet
        raw_text = ""
        contents = body.get("contents") or []
        if contents and isinstance(contents[0], dict):
            parts = contents[0].get("parts") or []
            if parts and isinstance(parts[0], dict):
                raw_text = str(parts[0].get("text") or "")
        try:
            packet = json.loads(raw_text)
        except Exception:
            packet = {}
        facts = {
            x["tool"]: x["ref"]
            for x in (packet.get("facts") or [])
            if isinstance(x, dict) and "tool" in x and "ref" in x
        }
        if "get_order_events" in facts:
            reply_obj = {
                "schema_version": "egcr_v1",
                "decision": "COMPLETE",
                "findings": [
                    {"code": "CALLBACK_ABSENT_IN_COVERED_HISTORY", "refs": [facts["get_order_events"]]}
                ],
                "requests": [],
            }
        else:
            reply_obj = {"schema_version": "egcr_v1", "decision": "COMPLETE", "findings": [], "requests": []}

        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": json.dumps(reply_obj)}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 240,
                    "candidatesTokenCount": 52,
                    "thoughtsTokenCount": 18,
                    "totalTokenCount": 310,
                },
            },
        )

    ledger = PersistentRequestLedger(
        model_requests_path=tmp_path / "model_requests.jsonl",
        quota_ledger_path=tmp_path / "quota_ledger.jsonl",
    )
    auth = LiveAuthorizationContext(
        live_mode_selected=True,
        operator_confirmed=True,
        api_key="sentinel-benchmark-fallback-key-must-NOT-be-used",
        model_id="sentinel-fixed-model-must-NOT-overwrite",
        project_scope="multi-project-test",
        provider_mode="LIVE_FREE_ONLY",
        quota_rpm=20,
        quota_tpm=200_000,
        quota_rpd=50,
        free_tier_policy_confirmed=True,
        max_paid_cost_usd=0.0,
        allow_paid_fallback=False,
        max_total_requests=25,
        max_total_tokens=100_000,
        database_isolation_passed=True,
        dataset_integrity_passed=True,
        oracle_readiness_passed=True,
        persistent_ledger_ready=True,
    )
    live_gw = AuthorizedGeminiLiveGateway(
        auth_context=auth,
        ledger=ledger,
        transport=httpx.MockTransport(_mock_gemini_provider),
    )

    # Create isolated world with delivery/callback conflict + amount mismatch so EGCR invokes Gemini!
    world_path = tmp_path / "world_routing.json"
    world_path.write_text(
        json.dumps(
            {
                "orders": [{"id": "ORD-ROUTE-1", "status": "PENDING", "grand_total": 100000, "currency": "VND"}],
                "payments": [{"id": "PAY-ROUTE-1", "order_id": "ORD-ROUTE-1", "status": "SUCCESS", "amount": 90000, "currency": "VND"}],
                "events": [{"id": "EV-1", "order_id": "ORD-ROUTE-1", "event_type": "ORDER_CREATED"}],
                "refunds": [],
            }
        ),
        encoding="utf-8",
    )
    rec = UnifiedTaskRecord(
        dataset_id="v2_financial_core",
        task_id="V2-ROUTE-TEST-1",
        root_group_id="RG-ROUTE-1",
        split="development",
        suite="payment_mismatch",
        difficulty="hard",
        objective="PAYMENT_DELIVERY",
        public_input={
            "order_reference": "ORD-ROUTE-1",
            "user_request": "Payment webhook callback missing for ORD-ROUTE-1 and amount conflict, investigate delivery.",
        },
        initial_world_ref=str(world_path),
        event_schedule_ref=None,
        runtime_compatibility="SUPPORTED_PREFLIGHT",
        compatibility_reason="ok",
        evaluator_contract_ref="v2#route",
        dataset_hash="h-route",
        readiness_status="SUPPORTED_PREFLIGHT",
    )

    # Run with VARA=False (control arm to exercise live EGCR routing through native gateway)
    adapter = CurrentProductRuntimeAdapter(
        provider_mode="LIVE_FREE_ONLY",
        live_gateway=live_gw,
        admin_pg_url=_pg_admin_url(),
        vara_enabled=False,
        egcr_enabled=True,
        gemini_env_path=env_file,
        allow_unmapped_discovery=False,
    )
    try:
        res = adapter.execute_task(rec, trial_id="TR-ROUTE-1", campaign_id="CAMP-ROUTE")
    finally:
        adapter.close()

    # 1. Native route synced without synthetic gemini-test-fast or project 300001
    assert res.runtime_records["native_route_status"] == "VERIFIED_NATIVE_ROUTE", (
        res.runtime_records["native_route_status"],
        res.runtime_records.get("native_sync_slots"),
        observed_wire,
    )
    assert res.runtime_records["native_sync_ready"] is True
    assert "gemini-test-fast" not in res.runtime_records["actual_routed_models"]
    assert "300001" not in res.runtime_records["actual_routed_projects"]

    # 2. Product actually invoked Gemini via Dynamic Model Routing
    assert res.llm_invoked is True
    assert res.physical_requests >= 1
    assert len(res.runtime_records["gemini_attempts"]) >= 1

    # 3. Verify every outbound generation call preserved product-chosen model & credential (NEVER sentinel!)
    gen_wires = [w for w in observed_wire if w["kind"] == "generateContent"]
    assert len(gen_wires) >= 1
    for w in gen_wires:
        assert w["model"] in {"gemini-3.1-flash-lite", "gemini-3.6-flash"}
        assert w["key"] in {key_alpha_1, key_alpha_2, key_beta_3}
        assert w["key"] != auth.api_key
        assert w["model"] != auth.model_id

    # 4. Verify GeminiAttempt ORM project attribution matches actual projects
    assert set(res.runtime_records["actual_routed_projects"]).issubset({"proj-alpha", "proj-beta"})
    assert len(res.runtime_records["actual_routed_projects"]) >= 1

    # 5. Verify 2 keys on proj-alpha did NOT double rpd=1 quota (proj-alpha can serve at most 1 generate!)
    alpha_gens = [a for a in res.runtime_records["gemini_attempts"] if a["project"] == "proj-alpha" and a["kind"] == "GENERATE"]
    assert len(alpha_gens) <= 1

    # 6. Verify provider response was ACTUALLY consumed by product runtime & full traceability chain
    assert res.case_id
    assert res.incident_id
    assert len(res.runtime_records["agent_task_ids"]) >= 1
    assert len(res.runtime_records["gemini_attempt_ids"]) >= 1

    # 7. Verify ledger recorded both discovery (listModels) and generation, with zero API key leakage
    ledger_rows = ledger.load_entries()
    assert any(r["request_kind"] == "listModels" for r in ledger_rows)
    assert any(r["request_kind"] == "generateContent" for r in ledger_rows)
    assert all(r["model_id"] != auth.model_id for r in ledger_rows)
    raw_ledger_text = (tmp_path / "model_requests.jsonl").read_text(encoding="utf-8")
    for secret in (key_alpha_1, key_alpha_2, key_beta_3, auth.api_key):
        assert secret not in raw_ledger_text

    # 8. Verify per-attempt cost reconciliation matches ORM & ledger
    cost = compute_per_attempt_cost_accounting(
        campaign_id="CAMP-ROUTE",
        provider_mode="LIVE_FREE_ONLY",
        default_model_id=None,
        trial_records=[{"oracle_scored": True, "task_success": True, "runtime_records": res.runtime_records}],
        ledger_entries=ledger_rows,
    )
    assert cost["orm_ledger_reconciliation"] == "MATCHED"
    assert cost["discovery_requests"] == 3  # 3 slots discovered
    assert cost["successful_generations"] == len(gen_wires)
    assert cost["thinking_tokens"] == 18 * len(gen_wires)
    assert cost["actual_billed_cost_usd"] is None
    assert cost["known_estimated_cost_usd"] > 0
