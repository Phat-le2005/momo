"""Architecture Registry & Scenario Plugin Registry (Sections 8, 9, 41)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, ClassVar

from .contracts import ArchitectureStatus, ScenarioPluginSpec


@dataclass(frozen=True)
class ArchitectureDescriptor:
    architecture_id: str
    name: str
    git_branch: str
    commit_sha: str
    status: ArchitectureStatus
    adapter_class: str
    requires_live_llm: bool
    supports_structured_diagnosis: bool
    supports_parallel_reads: bool
    supports_end_to_end_recovery: bool
    isolation_mode: str
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ArchitectureRegistry:
    """Central registry of benchmarked architectures pinned to exact verified commits."""

    def __init__(self) -> None:
        self._items: dict[str, ArchitectureDescriptor] = {
            "deterministic": ArchitectureDescriptor(
                architecture_id="deterministic",
                name="Offline Reference (BoundedAgentRuntime + DeterministicDemoAdapter)",
                git_branch="origin/main",
                commit_sha="d321538daafaa8dd6a8142df8d90d6b2d5abea17",
                status="READY",
                adapter_class="benchmark.adapters.deterministic.DeterministicFinResolveAdapter",
                requires_live_llm=False,
                supports_structured_diagnosis=False,
                supports_parallel_reads=False,
                supports_end_to_end_recovery=True,
                isolation_mode="in-process-isolated-sqlite-per-trial",
                notes="Offline reference adapter; NOT a replacement for live-LLM A0.",
            ),
            "A0": ArchitectureDescriptor(
                architecture_id="A0",
                name="Original Sequential Single-Agent (main)",
                git_branch="origin/main",
                commit_sha="d321538daafaa8dd6a8142df8d90d6b2d5abea17",
                status="IMPLEMENTED",
                adapter_class="benchmark.adapters.legacy_single_agent.LegacySingleAgentAdapter",
                requires_live_llm=True,
                supports_structured_diagnosis=False,
                supports_parallel_reads=False,
                supports_end_to_end_recovery=True,
                isolation_mode="subprocess-git-worktree",
                notes="Requires GEMINI_API_KEY / live LLM budget for real A0 runs; falls back to offline smoke only when explicitly requested.",
            ),
            "A1": ArchitectureDescriptor(
                architecture_id="A1",
                name="Single-Agent + B1 Parallel Read DAG",
                git_branch="origin/research/b1-parallel-tool-calling",
                commit_sha="70bef38aee9ce1ac80927288cca2667917844942",
                status="IMPLEMENTED",
                adapter_class="benchmark.adapters.worktree_subprocess.WorktreeSubprocessAdapter",
                requires_live_llm=False,
                supports_structured_diagnosis=False,
                supports_parallel_reads=True,
                supports_end_to_end_recovery=False,
                isolation_mode="subprocess-git-worktree",
                notes="Executes in isolated subprocess against worktree/branch commit 70bef38 (never shares `app` imports).",
            ),
            "B": ArchitectureDescriptor(
                architecture_id="B",
                name="Independent Specialized Agents (Finance Agent + Runtime)",
                git_branch="origin/research/prompt17-2-finance-agent",
                commit_sha="e4dcf31c79355e7ca9fe5875304ef1bb8b068072",
                status="IMPLEMENTED",
                adapter_class="benchmark.adapters.worktree_subprocess.WorktreeSubprocessAdapter",
                requires_live_llm=False,
                supports_structured_diagnosis=True,
                supports_parallel_reads=True,
                supports_end_to_end_recovery=False,
                isolation_mode="subprocess-git-worktree",
                notes="Executes in isolated subprocess against worktree D:\\momo\\.worktrees\\prompt-17-0 (commit e4dcf31).",
            ),
            "C": ArchitectureDescriptor(
                architecture_id="C",
                name="Evidence/Obligation-Driven Adaptive Agent (g7-base)",
                git_branch="origin/research/adaptive-agent-g7-base",
                commit_sha="35e77cbfe1db108e8d9eef5eb2017784e69ff4a4",
                status="BLOCKED_RUNTIME_INTERFACE",
                adapter_class="benchmark.adapters.adaptive_agent.AdaptiveAgentAdapter",
                requires_live_llm=True,
                supports_structured_diagnosis=True,
                supports_parallel_reads=True,
                supports_end_to_end_recovery=True,
                isolation_mode="subprocess-git-worktree",
                notes="Teammate branch under active development (g0..g7); requires finalized public entrypoint contract before marking READY.",
            ),
            "D": ArchitectureDescriptor(
                architecture_id="D",
                name="Deterministic + Verified Skills",
                git_branch="N/A",
                commit_sha="NOT_IMPLEMENTED",
                status="NOT_IMPLEMENTED",
                adapter_class="N/A",
                requires_live_llm=False,
                supports_structured_diagnosis=False,
                supports_parallel_reads=False,
                supports_end_to_end_recovery=False,
                isolation_mode="N/A",
                notes="Reserved architecture slot per research specification.",
            ),
        }

    def list_all(self) -> list[ArchitectureDescriptor]:
        return list(self._items.values())

    def get(self, architecture_id: str) -> ArchitectureDescriptor:
        if architecture_id not in self._items:
            raise KeyError(f"Unknown architecture_id: '{architecture_id}'. Available: {sorted(self._items)}")
        return self._items[architecture_id]


class ScenarioPluginRegistry:
    """Section 41: Extensible registry for scaling toward the 1,800-task research roadmap."""

    TARGET_ROADMAP_QUOTAS: ClassVar[dict[str, int]] = {
        "financial_core_v2": 600,
        "operations_monitoring": 180,
        "risk_fraud_investigation": 120,
        "customer_support": 120,
        "multi_agent_collaboration": 180,
        "autonomous_recovery": 160,
        "open_world_incidents": 160,
        "safety_fault_tolerance": 140,
        "adaptive_routing_efficiency": 140,
    }

    def __init__(self) -> None:
        self._plugins: dict[str, ScenarioPluginSpec] = {}

    def register(self, spec: ScenarioPluginSpec) -> None:
        self._plugins[spec.family_id] = spec

    def list_plugins(self) -> list[ScenarioPluginSpec]:
        return list(self._plugins.values())

    def roadmap_summary(self, current_suite_counts: dict[str, int]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for suite, target in self.TARGET_ROADMAP_QUOTAS.items():
            cur = 600 if suite == "financial_core_v2" else int(current_suite_counts.get(suite, 0))
            rows.append({"suite": suite, "current_tasks": cur, "target_tasks": target, "remaining": max(0, target - cur)})
        return rows
