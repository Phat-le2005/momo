"""Immutable AgentDefinition, stop conditions, and versioned system prompt loader.

Hard Domain Invariants (Prompt 17.1):
1. Strict Read-Only Agents: `can_execute_writes` is always False; `allowed_read_tools` must be a
   subset of `ALLOWED_READ_TOOLS`.
2. Immutable Configuration: `AgentDefinition` is frozen so an agent can never self-escalate
   permissions or increase its own execution budget at runtime.
3. No Hardcoded Models: `model_provider` and `model_name` are optional overrides resolved via
   configuration/registry rather than hardcoded inside Agent classes.
4. Independent Versioned Prompts: Each agent loads its own prompt file from disk with in-memory
   mtime caching, frontmatter version verification, and required section validation.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai_core.schemas import ALLOWED_READ_TOOLS

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

REQUIRED_PROMPT_SECTIONS: tuple[str, ...] = (
    "## Vai trò",
    "## Mục tiêu",
    "## Chuyên môn",
    "## Phương pháp điều tra",
    "## Điều kiện bằng chứng bắt buộc",
    "## Giới hạn quyền hạn",
    "## Điều kiện dừng",
    "## Xử lý dữ liệu thiếu",
    "## Output contract",
)


class AgentRole(StrEnum):
    LEAD = "LEAD"
    FINANCE = "FINANCE"
    OPERATIONS = "OPERATIONS"
    RISK = "RISK"
    SUPPORT = "SUPPORT"
    SUPERVISOR = "SUPERVISOR"
    CRITIC = "CRITIC"
    RECOVERY = "RECOVERY"


class AgentActivationState(StrEnum):
    ENABLED = "ENABLED"
    EXPERIMENTAL = "EXPERIMENTAL"
    DISABLED = "DISABLED"


class AgentStopCondition(BaseModel):
    """Backend-enforced completion contract for early stopping and evidence grounding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    require_evidence_refs_for_supported_findings: bool = True
    min_authoritative_observations: int = Field(default=1, ge=0, le=20)
    required_tools_before_complete: frozenset[str] = Field(default_factory=frozenset)
    allow_early_stop_on_insufficient_evidence: bool = True
    allow_early_stop_on_missing_capability: bool = True
    require_no_unresolved_critical_contradictions: bool = True

    @field_validator("required_tools_before_complete")
    @classmethod
    def _validate_required_tools(cls, value: frozenset[str]) -> frozenset[str]:
        invalid = value - ALLOWED_READ_TOOLS
        if invalid:
            raise ValueError(f"Unknown required_tools_before_complete: {sorted(invalid)}")
        return value


class AgentDefinition(BaseModel):
    """Validated, immutable specification for an independent specialized agent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_id: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    agent_name: str = Field(..., min_length=3, max_length=128)
    role: AgentRole
    description: str = Field(..., min_length=10, max_length=500)
    system_prompt_path: str = Field(..., min_length=3, max_length=256)
    prompt_version: str = Field(..., min_length=1, max_length=64)
    model_provider: str | None = Field(default=None, max_length=64)
    model_name: str | None = Field(default=None, max_length=128)
    allowed_read_tools: frozenset[str] = Field(..., min_length=1)
    allowed_capability_categories: frozenset[str] = Field(default_factory=frozenset)
    can_execute_writes: Literal[False] = False
    max_steps: int = Field(default=6, ge=1, le=20)
    max_replans: int = Field(default=2, ge=0, le=10)
    max_llm_requests: int = Field(default=8, ge=1, le=50)
    max_input_tokens: int = Field(default=32_000, ge=256, le=500_000)
    max_output_tokens: int = Field(default=8_000, ge=128, le=128_000)
    max_total_tokens: int = Field(default=40_000, ge=512, le=600_000)
    max_wall_time_seconds: float = Field(default=45.0, gt=0.0, le=300.0)
    max_tool_calls: int = Field(default=12, ge=1, le=60)
    max_cost_usd: float = Field(default=0.10, gt=0.0, le=10.0)
    stop_conditions: AgentStopCondition = Field(default_factory=AgentStopCondition)
    output_schema: str = Field(default="AgentInvestigationResult", min_length=3, max_length=128)
    activation_state: AgentActivationState = AgentActivationState.EXPERIMENTAL

    @field_validator("allowed_read_tools")
    @classmethod
    def _validate_allowed_read_tools(cls, value: frozenset[str]) -> frozenset[str]:
        invalid = value - ALLOWED_READ_TOOLS
        if invalid:
            raise ValueError(
                f"Disallowed or unknown read tools in AgentDefinition: {sorted(invalid)}"
            )
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> AgentDefinition:
        if self.max_total_tokens < self.max_output_tokens:
            raise ValueError("max_total_tokens must be >= max_output_tokens")
        if self.max_total_tokens < self.max_input_tokens:
            raise ValueError("max_total_tokens must be >= max_input_tokens")
        missing_req = self.stop_conditions.required_tools_before_complete - self.allowed_read_tools
        if missing_req:
            raise ValueError(
                "stop_conditions.required_tools_before_complete must be subset of "
                f"allowed_read_tools; missing: {sorted(missing_req)}"
            )
        return self

    def resolve_prompt_path(self) -> Path:
        raw = Path(self.system_prompt_path)
        if raw.is_absolute():
            return raw
        return (PROMPTS_DIR / raw).resolve()


@dataclass(frozen=True)
class LoadedSystemPrompt:
    agent_id: str
    role: str
    prompt_version: str
    status: str
    path: Path
    content: str
    body: str


class PromptLoadError(ValueError):
    """Raised when an agent's system prompt file is missing, malformed, or version-mismatched."""


