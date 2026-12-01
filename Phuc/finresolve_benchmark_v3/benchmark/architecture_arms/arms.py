"""5 Standardized Architecture Baselines (Arms A–E) for Benchmark V3.2.

Anchored to `origin/main` @ `2807aeca8aa0449a6cf4c153bf86fffe432f9932`:
- Arm A (`rule_based`): Deterministic BoundedAgentRuntime (0 LLM calls) -> READY
- Arm B (`single_agent`): Single LLM Agent -> NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED
- Arm C (`single_agent_parallel`): Single LLM Agent + B1 Parallel Read DAG -> NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED
- Arm D (`specialized_multi_agent`): IndependentAgentRuntime (`finance_agent` ENABLED; others EXPERIMENTAL/DISABLED) -> PARTIAL_ARCHITECTURE_READY
- Arm E (`adaptive_multi_agent_g7`): AdaptiveShadowCoordinator (G7 development base; 4/12 PASS, 8/12 BLOCKED) -> PARTIAL_G7_SIMULATOR_ONLY
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

TARGET_MAIN_COMMIT = "2807aeca8aa0449a6cf4c153bf86fffe432f9932"


@dataclass(frozen=True)
class ArchitectureArmSpec:
    arm_letter: str
    architecture_id: str
    display_name: str
    status: str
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
        status="NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED",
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
        blockers=["LIVE_MODEL_AUTHORIZATION_REQUIRED"],
        notes="Requires explicit operator opt-in and paid Gemini API key to execute.",
    ),
    "single_agent_parallel": ArchitectureArmSpec(
        arm_letter="C",
        architecture_id="single_agent_parallel",
        display_name="Single LLM Agent + B1 Parallel Read DAG",
        status="NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED",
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
        blockers=["LIVE_MODEL_AUTHORIZATION_REQUIRED"],
        notes="Tests B1 parallel read speedup and redundant-read reduction vs Arm B.",
    ),
    "specialized_multi_agent": ArchitectureArmSpec(
        arm_letter="D",
        architecture_id="specialized_multi_agent",
        display_name="Specialized Independent Multi-Agent (Finance Enabled)",
        status="PARTIAL_ARCHITECTURE_READY",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.agents.registry.build_default_agent_registry() / IndependentAgentRuntime",
        feature_flags={
            "model_mode": "DEMO_RULES_OR_GEMINI_LIVE",
            "finance_agent": "ENABLED",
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
        ],
        blockers=[
            "OPERATIONS_RISK_SUPPORT_EXPERIMENTAL_ONLY",
            "SUPERVISOR_CRITIC_RECOVERY_DISABLED",
            "LIVE_LLM_PLANNER_REQUIRES_AUTHORIZATION",
        ],
        notes="Only finance_agent is ENABLED on main 2807aec; offline smoke validates registry & bounded execution.",
    ),
    "adaptive_multi_agent_g7": ArchitectureArmSpec(
        arm_letter="E",
        architecture_id="adaptive_multi_agent_g7",
        display_name="Adaptive Multi-Agent Coordinator (G7 Development Base)",
        status="PARTIAL_G7_SIMULATOR_ONLY",
        requires_live_llm=False,
        target_commit_sha=TARGET_MAIN_COMMIT,
        runtime_entrypoint="app.ai_core.adaptive_coordinator.AdaptiveShadowCoordinator",
        feature_flags={
            "source_mode": "MOCK",
            "adaptive_coordinator_enabled": True,
            "agent_parallel_tools_enabled": True,
        },
        supported_capabilities=[
            "isolated_simulator_coordination",
            "triage_driven_routing",
            "shared_read_receipts",
            "extensible_recovery_skill_registry",
        ],
        blockers=[
            "G7_ACCEPTANCE_8_OF_12_BLOCKED",
            "BASE-03",
            "BASE-04",
            "BASE-06",
            "BASE-07",
            "BASE-08",
            "BASE-10",
            "BASE-11",
        ],
        notes="G7 development base passes 4/12 rollups (BASE-01,02,05,09) in isolated SIMULATOR mode; 8/12 remain BLOCKED.",
    ),
}


def get_architecture_arm(architecture_id: str) -> ArchitectureArmSpec:
    if architecture_id not in ARCHITECTURE_ARMS:
        raise KeyError(f"Unknown Benchmark V3.2 architecture arm: '{architecture_id}'")
    return ARCHITECTURE_ARMS[architecture_id]


def list_architecture_arms() -> list[dict[str, Any]]:
    return [arm.to_dict() for arm in ARCHITECTURE_ARMS.values()]


def validate_arm_comparison_fairness(run_manifests: list[dict[str, Any]]) -> dict[str, Any]:
    """Ensure cross-arm comparisons share identical dataset SHA, oracle version, approval policy & tasks."""
    if len(run_manifests) < 2:
        return {"comparable": True, "errors": [], "arms_checked": len(run_manifests)}

    errors: list[str] = []
    ref = run_manifests[0]
    ref_arm = ref.get("architecture_id", "arm_0")
    for m in run_manifests[1:]:
        arm = m.get("architecture_id", "unknown")
        for key in ("dataset_sha256", "oracle_version", "approval_policy", "split"):
            if m.get(key) != ref.get(key):
                errors.append(
                    f"FAIRNESS_MISMATCH:{key}:{ref_arm}({ref.get(key)})!={arm}({m.get(key)})"
                )
        if set(m.get("task_ids") or []) != set(ref.get("task_ids") or []):
            errors.append(f"FAIRNESS_MISMATCH:task_ids:{ref_arm}!={arm}")

    return {
        "comparable": len(errors) == 0,
        "errors": errors,
        "arms_checked": len(run_manifests),
    }
