"""Isolated per-run working memory and fencing state for Independent Agent Runtime.

Hard Domain Invariants (Prompt 17.1 Section 9):
1. Each Agent run owns an isolated `AgentRunState` instance; working memory is never shared across
   different agents or across separate runs of the same agent.
2. Strictly scoped to `(session_id, merchant_id, world_epoch, case_id/incident_id)`.
3. Supports fencing/lease verification (`assert_fencing()`) so stale workers or superseded epochs
   cannot continue executing or overwrite newer results.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.ai_core.agents.schemas import (
    AgentFinding,
    AgentHypothesis,
    AgentRunStatus,
    AgentTerminationReason,
)
from app.ai_core.telemetry import JobSupersededError


@dataclass(frozen=True)
class AuthoritativeObservation:
    evidence_id: str
    tool_name: str
    source: str
    source_ref: str
    status: str
    observed_at_iso: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class UntrustedClaimRecord:
    claim_id: str
    source: str
    raw_text: str


@dataclass(frozen=True)
class ExecutedToolCallRecord:
    step: int
    tool_name: str
    canonical_args_key: str
    args: dict[str, Any]
    status: str
    evidence_id: str | None
    duration_ms: float
    from_cache: bool = False
    error_reason: str | None = None


@dataclass
class AgentRunState:
    """Isolated working memory for a single independent agent execution."""

    agent_id: str
    session_id: str
    merchant_id: str
    world_epoch: int
    assigned_objective: str
    agent_run_id: str = field(default_factory=lambda: f"ARUN-{uuid.uuid4().hex[:10].upper()}")
    incident_id: str | None = None
    case_id: str | None = None
    target_entities: dict[str, str] = field(default_factory=dict)
    current_hypotheses: list[AgentHypothesis] = field(default_factory=list)
    findings: list[AgentFinding] = field(default_factory=list)
    known_evidence_refs: list[str] = field(default_factory=list)
    authoritative_observations: list[AuthoritativeObservation] = field(default_factory=list)
    untrusted_claims: list[UntrustedClaimRecord] = field(default_factory=list)
    missing_information: list[str] = field(default_factory=list)
    missing_capabilities: list[str] = field(default_factory=list)
    executed_tool_calls: list[ExecutedToolCallRecord] = field(default_factory=list)
    current_step: int = 0
    replan_count: int = 0
    budget_consumption: dict[str, Any] = field(default_factory=dict)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    deadline: datetime = field(default_factory=lambda: datetime.now(UTC) + timedelta(seconds=45))
    run_status: AgentRunStatus = AgentRunStatus.PENDING
    termination_reason: AgentTerminationReason | None = None
    validation_feedback: str | None = None
    fencing_token: str | None = None
    _fencing_checker: Callable[[], bool] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        # Deep-copy mutable inputs so caller mutations never bleed into isolated run state.
        self.target_entities = deepcopy(self.target_entities)
        self.current_hypotheses = deepcopy(self.current_hypotheses)
        self.findings = deepcopy(self.findings)
        self.known_evidence_refs = list(self.known_evidence_refs)
        self.authoritative_observations = list(self.authoritative_observations)
        self.untrusted_claims = list(self.untrusted_claims)
        self.missing_information = list(self.missing_information)
        self.missing_capabilities = list(self.missing_capabilities)
        self.executed_tool_calls = list(self.executed_tool_calls)

    def assert_fencing(self) -> None:
        """Verify worker lease/epoch validity before any consequential step or result commit."""
        if self._fencing_checker is not None and not self._fencing_checker():
            self.run_status = AgentRunStatus.SUPERSEDED
            self.termination_reason = AgentTerminationReason.FENCING_LOST
            raise JobSupersededError(
                f"FENCING_VIOLATION: agent run '{self.agent_run_id}' lost lease or epoch ownership"
            )

    def add_evidence_ref(self, ref: str) -> None:
        if ref and ref not in self.known_evidence_refs:
            self.known_evidence_refs.append(ref)

    def record_observation(self, obs: AuthoritativeObservation) -> None:
        self.authoritative_observations.append(obs)
        self.add_evidence_ref(obs.evidence_id)

    def successful_tool_names(self) -> set[str]:
        return {
            rec.tool_name
            for rec in self.executed_tool_calls
            if rec.status in ("OK", "NOT_FOUND", "CACHED")
        }
