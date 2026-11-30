"""Versioned model pricing registry for accurate token & cost accounting (Prompt 17.2 Section 7).

Hard Domain Invariants:
1. Never hardcodes a single input/output price across all providers and models.
2. Tracks per-(provider, model) input, output, cached, and thinking token rates with
   `effective_date`, `currency`, and `pricing_version`.
3. Distinguishes `calculated_cost_usd` (derived from manifest) vs `actual_billed_cost_usd`
   (only populated when provider billing API confirms billed cost; `None` otherwise).
4. Never reports `$0.0` when pricing is unavailable or usage is `UNKNOWN`/`PARTIAL`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from app.ai_core.gemini_types import Usage
from app.ai_core.pricebook import PROMOTION_END, TextRates, standard_text_rates


@dataclass(frozen=True)
class ModelPricingEntry:
    provider: str
    model_name: str
    input_per_1m_usd: float
    output_per_1m_usd: float
    cached_input_per_1m_usd: float
    thinking_per_1m_usd: float
    effective_date: str
    currency: str = "USD"
    pricing_version: str = "finresolve-pricing-v2.0"


@dataclass(frozen=True)
class CostCalculation:
    calculated_cost_usd: float | None
    actual_billed_cost_usd: float | None
    currency: str
    pricing_version: str | None
    pricing_available: bool
    is_estimated: bool
    completeness: Literal["EXACT", "PARTIAL", "UNKNOWN"]


DEFAULT_PRICING_ENTRIES: tuple[ModelPricingEntry, ...] = (
    ModelPricingEntry(
        provider="gemini",
        model_name="gemini-3.6-flash",
        input_per_1m_usd=0.15,
        output_per_1m_usd=0.60,
        cached_input_per_1m_usd=0.0375,
        thinking_per_1m_usd=0.60,
        effective_date="2026-01-01",
    ),
    ModelPricingEntry(
        provider="gemini",
        model_name="gemini-2.5-flash",
        input_per_1m_usd=0.15,
        output_per_1m_usd=0.60,
        cached_input_per_1m_usd=0.0375,
        thinking_per_1m_usd=0.60,
        effective_date="2025-06-01",
    ),
    ModelPricingEntry(
        provider="gemini",
        model_name="gemini-2.5-pro",
        input_per_1m_usd=1.25,
        output_per_1m_usd=10.00,
        cached_input_per_1m_usd=0.3125,
        thinking_per_1m_usd=10.00,
        effective_date="2025-06-01",
    ),
    ModelPricingEntry(
        provider="openai",
        model_name="gpt-4o-mini",
        input_per_1m_usd=0.15,
        output_per_1m_usd=0.60,
        cached_input_per_1m_usd=0.075,
        thinking_per_1m_usd=0.60,
        effective_date="2025-01-01",
    ),
    ModelPricingEntry(
        provider="openai",
        model_name="gpt-4o",
        input_per_1m_usd=2.50,
        output_per_1m_usd=10.00,
        cached_input_per_1m_usd=1.25,
        thinking_per_1m_usd=10.00,
        effective_date="2025-01-01",
    ),
    ModelPricingEntry(
        provider="anthropic",
        model_name="claude-3-5-sonnet",
        input_per_1m_usd=3.00,
        output_per_1m_usd=15.00,
        cached_input_per_1m_usd=0.30,
        thinking_per_1m_usd=15.00,
        effective_date="2025-01-01",
    ),
)


class PricingRegistry:
    """Thread-safe lookup registry for provider/model token pricing."""

    def __init__(
        self,
        entries: tuple[ModelPricingEntry, ...] = DEFAULT_PRICING_ENTRIES,
        *,
        fallback_conservative_cost_per_1k_tokens_usd: float = 0.01,
    ) -> None:
        self._entries: dict[tuple[str, str], ModelPricingEntry] = {
            (e.provider.lower(), e.model_name.lower()): e for e in entries
        }
        self._conservative_rate_per_1k = fallback_conservative_cost_per_1k_tokens_usd

    def register(self, entry: ModelPricingEntry) -> None:
        self._entries[(entry.provider.lower(), entry.model_name.lower())] = entry

    def lookup(self, provider: str, model_name: str) -> ModelPricingEntry | None:
        norm_p = provider.strip().lower()
        if norm_p in ("google", "google_gemini"):
            norm_p = "gemini"
        return self._entries.get((norm_p, model_name.strip().lower()))

    def estimate_reservation_cost(
        self,
        *,
        provider: str,
        model_name: str,
        estimated_input_tokens: int,
        output_token_limit: int,
        thinking_budget_tokens: int = 0,
        safety_margin: float = 1.15,
    ) -> tuple[float, bool]:
        """Return `(conservative_cost_usd, pricing_available)` for pre-call budget reservation."""
        if provider.strip().lower() in {"gemini", "google", "google_gemini"}:
            rates = standard_text_rates(model_name, max(datetime.now(UTC), PROMOTION_END))
            if rates is not None:
                raw_bound = (
                    estimated_input_tokens * rates.input
                    + (output_token_limit + thinking_budget_tokens) * rates.output
                ) / 1_000_000
                return round(float(raw_bound) * safety_margin, 8), True
        entry = self.lookup(provider, model_name)
        if entry is None:
            total_est = max(1, estimated_input_tokens + output_token_limit + thinking_budget_tokens)
            return round((total_est / 1000.0) * self._conservative_rate_per_1k, 8), False
        raw = (
            (estimated_input_tokens / 1_000_000.0) * entry.input_per_1m_usd
            + (output_token_limit / 1_000_000.0) * entry.output_per_1m_usd
            + (thinking_budget_tokens / 1_000_000.0) * entry.thinking_per_1m_usd
        )
        return round(raw * safety_margin, 8), True

    def calculate_cost(
        self,
        *,
        provider: str,
        model_name: str,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        cached_input_tokens: int | None = None,
        thinking_tokens: int | None = None,
        tokens_unknown: bool = False,
        usage: Usage | None = None,
        as_of: datetime | None = None,
    ) -> CostCalculation:
        """Compute `calculated_cost_usd` from actual usage; never fabricates `$0.0` when unknown."""
        entry = self.lookup(provider, model_name)
        if provider.strip().lower() in {"gemini", "google", "google_gemini"}:
            rates = standard_text_rates(model_name, as_of or datetime.now(UTC))
            if rates is None and entry is not None and model_name != "gemini-3.6-flash":
                rates = TextRates(
                    Decimal(str(entry.input_per_1m_usd)),
                    Decimal(str(entry.cached_input_per_1m_usd)),
                    Decimal(str(entry.output_per_1m_usd)),
                    entry.pricing_version,
                )
            normalized = usage or Usage(
                input=prompt_tokens,
                cached=cached_input_tokens,
                output=completion_tokens,
                thinking=thinking_tokens,
            )
            reference = rates.reference_cost(normalized) if rates and not tokens_unknown else None
            return CostCalculation(
                calculated_cost_usd=float(reference) if reference is not None else None,
                actual_billed_cost_usd=None,
                currency="USD",
                pricing_version=rates.version if rates else None,
                pricing_available=rates is not None,
                is_estimated=True,
                completeness=(
                    "EXACT"
                    if reference is not None
                    else "UNKNOWN"
                    if normalized.completeness == "UNKNOWN"
                    else "PARTIAL"
                ),
            )
        cached_input_tokens = cached_input_tokens or 0
        if tokens_unknown or prompt_tokens is None or completion_tokens is None:
            return CostCalculation(
                calculated_cost_usd=None,
                actual_billed_cost_usd=None,
                currency=entry.currency if entry else "USD",
                pricing_version=entry.pricing_version if entry else None,
                pricing_available=entry is not None,
                is_estimated=True,
                completeness="UNKNOWN" if tokens_unknown else "PARTIAL",
            )
        if entry is None:
            return CostCalculation(
                calculated_cost_usd=None,
                actual_billed_cost_usd=None,
                currency="USD",
                pricing_version=None,
                pricing_available=False,
                is_estimated=True,
                completeness="PARTIAL",
            )
        non_cached_in = max(0, prompt_tokens - cached_input_tokens)
        th = max(0, int(thinking_tokens or 0))
        cost = (
            (non_cached_in / 1_000_000.0) * entry.input_per_1m_usd
            + (cached_input_tokens / 1_000_000.0) * entry.cached_input_per_1m_usd
            + (completion_tokens / 1_000_000.0) * entry.output_per_1m_usd
            + (th / 1_000_000.0) * entry.thinking_per_1m_usd
        )
        return CostCalculation(
            calculated_cost_usd=round(cost, 8),
            actual_billed_cost_usd=None,
            currency=entry.currency,
            pricing_version=entry.pricing_version,
            pricing_available=True,
            is_estimated=False,
            completeness="EXACT",
        )


def estimate_text_tokens(text: str) -> int:
    """Lightweight deterministic token estimator (~4 chars/token + safety margin)."""
    if not text:
        return 0
    return max(1, int(len(text) / 3.5) + 16)


DEFAULT_PRICING_REGISTRY = PricingRegistry()
