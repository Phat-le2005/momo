"""Isolated per-run working memory, scope contract, and evidence classification.

Hard Domain Invariants (Prompt 17.1 & 17.2 Hardening):
1. Each Agent run owns an isolated `AgentRunState` and immutable `AgentScopeContract`.
2. Deep-copies all recorded evidence payloads so external callers cannot mutate observed facts.
3. Explicitly classifies every tool observation into `AgentEvidenceKind` (`OBSERVED_FACT`,
   `OBSERVED_ABSENCE`, `POLICY_REFERENCE`, `TOOL_ERROR`, `TIMEOUT`, `UNKNOWN`); tool errors
   and timeouts are NEVER stored in `authoritative_observations`.
4. Synchronizes `state.deadline` with `DeadlineController` and enforces `assert_fencing()`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from app.ai_core.agents.schemas import (
    AgentFinding,
    AgentHypothesis,
    AgentRunStatus,
    AgentTerminationReason,
)
from app.ai_core.telemetry import JobSupersededError


class AgentEvidenceKind(StrEnum):
    OBSERVED_FACT = "OBSERVED_FACT"
    OBSERVED_ABSENCE = "OBSERVED_ABSENCE"
    CLAIM = "CLAIM"
    POLICY_REFERENCE = "POLICY_REFERENCE"
    EXPERIENCE_REFERENCE = "EXPERIENCE_REFERENCE"
    HYPOTHESIS = "HYPOTHESIS"
    UNKNOWN = "UNKNOWN"
    TOOL_ERROR = "TOOL_ERROR"
    TIMEOUT = "TIMEOUT"


@dataclass(frozen=True)
class AgentScopeContract:
    """Immutable scope identity verified between AgentRunState and ToolBackend."""

    session_id: str
    merchant_id: str
    world_epoch: int
    agent_run_id: str
    case_id: str | None = None
    incident_id: str | None = None
    commerce_session_id: str | None = None
    source_binding_id: str | None = None
    source_system: str = "SIMULATOR"


@dataclass(frozen=True)
class AuthoritativeObservation:
    """Immutable evidence record with provenance, scope, version, and integrity digest."""

    evidence_id: str
    tool_name: str
    source: str
    source_ref: str
    status: str
    observed_at_iso: str
    payload: dict[str, Any]
    evidence_kind: AgentEvidenceKind = AgentEvidenceKind.OBSERVED_FACT
    canonical_args_key: str = ""
    scope_session_id: str = ""
    scope_merchant_id: str = ""
    scope_world_epoch: int = 1
    data_version: int | None = None
    payload_sha256: str = ""
    read_use: str | None = None
    scope_attested: bool = False

    def __post_init__(self) -> None:
        frozen_payload = deepcopy(self.payload)
        object.__setattr__(self, "payload", frozen_payload)
        if not self.payload_sha256:
            digest = hashlib.sha256(
                json.dumps(frozen_payload, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()[:16]
            object.__setattr__(self, "payload_sha256", digest)

    def payload_copy(self) -> dict[str, Any]:
        """Return an isolated copy so callers can never mutate recorded evidence."""
        return deepcopy(self.payload)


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
    evidence_kind: AgentEvidenceKind = AgentEvidenceKind.OBSERVED_FACT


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
    commerce_session_id: str | None = None
    source_binding_id: str | None = None
    source_system: str = "SIMULATOR"
    target_entities: dict[str, str] = field(default_factory=dict)
    current_hypotheses: list[AgentHypothesis] = field(default_factory=list)
    findings: list[AgentFinding] = field(default_factory=list)
    known_evidence_refs: list[str] = field(default_factory=list)
    authoritative_observations: list[AuthoritativeObservation] = field(default_factory=list)
    tool_errors: list[AuthoritativeObservation] = field(default_factory=list)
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
        self.target_entities = deepcopy(self.target_entities)
        self.current_hypotheses = deepcopy(self.current_hypotheses)
        self.findings = deepcopy(self.findings)
        self.known_evidence_refs = list(self.known_evidence_refs)
        self.authoritative_observations = list(self.authoritative_observations)
        self.tool_errors = list(self.tool_errors)
        self.untrusted_claims = list(self.untrusted_claims)
        self.missing_information = list(self.missing_information)
        self.missing_capabilities = list(self.missing_capabilities)
        self.executed_tool_calls = list(self.executed_tool_calls)

    @property
    def scope_contract(self) -> AgentScopeContract:
        return AgentScopeContract(
            session_id=self.session_id,
            merchant_id=self.merchant_id,
            world_epoch=self.world_epoch,
            agent_run_id=self.agent_run_id,
            case_id=self.case_id,
            incident_id=self.incident_id,
            commerce_session_id=self.commerce_session_id,
            source_binding_id=self.source_binding_id,
            source_system=self.source_system,
        )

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
        """Route tool errors/timeouts out of authoritative observations."""
        if obs.evidence_kind in (AgentEvidenceKind.TOOL_ERROR, AgentEvidenceKind.TIMEOUT):
            self.tool_errors.append(obs)
            return
        self.authoritative_observations.append(obs)
        self.add_evidence_ref(obs.evidence_id)

    def find_observation(self, evidence_id: str) -> AuthoritativeObservation | None:
        for obs in self.authoritative_observations:
            if obs.evidence_id == evidence_id:
                return obs
        return None

    def successful_tool_names(self) -> set[str]:
        return {
            rec.tool_name
            for rec in self.executed_tool_calls
            if rec.status in ("OK", "NOT_FOUND", "CACHED")
        }
