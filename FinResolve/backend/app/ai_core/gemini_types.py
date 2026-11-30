"""Types shared at the Gemini routing and provider boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal


class GeminiTask(StrEnum):
    PLANNER = "PLANNER"
    CORRELATION = "CORRELATION"
    ROLE_SELECTION = "ROLE_SELECTION"
    ROLE_SYNTHESIS = "ROLE_SYNTHESIS"
    STRUCTURED = "STRUCTURED"


class GatewayError(RuntimeError):
    """Only typed, provider-independent messages may cross the gateway boundary."""

    def __init__(
        self, code: str, status: int | None = None, retry_after: float | None = None
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after = retry_after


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


@dataclass(frozen=True)
class GatewayResult:
    generation: Generation
    route: Route
    attempts: int
