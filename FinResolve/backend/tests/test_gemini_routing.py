"""Unit contracts for capability discovery and task-aware ranking."""

from decimal import Decimal

import httpx
import pytest

from app.ai_core.gemini_provider import catalog_page, generation_payload
from app.ai_core.gemini_routing import RoutingWorkload, score_candidate
from app.ai_core.gemini_types import GeminiTask, task_profile
from app.core.config import GeminiRoutingEvidence, Settings
from app.models.gemini import GeminiLimit


def test_verified_free_routing_prefers_sufficient_capacity_with_unknown_paid_price() -> None:
    simple = RoutingWorkload(1, 500, 1000, False)
    lite = GeminiLimit(rpm=15, tpm=250_000, rpd=500, max_difficulty=1)
    flash = GeminiLimit(rpm=5, tpm=250_000, rpd=20, max_difficulty=2)
    lite_score = score_candidate(
        simple, lite, (0, 0, 0), None, input_rate=None, output_rate=None, free_tier=True
    )
    flash_score = score_candidate(
        simple,
        flash,
        (0, 0, 0),
        None,
        input_rate=Decimal("0.75"),
        output_rate=Decimal("3.75"),
        free_tier=True,
    )
    assert lite_score is not None and flash_score is not None and lite_score < flash_score


def test_catalog_keeps_provider_capabilities_without_treating_them_as_quota() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.params["pageToken"] == "continuation"
        assert "x-goog-api-key" in request.headers
        assert "key" not in request.url.params
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-candidate-1",
                        "supportedGenerationMethods": ["generateContent", "countTokens", "embed"],
                        "inputTokenLimit": 32000,
                        "outputTokenLimit": 2000,
                        "thinking": True,
                    },
                    {
                        "name": "models/gemini-flash-latest",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        facts, token = catalog_page(client, "test-key", "continuation")
    assert token is None
    assert facts == {
        "gemini-candidate-1": {
            "methods": ["generateContent", "countTokens"],
            "input_limit": 32000,
            "output_limit": 2000,
            "thinking": True,
        }
    }


def test_difficulty_and_risk_use_measured_quality_and_conservative_unknown_cost() -> None:
    workload = RoutingWorkload(3, 500, 200, True, high_risk=True)
    limit = GeminiLimit(rpm=10, rpd=100, tpm=5000)
    evidence = GeminiRoutingEvidence(
        model="gemini-candidate-1",
        task="PLANNER",
        difficulty=3,
        samples=8,
        correct=7,
        unsafe=0,
        median_latency_ms=100,
        median_output_tokens=50,
        evidence_ref="tests/calibration",
    )

    rates = {"input_rate": Decimal("1"), "output_rate": Decimal("2")}
    eligible = score_candidate(workload, limit, (0, 0, 0), evidence, **rates)
    unknown = score_candidate(workload, limit, (0, 0, 0), None, input_rate=None, output_rate=None)
    assert eligible is not None and unknown is not None and eligible < unknown
    assert (
        score_candidate(
            workload, limit, (0, 0, 0), evidence.model_copy(update={"correct": 6}), **rates
        )
        is None
    )
    assert (
        score_candidate(
            workload,
            limit,
            (0, 0, 0),
            evidence.model_copy(update={"samples": 1, "correct": 0, "unsafe": 1}),
            **rates,
        )
        is None
    )
    assert not workload.fits({"methods": ["generateContent"]}, limit)


def test_dynamic_thinking_budgets_follow_difficulty_and_model_interface() -> None:
    def config(model: str, difficulty: int, dynamic: bool) -> dict:
        profile = task_profile(GeminiTask.STRUCTURED, difficulty)
        payload = generation_payload(model, "S", "U", profile, adaptive_thinking=dynamic)
        return payload["generationConfig"]["thinkingConfig"]

    assert config("gemini-2.5-pro", 1, True) == {"thinkingBudget": 128}
    assert config("gemini-2.5-pro", 3, True) == {"thinkingBudget": 512}
    assert config("gemini-2.5-pro", 3, False) == {"thinkingBudget": 256}
    assert config("gemini-3.8-flash", 3, True) == {"thinkingLevel": "MEDIUM"}
    assert Settings(gemini_budget_case_usd="").gemini_budget_case_usd is None


def test_ranking_prices_metered_thinking_at_the_output_rate() -> None:
    workload = RoutingWorkload(1, 1000, 500, False)
    limit = GeminiLimit(rpm=10, rpd=100, tpm=5000)
    evidence = GeminiRoutingEvidence(
        model="gemini-candidate-1",
        task="STRUCTURED",
        difficulty=1,
        samples=5,
        correct=5,
        unsafe=0,
        median_output_tokens=100,
        evidence_ref="tests/calibration",
    )
    rates = {"input_rate": Decimal("1"), "output_rate": Decimal("4"), "thinking_bound": 200}
    unknown = score_candidate(workload, limit, (0, 0, 0), evidence, **rates)
    observed = score_candidate(
        workload,
        limit,
        (0, 0, 0),
        evidence.model_copy(update={"median_thinking_tokens": 50}),
        **rates,
    )
    assert unknown is not None and observed is not None
    assert abs(unknown - observed - 0.6) < 1e-9
    faster = score_candidate(workload, limit, (0, 0, 0), evidence, recent_latency_ms=500, **rates)
    assert faster is not None and abs(unknown - faster - 4) < 1e-9


@pytest.mark.parametrize("model", ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"])
def test_dynamic_lite_uses_minimal_only_for_economy(model: str) -> None:
    def level(task: GeminiTask, difficulty: int, dynamic: bool) -> str:
        config = generation_payload(
            model, "system", "message", task_profile(task, difficulty), adaptive_thinking=dynamic
        )
        return config["generationConfig"]["thinkingConfig"]["thinkingLevel"]

    assert level(GeminiTask.STRUCTURED, 1, False) == "LOW"
    assert level(GeminiTask.STRUCTURED, 1, True) == "MINIMAL"
    assert level(GeminiTask.PLANNER, 1, True) == "LOW"
    assert level(GeminiTask.STRUCTURED, 3, True) == "MEDIUM"
