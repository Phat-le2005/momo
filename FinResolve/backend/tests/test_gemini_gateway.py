"""Regression tests for the gateway. The provider boundary is replaced explicitly."""

from __future__ import annotations

import multiprocessing
import os
import threading
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.ai_core import gemini_provider as provider
from app.ai_core.gemini_env_pool import enroll as enroll_env_pool
from app.ai_core.gemini_gateway import GeminiGateway, ManagedGeminiAdapter
from app.ai_core.gemini_store import ENV_SHARED_PROJECT, GeminiStore, pacific_window
from app.ai_core.gemini_types import GatewayError, GeminiTask, Route, Usage
from app.ai_core.model_adapter import DeterministicDemoAdapter, get_model_adapter
from app.core.config import Settings, get_settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiAttempt

API = "/api/v1/admin/gemini-gateway"
PROJECT = "300001"
BACKUP = "300002"
FAST = "gemini-test-fast"
STRONG = "gemini-test-strong"
KEY_A = "test-credential-first-00001"
KEY_B = "test-credential-second-00002"
KEY_C = "test-credential-third-00003"
AUTH = {"X-Gemini-Admin-Token": "local-test-operator-credential-0000000000"}


@pytest.fixture()
def gateway_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    def clear() -> None:
        with get_sessionmaker().begin() as db:
            db.execute(
                text("TRUNCATE gemini_accounts, gemini_limits, gemini_attempts, gemini_billing")
            )

    clear()
    monkeypatch.setenv("GEMINI_GATEWAY_ENABLED", "true")
    monkeypatch.setenv("GEMINI_GATEWAY_ADMIN_TOKEN", AUTH["X-Gemini-Admin-Token"])
    monkeypatch.setenv("GEMINI_GATEWAY_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("GEMINI_GATEWAY_QUEUE_SECONDS", "0.7")

    def lookup(key: str) -> tuple[str, str]:
        project = {KEY_A: PROJECT, KEY_B: PROJECT, KEY_C: BACKUP}.get(key)
        if project is None:
            raise GatewayError("PROJECT_LOOKUP_REJECTED", 403)
        return project, f"projects/{project}/locations/global/keys/{key[-5:]}"

    monkeypatch.setattr(provider, "project_for_key", lookup)
    monkeypatch.setattr(provider, "check_models", lambda _client, _key, _models: None)
    get_settings.cache_clear()
    try:
        yield get_settings()
    finally:
        clear()


def quota(client: TestClient, project: str, model: str, **kwargs: Any) -> httpx.Response:
    body = {
        "provider_rpm": 20,
        "provider_tpm": 5000,
        "provider_rpd": 100,
        "rpm": 20,
        "tpm": 5000,
        "rpd": 100,
        "observed_at": datetime.now(UTC).isoformat(),
        "evidence_ref": "fixture/ai-studio",
        "tasks": [task.value for task in GeminiTask],
        "input_rate": "0.3",
        "output_rate": "2.5",
        "max_difficulty": 1 if model == FAST else 2,
    }
    body.update(kwargs)
    return client.put(f"{API}/projects/{project}/models/{model}", headers=AUTH, json=body)


def add(
    client: TestClient,
    project: str,
    key: str,
    models: list[str],
    *,
    failover: bool = False,
) -> str:
    response = client.post(
        f"{API}/accounts",
        headers=AUTH,
        json={
            "label": "Test credential",
            "api_key": key,
            "project": project,
            "models": models,
            "failover": failover,
        },
    )
    assert response.status_code == 201, response.text
    assert key not in response.text
    assert response.json()["enabled"] is False
    return response.json()["id"]


def enable(client: TestClient, account: str) -> httpx.Response:
    return client.patch(f"{API}/accounts/{account}", headers=AUTH, json={"enabled": True})


def success() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"text": '{"result": 1}'}]}}],
            "usageMetadata": {
                "promptTokenCount": 20,
                "cachedContentTokenCount": 0,
                "candidatesTokenCount": 5,
                "thoughtsTokenCount": 7,
                "totalTokenCount": 32,
            },
        },
    )


def test_adapter_flag_and_dst() -> None:
    assert isinstance(get_model_adapter(Settings()), DeterministicDemoAdapter)
    assert isinstance(
        get_model_adapter(Settings(gemini_gateway_enabled=True)), ManagedGeminiAdapter
    )
    stamp = datetime(2026, 3, 8, 13, tzinfo=UTC).timestamp()
    start, end = pacific_window(stamp)
    assert end - start == 23 * 3600


