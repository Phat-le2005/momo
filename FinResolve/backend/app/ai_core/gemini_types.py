"""Types shared at the Gemini routing and provider boundaries."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

PROJECT_ID_PATTERN = r"^(?:[0-9]{1,24}|[a-z][a-z0-9-]{4,28}[a-z0-9])$"


def is_managed_project(project: str) -> bool:
    return project not in {"env-shared", "legacy-env"} and bool(
        re.fullmatch(PROJECT_ID_PATTERN, project)
    )


class GeminiTask(StrEnum):
    PLANNER = "PLANNER"
    CORRELATION = "CORRELATION"
    ROLE_SELECTION = "ROLE_SELECTION"
    ROLE_SYNTHESIS = "ROLE_SYNTHESIS"
    STRUCTURED = "STRUCTURED"


@dataclass(frozen=True)
class TaskProfile:
    name: str
    max_input: int
    max_output: int
    max_seconds: float
    max_attempts: int
    thinking_level: str
    thinking_budget: int = 256


def task_profile(task: GeminiTask, difficulty: int) -> TaskProfile:
    if difficulty == 3:
        return TaskProfile("DEEP", 20_000, 3072, 40.0, 2, "MEDIUM", 512)
    if difficulty == 2 or (difficulty == 1 and task == GeminiTask.PLANNER):
        return TaskProfile("BALANCED", 16_000, 1536, 25.0, 2, "LOW")
    if difficulty == 1:
        return TaskProfile("ECONOMY", 12_000, 1024, 15.0, 2, "LOW", 128)
    raise GatewayError("UNSUPPORTED_PROFILE")


class GatewayError(RuntimeError):
    """Only typed, provider-independent messages may cross the gateway boundary."""

    def __init__(
        self,
        code: str,
        status: int | None = None,
        retry_after: float | None = None,
        *,
        invalid_credential: bool = False,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after = retry_after
        self.invalid_credential = invalid_credential


@dataclass(frozen=True)
class Route:
    account_id: str
    project: str
    model: str
    failover: bool
    input_rate: Decimal | None
    cached_rate: Decimal | None
    output_rate: Decimal | None


@dataclass(frozen=True)
class Usage:
    input: int | None = None
    cached: int | None = None
    output: int | None = None
    thinking: int | None = None
    total: int | None = None

    tool_use: int | None = None
    field_presence: tuple[str, ...] = ()
    raw_counts: tuple[tuple[str, int], ...] = ()
    reasons: tuple[str, ...] = ()

    @classmethod
    def from_metadata(cls, metadata: Any) -> Usage:
        if not isinstance(metadata, dict):
            return cls()
        fields = {
            "promptTokenCount": "input",
            "cachedContentTokenCount": "cached",
            "candidatesTokenCount": "output",
            "thoughtsTokenCount": "thinking",
            "totalTokenCount": "total",
            "toolUsePromptTokenCount": "tool_use",
        }
        presence = tuple(name for name in fields if name in metadata)
        numeric = {
            name: metadata[name]
            for name in presence
            if type(metadata[name]) is int and 0 <= metadata[name] <= 2_147_483_647
        }
        reasons = []
        if len(presence) != len(numeric):
            reasons.append("INVALID_NUMERIC_COUNT")
        for field in ("promptTokensDetails", "cacheTokensDetails", "candidatesTokensDetails"):
            if field in metadata and (
                not isinstance(metadata[field], list)
                or any(
                    not isinstance(item, dict) or item.get("modality") != "TEXT"
                    for item in metadata[field]
                )
            ):
                reasons.append("UNSUPPORTED_MODALITY")
                break
        return cls(
            **{target: numeric.get(source) for source, target in fields.items()},
            field_presence=presence,
            raw_counts=tuple(numeric.items()),
            reasons=tuple(reasons),
        )

    @property
    def completeness(self) -> Literal["COMPLETE", "PARTIAL", "UNKNOWN"]:
        if all(
            value is None
            for value in (self.input, self.cached, self.output, self.thinking, self.total)
        ):
            return "UNKNOWN"
        if (
            self.reasons
            or self.input is None
            or self.cached is None
            or self.output is None
            or self.thinking is None
            or not 0 <= self.cached <= self.input
            or min(self.input, self.output, self.thinking) < 0
            or self.tool_use not in (None, 0)
            or (self.total is not None and self.total != self.input + self.output + self.thinking)
        ):
            return "PARTIAL"
        return "COMPLETE"

    def estimate(self, route: Route) -> Decimal | None:
        from app.ai_core.pricebook import TextRates

        if route.input_rate is None or route.output_rate is None:
            return None
        return TextRates(
            route.input_rate, route.cached_rate, route.output_rate, version="operator-reference"
        ).reference_cost(self)


@dataclass(frozen=True)
class Generation:
    text: str
    usage: Usage
    error: str | None = None
    model_version: str | None = None
    finish_reason: str | None = None
    attempt_id: str | None = None


@dataclass(frozen=True)
class GatewayResult:
    generation: Generation
    route: Route
    attempts: int
