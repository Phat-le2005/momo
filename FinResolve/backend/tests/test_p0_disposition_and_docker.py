"""Regression tests for P0 Docker AI feature flags and WAITING_EVIDENCE vs REVIEW_REQUIRED."""

from __future__ import annotations

from pathlib import Path

import yaml

from app.ai_core.adaptive_integration import (
    _build_recovery_plan,
    _resolve_evidence_gap_disposition,
)


def test_docker_compose_passes_all_ai_architecture_feature_flags() -> None:
    class _StrictLoader(yaml.SafeLoader):
        pass

    def _no_dup_mapping(
        loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False
    ) -> dict:
        mapping: dict = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            assert key not in mapping, f"Duplicate YAML key in docker-compose.yml: {key!r}"
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    _StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_dup_mapping)
    compose_path = Path(__file__).resolve().parents[2] / "infra" / "docker-compose.yml"
    compose = yaml.load(compose_path.read_text(encoding="utf-8"), Loader=_StrictLoader)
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


def test_build_recovery_plan_multi_step_with_delivery_followup() -> None:
    plan_sync = _build_recovery_plan(
        action_type="ORDER_SYNC",
        proposal_id="PROP-SYNC-1",
        has_missing_delivery=True,
    )
    assert [s["kind"] for s in plan_sync] == [
        "PRECONDITION_VERIFY",
        "PROPOSE_PRIMARY_ACTION",
        "POSTCONDITION_VERIFY",
        "FOLLOWUP_DELIVERY_RECONCILIATION",
    ]
    assert plan_sync[1]["requires_approval"] is True
    assert plan_sync[1]["proposal_id"] == "PROP-SYNC-1"

    plan_refund = _build_recovery_plan(
        action_type="REFUND_EXECUTE",
        proposal_id="PROP-REF-1",
        has_missing_delivery=True,
    )
    assert [s["kind"] for s in plan_refund] == [
        "PRECONDITION_VERIFY",
        "PROPOSE_PRIMARY_ACTION",
        "POSTCONDITION_VERIFY",
    ]
