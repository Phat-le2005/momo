"""Structured contracts for Independent Agent Runtime steps, findings, handoffs, and results.

Hard Domain Invariants (Prompt 17.1):
1. Strict validation (`extra="forbid"`) on all model-generated step decisions and tool arguments.
2. Rejects privileged key injection (`FORBIDDEN_PRIVILEGE_KEYS`) and SSRF URLs in tool arguments.
3. No LLM self-reported confidence field is accepted as evidence; findings carry explicit
   `evidence_refs` and backend-verifiable `FindingVerificationStatus`.
4. Minimal typed `AgentHandoffRequest` never embeds full conversation history.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai_core.egcr_contracts import ReasoningDelta
from app.ai_core.schemas import FORBIDDEN_PRIVILEGE_KEYS, ReadTaskSpec

_URL_RE = re.compile(
    r"(?:https?|ftp|file|ws|wss|gopher|javascript|data)://",
    re.IGNORECASE,
)


class FindingVerificationStatus(StrEnum):
    SUPPORTED = "SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    UNKNOWN = "UNKNOWN"


class AgentOutcome(StrEnum):
    COMPLETED = "COMPLETED"
    INCOMPLETE = "INCOMPLETE"
    ESCALATED = "ESCALATED"
    CAPABILITY_GAP = "CAPABILITY_GAP"
    TIMED_OUT = "TIMED_OUT"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class AgentRunStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    TIMED_OUT = "TIMED_OUT"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"
    SUPERSEDED = "SUPERSEDED"


class AgentTerminationReason(StrEnum):
    OBJECTIVE_ACHIEVED = "OBJECTIVE_ACHIEVED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    MISSING_CAPABILITY = "MISSING_CAPABILITY"
    NO_REMAINING_TOOLS = "NO_REMAINING_TOOLS"
    MAX_STEPS_REACHED = "MAX_STEPS_REACHED"
    MAX_REPLANS_REACHED = "MAX_REPLANS_REACHED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    DEADLINE_EXCEEDED = "DEADLINE_EXCEEDED"
    CANCELLED = "CANCELLED"
    FENCING_LOST = "FENCING_LOST"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    VALIDATION_ERROR = "VALIDATION_ERROR"


class AgentStepActionKind(StrEnum):
    READ_TOOL = "READ_TOOL"
    PARALLEL_READ_TOOLS = "PARALLEL_READ_TOOLS"
    REPLAN = "REPLAN"
    COMPLETE = "COMPLETE"
    ESCALATE = "ESCALATE"
    REQUEST_HANDOFF = "REQUEST_HANDOFF"
    STOP = "STOP"


class AgentFinding(BaseModel):
    """Evidence-grounded investigation finding (never relies on LLM self-reported confidence)."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(..., min_length=1, max_length=64)
    conclusion: str = Field(..., min_length=3, max_length=1000)
    affected_entities: dict[str, str] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    verification_status: FindingVerificationStatus = FindingVerificationStatus.UNKNOWN


class AgentHypothesis(BaseModel):
    """Working hypothesis tracked across investigation steps."""

    model_config = ConfigDict(extra="forbid")

    hypothesis_id: str = Field(..., min_length=1, max_length=64)
    statement: str = Field(..., min_length=3, max_length=600)
    status: Literal["OPEN", "SUPPORTED", "REFUTED", "INCONCLUSIVE"] = "OPEN"
    supporting_evidence_refs: list[str] = Field(default_factory=list)
    contradicting_evidence_refs: list[str] = Field(default_factory=list)