def test_provider_count_preserves_system_and_quota_classification() -> None:
    def fake(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == KEY_A
        assert KEY_A not in str(request.url)
        assert b"systemInstruction" in request.content
        assert (b"generateContentRequest" in request.content) == (
            request.url.path.endswith(":countTokens")
        )
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 123})
        return httpx.Response(
            429,
            headers={"Retry-After": "75"},
            json={
                "error": {
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                            "violations": [
                                {
                                    "quotaId": "GenerateRequestsPerDay",
                                    "quotaDimensions": {"model": FAST},
                                }
                            ],
                        }
                    ]
                }
            },
        )

    with httpx.Client(transport=httpx.MockTransport(fake)) as remote:
        body = provider.generation_payload(FAST, "System", "User")
        assert provider.count_input(remote, KEY_A, FAST, body) == 123
        with pytest.raises(GatewayError, match="QUOTA_DAILY") as error:
            provider.generate(remote, KEY_A, FAST, body)
        assert error.value.retry_after == 75


def test_enrollment_deletion_and_secret_redaction(
    client: TestClient,
    gateway_env: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert client.get(f"{API}/status").status_code == 401
    result = client.post(
        f"{API}/accounts",
        headers=AUTH,
        json={
            "label": "Wrong project",
            "api_key": KEY_A,
            "project": BACKUP,
            "models": [FAST],
        },
    )
    assert result.status_code == 422
    assert result.json()["error"]["details"]["reason"] == "PROJECT_MISMATCH"
    assert KEY_A not in result.text

    account = add(client, PROJECT, KEY_A, [FAST])
    assert enable(client, account).status_code == 409
    assert quota(client, PROJECT, FAST, rpm=21).status_code == 422
    assert quota(client, PROJECT, FAST).status_code == 200
    assert enable(client, account).status_code == 200
    store = GeminiStore(gateway_env)
    assert len(store.routes(GeminiTask.STRUCTURED, 1)) == 1
    with get_sessionmaker()() as db:
        row = db.get(GeminiAccount, account)
        assert row is not None and row.ciphertext not in (None, KEY_A)
    assert client.get(f"{API}/status", headers=AUTH).headers["cache-control"] == "no-store"
    assert client.delete(f"{API}/accounts/{account}", headers=AUTH).status_code == 204
    assert store.routes(GeminiTask.STRUCTURED, 1) == []
    with get_sessionmaker()() as db:
        row = db.get(GeminiAccount, account)
        assert row is not None and row.ciphertext is None
    assert KEY_A not in client.get(f"{API}/status", headers=AUTH).text
    assert KEY_A not in caplog.text


def _worker_admit(account: str, barrier: Any) -> tuple[int, bool]:
    task = GeminiTask.STRUCTURED
    store = GeminiStore(get_settings())
    route = next(item for item in store.routes(task, 1) if item.account_id == account)
    barrier.wait(timeout=10)
    attempt = store.enqueue(route, task, 1, 12)
    key, _ = store.try_admit(attempt, route, task, 1)
    return os.getpid(), key is not None


@pytest.mark.parametrize("limiting", ["rpm", "tpm", "rpd"])
def test_project_quota_shared_between_worker_processes(
    client: TestClient,
    gateway_env: Settings,
    limiting: str,
) -> None:
    accounts = [add(client, PROJECT, key, [FAST]) for key in (KEY_A, KEY_B)]
    assert quota(client, PROJECT, FAST, **{limiting: 20 if limiting == "tpm" else 1}).is_success
    assert all(enable(client, account).is_success for account in accounts)
    context = multiprocessing.get_context("spawn")
    with (
        context.Manager() as manager,
        ProcessPoolExecutor(max_workers=2, mp_context=context) as pool,
    ):
        barrier = manager.Barrier(2)
        attempts = [pool.submit(_worker_admit, account, barrier) for account in accounts]
        outcomes = [attempt.result(timeout=15) for attempt in attempts]
    assert len({pid for pid, _ in outcomes}) == 2
    assert sorted(admitted for _, admitted in outcomes) == [False, True]
    limits = client.get(f"{API}/status", headers=AUTH).json()["models"]
    assert len(limits) == 1
    assert (limits[0]["rpm"], limits[0]["tpm_reserved"], limits[0]["rpd"]) == (1, 12, 1)


def test_disabled_key_is_rechecked_after_enqueue(
    client: TestClient,
    gateway_env: Settings,
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success and enable(client, account).is_success
    task = GeminiTask.STRUCTURED
    store = GeminiStore(gateway_env)
    route = store.routes(task, 1)[0]
    attempt = store.enqueue(route, task, 1, 12)
    assert client.patch(
        f"{API}/accounts/{account}", headers=AUTH, json={"enabled": False}
    ).is_success
    with pytest.raises(GatewayError, match="KEY_REJECTED"):
        store.try_admit(attempt, route, task, 1)


@pytest.mark.parametrize("status, expected", [(503, "SUCCESS"), (429, "QUOTA_PROJECT")])
def test_only_service_failure_uses_authorized_backup(
    client: TestClient,
    gateway_env: Settings,
    status: int,
    expected: str,
) -> None:
    primary = add(client, PROJECT, KEY_A, [FAST])
    backup = add(client, BACKUP, KEY_C, [FAST], failover=True)
    assert quota(client, PROJECT, FAST).is_success
    assert quota(client, BACKUP, FAST).is_success
    assert enable(client, primary).is_success and enable(client, backup).is_success
    sent = []

    def fake(request: httpx.Request) -> httpx.Response:
        key = request.headers["x-goog-api-key"]
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 20})
        sent.append(key)
        return httpx.Response(status) if key == KEY_A else success()

    with httpx.Client(transport=httpx.MockTransport(fake)) as remote:
        gateway = GeminiGateway(gateway_env, remote)
        if expected == "SUCCESS":
            result = gateway.run(GeminiTask.STRUCTURED, 1, "System", "Prompt")
            assert result.route.project == BACKUP
            assert sent == [KEY_A, KEY_C]
        else:
            with pytest.raises(GatewayError, match=expected):
                gateway.run(GeminiTask.STRUCTURED, 1, "System", "Prompt")
            with pytest.raises(GatewayError, match=expected):
                gateway.run(GeminiTask.STRUCTURED, 1, "System", "Prompt")
            assert sent == [KEY_A]
    status_rows = client.get(f"{API}/status", headers=AUTH).json()["usage"]
    by_generation = [row for row in status_rows if row["kind"] == "GENERATE"]
    assert sum(row["requests"] for row in by_generation) == len(sent)
    assert sum(row["errors"] for row in by_generation) == 1


