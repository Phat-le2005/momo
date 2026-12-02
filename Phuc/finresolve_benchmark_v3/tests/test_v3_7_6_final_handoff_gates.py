"""V3.7.6 Final Acceptance Gate Tests (Prompt 18.8 Sections 3, 4, 5, 6, 7).

Verifies all 5 mandatory pre-merge acceptance gates:
  1. NATIVE_GATEWAY_CLI_END_TO_END_PASS (run_benchmark.py --gemini-env for new campaign & resume)
  2. Key-only Failover & Verified Project Mode safety (GEMINI_GATEWAY_KEY_ONLY=false default)
  3. PER_ATTEMPT_RECONCILIATION_PASS (positive match + all 6 negative discrepancy tests)
  4. CAMPAIGN_BUDGET_INTEGRITY_PASS (input + maxOutputTokens + thinkingBudget pre-dispatch exposure)
  5. SECRET_AND_NETWORK_BOUNDARY_PASS (Google host allowlist, .gitignore coverage, DB/safety isolation)
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

import run_benchmark
from benchmark.live_gateway import (
    AuthorizedGeminiLiveGateway,
    DailyQuotaExhaustedError,
    LiveAuthorizationContext,
    LiveAuthorizationError,
    PersistentRequestLedger,
    estimate_request_token_exposure,
    load_gemini_only_env,
    validate_provider_endpoint,
)
from benchmark.module_telemetry import reconcile_orm_and_ledger_attempts
from benchmark.v3_catalog import V3_ROOT
from benchmark.version import BENCHMARK_VERSION, PRODUCT_TARGET_COMMIT


def test_v376_native_gateway_cli_end_to_end_and_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Section 3 (NATIVE_GATEWAY_CLI_END_TO_END_PASS): CLI --gemini-env passes to campaign & resume without redundant GEMINI_API_KEY."""
    assert BENCHMARK_VERSION in {"v3.7.6", "v3.7.7", "v3.7.8"}
    assert PRODUCT_TARGET_COMMIT in {
        "95c1b2d2ea6f0ecf013c38600367ddeaab94d623",
        "fad694a09cbd508ce146b61a4e3c0c579ea4f356",
    }

    gemini_env = tmp_path / ".env.gemini.local"
    gemini_env.write_text(
        "GEMINI_GATEWAY_ENABLED=true\nGEMINI_GATEWAY_ENV_POOL=true\nGEMINI_API_KEYS='{\"4\":\"dummy-slot4-key-00001\"}'\n",
        encoding="utf-8",
    )
    cfg_file = tmp_path / "live_cfg.json"
    cfg_file.write_text(
        json.dumps(
            {
                "provider_mode": "LIVE_FREE_ONLY",
                "free_tier_policy_confirmed": True,
                "quota": {"requests_per_minute": 5, "tokens_per_minute": 100000, "requests_per_day": 20},
                "budget": {
                    "max_paid_cost_usd": 0,
                    "allow_paid_fallback": False,
                    "max_total_requests": 10,
                    "max_total_tokens": 50000,
                },
            }
        ),
        encoding="utf-8",
    )
    # Remove single GEMINI_API_KEY & fixed model to prove Native Gateway CLI does NOT require them!
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("FINRESOLVE_LIVE_MODEL", raising=False)

    # 1. Preflight reports gemini_env_configured=True
    rc_pf = run_benchmark.main(["--preflight", "--config", str(cfg_file), "--gemini-env", str(gemini_env)])
    assert rc_pf == 0
    pf_out = json.loads(capsys.readouterr().out)
    assert pf_out["benchmark_version"] in {"v3.7.6", "v3.7.7", "v3.7.8"}
    assert pf_out["gemini_env_configured"] is True

    # 2. Capture run_unified_campaign calls from real CLI main() for BOTH new campaign & --resume
    captured: list[dict[str, Any]] = []

    def _fake_run_campaign(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {"status": "OK", "campaign_id": kwargs.get("campaign_id") or "C1"}

    monkeypatch.setattr(run_benchmark, "run_unified_campaign", _fake_run_campaign)

    rc_new = run_benchmark.main(
        [
            "--mode",
            "live",
            "--split",
            "development",
            "--limit",
            "2",
            "--campaign-id",
            "CLI-NATIVE-1",
            "--config",
            str(cfg_file),
            "--gemini-env",
            str(gemini_env),
            "--authorize-live",
            "--confirm-free-tier",
        ]
    )
    assert rc_new == 0
    assert len(captured) == 1
    assert captured[0]["gemini_env_path"] == gemini_env
    assert captured[0]["auth_context"].native_env_pool_mode is True
    assert captured[0]["resume"] is False

    rc_res = run_benchmark.main(
        [
            "--resume",
            "CLI-NATIVE-1",
            "--mode",
            "live",
            "--config",
            str(cfg_file),
            "--gemini-env",
            str(gemini_env),
            "--authorize-live",
            "--confirm-free-tier",
        ]
    )
    assert rc_res == 0
    assert len(captured) == 2
    assert captured[1]["gemini_env_path"] == gemini_env
    assert captured[1]["resume"] is True
    assert captured[1]["campaign_id"] == "CLI-NATIVE-1"


def test_v376_key_only_mode_disabled_by_default_in_verified_project_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Section 4: Verified Project Mode forces GEMINI_GATEWAY_KEY_ONLY=false even if .env sets true."""
    env_file = tmp_path / ".env.gemini.local"
    env_file.write_text(
        "\n".join(
            [
                "GEMINI_GATEWAY_ENABLED=true",
                "GEMINI_GATEWAY_KEY_ONLY=true",
                "GEMINI_GATEWAY_DISCOVER_UNMAPPED=true",
                "GEMINI_API_KEYS='{\"1\":\"k1\",\"2\":\"k2\"}'",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("GEMINI_GATEWAY_KEY_ONLY", raising=False)
    load_gemini_only_env(env_file, allow_unmapped_discovery=False, allow_key_only=False, overwrite=True)
    assert os.environ["GEMINI_GATEWAY_KEY_ONLY"] == "false"
    assert os.environ["GEMINI_GATEWAY_DISCOVER_UNMAPPED"] == "false"


def test_v376_per_attempt_reconciliation_positive_and_six_negative_cases() -> None:
    """Section 5 (PER_ATTEMPT_RECONCILIATION_PASS): Positive match + all 6 negative controls NEVER return MATCHED."""
    base_orm = [
        {
            "attempt_id": "ATT-1",
            "project": "gen-lang-client-0880083903",
            "model": "gemini-3.1-flash-lite",
            "kind": "GENERATE",
            "provider_status": 200,
            "input_tokens": 500,
            "output_tokens": 120,
            "thinking_tokens": 80,
            "total_tokens": 700,
        }
    ]
    base_led = [
        {
            "request_id": "REQ-1",
            "attempt_id": "ATT-1",
            "project_id": "gen-lang-client-0880083903",
            "model_id": "gemini-3.1-flash-lite",
            "request_kind": "generateContent",
            "http_status": 200,
            "input_tokens": 500,
            "output_tokens": 120,
            "total_tokens": 700,
            "usage_status": "ACTUAL_PROVIDER_USAGE",
        }
    ]

    # Positive control -> MATCHED
    pos = reconcile_orm_and_ledger_attempts(base_orm, base_led)
    assert pos["status"] == "MATCHED"
    assert pos["matched_attempts"] == 1

    # Negative 1: Same count (1 vs 1) but DIFFERENT MODEL -> MUST NOT be MATCHED
    neg_model = [dict(base_led[0], model_id="gemini-3.6-flash")]
    assert reconcile_orm_and_ledger_attempts(base_orm, neg_model)["status"] == "MISMATCH"

    # Negative 2: Same count but DIFFERENT PROJECT -> MUST NOT be MATCHED
    neg_proj = [dict(base_led[0], project_id="other-project-999")]
    assert reconcile_orm_and_ledger_attempts(base_orm, neg_proj)["status"] == "MISMATCH"

    # Negative 3: Same count but DIFFERENT TOKEN USAGE -> MUST NOT be MATCHED
    neg_tok = [dict(base_led[0], output_tokens=999, total_tokens=1579)]
    assert reconcile_orm_and_ledger_attempts(base_orm, neg_tok)["status"] == "MISMATCH"

    # Negative 4: MISSING ATTEMPT (ORM has 2, ledger has 1) -> PARTIAL_MATCH (NOT MATCHED)
    orm_two = base_orm + [dict(base_orm[0], attempt_id="ATT-2")]
    r_miss = reconcile_orm_and_ledger_attempts(orm_two, base_led)
    assert r_miss["status"] != "MATCHED"

    # Negative 5: DUPLICATE REQUEST_ID -> MISMATCH
    dup_led = [base_led[0], dict(base_led[0])]
    r_dup = reconcile_orm_and_ledger_attempts(base_orm, dup_led)
    assert r_dup["status"] == "MISMATCH"
    assert any("DUPLICATE_REQUEST_ID" in d for d in r_dup["discrepancies"])

    # Negative 6: Provider TIMEOUT / UNKNOWN_USAGE -> UNKNOWN_USAGE (NOT MATCHED)
    orm_to = [dict(base_orm[0], provider_status=None, input_tokens=None, output_tokens=None, error="TIMEOUT")]
    led_to = [dict(base_led[0], http_status=None, input_tokens=None, output_tokens=None, total_tokens=None, usage_status="UNKNOWN_USAGE")]
    r_to = reconcile_orm_and_ledger_attempts(orm_to, led_to)
    assert r_to["status"] == "UNKNOWN_USAGE"
    assert r_to["status"] != "MATCHED"

    # Empty -> NOT_APPLICABLE
    assert reconcile_orm_and_ledger_attempts([], [])["status"] == "NOT_APPLICABLE"


def test_v376_campaign_budget_token_exposure_guard(tmp_path: Path) -> None:
    """Section 6 (CAMPAIGN_BUDGET_INTEGRITY_PASS): Conservative input+output+thinking exposure enforced before dispatch."""
    body_high_think = {
        "contents": [{"parts": [{"text": "A" * 600}]}],
        "generationConfig": {
            "maxOutputTokens": 1024,
            "thinkingConfig": {"thinkingBudget": 2048},
        },
    }
    exp = estimate_request_token_exposure(body_high_think, model_id="gemini-3.6-flash", request_kind="generateContent")
    # Input (~200+64=264) + output (1024) + thinking (2048) = 3336+
    assert exp >= 3000
    assert estimate_request_token_exposure(None, request_kind="listModels") == 0
    assert estimate_request_token_exposure(body_high_think, request_kind="countTokens") == 0

    # Campaign token cap of 2000 MUST reject a request with >= 3000 conservative exposure BEFORE outbound HTTP!
    dispatched = 0

    def _never_called(_: httpx.Request) -> httpx.Response:
        nonlocal dispatched
        dispatched += 1
        return httpx.Response(200, json={})

    ledger = PersistentRequestLedger(tmp_path / "mr.jsonl", tmp_path / "ql.jsonl")
    auth = LiveAuthorizationContext(
        live_mode_selected=True,
        operator_confirmed=True,
        native_env_pool_mode=True,
        quota_rpm=10,
        quota_tpm=100_000,
        quota_rpd=50,
        free_tier_policy_confirmed=True,
        max_paid_cost_usd=0.0,
        allow_paid_fallback=False,
        max_total_requests=10,
        max_total_tokens=2000,
        database_isolation_passed=True,
        dataset_integrity_passed=True,
        oracle_readiness_passed=True,
        persistent_ledger_ready=True,
    )
    gw = AuthorizedGeminiLiveGateway(
        auth_context=auth,
        ledger=ledger,
        transport=httpx.MockTransport(_never_called),
    )
    with pytest.raises(DailyQuotaExhaustedError, match="CAMPAIGN_MAX_TOKENS_REACHED"):
        gw.forward_raw_request(
            endpoint="https://generativelanguage.googleapis.com/v1beta/models/gemini-3.6-flash:generateContent",
            body_json=body_high_think,
            headers={"x-goog-api-key": "test-key-0001"},
        )
    assert dispatched == 0


def test_v376_secret_and_network_boundary_enforcement() -> None:
    """Section 7 (SECRET_AND_NETWORK_BOUNDARY_PASS): Non-Google hosts blocked & .gitignore covers all secret paths."""
    # Allowed Google endpoint
    validate_provider_endpoint("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent")

    # Disallowed endpoints MUST fail closed
    for bad_url in (
        "http://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent",
        "https://evil.example.com/v1beta/models/gemini-3.1-flash-lite:generateContent",
        "http://127.0.0.1:8080/v1beta/models",
        "https://api.openai.com/v1/chat/completions",
    ):
        with pytest.raises(LiveAuthorizationError, match="NETWORK_BOUNDARY_VIOLATION"):
            validate_provider_endpoint(bad_url)

    # Verify .gitignore actually ignores all sensitive files
    repo_root = V3_ROOT.parents[1]
    for rel in (
        "Phuc/finresolve_benchmark_v3/.env",
        "Phuc/finresolve_benchmark_v3/.env.local",
        "Phuc/finresolve_benchmark_v3/.env.gemini.local",
        "Phuc/finresolve_benchmark_v3/configs/live_benchmark.local.json",
        "Phuc/finresolve_benchmark_v3/datasets/evaluator_private_locked.jsonl",
        "Phuc/finresolve_benchmark_v3/artifacts/campaigns/dummy.jsonl",
    ):
        res = subprocess.run(
            ["git", "-C", str(repo_root), "check-ignore", rel],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"Sensitive path is NOT git-ignored: {rel}"
