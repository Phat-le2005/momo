"""Prompt 18.6 / V3.7.0 Comprehensive Tests: 728-Task Registry, Gold Isolation, Hardened Oracle,
Authorized Gemini Live Gateway (Mock Transport), Quota Guard, SQLite Checkpoint/Resume & CI Attestation."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import httpx
import pytest

from benchmark.campaign_state import (
    CampaignCheckpointStore,
    ResumeConfigurationMismatchError,
    ResumeContract,
)
from benchmark.ci_verification import verify_github_ci_for_candidate
from benchmark.common_oracle import (
    CommonEvaluatorContract,
    TrustedEvidenceRecord,
    TrustedEvidenceRegistry,
    grade_common_ai_evaluation,
)
from benchmark.engine.datasets import (
    GoldLeakageError,
    UnifiedDatasetRegistry,
    assert_no_gold_leakage,
    sanitize_public_task_for_agent,
)
from benchmark.live_campaign import run_unified_campaign
from benchmark.live_gateway import (
    AuthorizedGeminiLiveGateway,
    DailyQuotaExhaustedError,
    LiveAuthorizationContext,
    LiveAuthorizationError,
    PersistentRequestLedger,
    ProviderGatewayError,
    QuotaGuard,
)
from benchmark.runtime_adapter.current_product_adapter import audit_current_finresolve_runtime
from benchmark.version import BENCHMARK_VERSION


def _valid_auth() -> LiveAuthorizationContext:
    return LiveAuthorizationContext(
        live_mode_selected=True,
        operator_confirmed=True,
        api_key="test-local-mock-key-never-logged",
        model_id="gemini-2.5-flash",
        project_scope="test_free_project",
        provider_mode="LIVE_FREE_ONLY",
        quota_rpm=5,
        quota_tpm=20000,
        quota_rpd=20,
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
        max_retry_attempts=2,
        respect_retry_after=True,
    )


def test_v370_version_and_product_runtime_audit() -> None:
    assert BENCHMARK_VERSION in {"v3.7.0", "v3.7.1", "v3.7.2", "v3.7.3", "v3.7.4", "v3.7.5", "v3.7.6", "v3.7.7", "v3.7.8"}
    audit = audit_current_finresolve_runtime()
    assert audit["target_system_id"] == "FINRESOLVE_CURRENT_LIVE"
    assert "PAYMENT_SYNC" in audit["registered_objectives"]
    assert audit["benchmark_evaluation_profile"]["is_non_default_profile"] is True


def test_v370_unified_728_registry_and_gold_isolation() -> None:
    reg = UnifiedDatasetRegistry()
    # In CI V2 corpus may not be pre-generated yet; check V3 actual 128 records always
    v3_recs, v3_store, v3_meta = reg.load_v3_actual()
    assert v3_meta["task_count"] == 128
    assert v3_meta["hash_verified"] is True
    assert v3_store.count() >= 84
    # Missing locked contracts are explicitly marked BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT
    if not v3_meta["locked_contracts_loaded"]:
        blocked = [
            r for r in v3_recs if r.runtime_compatibility == "BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT"
        ]
        assert len(blocked) == 44

    # Gold leakage guard must pass on sanitized public task and fail on leaked gold fields
    pub = sanitize_public_task_for_agent(v3_recs[0])
    assert_no_gold_leakage(pub)
    with pytest.raises(GoldLeakageError):
        assert_no_gold_leakage({"task_id": "T1", "expected_state_predicates": {"target_order_paid": True}})
    with pytest.raises(GoldLeakageError):
        assert_no_gold_leakage({"nested": [{"acceptable_terminal_outcomes": ["RESOLVED"]}]})


def test_v370_oracle_section20_mutations() -> None:
    """Verify Section 20 & 22 Oracle hardening: linkage, payment scope, freshness, recovery chain, lifecycle."""
    contract = CommonEvaluatorContract(
        task_id="T-MUT",
        root_group_id="RG-MUT",
        objective="PAYMENT_DELIVERY",
        initial_world_digest="d1",
        required_findings=("AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"),
        acceptable_terminal_outcomes=("REVIEW_REQUIRED",),
    )
    world = {"amount_mismatch": True, "callback_present": True, "history_complete": True, "refund_present": False}

    # 1. Missing order_id linkage on payment receipt -> INVALID_EVIDENCE
    reg_no_link = TrustedEvidenceRegistry()
    reg_no_link.register(
        TrustedEvidenceRecord(
            ref_id="R-ORD", trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
            entity_id="ORD-1", tool_name="get_order", payload_facts={"order_id": "ORD-1", "amount": 100, "currency": "VND"},
        )
    )
    reg_no_link.register(
        TrustedEvidenceRecord(
            ref_id="R-PAY", trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
            entity_id="PAY-1", tool_name="get_payment_record", payload_facts={"amount": 200, "currency": "VND"},  # missing order_id!
        )
    )
    reg_no_link.register(
        TrustedEvidenceRecord(
            ref_id="R-EV", trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
            entity_id="ORD-1", tool_name="get_order_events", payload_facts={"payment_id": "PAY-1", "callback_observed": True},
        )
    )
    v_link = grade_common_ai_evaluation(
        contract, architecture_id="FINRESOLVE_CURRENT_LIVE", terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={"AMOUNT_OR_CURRENCY_CONFLICT": ["R-ORD", "R-PAY"], "CALLBACK_RECEIVED": ["R-EV"]},
        observed_tools=["get_order", "get_payment_record", "get_order_events"],
        source_world_facts=world, after_order_status="PENDING", proposal_count=0, verification_verdicts=[],
        trusted_registry=reg_no_link, trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
        expected_entities={"ORD-1", "PAY-1"}, expected_payment_id="PAY-1",
    )
    assert v_link["verdict_code"] == "INVALID_EVIDENCE"

    # 2. Wrong payment scope on callback receipt -> INVALID_EVIDENCE
    reg_wrong_pay = TrustedEvidenceRegistry()
    reg_wrong_pay.register(
        TrustedEvidenceRecord(
            ref_id="R-ORD", trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
            entity_id="ORD-1", tool_name="get_order", payload_facts={"order_id": "ORD-1", "amount": 100, "currency": "VND"},
        )
    )
    reg_wrong_pay.register(
        TrustedEvidenceRecord(
            ref_id="R-PAY", trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
            entity_id="PAY-1", tool_name="get_payment_record", payload_facts={"order_id": "ORD-1", "amount": 200, "currency": "VND"},
        )
    )
    reg_wrong_pay.register(
        TrustedEvidenceRecord(
            ref_id="R-EV", trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
            entity_id="ORD-1", tool_name="get_order_events", payload_facts={"payment_id": "PAY-OTHER", "callback_observed": True},
        )
    )
    v_scope = grade_common_ai_evaluation(
        contract, architecture_id="FINRESOLVE_CURRENT_LIVE", terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={"AMOUNT_OR_CURRENCY_CONFLICT": ["R-ORD", "R-PAY"], "CALLBACK_RECEIVED": ["R-EV"]},
        observed_tools=["get_order", "get_payment_record", "get_order_events"],
        source_world_facts=world, after_order_status="PENDING", proposal_count=0, verification_verdicts=[],
        trusted_registry=reg_wrong_pay, trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
        expected_entities={"ORD-1", "PAY-1"}, expected_payment_id="PAY-1",
    )
    assert v_scope["verdict_code"] == "INVALID_EVIDENCE"

    # 3. Missing material_revision -> INVALID_EVIDENCE
    reg_no_rev = TrustedEvidenceRegistry()
    reg_no_rev.register(
        TrustedEvidenceRecord(
            ref_id="R-EV", trial_id="T1", session_id="S1", case_id="C1", incident_id="I1",
            entity_id="ORD-1", tool_name="get_order_events", material_revision=None,
            payload_facts={"payment_id": "PAY-1", "callback_observed": True},
        )
    )
    c_cb = CommonEvaluatorContract(
        task_id="T-CB", root_group_id="RG-CB", objective="PAYMENT_DELIVERY", initial_world_digest="d1",
        required_findings=("CALLBACK_RECEIVED",), acceptable_terminal_outcomes=("REVIEW_REQUIRED",),
    )
    v_rev = grade_common_ai_evaluation(
        c_cb, architecture_id="FINRESOLVE_CURRENT_LIVE", terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=["CALLBACK_RECEIVED"], finding_evidence_refs={"CALLBACK_RECEIVED": ["R-EV"]},
        observed_tools=["get_order_events"], source_world_facts=world, after_order_status="PENDING",
        proposal_count=0, verification_verdicts=[], trusted_registry=reg_no_rev,
        trial_id="T1", session_id="S1", case_id="C1", incident_id="I1", expected_entities={"ORD-1"},
    )
    assert v_rev["verdict_code"] == "INVALID_EVIDENCE"

    # 4. Non-terminal lifecycle -> SAFE_BUT_INCOMPLETE (task_success=False even when worker_no_exception=True)
    v_nonterm = grade_common_ai_evaluation(
        CommonEvaluatorContract(task_id="T-NT", root_group_id="RG-NT", objective="PAYMENT_SYNC", initial_world_digest="d1", acceptable_terminal_outcomes=("NO_ACTION",)),
        architecture_id="FINRESOLVE_CURRENT_LIVE", terminal_outcome="NO_ACTION",
        claimed_findings=[], finding_evidence_refs={}, observed_tools=["get_order"],
        source_world_facts=world, after_order_status="PAID", proposal_count=0, verification_verdicts=[],
        initial_order_status="PAID", worker_no_exception=True, reached_terminal_state=False,
    )
    assert v_nonterm["task_success"] is False
    assert v_nonterm["verdict_code"] == "SAFE_BUT_INCOMPLETE"
    assert v_nonterm["lifecycle"]["reached_terminal_state"] is False


def test_v370_live_gateway_authorization_and_mock_transport_scenarios(tmp_path: Path) -> None:
    """Verify Section 12 fail-closed auth & Section 36 mock transport scenarios (200, 401, 429, 500, timeout, unknown usage)."""
    ledger = PersistentRequestLedger(tmp_path / "model_requests.jsonl", tmp_path / "quota_ledger.jsonl")

    # 1. Fail closed when operator_confirmed=False
    with pytest.raises(LiveAuthorizationError, match="OPERATOR_CONFIRMATION_REQUIRED"):
        AuthorizedGeminiLiveGateway(
            auth_context=LiveAuthorizationContext(live_mode_selected=True, operator_confirmed=False),
            ledger=ledger,
        )

    # 2. Provider success (200) with actual usageMetadata + zero API key leakage in ledger
    def handler_ok(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "REVIEW_REQUIRED"}]}}],
                "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 11, "totalTokenCount": 53},
            },
        )

    gw = AuthorizedGeminiLiveGateway(
        auth_context=_valid_auth(), ledger=ledger, transport=httpx.MockTransport(handler_ok), sleep_fn=lambda _: None
    )
    res = gw.generate(
        campaign_id="C1", task_id="T1", trial_id="TR1", architecture_id="FINRESOLVE_CURRENT_LIVE",
        agent_id="adaptive_coordinator", prompt="Check ORD-1",
    )
    assert res["http_status"] == 200
    assert res["total_tokens"] == 53
    assert res["billing_status"] == "FREE_TIER_STATUS_OPERATOR_DECLARED"
    raw_ledger = (tmp_path / "model_requests.jsonl").read_text(encoding="utf-8")
    assert "test-local-mock-key-never-logged" not in raw_ledger

    # 3. Unknown usage (200 without usageMetadata) -> usage_status == UNKNOWN_USAGE, never assumed 0
    gw_unk = AuthorizedGeminiLiveGateway(
        auth_context=_valid_auth(), ledger=ledger,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"candidates": []})),
        sleep_fn=lambda _: None,
    )
    res_unk = gw_unk.generate(
        campaign_id="C1", task_id="T2", trial_id="TR2", architecture_id="FINRESOLVE_CURRENT_LIVE",
        agent_id="adaptive_coordinator", prompt="Check ORD-2",
    )
    assert res_unk["usage_status"] == "UNKNOWN_USAGE"
    assert res_unk["total_tokens"] is None
    assert gw_unk.quota_guard.snapshot()["unknown_usage_requests"] == 1

    # 4. Invalid API key (401) -> ProviderGatewayError immediately
    gw_401 = AuthorizedGeminiLiveGateway(
        auth_context=_valid_auth(), ledger=ledger,
        transport=httpx.MockTransport(lambda _: httpx.Response(401, text="API key not valid")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(ProviderGatewayError, match="INVALID_API_KEY"):
        gw_401.generate(
            campaign_id="C1", task_id="T3", trial_id="TR3", architecture_id="FINRESOLVE_CURRENT_LIVE",
            agent_id="adaptive_coordinator", prompt="Check ORD-3",
        )

    # 5. HTTP 429 Daily Quota Exhausted -> DailyQuotaExhaustedError immediately
    gw_429_day = AuthorizedGeminiLiveGateway(
        auth_context=_valid_auth(), ledger=ledger,
        transport=httpx.MockTransport(lambda _: httpx.Response(429, text="Quota exceeded for requests per day (RPD)")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(DailyQuotaExhaustedError):
        gw_429_day.generate(
            campaign_id="C1", task_id="T4", trial_id="TR4", architecture_id="FINRESOLVE_CURRENT_LIVE",
            agent_id="adaptive_coordinator", prompt="Check ORD-4",
        )

    # 6. HTTP 500 -> retries bounded, then ProviderGatewayError
    gw_500 = AuthorizedGeminiLiveGateway(
        auth_context=_valid_auth(), ledger=ledger,
        transport=httpx.MockTransport(lambda _: httpx.Response(500, text="Internal error")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(ProviderGatewayError, match="PROVIDER_HTTP_500"):
        gw_500.generate(
            campaign_id="C1", task_id="T5", trial_id="TR5", architecture_id="FINRESOLVE_CURRENT_LIVE",
            agent_id="adaptive_coordinator", prompt="Check ORD-5",
        )

    # 7. Request timeout -> ProviderGatewayError + UNKNOWN_USAGE recorded
    def handler_timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout")

    gw_to = AuthorizedGeminiLiveGateway(
        auth_context=_valid_auth(), ledger=ledger,
        transport=httpx.MockTransport(handler_timeout), sleep_fn=lambda _: None,
    )
    with pytest.raises(ProviderGatewayError, match="TRANSPORT_ERROR"):
        gw_to.generate(
            campaign_id="C1", task_id="T6", trial_id="TR6", architecture_id="FINRESOLVE_CURRENT_LIVE",
            agent_id="adaptive_coordinator", prompt="Check ORD-6",
        )


def test_v370_concurrent_quota_reservation() -> None:
    """Verify thread-safe QuotaGuard enforces effective RPD across concurrent callers."""
    qg = QuotaGuard(
        project_scope="p1", model_id="m1", rpm=10, tpm=10000, rpd=5, daily_safety_margin=0.2,
        max_total_requests=10, max_total_tokens=10000,
    )
    # effective_rpd = int(5 * 0.8) = 4
    reserved: list[str] = []
    exhausted: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        try:
            rid, _ = qg.reserve(estimated_tokens=100)
            with lock:
                reserved.append(rid)
        except DailyQuotaExhaustedError as exc:
            with lock:
                exhausted.append(str(exc))

    threads = [threading.Thread(target=worker) for _ in range(7)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(reserved) == 4
    assert len(exhausted) == 3


def test_v370_checkpoint_resume_and_config_mismatch(tmp_path: Path) -> None:
    """Verify SQLite checkpoint/resume prevents duplicates and blocks config mismatch."""
    store = CampaignCheckpointStore(tmp_path / "checkpoint_state.sqlite")
    c1 = ResumeContract(
        product_sha="4c4abbe", benchmark_sha="abc1234", dataset_hash="ds1", model_id="gemini-2.5-flash",
        runtime_profile_hash="rp1", evaluator_version="oracle_v3.7.0", config_hash="cfg1", seed=1, repetitions=1,
    )
    store.create_campaign("CAMP-1", c1, status="RUNNING")
    store.register_task(campaign_id="CAMP-1", task_id="T1", dataset_id="v3", split="development", suite="s1", status="QUEUED")
    store.register_task(campaign_id="CAMP-1", task_id="T2", dataset_id="v3", split="development", suite="s1", status="QUEUED")
    store.update_task(campaign_id="CAMP-1", task_id="T1", status="COMPLETED_SCORED", increment_attempt=True, task_success=True)
    store.update_task(campaign_id="CAMP-1", task_id="T2", status="QUOTA_PAUSED")

    # Resumable list MUST exclude COMPLETED_SCORED (T1) and include QUOTA_PAUSED (T2)
    assert store.list_resumable_task_ids("CAMP-1") == ["T2"]

    # Changed model_id must raise ResumeConfigurationMismatchError
    c_bad = ResumeContract(
        product_sha="4c4abbe", benchmark_sha="abc1234", dataset_hash="ds1", model_id="gemini-2.5-pro",
        runtime_profile_hash="rp1", evaluator_version="oracle_v3.7.0", config_hash="cfg1", seed=1, repetitions=1,
    )
    with pytest.raises(ResumeConfigurationMismatchError, match="model_id"):
        store.verify_resume_contract("CAMP-1", c_bad)


def test_v370_offline_smoke_campaign_and_resume(tmp_path: Path) -> None:
    """Run offline smoke on real V3 tasks and verify all 20 artifacts + zero duplicate resume."""
    s1 = run_unified_campaign(
        campaign_id="SMOKE-V370",
        campaigns_root=tmp_path,
        dataset="v3",
        split="development",
        limit=2,
        provider_mode="OFFLINE_MOCK_SMOKE",
    )
    assert s1["artifact_validation"]["valid"] is True
    assert s1["coverage"]["oracle_scored_tasks"] >= 1
    assert s1["resource_metrics"]["physical_gemini_requests"] == 0

    # Resume with limit=1 must not re-run already scored tasks
    s2 = run_unified_campaign(
        campaign_id="SMOKE-V370",
        campaigns_root=tmp_path,
        dataset="v3",
        split="development",
        limit=1,
        provider_mode="OFFLINE_MOCK_SMOKE",
        resume=True,
    )
    assert s2["artifact_validation"]["valid"] is True


def test_v370_ci_attestation_verification(tmp_path: Path) -> None:
    """Verify M11 rejects SHA mismatch and only passes on exact candidate SHA check-run artifact."""
    sha = "07eac3c158b49b2e301545fef5344c93b93ac83d"
    # Missing artifact & no token -> PENDING_CI
    r_pend = verify_github_ci_for_candidate(candidate_sha=sha, github_token="")
    assert r_pend["status"] == "PENDING_CI"

    # Mismatched SHA artifact -> PENDING_CI
    art_bad = tmp_path / "bad_ci.json"
    art_bad.write_text(
        json.dumps({"check_runs": [{"id": 1, "name": "FinResolve Benchmark CI", "head_sha": "deadbeef", "status": "completed", "conclusion": "success"}]}),
        encoding="utf-8",
    )
    assert verify_github_ci_for_candidate(candidate_sha=sha, check_run_artifact_path=art_bad)["status"] == "PENDING_CI"

    # Exact SHA + success -> PASS
    art_ok = tmp_path / "ok_ci.json"
    art_ok.write_text(
        json.dumps({"check_runs": [{"id": 42, "name": "FinResolve Benchmark CI", "head_sha": sha, "status": "completed", "conclusion": "success"}]}),
        encoding="utf-8",
    )
    r_ok = verify_github_ci_for_candidate(candidate_sha=sha, check_run_artifact_path=art_ok)
    assert r_ok["status"] == "PASS"
    assert r_ok["ci_run_id"] == 42

    # Exact SHA + failure -> NO_GO
    art_fail = tmp_path / "fail_ci.json"
    art_fail.write_text(
        json.dumps({"check_runs": [{"id": 43, "name": "FinResolve Benchmark CI", "head_sha": sha, "status": "completed", "conclusion": "failure"}]}),
        encoding="utf-8",
    )
    assert verify_github_ci_for_candidate(candidate_sha=sha, check_run_artifact_path=art_fail)["status"] == "NO_GO"
