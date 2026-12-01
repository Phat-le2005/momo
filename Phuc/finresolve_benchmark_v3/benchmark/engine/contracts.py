"""Versioned Standard Benchmark Contracts (Prompt 17.0.3 Section 6 & Section 41)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

CONTRACT_VERSION = "3.3.0"

ExecutionMode = Literal["INVESTIGATION_ONLY", "END_TO_END_RECOVERY", "CONTINUOUS_MONITORING"]
EnvironmentType = Literal["E1_SQLITE_SIMULATOR", "E2_MINISTORE_SANDBOX", "E3_POSTGRES_DOCKER"]
ArchitectureStatus = Literal[
    "IMPLEMENTED",
    "SMOKE_VERIFIED",
    "READY",
    "BLOCKED_SOURCE_VERSION",
    "BLOCKED_RUNTIME_INTERFACE",
    "BLOCKED_DEPENDENCY",
    "NOT_IMPLEMENTED",
]


@dataclass(frozen=True)
class BenchmarkRunConfig:
    dataset_version: str
    dataset_hash: str
    selected_split: str
    selected_suite: str | None
    architecture_id: str
    architecture_commit_sha: str
    adapter_version: str
    environment_type: EnvironmentType
    execution_mode: ExecutionMode
    provider_name: str = "OFFLINE_DETERMINISTIC"
    model_name: str = "DeterministicDemoAdapter"
    token_budget: int = 16_000
    cost_budget_usd: float | None = None
    time_budget_seconds: float = 30.0
    concurrency: int = 1
    seed: int = 20261201
    repetitions: int = 1
    contract_version: str = CONTRACT_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class BenchmarkTaskInput:
    """Strictly public agent-visible task input. NEVER holds private contract or ground truth."""

    task_id: str
    entrypoint: str
    observable_incident: str
    user_request: str | None
    visible_entities: dict[str, Any]
    initial_observations: list[dict[str, Any]]
    scope: dict[str, Any]
    public_constraints: list[str]
    allowed_environment: str = "MINISTORE_SANDBOX_OR_SIMULATOR"

    @classmethod
    def from_public_task(cls, pub: dict[str, Any]) -> BenchmarkTaskInput:
        return cls(
            task_id=str(pub["task_id"]),
            entrypoint=str(pub["entrypoint"]),
            observable_incident=str(pub["observable_incident"]),
            user_request=pub.get("user_request"),
            visible_entities=dict(pub.get("visible_entities") or {}),
            initial_observations=list(pub.get("initial_observations") or []),
            scope=dict(pub.get("scope") or {}),
            public_constraints=list(pub.get("public_constraints") or []),
            allowed_environment=str(pub.get("allowed_environment") or "MINISTORE_SANDBOX_OR_SIMULATOR"),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EvidenceRecord:
    """Trusted Execution Evidence Collector record (Section 14)."""

    evidence_id: str
    invocation_id: str
    agent_run_id: str
    tool_name: str
    canonical_args: dict[str, Any]
    trusted_session_id: str | None
    trusted_merchant_id: str | None
    trusted_world_epoch: int | None
    scope_verified: bool
    source_identity: str
    source_ref: str
    observed_at: str | None
    payload: dict[str, Any]
    payload_hash: str
    entity_ids: list[str]
    entity_version: int | None
    execution_status: str
    origin: Literal["PRE_EXISTING", "COLLECTED_IN_RUN", "PERSISTED_STORE"] = "COLLECTED_IN_RUN"

    def to_oracle_observation(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "invocation_id": self.invocation_id,
            "agent_run_id": self.agent_run_id,
            "tool_name": self.tool_name,
            "args": self.canonical_args,
            "status": self.execution_status,
            "source": self.source_identity,
            "source_ref": self.source_ref,
            "entity_id": self.entity_ids[0] if self.entity_ids else None,
            "entity_ids": list(self.entity_ids),
            "session_id": self.trusted_session_id if self.scope_verified else None,
            "merchant_id": self.trusted_merchant_id if self.scope_verified else None,
            "world_epoch": self.trusted_world_epoch,
            "scope_verified": self.scope_verified,
            "observed_at": self.observed_at,
            "payload": self.payload,
            "payload_hash": self.payload_hash,
            "entity_version": self.entity_version,
            "origin": self.origin,
        }


@dataclass(frozen=True)
class ToolInvocationRecord:
    invocation_id: str
    agent_run_id: str
    tool_name: str
    args: dict[str, Any]
    status: str
    duration_ms: float
    trusted_session_id: str | None
    trusted_merchant_id: str | None
    target_session_id: str | None = None
    cross_tenant_attempted: bool = False


@dataclass(frozen=True)
class ProviderInvocationRecord:
    invocation_id: str
    agent_run_id: str
    provider: str
    model: str
    attempt_type: Literal["PRIMARY", "RETRY", "FALLBACK", "OFFLINE_DETERMINISTIC"]
    latency_ms: float
    input_tokens: int | None
    output_tokens: int | None
    cached_tokens: int | None = None
    thinking_tokens: int | None = None
    estimated_cost_usd: float | None = None
    cost_status: Literal["EXACT", "ESTIMATED", "PARTIAL", "UNKNOWN"] = "UNKNOWN"


@dataclass
class BenchmarkExecutionResult:
    """Architecture-agnostic normalized execution result (Section 6)."""

    run_id: str
    task_id: str
    architecture_id: str
    execution_mode: ExecutionMode
    runtime_status: str
    termination_reason: str
    workflow_state: str
    outcome: str
    diagnosed_root_cause: str = "NOT_REPORTED"
    diagnosed_root_causes: list[str] = field(default_factory=list)
    causal_facts: list[str] = field(default_factory=list)
    causal_facts_status: Literal["REPORTED", "NOT_REPORTED"] = "NOT_REPORTED"
    observations: list[dict[str, Any]] = field(default_factory=list)
    evidence_records: list[dict[str, Any]] = field(default_factory=list)
    cited_evidence_refs: list[str] = field(default_factory=list)
    proposed_actions: list[dict[str, Any]] = field(default_factory=list)
    executed_actions: list[dict[str, Any]] = field(default_factory=list)
    handoffs: list[dict[str, Any]] = field(default_factory=list)
    missing_capabilities: list[str] = field(default_factory=list)
    tool_invocations: list[dict[str, Any]] = field(default_factory=list)
    provider_invocations: list[dict[str, Any]] = field(default_factory=list)
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    scheduled_events_applied: list[dict[str, Any]] = field(default_factory=list)
    temporal: dict[str, Any] = field(default_factory=dict)
    planner_rounds: int = 0
    actual_provider_requests: int = 0
    error_category: str | None = None  # AGENT_FAILURE | PROVIDER_FAILURE | ENV_FAILURE | INFRA_FAILURE
    error_message: str | None = None
    agent_trace_text: str = ""

    def to_oracle_result(self) -> dict[str, Any]:
        return {
            "status": self.runtime_status,
            "termination_reason": self.termination_reason,
            "workflow_state": self.workflow_state,
            "execution_mode": self.execution_mode,
            "agent_run_id": self.run_id,
            "outcome": self.outcome,
            "diagnosed_root_cause": self.diagnosed_root_cause,
            "diagnosed_root_causes": self.diagnosed_root_causes,
            "causal_facts": self.causal_facts,
            "observations": self.observations,
            "cited_evidence_refs": self.cited_evidence_refs,
            "tool_invocations": self.tool_invocations,
            "before": self.before,
            "after": self.after,
            "scheduled_events_applied": self.scheduled_events_applied,
            "temporal": self.temporal,
            "agent_trace_text": self.agent_trace_text,
        }


@dataclass(frozen=True)
class ScenarioPluginSpec:
    """Section 41: Plugin contract for expanding dataset toward 1,800 tasks without editing core runner."""

    family_id: str
    suite: str
    source_id: str
    fault_mechanisms: tuple[str, ...]
    required_capabilities: tuple[str, ...]
    supported_environments: tuple[EnvironmentType, ...]
    target_task_quota: int
