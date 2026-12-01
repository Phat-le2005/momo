"""5 Standardized Architecture Baselines (Arms A–E) & 23-Field Fairness Validator (V3.4.0).

Prompt 18.1 Hardening:
- Arm D explicitly labeled `FINANCE_ONLY` (`PARTIAL_ARCHITECTURE`), NEVER claiming full Multi-Agent.
- Fairness validator enforces all 23 required manifest fields, supports declared `experimental_variables`,
  and separates `configuration_comparable`, `execution_comparable`, `sufficient_paired_samples`,
  and `comparison_ready`.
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
    feature_flags: dict[str, Any] = field(default_factory=dict)
    supported_capabilities: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


ARCHITECTURE_ARMS: dict[str, ArchitectureArmSpec] = {
    "rule_based": ArchitectureArmSpec(
        arm_letter="A",
        architecture_id="rule_based",
        display_name="Rule-Based Deterministic Runtime (No LLM)",
        status="READY",
        execution_scope="FULL_DETERMINISTIC",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.runtime.BoundedAgentRuntime(DeterministicDemoAdapter)",
        feature_flags={
            "model_mode": "DEMO_RULES",
            "agent_parallel_tools_enabled": False,
            "adaptive_coordinator_enabled": False,
        },
        supported_capabilities=[
            "deterministic_investigation",
            "authoritative_payment_proof",
            "v2_approval_gateway",
            "idempotent_action_execution",
        ],
        blockers=[],
        notes="Offline zero-LLM reference baseline proving Quiet-When-Healthy efficiency.",
    ),
    "single_agent": ArchitectureArmSpec(
        arm_letter="B",
        architecture_id="single_agent",
        display_name="Single LLM Agent (Sequential Tools)",
        status="READY_WITH_MOCK_OR_LIVE_AUTH",
        execution_scope="SINGLE_AGENT_SEQUENTIAL",
        requires_live_llm=True,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.runtime.BoundedAgentRuntime(LLMModelAdapter)",
        feature_flags={
            "model_mode": "GEMINI_LIVE",
            "agent_parallel_tools_enabled": False,
            "adaptive_coordinator_enabled": False,
        },
        supported_capabilities=[
            "bounded_llm_investigation",
            "sequential_read_tools",
            "structured_action_proposal",
        ],
        blockers=["LIVE_MODEL_AUTHORIZATION_REQUIRED_FOR_LIVE_PILOT"],
        notes="Real LLMModelAdapter path wired; offline verification uses injected mock transport, live runs require explicit authorization.",
    ),
    "single_agent_parallel": ArchitectureArmSpec(
        arm_letter="C",
        architecture_id="single_agent_parallel",
        display_name="Single LLM Agent + B1 Parallel Read DAG",
        status="READY_WITH_MOCK_OR_LIVE_AUTH",
        execution_scope="SINGLE_AGENT_PARALLEL_B1",
        requires_live_llm=True,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.runtime.BoundedAgentRuntime(LLMModelAdapter) + ReadTaskScheduler",
        feature_flags={
            "model_mode": "GEMINI_LIVE",
            "agent_parallel_tools_enabled": True,
            "agent_max_parallel_reads": 3,
            "agent_max_global_parallel_reads": 6,
            "adaptive_coordinator_enabled": False,
        },
        supported_capabilities=[
            "bounded_llm_investigation",
            "b1_parallel_read_dag",
            "shared_read_dedup",
        ],
        blockers=["LIVE_MODEL_AUTHORIZATION_REQUIRED_FOR_LIVE_PILOT"],
        notes="Real B1 parallel read scheduler wired; compares directly against Arm B under AB-01.",
    ),
    "specialized_multi_agent": ArchitectureArmSpec(
        arm_letter="D",
        architecture_id="specialized_multi_agent",
        display_name="Specialized Independent Agent (FINANCE_ONLY)",
        status="PARTIAL_ARCHITECTURE",
        execution_scope="FINANCE_ONLY",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.agents.runtime.IndependentAgentRuntime(finance_agent)",
        feature_flags={
            "finance_agent": "INDEPENDENT_RUNTIME_ENABLED",
            "operations_agent": "EXPERIMENTAL",
            "risk_agent": "EXPERIMENTAL",
            "support_agent": "EXPERIMENTAL",
            "supervisor_agent": "DISABLED",
            "critic_agent": "DISABLED",
            "recovery_agent": "DISABLED",
        },
        supported_capabilities=[
            "independent_finance_agent",
            "scoped_read_tools",
            "domain_evidence_validator",
            "finance_reconciliation_result",
        ],
        blockers=[
            "FINANCE_ONLY_NOT_FULL_MULTI_AGENT",
            "OPERATIONS_RISK_SUPPORT_EXPERIMENTAL_ONLY",
            "SUPERVISOR_CRITIC_RECOVERY_DISABLED",
        ],
        notes="Executes REAL IndependentAgentRuntime(finance_agent) — NEVER falls back to rule_based. Honestly classified FINANCE_ONLY / PARTIAL_ARCHITECTURE.",
    ),
    "adaptive_multi_agent_g7": ArchitectureArmSpec(
        arm_letter="E",
        architecture_id="adaptive_multi_agent_g7",
        display_name="Adaptive Multi-Agent Coordinator (G7 Development Base)",
        status="PARTIAL_G7_SIMULATOR_ONLY",
        execution_scope="G7_SIMULATOR_LIFECYCLE_PARTIAL",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.adaptive_integration + AdaptiveShadowCoordinator",
        feature_flags={
            "source_mode": "MOCK",
            "adaptive_coordinator_enabled": True,
            "agent_parallel_tools_enabled": True,
        },
        supported_capabilities=[
            "isolated_simulator_coordination",
            "supervisor_job_lifecycle",
            "triage_driven_routing",
            "shared_read_receipts",
            "extensible_recovery_skill_registry",
        ],
        blockers=[
            "G7_ACCEPTANCE_8_OF_12_BLOCKED",
            "POSTGRES_CONCURRENCY_REQUIRES_DOCKER",
            "BASE-03",
            "BASE-04",
            "BASE-06",
            "BASE-07",
            "BASE-08",
            "BASE-10",
            "BASE-11",
        ],
        notes="G7 development base passes 4/12 rollups in isolated SIMULATOR mode; 8/12 remain BLOCKED.",
    ),
}


def get_architecture_arm(architecture_id: str) -> ArchitectureArmSpec:
    if architecture_id not in ARCHITECTURE_ARMS:
        raise KeyError(f"Unknown Benchmark architecture arm: '{architecture_id}'")
    return ARCHITECTURE_ARMS[architecture_id]


def list_architecture_arms() -> list[dict[str, Any]]:
    return [arm.to_dict() for arm in ARCHITECTURE_ARMS.values()]


def validate_arm_comparison_fairness(
    run_manifests: list[dict[str, Any]],
    *,
    experimental_variables: set[str] | list[str] | None = None,
    min_paired_samples: int = 1,
) -> dict[str, Any]:
    """Strict 23-field fairness validator (Prompt 18.1 Section 9).

    Distinguishes:
      - `configuration_comparable`: All required fields present & equal (except declared `experimental_variables`)
      - `execution_comparable`: All arms actually executed (`executed_trials > 0`) on identical `task_ids`
      - `sufficient_paired_samples`: Paired executed task count >= `min_paired_samples`
      - `comparison_ready`: All three above hold simultaneously
    """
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

    # 1. Check all 23 required fields exist on every manifest
    for m in run_manifests:
        arm = str(m.get("architecture_id") or "unknown")
        for req in REQUIRED_FAIRNESS_MANIFEST_FIELDS:
            if req not in m or m.get(req) is None:
                missing_fields.append(f"{arm}:{req}")

    # 2. Compare non-experimental fields across arms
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

    # 3. Execution comparability: every arm must have executed > 0 trials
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