class SystemPromptLoader:
    """Loads, validates, and caches independent versioned agent system prompts in memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, int], LoadedSystemPrompt] = {}

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def load_for_definition(self, definition: AgentDefinition) -> LoadedSystemPrompt:
        path = definition.resolve_prompt_path()
        if not path.is_file():
            raise PromptLoadError(
                f"System prompt file not found for agent '{definition.agent_id}': {path}"
            )
        mtime_ns = path.stat().st_mtime_ns
        cache_key = (str(path), mtime_ns)
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._verify_definition_match(cached, definition)
                return cached

        raw_text = path.read_text(encoding="utf-8")
        loaded = self._parse_and_validate(raw_text, path)
        self._verify_definition_match(loaded, definition)
        with self._lock:
            self._cache[cache_key] = loaded
        return loaded

    @staticmethod
    def _parse_and_validate(raw_text: str, path: Path) -> LoadedSystemPrompt:
        lines = raw_text.splitlines()
        if len(lines) < 5 or lines[0].strip() != "---":
            raise PromptLoadError(f"Prompt file '{path}' must start with '---' frontmatter")
        end_idx = -1
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx == -1:
            raise PromptLoadError(f"Prompt file '{path}' has unterminated frontmatter")

        meta: dict[str, str] = {}
        for line in lines[1:end_idx]:
            stripped = line.strip()
            if not stripped or ":" not in stripped:
                continue
            k, v = stripped.split(":", 1)
            meta[k.strip()] = v.strip()

        for required_key in ("agent_id", "role", "prompt_version", "status"):
            if not meta.get(required_key):
                raise PromptLoadError(
                    f"Prompt file '{path}' missing required frontmatter key '{required_key}'"
                )

        body = "\n".join(lines[end_idx + 1 :]).strip()
        missing_sections = [s for s in REQUIRED_PROMPT_SECTIONS if s not in body]
        if missing_sections:
            raise PromptLoadError(
                f"Prompt file '{path}' missing required sections: {missing_sections}"
            )

        return LoadedSystemPrompt(
            agent_id=meta["agent_id"],
            role=meta["role"].upper(),
            prompt_version=meta["prompt_version"],
            status=meta["status"].lower(),
            path=path,
            content=raw_text,
            body=body,
        )

    @staticmethod
    def _verify_definition_match(loaded: LoadedSystemPrompt, definition: AgentDefinition) -> None:
        if loaded.agent_id != definition.agent_id:
            raise PromptLoadError(
                f"Prompt agent_id '{loaded.agent_id}' != definition '{definition.agent_id}'"
            )
        if loaded.role != definition.role.value:
            raise PromptLoadError(
                f"Prompt role '{loaded.role}' != definition role '{definition.role.value}'"
            )
        if loaded.prompt_version != definition.prompt_version:
            raise PromptLoadError(
                f"Prompt version '{loaded.prompt_version}' != definition "
                f"'{definition.prompt_version}'"
            )