class AgentHandoffRequest(BaseModel):
    """Minimal structured handoff contract between agents (never includes chat history)."""

    model_config = ConfigDict(extra="forbid")

    handoff_id: str = Field(..., min_length=1, max_length=64)
    source_agent_id: str = Field(..., min_length=3, max_length=64)
    target_agent_id: str | None = Field(default=None, max_length=64)
    requested_capability: str | None = Field(default=None, max_length=128)
    task_objective: str = Field(..., min_length=5, max_length=500)
    related_entities: dict[str, str] = Field(default_factory=dict)
    verified_evidence_refs: list[str] = Field(default_factory=list)
    unresolved_hypotheses: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    priority: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "MEDIUM"
    deadline_iso: str | None = None
    remaining_budget_snapshot: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_target_or_capability(self) -> AgentHandoffRequest:
        if not self.target_agent_id and not self.requested_capability:
            raise ValueError("Handoff must specify target_agent_id or requested_capability")
        return self


class ToolCallRequest(BaseModel):
    """Validated read-tool request emitted by an independent agent step."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(..., min_length=1, max_length=64)
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=300)
    force_refresh: bool = False

    @field_validator("args")
    @classmethod
    def _reject_privileged_or_url_args(cls, value: dict[str, Any]) -> dict[str, Any]:
        for k, v in value.items():
            if k in FORBIDDEN_PRIVILEGE_KEYS:
                raise ValueError(f"Forbidden privileged argument key '{k}' rejected")
            if isinstance(v, str) and _URL_RE.search(v):
                raise ValueError(f"URL value in tool argument '{k}' is forbidden")
        return value


class AgentStepDecision(BaseModel):
    """Structured planner output for a single reasoning turn of an independent agent."""

    model_config = ConfigDict(extra="forbid")

    action_kind: AgentStepActionKind
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    read_tasks: list[ReadTaskSpec] | None = Field(default=None, min_length=1, max_length=6)
    hypotheses: list[AgentHypothesis] = Field(default_factory=list)
    findings: list[AgentFinding] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    missing_capabilities: list[str] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(default_factory=list)
    requested_handoffs: list[AgentHandoffRequest] = Field(default_factory=list)
    rationale: str = Field(default="", max_length=1000)
    egcr_delta: ReasoningDelta | None = None

    @model_validator(mode="after")
    def _validate_action_consistency(self) -> AgentStepDecision:
        if self.read_tasks is not None:
            if self.tool_calls or self.action_kind != AgentStepActionKind.PARALLEL_READ_TOOLS:
                raise ValueError("read_tasks requires PARALLEL_READ_TOOLS without tool_calls")
            return self
        if self.action_kind == AgentStepActionKind.READ_TOOL and len(self.tool_calls) != 1:
            raise ValueError("READ_TOOL action requires exactly 1 ToolCallRequest")
        if self.action_kind == AgentStepActionKind.PARALLEL_READ_TOOLS and not self.tool_calls:
            raise ValueError("PARALLEL_READ_TOOLS action requires >= 1 ToolCallRequest")
        return self


class AgentExecutionMetrics(BaseModel):
    """Accurate per-run execution, token, and cost telemetry."""

    steps_executed: int = 0
    replan_count: int = 0
    tool_calls_executed: int = 0
    duplicate_tool_calls_suppressed: int = 0
    unauthorized_tool_attempts: int = 0
    deterministic_planner_rounds: int = 0
    llm_api_requests: int = 0
    retry_requests: int = 0
    fallback_requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float | None = None
    usage_completeness: Literal["EXACT", "PARTIAL", "UNKNOWN", "NONE"] = "NONE"
    elapsed_ms: float = 0.0
    in_flight_uncertain_requests: int = 0


class AgentInvestigationResult(BaseModel):
    """Base structured output contract extensible by Finance/Ops/Risk/Support agents."""

    agent_run_id: str
    agent_id: str
    role: str
    objective: str
    outcome: AgentOutcome
    findings: list[AgentFinding] = Field(default_factory=list)
    hypotheses: list[AgentHypothesis] = Field(default_factory=list)
    supporting_evidence_refs: list[str] = Field(default_factory=list)
    contradicting_evidence_refs: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    missing_capabilities: list[str] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(default_factory=list)
    requested_handoffs: list[AgentHandoffRequest] = Field(default_factory=list)
    termination_reason: AgentTerminationReason
    execution_metrics: AgentExecutionMetrics = Field(default_factory=AgentExecutionMetrics)
