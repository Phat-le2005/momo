"""Regression tests for P0 Docker AI feature flags and WAITING_EVIDENCE vs REVIEW_REQUIRED."""

from __future__ import annotations

from pathlib import Path

import yaml

from app.ai_core.adaptive_integration import _resolve_evidence_gap_disposition


def test_docker_compose_passes_all_ai_architecture_feature_flags() -> None:
    compose_path = Path(__file__).resolve().parents[2] / "infra" / "docker-compose.yml"
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    required_flags = {
        "AGENT_SPECIALIST_B1_ENABLED",
        "AGENT_SHARED_READS_ENABLED",
        "ADAPTIVE_COORDINATOR_ENABLED",
        "AGENT_EGCR_ENABLED",
        "AGENT_REASONING_ADMISSION_ENABLED",
        "AGENT_GENERALIZED_REASONING_ENABLED",
        "AGENT_DYNAMIC_REPLANNING_ENABLED",
        "AGENT_MAX_REASONING_ROUNDS",
        "GEMINI_GATEWAY_ENABLED",
        "GEMINI_DYNAMIC_ROUTING_ENABLED",
    }
    for service_name in ("api", "worker"):
        env = compose["services"][service_name]["environment"]
        missing = required_flags - set(env.keys())
        assert not missing, f"Service '{service_name}' missing AI feature flags: {sorted(missing)}"


def test_inconclusive_hypotheses_with_missing_facts_yield_waiting_evidence() -> None:
    hyps = [
        {"status": "INCONCLUSIVE", "missing_facts": ["refund_status"]},
        {"status": "INCONCLUSIVE", "missing_facts": ["delivery_callback_logs"]},
    ]
    stop, reason, missing = _resolve_evidence_gap_disposition(
        stop="REVIEW_REQUIRED",
        generalized_enabled=True,
        has_accepted_deltas=True,
        gen_hyps=hyps,
        hyp_status_counts={"SUPPORTED": 0, "CONTRADICTED": 0, "INCONCLUSIVE": 2},
    )
    assert stop == "WAITING_EVIDENCE"
    assert reason == "INCONCLUSIVE_HYPOTHESES_MISSING_EVIDENCE"
    assert missing == ["refund_status", "delivery_callback_logs"]


def test_supported_conflict_hypothesis_stays_review_required() -> None:
    hyps = [
        {"status": "SUPPORTED", "missing_facts": []},
        {"status": "INCONCLUSIVE", "missing_facts": ["delivery_callback_logs"]},
    ]
    stop, reason, _ = _resolve_evidence_gap_disposition(
        stop="REVIEW_REQUIRED",
        generalized_enabled=True,
        has_accepted_deltas=True,
        gen_hyps=hyps,
        hyp_status_counts={"SUPPORTED": 1, "CONTRADICTED": 0, "INCONCLUSIVE": 1},
    )
    assert stop == "REVIEW_REQUIRED"
    assert reason is None


def test_legacy_mode_or_provider_failure_keeps_review_required() -> None:
    hyps = [{"status": "INCONCLUSIVE", "missing_facts": ["refund_status"]}]
    stop_off, reason_off, _ = _resolve_evidence_gap_disposition(
        stop="REVIEW_REQUIRED",
        generalized_enabled=False,
        has_accepted_deltas=True,
        gen_hyps=hyps,
        hyp_status_counts={"SUPPORTED": 0, "INCONCLUSIVE": 1},
    )
    assert stop_off == "REVIEW_REQUIRED"
    assert reason_off is None

    stop_503, reason_503, _ = _resolve_evidence_gap_disposition(
        stop="REVIEW_REQUIRED",
        generalized_enabled=True,
        has_accepted_deltas=False,
        gen_hyps=hyps,
        hyp_status_counts={"SUPPORTED": 0, "INCONCLUSIVE": 1},
    )
    assert stop_503 == "REVIEW_REQUIRED"
    assert reason_503 is None
