"""Four Official Architecture Arms (A/D/E/F) + Historical/Ablation Arms (B/C) & 23-Field Fairness (V3.5.0).

Official Comparison Arms (Prompt 18.3 Phase 1):
- Arm A (`rule_based`): Deterministic BoundedAgentRuntime (0 LLM calls)
- Arm D (`finance_only`): IndependentAgentRuntime (`finance_agent` — `FINANCE_ONLY_OFFLINE` / `MOCK` / `LIVE`)
- Arm E (`adaptive_ac01`): AC-01 Obligation-Driven Adaptive Coordinator (`ADAPTIVE_COORDINATOR_ENABLED=true`, `AGENT_SPECIALIST_B1_ENABLED=true`, `AGENT_EGCR_ENABLED=false`)
- Arm F (`adaptive_egcr`): AC-01 + EGCR (`ADAPTIVE_COORDINATOR_ENABLED=true`, `AGENT_SPECIALIST_B1_ENABLED=true`, `AGENT_EGCR_ENABLED=true`, AgentTask v3)

Technical Ablation / Historical Arms (excluded from official A/D/E/F table):
- Arm B (`single_agent`), Arm C (`single_agent_parallel`)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from ..version import PRODUCT_TARGET_COMMIT

TARGET_MAIN_COMMIT = PRODUCT_TARGET_COMMIT

REQUIRED_FAIRNESS_MANIFEST_FIELDS: tuple[str, ...] = (
    "product_source_commit",
    "benchmark_source_commit",
    "dataset_sha256",
    "initial_world_sha256",
    "event_schedule_sha256",
    "oracle_sha256",
    "model_id",
    "model_config",
    "prompt_version",
    "tool_permissions",
    "approval_policy",
    "seed",
    "repetitions",
    "timeouts",
    "model_budget",
    "token_budget",
    "tool_budget",
    "cost_budget",
    "concurrency",
    "database_engine",
    "cache_policy",
    "memory_policy",
    "environment_config",
)


@dataclass(frozen=True)
class ArchitectureArmSpec:
    arm_letter: str
    architecture_id: str
    display_name: str
    status: str
    execution_scope: str
    requires_live_llm: bool
    target_commit_sha: str
    runtime_entrypoint: str
    official_comparison_arm: bool = True
    feature_flags: dict[str, Any] = field(default_factory=dict)
    supported_capabilities: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


OFFICIAL_ARCHITECTURE_ARMS: dict[str, ArchitectureArmSpec] = {
    "rule_based": ArchitectureArmSpec(
        arm_letter="A",
        architecture_id="rule_based",
        display_name="Rule-Based Deterministic Runtime (No LLM)",
        status="READY",
        execution_scope="FULL_DETERMINISTIC",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.runtime.BoundedAgentRuntime(DeterministicDemoAdapter)",
        official_comparison_arm=True,
        feature_flags={
            "model_mode": "DEMO_RULES",
            "adaptive_coordinator_enabled": False,
            "agent_specialist_b1_enabled": False,
            "agent_egcr_enabled": False,
        },
        supported_capabilities=[
            "deterministic_investigation",
            "authoritative_payment_proof",
            "v2_approval_gateway",
            "idempotent_action_execution",
        ],
        blockers=[],
        notes="Zero-LLM deterministic baseline; never fabricates structured root causes.",
    ),
    "finance_only": ArchitectureArmSpec(
        arm_letter="D",
        architecture_id="finance_only",
        display_name="Independent Finance Agent (FINANCE_ONLY)",
        status="PARTIAL_ARCHITECTURE",
        execution_scope="FINANCE_ONLY",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.agents.runtime.IndependentAgentRuntime(finance_agent)",
        official_comparison_arm=True,
        feature_flags={
            "finance_agent": "INDEPENDENT_RUNTIME_ENABLED",
            "operations_agent": "EXPERIMENTAL",
            "risk_agent": "EXPERIMENTAL",
            "support_agent": "EXPERIMENTAL",
            "critic_agent": "DISABLED",
            "recovery_agent": "DISABLED",
        },
        supported_capabilities=[
            "independent_finance_agent",
            "scoped_read_tools",
            "domain_evidence_validator",
            "finance_reconciliation_result",
        ],
        blockers=["FINANCE_ONLY_NOT_FULL_MULTI_AGENT", "BLOCKED_LIVE_FINANCE_PLANNER_WITHOUT_AUTH"],
        notes="Executes real IndependentAgentRuntime(finance_agent) on financial tasks; never falls back to rule_based.",
    ),
    "adaptive_ac01": ArchitectureArmSpec(
        arm_letter="E",
        architecture_id="adaptive_ac01",
        display_name="AC-01 Obligation-Driven Adaptive Coordinator",
        status="ADAPTIVE_COORDINATOR_DEV_READY",
        execution_scope="LOCAL_MOCK_POSTGRES_SUPERVISOR",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.supervisor.service.process_next_supervisor_job -> app.ai_core.adaptive_integration + adaptive_obligations",
        official_comparison_arm=True,
        feature_flags={
            "source_mode": "MOCK",
            "adaptive_coordinator_enabled": True,
            "agent_specialist_b1_enabled": True,
            "agent_egcr_enabled": False,
            "agent_reasoning_admission_enabled": False,
        },
        supported_capabilities=[
            "exclusive_incident_routing",
            "obligation_evaluation",
            "deterministic_early_exit",
            "dynamic_capability_selection",
            "g1_managed_reasoning",
            "g2_shared_reads",
            "b1_parallel_reads",
            "verified_recovery",
        ],
        blockers=["ISOLATED_LOCAL_MOCK_SIMULATOR_ONLY", "REQUIRES_POSTGRES_FOR_DURABLE_LIFECYCLE"],
        notes="AC-01 passed 8/8 criteria (A00..A07) in isolated LOCAL_MOCK PostgreSQL supervisor lifecycle.",
    ),
    "adaptive_egcr_vara": ArchitectureArmSpec(
        arm_letter="F",
        architecture_id="adaptive_egcr_vara",
        display_name="AC-01 + EGCR + VARA Value-Aware Reasoning Admission",
        status="VARA_DEV_READY",
        execution_scope="LOCAL_MOCK_EXACT_PAYMENT_POSTGRES_SUPERVISOR",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.supervisor.service.process_next_supervisor_job -> app.ai_core.reasoning_admission + egcr_knowledge + egcr_reasoning (AgentTask v3 VARA_V1)",
        official_comparison_arm=True,
        feature_flags={
            "source_mode": "MOCK",
            "adaptive_coordinator_enabled": True,
            "agent_specialist_b1_enabled": True,
            "agent_egcr_enabled": True,
            "agent_reasoning_admission_enabled": True,
        },
        supported_capabilities=[
            "canonical_shared_knowledge",
            "deterministic_knowledge_closure",
            "value_aware_reasoning_admission",
            "diagnostic_capability_selection",
            "typed_reasoning_deltas",
            "hypothesis_validation",
            "selective_residual_reasoning_extension",
            "g2_shared_reads",
            "verified_recovery",
        ],
        blockers=["EXACT_PAYMENT_LOCAL_MOCK_ONLY", "REQUIRES_POSTGRES_FOR_DURABLE_LIFECYCLE"],
        notes="VARA passed 7/7 criteria (V00..V06) on isolated LOCAL_MOCK exact-payment objectives.",
    ),
}

TECHNICAL_ABLATION_ARMS: dict[str, ArchitectureArmSpec] = {
    "adaptive_egcr_without_vara": ArchitectureArmSpec(
        arm_letter="F0",
        architecture_id="adaptive_egcr_without_vara",
        display_name="AC-01 + EGCR (Without VARA — AB-18 Ablation Baseline Only)",
        status="EGCR_DEV_READY",
        execution_scope="LOCAL_MOCK_EXACT_PAYMENT_POSTGRES_SUPERVISOR",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.supervisor.service.process_next_supervisor_job -> app.ai_core.egcr_knowledge + egcr_reasoning (AgentTask v3 EGCR_V1)",
        official_comparison_arm=False,
        feature_flags={
            "source_mode": "MOCK",
            "adaptive_coordinator_enabled": True,
            "agent_specialist_b1_enabled": True,
            "agent_egcr_enabled": True,
            "agent_reasoning_admission_enabled": False,
        },
        supported_capabilities=[
            "canonical_shared_knowledge",
            "role_aware_bounded_reasoning",
            "typed_reasoning_deltas",
            "hypothesis_validation",
            "active_diagnosis",
            "selective_critic",
            "g2_shared_reads",
            "verified_recovery",
        ],
        blockers=["EXCLUDED_FROM_OFFICIAL_ADEF_TABLE_USE_FOR_AB18_ABLATION"],
        notes="EGCR without VARA retained strictly for AB-18 ablation and historical comparison.",
    ),
    "single_agent": ArchitectureArmSpec(
        arm_letter="B",
        architecture_id="single_agent",
        display_name="Single LLM Agent (Sequential Tools — Technical Ablation Only)",
        status="READY_WITH_MOCK_OR_LIVE_AUTH",
        execution_scope="SINGLE_AGENT_SEQUENTIAL",
        requires_live_llm=True,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.runtime.BoundedAgentRuntime(LLMModelAdapter)",
        official_comparison_arm=False,
        feature_flags={"model_mode": "LLM_API", "agent_parallel_tools_enabled": False},
        supported_capabilities=["bounded_llm_investigation", "sequential_read_tools"],
        blockers=["EXCLUDED_FROM_OFFICIAL_ADEF_TABLE"],
        notes="Retained for B1 technical ablation (AB-01) and historical comparison.",
    ),
    "single_agent_parallel": ArchitectureArmSpec(
        arm_letter="C",
        architecture_id="single_agent_parallel",
        display_name="Single LLM Agent + B1 Parallel DAG (Technical Ablation Only)",
        status="READY_WITH_MOCK_OR_LIVE_AUTH",
        execution_scope="SINGLE_AGENT_PARALLEL_B1",
        requires_live_llm=True,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.runtime.BoundedAgentRuntime(LLMModelAdapter) + ReadTaskScheduler",
        official_comparison_arm=False,
        feature_flags={"model_mode": "LLM_API", "agent_parallel_tools_enabled": True},
        supported_capabilities=["bounded_llm_investigation", "b1_parallel_read_dag"],
        blockers=["EXCLUDED_FROM_OFFICIAL_ADEF_TABLE"],
        notes="Retained for B1 technical ablation (AB-01) and historical comparison.",
    ),
}

# Backward-compatible aliases so existing tests and historical scripts keep working
_LEGACY_ALIASES: dict[str, str] = {
    "specialized_multi_agent": "finance_only",
    "adaptive_multi_agent_g7": "adaptive_ac01",
    "adaptive_egcr": "adaptive_egcr_without_vara",
}

ARCHITECTURE_ARMS: dict[str, ArchitectureArmSpec] = {
    **OFFICIAL_ARCHITECTURE_ARMS,
    **TECHNICAL_ABLATION_ARMS,
}


def get_architecture_arm(architecture_id: str) -> ArchitectureArmSpec:
    resolved = _LEGACY_ALIASES.get(architecture_id, architecture_id)
    if resolved not in ARCHITECTURE_ARMS:
        raise KeyError(f"Unknown Benchmark architecture arm: '{architecture_id}'")
    return ARCHITECTURE_ARMS[resolved]


def list_architecture_arms(*, official_only: bool = False) -> list[dict[str, Any]]:
    src = OFFICIAL_ARCHITECTURE_ARMS if official_only else ARCHITECTURE_ARMS
    return [arm.to_dict() for arm in src.values()]


def validate_arm_comparison_fairness(
    run_manifests: list[dict[str, Any]],
    *,
    experimental_variables: set[str] | list[str] | None = None,
    min_paired_samples: int = 1,
) -> dict[str, Any]:
    """Strict 23-field fairness validator separating configuration vs execution vs comparison readiness."""
    exp_vars = set(experimental_variables or ())
    if len(run_manifests) < 2:
        return {
            "comparable": False,
            "configuration_comparable": False,
            "execution_comparable": False,
            "sufficient_paired_samples": False,
            "comparison_ready": False,
            "errors": ["REQUIRES_AT_LEAST_TWO_ARMS"],
            "missing_fields": [],
            "experimental_variables": sorted(exp_vars),
            "paired_sample_count": 0,
            "arms_checked": len(run_manifests),
        }

    errors: list[str] = []
    missing_fields: list[str] = []

    for m in run_manifests:
        arm = str(m.get("architecture_id") or "unknown")
        for req in REQUIRED_FAIRNESS_MANIFEST_FIELDS:
            if req not in m or m.get(req) is None:
                missing_fields.append(f"{arm}:{req}")

    ref = run_manifests[0]
    ref_arm = str(ref.get("architecture_id") or "arm_0")
    for m in run_manifests[1:]:
        arm = str(m.get("architecture_id") or "unknown")
        for key in REQUIRED_FAIRNESS_MANIFEST_FIELDS:
            if key in exp_vars:
                continue
            if m.get(key) != ref.get(key):
                errors.append(
                    f"FAIRNESS_MISMATCH:{key}:{ref_arm}({ref.get(key)})!={arm}({m.get(key)})"
                )
        if set(m.get("task_ids") or []) != set(ref.get("task_ids") or []):
            errors.append(f"FAIRNESS_MISMATCH:task_ids:{ref_arm}!={arm}")

    config_ok = (len(missing_fields) == 0) and (len(errors) == 0)

    exec_errors: list[str] = []
    paired_sets: list[set[str]] = []
    for m in run_manifests:
        arm = str(m.get("architecture_id") or "unknown")
        ex_cnt = int(m.get("executed_trials") or 0)
        if ex_cnt <= 0:
            exec_errors.append(f"ARM_NOT_EXECUTED:{arm}")
        ex_ids = set(m.get("executed_task_ids") or (m.get("task_ids") if ex_cnt > 0 else []))
        paired_sets.append(ex_ids)

    common_paired = set.intersection(*paired_sets) if paired_sets else set()
    exec_ok = len(exec_errors) == 0 and len(common_paired) > 0
    suff_ok = len(common_paired) >= min_paired_samples
    ready = config_ok and exec_ok and suff_ok

    return {
        "comparable": config_ok,
        "configuration_comparable": config_ok,
        "execution_comparable": exec_ok,
        "sufficient_paired_samples": suff_ok,
        "comparison_ready": ready,
        "errors": errors + exec_errors,
        "missing_fields": missing_fields,
        "experimental_variables": sorted(exp_vars),
        "paired_sample_count": len(common_paired),
        "arms_checked": len(run_manifests),
    }