def test_parallel_model_routes_and_usage(
    client: TestClient,
    gateway_env: Settings,
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST, STRONG])
    assert quota(client, PROJECT, FAST).is_success
    assert quota(client, PROJECT, STRONG, input_rate="1.2").is_success
    assert enable(client, account).is_success
    concurrent = threading.Barrier(2, timeout=4)

    def fake(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 20})
        concurrent.wait()
        return success()

    with httpx.Client(transport=httpx.MockTransport(fake)) as remote:
        adapter = ManagedGeminiAdapter(gateway_env, remote)
        results = adapter.generate_independent(
            [
                (GeminiTask.ROLE_SYNTHESIS, 1, "System", "Prompt A"),
                (GeminiTask.CORRELATION, 2, "System", "Prompt B"),
            ],
            project=PROJECT,
        )
        assert [row.model_name for row in results] == [FAST, STRONG]
    with get_sessionmaker()() as db:
        rows = db.scalars(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE")).all()
        assert len(rows) == 2
        assert all(row.thinking_tokens == 7 and row.paid_estimate_usd is not None for row in rows)
    dashboard = client.get(f"{API}/status", headers=AUTH).json()
    assert sum(row["rpd"] for row in dashboard["models"]) == 2
    assert dashboard["actual_billing"] == []
    current_month = datetime.now(UTC).date().replace(day=1)
    ledger = client.put(
        f"{API}/projects/{PROJECT}/billing/{current_month}",
        headers=AUTH,
        json={
            "net_cost": "1.25",
            "currency": "USD",
            "evidence_ref": "fixture/billing",
        },
    )
    assert ledger.is_success
    billed = client.get(f"{API}/status", headers=AUTH).json()["actual_billing"][0]
    assert billed["net_cost"] == "1.250000" and billed["source"] == "OPERATOR_CLOUD_BILLING"


def test_cached_and_thinking_usage_cost() -> None:
    route = Route("id", PROJECT, FAST, False, Decimal("1.0"), Decimal("0.1"), Decimal("5.0"))
    assert Usage(input=100, cached=30, output=10, thinking=20).estimate(route) == Decimal(
        "0.000223"
    )
    assert Usage(input=100).estimate(route) is None


def test_stale_quota_rejected_and_catalog_failure_does_not_enable(
    client: TestClient,
    gateway_env: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST])
    stale = (datetime.now(UTC) - timedelta(days=8)).isoformat()
    assert quota(client, PROJECT, FAST, observed_at=stale).status_code == 422
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success

    def reject(*_args: object) -> None:
        raise GatewayError("MODEL_UNAVAILABLE", 404)

    monkeypatch.setattr(provider, "check_models", reject)
    assert client.post(f"{API}/accounts/{account}/health", headers=AUTH, json={}).status_code == 422
    assert GeminiStore(gateway_env).routes(GeminiTask.STRUCTURED, 1) == []
    assert enable(client, account).status_code == 409


