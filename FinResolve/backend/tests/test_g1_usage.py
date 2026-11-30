from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from app.ai_core.gemini_provider import generate, generation_payload
from app.ai_core.gemini_types import Usage
from app.ai_core.pricebook import standard_text_rates


def _usage():
    return {
        "promptTokenCount": 110,
        "cachedContentTokenCount": 20,
        "candidatesTokenCount": 40,
        "thoughtsTokenCount": 30,
        "totalTokenCount": 180,
    }


def test_standard_text_reference_effective_boundary():
    usage = Usage.from_metadata(_usage())
    before = standard_text_rates("gemini-3.6-flash", datetime(2026, 12, 31, 23, 59, tzinfo=UTC))
    after = standard_text_rates("gemini-3.6-flash", datetime(2027, 1, 1, tzinfo=UTC))
    assert before is not None and after is not None
    assert before.version != after.version
    assert before.reference_cost(usage) == Decimal("0.0003315")
    assert after.reference_cost(usage) == Decimal("0.0006630")
    assert standard_text_rates("gemini-3.6-flash-unverified", datetime.now(UTC)) is None


@pytest.mark.parametrize(
    "metadata",
    [
        {"promptTokenCount": 110, "candidatesTokenCount": 40, "totalTokenCount": 180},
        _usage() | {"cachedContentTokenCount": 111},
        _usage() | {"totalTokenCount": 179},
        _usage() | {"thoughtsTokenCount": True},
        _usage() | {"toolUsePromptTokenCount": 1},
        _usage() | {"promptTokensDetails": [{"modality": "IMAGE", "tokenCount": 11}]},
    ],
)
def test_incomplete_report_preserves_safe_fields_without_pricing_as_exact(metadata):
    usage = Usage.from_metadata(metadata)
    rates = standard_text_rates("gemini-3.6-flash", datetime(2026, 12, 31, tzinfo=UTC))
    assert usage.completeness == "PARTIAL"
    assert usage.input == 110
    assert "promptTokenCount" in usage.field_presence
    assert rates is not None and rates.reference_cost(usage) is None


def test_truncation_retains_normalized_usage_and_model_identity():
    def respond(request):
        return httpx.Response(
            200,
            json={
                "modelVersion": "gemini-3.6-flash",
                "usageMetadata": _usage(),
                "candidates": [{"finishReason": "MAX_TOKENS"}],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = generate(
            client,
            "fixture",
            "gemini-3.6-flash",
            generation_payload("gemini-3.6-flash", "synthetic system", "synthetic user"),
        )
    assert result.error == "OUTPUT_TRUNCATED"
    assert result.finish_reason == "MAX_TOKENS"
    assert result.model_version == "gemini-3.6-flash"
    assert result.usage.completeness == "COMPLETE"
    assert result.usage.thinking == 30 and result.usage.cached == 20
