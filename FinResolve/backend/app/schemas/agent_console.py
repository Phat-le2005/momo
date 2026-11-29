"""Pydantic v2 schemas for the Agent Console (Prompt 27).

Provides honest trace envelopes, directed flow steps, canonical run summaries,
and truthful aggregate KPIs for observing agentic execution.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TraceEventEnvelope(BaseModel):
    """Unified standardized trace event envelope representing a single granular action."""

    model_config = ConfigDict(extra="ignore")

    event_id: str
    schema_version: str = "1.0"
    session_id: str
    world_epoch: int
    merchant_scope: str | None = None

    trace_id: str | None = None
    run_id: str | None = None
    job_id: str | None = None
    case_id: str | None = None
    incident_id: str | None = None

    span_id: str | None = None
    parent_span_id: str | None = None
    seq: int

    timestamp: datetime
    occurred_at: datetime | None = None
    recorded_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None

    actor_role: str
    component: str  # supervisor | ai_core | policy | connectors | verifier | monitoring
    kind: str
    status: str

    title_vi: str
    decision_summary: str | None = None
    input_summary: str | None = None
    output_summary: str | None = None

    tool_name: str | None = None
    sanitized_arguments: dict[str, Any] | None = None
    sanitized_result: dict[str, Any] | None = None

    evidence_refs: list[str | dict[str, Any]] = Field(default_factory=list)
    proposal_id: str | None = None
    approval_id: str | None = None
    command_id: str | None = None
    verification_id: str | None = None

    attempt: int | None = None
    error_code: str | None = None
    error_summary: str | None = None

    model_mode: str | None = None
    provider: str | None = None
    model_name: str | None = None
    token_usage: dict[str, Any] | None = None

    recovery_origin: str | None = None
    payload_redacted: bool = True
    trace_completeness: str = "PARTIAL"
    metadata: dict[str, Any] = Field(default_factory=dict)


class StepNode(BaseModel):
    """Directed execution flow graph step node."""

    model_config = ConfigDict(extra="ignore")

    id: str
    step_index: int
    title_vi: str
    description_vi: str
    status: str
    status_label_vi: str
    is_current_halt: bool = False
    event_ids: list[str] = Field(default_factory=list)
    summary_vi: str = ""
    details_json: dict[str, Any] = Field(default_factory=dict)


class AgentRunSummary(BaseModel):
    """Canonical Agent Run summary item for left-hand listing and quick filtering."""

    model_config = ConfigDict(extra="ignore")

    run_id: str
    canonical_type: str  # CASE_INVESTIGATION | SUPERVISOR_JOB | AUTONOMOUS_RECOVERY | CHALLENGE
    job_id: str | None = None
    case_id: str | None = None
    order_id: str | None = None
    payment_id: str | None = None
    anomaly_id: str | None = None
    challenge_id: str | None = None

    status: str
    status_label_vi: str

    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None

    trigger_summary_vi: str
    decision_summary_vi: str | None = None

    model_mode: str
    is_fallback: bool | None = None
    tools_called_count: int = 0
    evidence_count: int = 0
    verification_verdict: str | None = None
    trace_completeness: str = "PARTIAL"
    events_count: int = 0


class AgentRunDetail(BaseModel):
    """Full detail of a selected Agent Run including graph nodes, timeline, and inspectors."""

    model_config = ConfigDict(extra="ignore")

    run_id: str
    summary: AgentRunSummary
    flow_steps: list[StepNode]
    events: list[TraceEventEnvelope]
    total_events_in_run: int

    # Inspector specific aggregates
    evidence_items: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    proposal: dict[str, Any] | None = None
    approval: dict[str, Any] | None = None
    command_execution: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    proposals: list[dict[str, Any]] = Field(default_factory=list)
    approvals: list[dict[str, Any]] = Field(default_factory=list)
    executions: list[dict[str, Any]] = Field(default_factory=list)
    verifications: list[dict[str, Any]] = Field(default_factory=list)
    d08_backlog_state: dict[str, Any] | None = None

    redacted_technical_json: dict[str, Any] = Field(default_factory=dict)


class AgentRunListResponse(BaseModel):
    """Paginated response of canonical runs."""

    runs: list[AgentRunSummary]
    total_count: int
    page: int
    page_size: int
    has_more: bool


class AgentConsoleOverviewResponse(BaseModel):
    """Session-scoped truthful KPIs, supervisor status, and recovery breakdown."""

    model_config = ConfigDict(extra="ignore")

    session_id: str
    world_epoch: int
    workspace_role: str
    connectivity_status: str

    configured_model_mode: str
    configured_provider: str | None = None
    configured_model_name: str | None = None

    supervisor_status: str
    supervisor_status_label_vi: str
    worker_healthy: bool
    autopilot_enabled: bool

    total_runs_count: int
    active_runs_count: int
    verified_recoveries_count: int
    waiting_approvals_count: int
    blocked_actions_count: int
    failed_runs_count: int
    unverified_unknown_count: int

    d08_backlog_active: bool
    d08_backlog_note_vi: str

    # Explicit breakdown so no false "Agent repaired" counts are claimed
    recovery_breakdown: dict[str, int | None] = Field(default_factory=dict)
    updated_at: datetime


class AgentConsoleEventsPageResponse(BaseModel):
    """Paginated cursor-based event list for full history traversal."""

    events: list[TraceEventEnvelope]
    after_seq: int
    next_cursor: int | None = None
    has_more: bool
    total_matching: int