def test_routing_can_choose_a_model_with_available_capacity(
    client: TestClient,
    gateway_env: Settings,
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST, STRONG])
    assert quota(client, PROJECT, FAST, rpd=1).is_success
    assert quota(client, PROJECT, STRONG, input_rate="1.2").is_success
    assert enable(client, account).is_success
    store = GeminiStore(gateway_env)
    task = GeminiTask.STRUCTURED
    route = store.routes(task, 1)[0]
    assert route.model == FAST
    attempt = store.enqueue(route, task, 1, 12)
    assert store.try_admit(attempt, route, task, 1)[0] is not None
    store.dispatch(route, attempt, task, 1)
    store.finish(route, attempt)
    after = store.routes(task, 1)
    assert after[0].project == PROJECT and after[0].model == STRONG


def test_selected_account_probe_respects_quota(
    client: TestClient,
    gateway_env: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST])
    path = f"{API}/accounts/{account}/probe/{FAST}"
    assert client.post(path, headers=AUTH).status_code == 409
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success

    seen: list[str] = []

    def count(_client: httpx.Client, key: str, *_args: Any, **_kwargs: Any) -> int:
        seen.append(key)
        return 20

    def generate(
        _client: httpx.Client, key: str, *_args: Any, **_kwargs: Any
    ) -> provider.Generation:
        seen.append(key)
        return provider.Generation('{"ok":true}', Usage(input=20, output=4, total=24))

    monkeypatch.setattr(provider, "count_input", count)
    monkeypatch.setattr(provider, "generate", generate)
    result = client.post(path, headers=AUTH)
    assert result.status_code == 200 and result.json()["total_tokens"] == 24
    assert seen == [KEY_A, KEY_A]
    assert KEY_A not in result.text


def test_env_pool_requires_no_adc_and_reports_shared_local_limits(
    client: TestClient,
    gateway_env: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    managed = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, managed).is_success

    def no_lookup(*_args: Any) -> None:
        pytest.fail("Local environment enrollment should not call project lookup")

    monkeypatch.setattr(provider, "project_for_key", no_lookup)
    monkeypatch.setenv("GEMINI_GATEWAY_ENV_POOL", "true")
    monkeypatch.setenv("MODEL_NAME", FAST)
    monkeypatch.setenv("MODEL_API_KEY", KEY_B)
    get_settings.cache_clear()
    local = get_settings()
    result = enroll_env_pool(local, [(1, KEY_A), (2, KEY_B), (3, KEY_C), (4, KEY_A)])
    assert result["enabled_accounts"] == 3
    assert result["provider_quota_verified"] is False
    assert result["slots"][-1] == {"slot": 4, "state": "DUPLICATE"}

    routes = GeminiStore(local).routes(GeminiTask.STRUCTURED, 1)
    assert len(routes) == 3 and {route.project for route in routes} == {ENV_SHARED_PROJECT}
    assert GeminiStore(local).count_lease(routes[0], GeminiTask.STRUCTURED, 1)[1] == KEY_B
    monitoring = client.get(f"{API}/status", headers=AUTH).json()
    limits = next(row for row in monitoring["models"] if row["project"] == ENV_SHARED_PROJECT)
    assert limits["quota_state"] == "LOCAL_CAP"
    assert limits["provider_rpm"] is None and limits["provider_tpm"] is None
    assert all(
        row["project_verified"] is False
        for row in monitoring["accounts"]
        if row["project"] == ENV_SHARED_PROJECT
    )
    account = routes[0].account_id
    assert client.post(f"{API}/accounts/{account}/health", headers=AUTH, json={}).is_success
    disabled = client.patch(f"{API}/accounts/{account}", headers=AUTH, json={"enabled": False})
    assert disabled.is_success
    again = enroll_env_pool(local, [(1, KEY_A), (2, KEY_B), (3, KEY_C)])
    assert again["enabled_accounts"] == 2
    assert [r.project for r in GeminiStore(gateway_env).routes(GeminiTask.STRUCTURED, 1)] == [
        PROJECT
    ]


@pytest.mark.parametrize("status", [401, 429])
def test_env_pool_switches_keys_only_for_eligible_failures(
    gateway_env: Settings,
    status: int,
) -> None:
    local = gateway_env.model_copy(update={"gemini_gateway_env_pool": True, "model_name": FAST})
    assert enroll_env_pool(local, [(1, KEY_A), (2, KEY_B), (3, KEY_C)])["ready"]
    sends = []

    def dispatch(request: httpx.Request) -> httpx.Response:
        credential = request.headers["x-goog-api-key"]
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 20})
        sends.append(credential != KEY_A)
        return httpx.Response(status) if credential == KEY_A else success()

    with httpx.Client(transport=httpx.MockTransport(dispatch)) as remote:
        gateway = GeminiGateway(local, remote)
        if status == 429:
            for _ in range(2):
                with pytest.raises(GatewayError, match="QUOTA_PROJECT"):
                    gateway.run(GeminiTask.STRUCTURED, 1, "System", "Message")
            assert sends == [False]
        else:
            assert gateway.run(GeminiTask.STRUCTURED, 1, "System", "Message").attempts == 2
            assert sends == [False, True]
