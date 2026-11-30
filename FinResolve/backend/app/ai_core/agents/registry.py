"""AgentRegistry managing AgentDefinitions, prompt validation, activation state, and run creation.

Hard Domain Invariants (Prompt 17.1 Section 17 & 20):
1. Registers all 7 foundational agent roles (`finance_agent`, `operations_agent`, `risk_agent`,
   `support_agent`, `supervisor_agent`, `critic_agent`, `recovery_agent`) with distinct prompts
   and strict read-only tool allowlists aligned with `CapabilityRegistry`.
2. Unfinished specialized agents default to `EXPERIMENTAL` or `DISABLED` — never auto-activated
   for every incident in production traffic.
3. Validates prompt files, version consistency, tool allowlists, and output schema registration on
   register/resolve.
4. Provides clean resolution interfaces for Adaptive Supervisor (Prompt 17.6).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.ai_core.agents.definitions import (
    AgentActivationState,
    AgentDefinition,
    AgentRole,
    AgentStopCondition,
    LoadedSystemPrompt,
    SystemPromptLoader,
)
from app.ai_core.agents.runtime import AgentPlannerAdapter, IndependentAgentRuntime
from app.ai_core.agents.schemas import AgentInvestigationResult
from app.ai_core.agents.scoped_tools import ReadToolBackend
from app.ai_core.agents.state import AgentRunState, UntrustedClaimRecord
from app.core.config import Settings, get_settings


class AgentRegistry:
    """Central registry for independent specialized agent definitions and runtime factories."""

    def __init__(self, *, prompt_loader: SystemPromptLoader | None = None) -> None:
        self._definitions: dict[str, AgentDefinition] = {}
        self._output_schemas: dict[str, type[AgentInvestigationResult]] = {
            "AgentInvestigationResult": AgentInvestigationResult,
        }
        self._prompt_loader = prompt_loader or SystemPromptLoader()

    def register_output_schema(self, name: str, schema_cls: type[AgentInvestigationResult]) -> None:
        self._output_schemas[name] = schema_cls

    def resolve_output_schema(self, name: str) -> type[AgentInvestigationResult]:
        schema = self._output_schemas.get(name)
        if schema is None:
            raise KeyError(f"Unknown agent output schema '{name}'")
        return schema

    def register(self, definition: AgentDefinition, *, validate_prompt: bool = True) -> None:
        if definition.output_schema not in self._output_schemas:
            raise ValueError(
                f"Output schema '{definition.output_schema}' is not registered for "
                f"agent '{definition.agent_id}'"
            )
        if validate_prompt:
            self._prompt_loader.load_for_definition(definition)
        self._definitions[definition.agent_id] = definition

    def resolve(self, agent_id: str) -> AgentDefinition:
        defn = self._definitions.get(agent_id)
        if defn is None:
            raise KeyError(f"Agent '{agent_id}' is not registered")
        return defn

    def list_definitions(self, *, enabled_only: bool = False) -> list[AgentDefinition]:
        items = list(self._definitions.values())
        if enabled_only:
            return [d for d in items if d.activation_state == AgentActivationState.ENABLED]
        return items

    def set_activation_state(self, agent_id: str, state: AgentActivationState) -> AgentDefinition:
        defn = self.resolve(agent_id)
        updated = defn.model_copy(update={"activation_state": state})
        self._definitions[agent_id] = updated
        return updated

    def enable(self, agent_id: str) -> AgentDefinition:
        return self.set_activation_state(agent_id, AgentActivationState.ENABLED)

    def disable(self, agent_id: str) -> AgentDefinition:
        return self.set_activation_state(agent_id, AgentActivationState.DISABLED)

    def load_prompt(self, agent_id: str) -> LoadedSystemPrompt:
        return self._prompt_loader.load_for_definition(self.resolve(agent_id))

    def resolve_scoped_tools(self, agent_id: str) -> list[str]:
        return sorted(self.resolve(agent_id).allowed_read_tools)

    def resolve_model_config(
        self, agent_id: str, *, settings: Settings | None = None
    ) -> dict[str, str]:
        defn = self.resolve(agent_id)
        cfg = settings or get_settings()
        return {
            "provider": defn.model_provider or cfg.model_provider or "deterministic",
            "model_name": defn.model_name or cfg.model_name or "deterministic",
        }

    def create_isolated_state(
        self,
        agent_id: str,
        *,
        session_id: str,
        merchant_id: str,
        world_epoch: int,
        assigned_objective: str,
        incident_id: str | None = None,
        case_id: str | None = None,
        target_entities: dict[str, str] | None = None,
        untrusted_claims: list[UntrustedClaimRecord] | None = None,
        fencing_token: str | None = None,
        fencing_checker: Any = None,
    ) -> AgentRunState:
        defn = self.resolve(agent_id)
        now = datetime.now(UTC)
        return AgentRunState(
            agent_id=defn.agent_id,
            session_id=session_id,
            merchant_id=merchant_id,
            world_epoch=world_epoch,
            assigned_objective=assigned_objective,
            incident_id=incident_id,
            case_id=case_id,
            target_entities=dict(target_entities or {}),
            untrusted_claims=list(untrusted_claims or []),
            started_at=now,
            deadline=now + timedelta(seconds=defn.max_wall_time_seconds),
            fencing_token=fencing_token,
            _fencing_checker=fencing_checker,
        )

    def create_runtime(
        self,
        agent_id: str,
        *,
        planner: AgentPlannerAdapter,
        tool_backend: ReadToolBackend,
        allow_experimental: bool = False,
    ) -> IndependentAgentRuntime:
        defn = self.resolve(agent_id)
        return IndependentAgentRuntime(
            definition=defn,
            planner=planner,
            tool_backend=tool_backend,
            prompt_loader=self._prompt_loader,
            allow_experimental=allow_experimental,
        )


def build_default_agent_registry() -> AgentRegistry:
    """Create the default Prompt 17.1 foundation registry (all roles experimental/disabled)."""
    registry = AgentRegistry()
    defaults = [
        AgentDefinition(
            agent_id="finance_agent",
            agent_name="Finance Reconciliation Agent",
            role=AgentRole.FINANCE,
            description="Independent read-only payment ledger & refund balance investigator.",
            system_prompt_path="finance_agent.md",
            prompt_version="1.0.0-foundation",
            allowed_read_tools=frozenset(
                {"find_payment_candidates", "get_payment_record", "get_refund_history"}
            ),
            allowed_capability_categories=frozenset({"payment_ledger", "refund_history"}),
            max_steps=6,
            max_replans=2,
            max_llm_requests=8,
            max_tool_calls=10,
            max_wall_time_seconds=45.0,
            max_cost_usd=0.05,
            stop_conditions=AgentStopCondition(
                require_evidence_refs_for_supported_findings=True,
                min_authoritative_observations=1,
            ),
            activation_state=AgentActivationState.EXPERIMENTAL,
        ),
        AgentDefinition(
            agent_id="operations_agent",
            agent_name="Operations Sync & Inventory Agent",
            role=AgentRole.OPERATIONS,
            description="Independent read-only order state, sync events, & inventory investigator.",
            system_prompt_path="operations_agent.md",
            prompt_version="1.0.0-foundation",
            allowed_read_tools=frozenset(
                {"get_order", "get_order_events", "get_inventory", "get_operational_telemetry"}
            ),
            allowed_capability_categories=frozenset({"order_state", "inventory", "telemetry"}),
            max_steps=6,
            max_replans=2,
            max_llm_requests=8,
            max_tool_calls=10,
            max_wall_time_seconds=45.0,
            max_cost_usd=0.05,
            stop_conditions=AgentStopCondition(
                require_evidence_refs_for_supported_findings=True,
                min_authoritative_observations=1,
            ),
            activation_state=AgentActivationState.EXPERIMENTAL,
        ),
        AgentDefinition(
            agent_id="risk_agent",
            agent_name="Risk & Policy Compliance Agent",
            role=AgentRole.RISK,
            description="Independent read-only financial risk, refund limit & policy investigator.",
            system_prompt_path="risk_agent.md",
            prompt_version="1.0.0-foundation",
            allowed_read_tools=frozenset(
                {"get_payment_record", "get_refund_history", "get_policy"}
            ),
            allowed_capability_categories=frozenset({"risk_policy", "refund_history"}),
            max_steps=6,
            max_replans=2,
            max_llm_requests=8,
            max_tool_calls=10,
            max_wall_time_seconds=45.0,
            max_cost_usd=0.05,
            stop_conditions=AgentStopCondition(
                require_evidence_refs_for_supported_findings=True,
                min_authoritative_observations=1,
            ),
            activation_state=AgentActivationState.EXPERIMENTAL,
        ),
        AgentDefinition(
            agent_id="support_agent",
            agent_name="Customer Support Investigation Agent",
            role=AgentRole.SUPPORT,
            description=(
                "Independent read-only customer intent, order lookup & support policy agent."
            ),
            system_prompt_path="support_agent.md",
            prompt_version="1.0.0-foundation",
            allowed_read_tools=frozenset({"get_order", "get_policy"}),
            allowed_capability_categories=frozenset({"order_state", "support_policy"}),
            max_steps=5,
            max_replans=2,
            max_llm_requests=6,
            max_tool_calls=8,
            max_wall_time_seconds=35.0,
            max_cost_usd=0.04,
            stop_conditions=AgentStopCondition(
                require_evidence_refs_for_supported_findings=True,
                min_authoritative_observations=1,
            ),
            activation_state=AgentActivationState.EXPERIMENTAL,
        ),
        AgentDefinition(
            agent_id="supervisor_agent",
            agent_name="Adaptive Supervisor Agent (Foundation)",
            role=AgentRole.SUPERVISOR,
            description="Foundation supervisor agent reserved for Prompt 17.6 dynamic routing.",
            system_prompt_path="supervisor_agent.md",
            prompt_version="1.0.0-foundation",
            allowed_read_tools=frozenset(
                {"get_order", "get_operational_telemetry", "get_incident_experience"}
            ),
            allowed_capability_categories=frozenset({"orchestration", "telemetry"}),
            max_steps=5,
            max_replans=2,
            max_llm_requests=6,
            max_tool_calls=8,
            max_wall_time_seconds=40.0,
            max_cost_usd=0.05,
            activation_state=AgentActivationState.DISABLED,
        ),
        AgentDefinition(
            agent_id="critic_agent",
            agent_name="Evidence Critic Agent (Foundation)",
            role=AgentRole.CRITIC,
            description="Foundation evidence consistency & contradiction verifier (disabled).",
            system_prompt_path="critic_agent.md",
            prompt_version="1.0.0-foundation",
            allowed_read_tools=frozenset(
                {"get_order", "get_payment_record", "get_refund_history", "get_policy"}
            ),
            allowed_capability_categories=frozenset({"verification"}),
            max_steps=5,
            max_replans=1,
            max_llm_requests=6,
            max_tool_calls=8,
            max_wall_time_seconds=40.0,
            max_cost_usd=0.05,
            activation_state=AgentActivationState.DISABLED,
        ),
        AgentDefinition(
            agent_id="recovery_agent",
            agent_name="Recovery Proposal Agent (Foundation)",
            role=AgentRole.RECOVERY,
            description="Foundation read-only recovery precondition checker (disabled).",
            system_prompt_path="recovery_agent.md",
            prompt_version="1.0.0-foundation",
            allowed_read_tools=frozenset(
                {"get_order", "get_payment_record", "get_refund_history", "get_policy"}
            ),
            allowed_capability_categories=frozenset({"recovery_planning"}),
            max_steps=5,
            max_replans=1,
            max_llm_requests=6,
            max_tool_calls=8,
            max_wall_time_seconds=40.0,
            max_cost_usd=0.05,
            activation_state=AgentActivationState.DISABLED,
        ),
    ]
    for defn in defaults:
        registry.register(defn, validate_prompt=True)
    return registry
