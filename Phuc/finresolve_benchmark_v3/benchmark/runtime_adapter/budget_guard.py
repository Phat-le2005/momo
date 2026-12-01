"""Live Model Budget Protection Guard (Prompt 18.1 Section 38)."""

from __future__ import annotations

from dataclasses import dataclass, field


class BudgetLimitExceededError(RuntimeError):
    """Raised when a live experiment would exceed an operator-approved budget cap."""


@dataclass
class LiveBudgetGuard:
    """Enforces hard caps across an entire experiment (resume NEVER resets consumed totals)."""

    max_model_calls: int = 25
    max_input_tokens: int = 100_000
    max_output_tokens: int = 25_000
    max_total_tokens: int = 125_000
    max_cost_usd: float = 0.50
    max_rpm: int = 15
    timeout_s: float = 45.0
    retry_cap: int = 2

    consumed_calls: int = 0
    consumed_input_tokens: int = 0
    consumed_output_tokens: int = 0
    consumed_total_tokens: int = 0
    consumed_cost_usd: float = 0.0
    reserved_cost_usd: float = 0.0
    history: list[dict[str, object]] = field(default_factory=list)

    def check_before_call(self, *, reserve_cost_usd: float = 0.005) -> None:
        if self.consumed_calls + 1 > self.max_model_calls:
            raise BudgetLimitExceededError(
                f"max_model_calls exceeded ({self.consumed_calls}/{self.max_model_calls})"
            )
        if self.consumed_cost_usd + self.reserved_cost_usd + reserve_cost_usd > self.max_cost_usd:
            raise BudgetLimitExceededError(
                f"max_cost_usd exceeded ({self.consumed_cost_usd + self.reserved_cost_usd:.4f}/{self.max_cost_usd:.4f})"
            )
        self.reserved_cost_usd += reserve_cost_usd

    def settle_call(
        self,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        total_tokens: int = 0,
        actual_cost_usd: float | None = None,
        released_reserve_usd: float = 0.005,
        status: str = "OK",
    ) -> None:
        self.reserved_cost_usd = max(0.0, self.reserved_cost_usd - released_reserve_usd)
        self.consumed_calls += 1
        self.consumed_input_tokens += input_tokens
        self.consumed_output_tokens += output_tokens
        self.consumed_total_tokens += total_tokens or (input_tokens + output_tokens)
        if actual_cost_usd is not None:
            self.consumed_cost_usd += actual_cost_usd
        self.history.append(
            {
                "call_index": self.consumed_calls,
                "status": status,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
                "actual_cost_usd": actual_cost_usd,
            }
        )
        if self.consumed_total_tokens > self.max_total_tokens:
            raise BudgetLimitExceededError(
                f"max_total_tokens exceeded ({self.consumed_total_tokens}/{self.max_total_tokens})"
            )
        if self.consumed_input_tokens > self.max_input_tokens:
            raise BudgetLimitExceededError(
                f"max_input_tokens exceeded ({self.consumed_input_tokens}/{self.max_input_tokens})"
            )
        if self.consumed_output_tokens > self.max_output_tokens:
            raise BudgetLimitExceededError(
                f"max_output_tokens exceeded ({self.consumed_output_tokens}/{self.max_output_tokens})"
            )
