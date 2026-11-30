"""Types shared at the Gemini routing and provider boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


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

    def estimate(self, route: Route) -> Decimal | None:
        if None in (self.input, self.output, route.input_rate, route.output_rate):
            return None
        cached = min(self.cached or 0, self.input or 0)
        if cached and route.cached_rate is None:
            return None
        return (
            (self.input or 0) * (route.input_rate or Decimal(0))
            - cached * ((route.input_rate or Decimal(0)) - (route.cached_rate or Decimal(0)))
            + ((self.output or 0) + (self.thinking or 0)) * (route.output_rate or Decimal(0))
        ) / 1_000_000


@dataclass(frozen=True)
class Generation:
    text: str
    usage: Usage
    error: str | None = None


@dataclass(frozen=True)
class GatewayResult:
    generation: Generation
    route: Route
    attempts: int
