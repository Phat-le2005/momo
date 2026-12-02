"""Verify smoke isolation and dispatch limits without using Gemini credentials."""

import json
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import Response
from sqlalchemy import select

from app.ai_core.gemini_store import (
    ENV_DISCOVERY_BINDING,
    ENV_SHARED_PROJECT,
    ENV_SLOT_PREFIX,
    GeminiStore,
)
from app.api.v1.gemini_gateway import gateway_status
from app.core.config import GeminiFreeProfile, Settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiAttempt
from scripts import gemini_inference_smoke as smoke

LITE = "gemini-3.1-flash-lite"
OTHER = "gemini-other-fixture"
KEY1 = "synthetic-key-fixture-first"
KEY2 = "synthetic-key-fixture-second"


@pytest.fixture
def profile() -> GeminiFreeProfile:
    return GeminiFreeProfile(
        projects={"reference-project"},
        evidence_ref="fixture/reference",
        observed_at=datetime.now(UTC),
        models={
            LITE: {"rpm": 15, "tpm": 100, "rpd": 50, "max_difficulty": 1},
            OTHER: {"rpm": 5, "tpm": 100, "rpd": 10, "max_difficulty": 2},
        },
    )


def catalog(*models: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "models": [
                {"name": f"models/{model}", "supportedGenerationMethods": ["generateContent"]}
                for model in models
            ]
        },
    )


def test_each_key_uses_its_catalog_and_shares_a_dispatch_budget(
    profile: GeminiFreeProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests = []
    sleeps = []
    monkeypatch.setattr(smoke, "sleep", sleeps.append)

    def respond(request: httpx.Request) -> httpx.Response:
        key = request.headers["x-goog-api-key"]
        requests.append((key, request.method, request.url.path))
        assert "key" not in request.url.params
        if request.method == "GET":
            return catalog(OTHER, LITE) if key == KEY1 else catalog(OTHER)
        payload = json.loads(request.content)
        assert payload["generationConfig"]["maxOutputTokens"] == 128
        assert payload["contents"][0]["parts"] == [{"text": smoke.PROMPT}]
        assert "tools" not in payload
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": '{"synthetic":true,"sum":17}'}]},
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 23,
                    "candidatesTokenCount": 9,
                    "totalTokenCount": 32,
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = smoke.run_smoke({1: KEY1, 2: KEY2, 3: KEY1}, profile, client, 4)
        assert client.event_hooks["response"] == []
    assert result["requests"] == {"catalog": 2, "generation": 2}
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 12
    assert [method for _, method, _ in requests] == ["GET", "POST", "GET", "POST"]
    assert [row["model"] for row in result["results"]] == [LITE, OTHER, None]
    assert [row["error"] for row in result["results"]] == [None, None, "DUPLICATE_KEY"]
    assert result["results"][0]["thinking_tokens"] is None
    assert result["results"][0]["total_tokens"] == 32
    assert result["results"][1]["inference_available"] is True
    assert result["managed_runtime_evaluated"] is False
    assert all(key not in json.dumps(result) for key in (KEY1, KEY2))


@pytest.mark.parametrize(("fail_method", "budget"), [("GET", 8), ("POST", 8), (None, 1)])
def test_quota_or_budget_stops_every_following_slot(
    profile: GeminiFreeProfile, fail_method: str | None, budget: int
) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        assert request.headers["x-goog-api-key"] == KEY1
        if request.method == fail_method:
            return httpx.Response(429, json={"error": {"message": KEY1}})
        return catalog(LITE)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = smoke.run_smoke({1: KEY1, 2: KEY2}, profile, client, budget)
    first, second = result["results"]
    assert calls == (["GET", "POST"] if fail_method == "POST" else ["GET"])
    if fail_method:
        http_field = "catalog_http_status" if fail_method == "GET" else "http_status"
        assert first[http_field] == 429 and first["error"] == "QUOTA_PROJECT"
        assert second["error"] == "NOT_RUN_QUOTA_STOP"
    else:
        assert first["error"] == "SMOKE_REQUEST_BUDGET_EXHAUSTED"
        assert second["error"] == "NOT_RUN_REQUEST_BUDGET_STOP"
    assert not second["generation_attempted"]


def test_retry_reuses_current_catalog_and_passes_fifteen_second_timeout(
    profile: GeminiFreeProfile,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.extensions["timeout"]["read"] == 15
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"synthetic":true,"sum":17}'}]}}]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = smoke.run_smoke(
            {2: KEY1},
            profile,
            client,
            1,
            timeout_seconds=15,
            catalogs={2: {LITE: {"methods": ["generateContent"]}}},
        )
    assert result["requests"] == {"catalog": 0, "generation": 1}
    assert result["results"][0]["catalog_cached"]
    assert result["results"][0]["inference_available"]


def test_published_smoke_health_preserves_managed_admission(profile: GeminiFreeProfile) -> None:
    slot = 872
    account_id = "4aff19ee-c403-4b32-a083-648f55644f61"
    when = datetime.now(UTC)
    settings = Settings(gemini_gateway_enabled=True, gemini_gateway_free_profile=profile)
    catalog_data = {LITE: {"methods": ["generateContent"]}}
    with get_sessionmaker().begin() as db:
        previous = db.get(GeminiAccount, account_id)
        if previous:
            for row in db.scalars(
                select(GeminiAttempt).where(GeminiAttempt.account_id == account_id)
            ):
                db.delete(row)
            db.delete(previous)
            db.flush()
        db.add(
            GeminiAccount(
                id=account_id,
                label="Gemini smoke fixture",
                project=ENV_SHARED_PROJECT,
                project_binding=ENV_DISCOVERY_BINDING,
                key_resource=f"{ENV_SLOT_PREFIX}{slot}/{GeminiStore.credential_fingerprint(KEY1)}",
                enabled=False,
                failover=False,
                priority=slot,
                models=[],
                model_catalog=catalog_data,
                health="VERIFIED",
                checked_at=when.timestamp() - 1,
            )
        )

    report = smoke.SmokeReport.model_validate(
        {
            "schema": smoke.SCHEMA,
            "generated_utc": when,
            "data_class": "SYNTHETIC",
            "results": [
                {
                    "slot": slot,
                    "generation_attempted": True,
                    "inference_available": True,
                    "model": LITE,
                    "latency_ms": 1020.2,
                    "http_status": 200,
                    "error": None,
                    "input_tokens": 36,
                    "output_tokens": 18,
                    "thinking_tokens": None,
                    "total_tokens": 54,
                }
            ],
        }
    )
    with get_sessionmaker().begin() as db:
        assert smoke.record_smoke_report(db, report, {slot: KEY2}) == 0
        assert smoke.record_smoke_report(db, report, {slot: KEY1}) == 1
        assert smoke.record_smoke_report(db, report, {slot: KEY1}) == 0
    dashboard = gateway_status(Response(), 24, settings)
    account = next(row for row in dashboard["accounts"] if row["id"] == account_id)
    assert account["catalog_available"] is account["inference_available"] is True
    assert account["managed_inference_available"] is None
    assert account["inference_smoke"]["latency_ms"] == 1020
    assert account["runtime_ready"] is False
    assert account["runtime_blocker"] == "PROJECT_QUOTA_UNCONFIRMED"
    assert all(entry["kind"] != "SMOKE" for entry in dashboard["usage"])
