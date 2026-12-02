"""Task-aware ranking. Route admission remains authoritative in GeminiStore."""

from dataclasses import dataclass
from decimal import Decimal

from app.core.config import GeminiRoutingEvidence
from app.models.gemini import GeminiLimit

MIN_EVIDENCE_SAMPLES = 5


@dataclass(frozen=True)
class RoutingWorkload:
    difficulty: int
    input_tokens: int
    output_tokens: int
    count_required: bool
    high_risk: bool = False
    thinking_budget: int = 256

    def fits(self, catalog: dict[str, object] | None, limit: GeminiLimit) -> bool:
        if min(limit.rpm, limit.tpm, limit.rpd) <= 0 or self.input_tokens > limit.tpm:
            return False
        if catalog is None:
            # Existing enrolled models retain their explicitly approved limits.
            return True
        methods = catalog.get("methods")
        if not isinstance(methods, list) or "generateContent" not in methods:
            return False
        if self.count_required and "countTokens" not in methods:
            return False
        if self.high_risk and catalog.get("thinking") is False:
            return False
        input_limit = catalog.get("input_limit")
        output_limit = catalog.get("output_limit")
        return (not isinstance(input_limit, int) or self.input_tokens <= input_limit) and (
            not isinstance(output_limit, int) or self.output_tokens <= output_limit
        )


def score_candidate(
    workload: RoutingWorkload,
    limit: GeminiLimit,
    usage: tuple[int, int, int],
    evidence: GeminiRoutingEvidence | None,
    *,
    input_rate: Decimal | None,
    output_rate: Decimal | None,
    thinking_bound: int = 0,
    recent_latency_ms: float | None = None,
    free_tier: bool = False,
) -> float | None:
    if evidence is not None and evidence.unsafe > 0:
        return None
    if evidence is not None and evidence.samples < MIN_EVIDENCE_SAMPLES:
        evidence = None
    if evidence is not None and workload.high_risk and evidence.correct * 5 < evidence.samples * 4:
        return None

    # Cold starts retain operator-approved capability. Missing data has a penalty
    # and never masquerades as measured accuracy or zero cost.
    quality = 1 - evidence.correct / evidence.samples if evidence else 0.25
    latency = recent_latency_ms
    if latency is None and evidence is not None:
        latency = evidence.median_latency_ms
    measured_output = evidence.median_output_tokens if evidence else None
    expected_output = (
        min(measured_output, workload.output_tokens)
        if measured_output is not None
        else workload.output_tokens
    )
    measured_thinking = evidence.median_thinking_tokens if evidence else None
    expected_thinking = (
        min(measured_thinking, thinking_bound) if measured_thinking is not None else thinking_bound
    )
    if free_tier:
        # Keep scarce, higher-capability models available for work that needs them.
        # Budget admission and metering still use the existing reference rates.
        cost = float(max(0, limit.max_difficulty - workload.difficulty))
    elif input_rate is not None and output_rate is not None:
        cost = float(
            (
                workload.input_tokens * input_rate
                + (expected_output + expected_thinking) * output_rate
            )
            / 1000
        )
    else:
        cost = 10.0
    recent, tokens, daily = usage
    pressure = max(
        (recent + 1) / limit.rpm,
        (tokens + workload.input_tokens) / limit.tpm,
        (daily + 1) / limit.rpd,
    )
    quality_weight = 24 if workload.high_risk else 4 + workload.difficulty * 3
    latency_weight = 1.0 if workload.high_risk else 2.0
    return (
        quality_weight * quality
        + latency_weight * (latency if latency is not None else 2500) / 1000
        + cost
        + pressure * 3
    )
