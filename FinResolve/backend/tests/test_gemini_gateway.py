"""Regression tests for the gateway. The provider boundary is replaced explicitly."""

from __future__ import annotations

import json
import multiprocessing
import os
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.ai_core import gemini_provider as provider
from app.ai_core.gemini_env_pool import enroll as enroll_env_pool
from app.ai_core.gemini_env_pool import sync_projects
from app.ai_core.gemini_gateway import GeminiGateway, ManagedGeminiAdapter
from app.ai_core.gemini_routing import RoutingWorkload
from app.ai_core.gemini_store import ENV_SHARED_PROJECT, GeminiStore, pacific_window
from app.ai_core.gemini_types import GatewayError, GeminiTask, Route, Usage
from app.ai_core.model_adapter import DeterministicDemoAdapter, get_model_adapter
from app.ai_core.telemetry import BudgetExhaustedError
from app.core.config import GeminiRoutingEvidence, Settings, get_settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiAttempt
from app.supervisor.service import session_budget_context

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
    monkeypatch.setenv(
        "GEMINI_GATEWAY_PROJECT_POLICIES",
        json.dumps(
            {
                project: {
                    "billing": "PAID_APPROVED",
                    "models": [FAST, STRONG],
                    "evidence_ref": "offline-test-transport",
                    "max_output_exposure_tokens": 4096,
                }
                for project in (PROJECT, BACKUP)
            }
        ),
    )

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
            "project_binding": "GOOGLE_IAM",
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


KEY_ONLY_MODEL = "gemini-3.1-flash-lite"
KEY_ONLY_BACKUP = "gemini-3.5-flash-lite"


@pytest.mark.parametrize("first_status", [401, 403, 429, 503])
def test_key_only_pool_switches_only_for_invalid_credentials(
    gateway_env: Settings, first_status: int
) -> None:
    settings = gateway_env.model_copy(
        update={"gemini_gateway_key_only": True, "model_max_retries": 0}
    )
    sent = []
    fetched = []
    models_sent = []

    def transport(request: httpx.Request) -> httpx.Response:
        key = request.headers["x-goog-api-key"]
        if request.method == "GET":
            fetched.append(key)
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": f"models/{model}",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                        for model in (KEY_ONLY_MODEL, KEY_ONLY_BACKUP)
                    ]
                },
            )
        assert request.url.path.endswith(":generateContent")
        sent.append(key)
        models_sent.append(request.url.path)
        if key != KEY_A:
            return success()
        if first_status == 429:
            return httpx.Response(
                429,
                json={
                    "error": {
                        "details": [
                            {"violations": [{"quotaDimensions": {"model": KEY_ONLY_MODEL}}]}
                        ]
                    }
                },
            )
        return httpx.Response(first_status)

    with httpx.Client(transport=httpx.MockTransport(transport)) as remote:
        assert sync_projects(settings, {1: KEY_A, 2: KEY_B, 12: KEY_A}, remote)["ready"]
        assert sync_projects(settings, {1: KEY_A, 2: KEY_B, 12: KEY_A}, remote)["ready"]
        assert fetched == [KEY_A, KEY_B]
        gateway = GeminiGateway(settings, remote)
        task = GeminiTask.STRUCTURED
        if first_status == 401:
            assert gateway.run(task, 1, "Synthetic test", "Return JSON").attempts == 2
            assert sent == [KEY_A, KEY_B]
            assert gateway.run(task, 1, "Synthetic test", "Return JSON").attempts == 1
            assert sent == [KEY_A, KEY_B, KEY_B]
        else:
            with pytest.raises(GatewayError) as exc:
                gateway.run(task, 1, "Synthetic test", "Return JSON")
            assert exc.value.status == first_status
            if first_status == 503:
                assert sent == [KEY_A, KEY_A]
                assert len(set(models_sent)) == 1
            else:
                assert sent == [KEY_A]
        if first_status == 429:
            with pytest.raises(GatewayError, match="QUOTA"):
                GeminiGateway(settings, remote).run(
                    task, 1, "Synthetic test", "Return JSON", model=KEY_ONLY_BACKUP
                )
            assert sent == [KEY_A]
            sync_projects(settings, {3: KEY_C}, remote)
            assert fetched == [KEY_A, KEY_B]


def test_key_only_rejects_unclassified_data_and_shares_caps_across_models(
    gateway_env: Settings,
) -> None:
    settings = gateway_env.model_copy(
        update={"gemini_gateway_key_only": True, "gemini_gateway_env_rpd": 1}
    )
    sent = []

    def transport(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": f"models/{model}",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                        for model in (KEY_ONLY_MODEL, KEY_ONLY_BACKUP)
                    ]
                },
            )
        sent.append(request.headers["x-goog-api-key"])
        return success()

    with httpx.Client(transport=httpx.MockTransport(transport)) as remote:
        assert sync_projects(settings, {1: KEY_A, 2: KEY_B}, remote)["ready"]
        task_evidence = GeminiRoutingEvidence(
            model=KEY_ONLY_BACKUP,
            task="ROLE_SYNTHESIS",
            difficulty=2,
            samples=10,
            correct=10,
            unsafe=0,
            median_latency_ms=100,
            evidence_ref="test/key-only-scoring",
        )
        adaptive = settings.model_copy(update={"gemini_routing_evidence": [task_evidence]})
        routes = GeminiStore(adaptive).routes(
            GeminiTask.ROLE_SYNTHESIS, 2, workload=RoutingWorkload(2, 256, 1024, False)
        )
        assert routes[0].model == KEY_ONLY_BACKUP
        unsafe = settings.model_copy(update={"gemini_gateway_data_class": "UNCLASSIFIED"})
        with pytest.raises(GatewayError, match="PAYLOAD_CLASS_NOT_APPROVED"):
            GeminiGateway(unsafe, remote).run(GeminiTask.STRUCTURED, 1, "Test", "Return JSON")
        first = GeminiGateway(settings, remote).run(
            GeminiTask.STRUCTURED, 1, "Synthetic test", "Return JSON"
        )
        assert first.route.model == KEY_ONLY_MODEL
        with pytest.raises(GatewayError, match="QUEUE_TIMEOUT"):
            GeminiGateway(settings, remote).run(
                GeminiTask.STRUCTURED, 1, "Synthetic test", "Return JSON", model=KEY_ONLY_BACKUP
            )
        assert sent == [KEY_A]
        sync_projects(settings, {2: KEY_B}, remote)
        remaining = {r.account_id for r in GeminiStore(settings).routes(GeminiTask.STRUCTURED, 1)}
        assert len(remaining) == 1 and first.route.account_id not in remaining


def test_manual_env_key_slots_share_named_project_without_iam(
    client: TestClient, gateway_env: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = "finresolve-manual-project-test"
    gateway_env.gemini_gateway_project_policies[project] = (
        gateway_env.gemini_gateway_project_policies[PROJECT]
    )
    monkeypatch.setattr(gateway_env, "gemini_gateway_env_pool", True)
    monkeypatch.setattr(gateway_env, "gemini_gateway_count_strategy", "LOCAL_BOUND")
    monkeypatch.setenv("GEMINI_API_KEY_12", KEY_A)
    monkeypatch.setenv("GEMINI_API_KEY_11", KEY_B)

    def unexpected_lookup(_key: str) -> tuple[str, str]:
        pytest.fail("Manual enrollment and health must not look up the project")

    monkeypatch.setattr(provider, "project_for_key", unexpected_lookup)
    accounts = []
    for slot in (11, 12):
        payload = {
            "label": f"Manual slot {slot}",
            "env_key_slot": slot,
            "project": project,
            "models": [FAST],
        }
        created = client.post(f"{API}/accounts", headers=AUTH, json=payload)
        assert created.status_code == 201, created.text
        assert KEY_A not in created.text and KEY_B not in created.text
        account = created.json()
        assert account["project_binding"] == "MANUAL" and account["project_verified"] is False
        accounts.append(account["id"])
        assert enable(client, account["id"]).status_code == 409
        checked = client.post(f"{API}/accounts/{account['id']}/health", headers=AUTH, json={})
        assert checked.is_success
    declared = quota(
        client, project, FAST, provider_rpm=None, provider_tpm=None, provider_rpd=None, rpd=2
    )
    assert declared.is_success and declared.json()["quota_source"] == "OPERATOR_DECLARED"
    for account in accounts:
        assert enable(client, account).is_success

    concurrent = threading.Barrier(2, timeout=8)

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith(":generateContent")
        concurrent.wait()
        return success()

    def invoke(account: str) -> str:
        with httpx.Client(transport=httpx.MockTransport(respond)) as remote:
            return (
                GeminiGateway(gateway_env, remote)
                .run(GeminiTask.STRUCTURED, 1, "S", "U", account_id=account, dynamic_routing=True)
                .route.project
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(invoke, accounts)) == {project}

    dashboard = client.get(f"{API}/status", headers=AUTH).json()
    assert {11, 12} <= set(dashboard["configured_key_slots"])
    limits = next(row for row in dashboard["models"] if row["project"] == project)
    assert (limits["rpd"], limits["rpd_limit"], limits["quota_state"]) == (
        2,
        2,
        "OPERATOR_DECLARED",
    )
    aggregate = next(
        row
        for row in dashboard["project_usage"]
        if row["project"] == project and row["model"] == FAST and row["kind"] == "GENERATE"
    )
    assert (
        aggregate["requests"],
        aggregate["input_tokens"],
        aggregate["output_tokens"],
        aggregate["thinking_tokens"],
        aggregate["priced_requests"],
    ) == (2, 40, 10, 14, 2)
    assert KEY_A not in json.dumps(dashboard) and KEY_B not in json.dumps(dashboard)


def test_manual_duplicate_key_keeps_its_project_even_after_remove(
    client: TestClient, gateway_env: Settings
) -> None:
    body = {
        "label": "Manual key",
        "api_key": KEY_A,
        "project": "manual-project-a",
        "models": [FAST],
    }
    first = client.post(f"{API}/accounts", headers=AUTH, json=body)
    assert first.status_code == 201
    account_id = first.json()["id"]
    assert client.delete(f"{API}/accounts/{account_id}", headers=AUTH).status_code == 204
    duplicate = client.post(
        f"{API}/accounts", headers=AUTH, json={**body, "project": "manual-project-b"}
    )
    assert duplicate.status_code == 409 and KEY_A not in duplicate.text
    renewed = client.post(f"{API}/accounts", headers=AUTH, json=body)
    assert renewed.status_code == 201 and renewed.json()["id"] == account_id


def test_dynamic_routes_use_scored_task_evidence_and_catalog(
    client: TestClient, gateway_env: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST, STRONG])
    assert quota(client, PROJECT, FAST).is_success
    assert quota(client, PROJECT, STRONG, input_rate="1.2").is_success
    assert enable(client, account).is_success

    def page(_client: httpx.Client, _key: str, token: str | None) -> tuple[dict, str | None]:
        if token is None:
            return {FAST: {"methods": ["generateContent", "countTokens"]}}, "page-two"
        return {
            STRONG: {"methods": ["generateContent", "countTokens"], "output_limit": 4096},
            "gemini-extra": {"methods": ["generateContent", "countTokens"]},
        }, None

    monkeypatch.setattr(provider, "catalog_page", page)
    discovered = client.post(
        f"{API}/accounts/{account}/health", headers=AUTH, json={"discover": True}
    )
    assert discovered.is_success, discovered.text
    assert set(discovered.json()["model_catalog"]) == {FAST, STRONG, "gemini-extra"}
    assert set(discovered.json()["models"]) == {FAST, STRONG}
    checked = client.post(f"{API}/accounts/{account}/health", headers=AUTH, json={})
    assert checked.json()["model_catalog"] == discovered.json()["model_catalog"]
    evidence = [
        GeminiRoutingEvidence(
            model=model,
            task="ROLE_SYNTHESIS",
            difficulty=1,
            samples=10,
            correct=correct,
            unsafe=0,
            median_latency_ms=latency,
            evidence_ref="test/scoring",
        )
        for model, correct, latency in ((FAST, 4, 900), (STRONG, 10, 100))
    ]
    settings = gateway_env.model_copy(
        update={
            "gemini_dynamic_routing_enabled": True,
            "gemini_routing_evidence": evidence,
        }
    )

    def respond(req: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(200, json={"totalTokens": 20})
            if req.url.path.endswith(":countTokens")
            else success()
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as remote:
        gateway = GeminiGateway(settings, remote)
        assert gateway.run(GeminiTask.ROLE_SYNTHESIS, 1, "S", "U").route.model == STRONG
        assert (
            gateway.run(GeminiTask.ROLE_SYNTHESIS, 1, "S", "U", dynamic_routing=False).route.model
            == FAST
        )
        assert gateway.run(GeminiTask.PLANNER, 1, "S", "U").route.model == FAST
        with get_sessionmaker().begin() as db:
            db.get(GeminiAccount, account).model_catalog = {
                FAST: {"methods": ["generateContent", "countTokens"]},
                STRONG: {"methods": ["generateContent", "countTokens"], "output_limit": 16},
            }
        assert gateway.run(GeminiTask.ROLE_SYNTHESIS, 1, "S", "U").route.model == FAST
    dashboard = client.get(f"{API}/status", headers=AUTH).json()
    assert sum(row["requests"] for row in dashboard["task_usage"]) == 4
    assert sum(row["thinking_tokens"] for row in dashboard["task_usage"]) == 28


def test_runtime_latency_by_task_affects_dynamic_order(
    client: TestClient, gateway_env: Settings
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST, STRONG])
    assert quota(client, PROJECT, FAST).is_success
    assert quota(client, PROJECT, STRONG, input_rate="1.2").is_success
    assert enable(client, account).is_success
    now = time.time()
    with get_sessionmaker().begin() as db:
        for model, latency in ((FAST, 6000), (STRONG, 600)):
            db.add_all(
                GeminiAttempt(
                    id=str(uuid4()),
                    account_id=account,
                    project=PROJECT,
                    model=model,
                    task=GeminiTask.STRUCTURED.value,
                    kind="GENERATE",
                    status="SUCCESS",
                    started_at=now,
                    queued_at=now,
                    deadline=now,
                    reserved_input=20,
                    latency_ms=latency,
                    outcome_metadata={"difficulty": 1},
                )
                for _ in range(5)
            )
    store = GeminiStore(gateway_env)
    workload = RoutingWorkload(1, 100, 128, False)
    assert store.routes(GeminiTask.STRUCTURED, 1, workload=workload)[0].model == STRONG
    assert store.routes(GeminiTask.ROLE_SYNTHESIS, 1, workload=workload)[0].model == FAST


def test_dynamic_quota_429_does_not_change_key_or_project(
    client: TestClient, gateway_env: Settings
) -> None:
    for project, key, failover in (
        (PROJECT, KEY_A, False),
        (PROJECT, KEY_B, True),
        (BACKUP, KEY_C, True),
    ):
        account = add(client, project, key, [FAST], failover=failover)
        assert quota(client, project, FAST).is_success
        assert enable(client, account).is_success
    seen = []

    def reject(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers["x-goog-api-key"])
        return httpx.Response(429)

    settings = gateway_env.model_copy(
        update={
            "gemini_dynamic_routing_enabled": True,
            "gemini_gateway_count_strategy": "LOCAL_BOUND",
        }
    )
    with httpx.Client(transport=httpx.MockTransport(reject)) as remote:
        with pytest.raises(GatewayError, match="QUOTA_PROJECT"):
            GeminiGateway(settings, remote).run(GeminiTask.STRUCTURED, 1, "S", "U")
    assert seen == [KEY_A]


@pytest.mark.parametrize("limit", ["token", "cost"])
def test_case_budget_is_shared_across_contexts(
    client: TestClient,
    gateway_env: Settings,
    active_session: dict,
    limit: str,
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success
    case = client.post(
        "/api/v1/cases",
        headers={"X-Demo-Session": active_session["token"]},
        json={"type": "PAYMENT_DISPUTE", "text": "Synthetic case budget integration."},
    )
    assert case.status_code == 201
    case_id = case.json()["id"]
    case_limit = (
        {"gemini_budget_case_tokens": 6000}
        if limit == "token"
        else {"gemini_budget_case_usd": Decimal("0.015")}
    )
    settings = gateway_env.model_copy(
        update={
            "gemini_dynamic_routing_enabled": limit == "token",
            "gemini_gateway_count_strategy": "LOCAL_BOUND",
            **case_limit,
        }
    )
    sent = threading.Event()
    release = threading.Event()

    def hold(_request: httpx.Request) -> httpx.Response:
        sent.set()
        assert release.wait(12)
        return success()

    def invoke(remote: httpx.Client) -> None:
        with session_budget_context(active_session["id"], subject=case_id):
            GeminiGateway(settings, remote).run(GeminiTask.STRUCTURED, 1, "S", "U")

    with httpx.Client(transport=httpx.MockTransport(hold)) as remote:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(invoke, remote)
            try:
                assert sent.wait(8)
                second = executor.submit(invoke, remote)
                with pytest.raises(BudgetExhaustedError, match=f"Case {limit} budget"):
                    second.result(timeout=8)
            finally:
                release.set()
            first.result(timeout=8)
    with get_sessionmaker()() as db:
        attempts = db.scalars(
            select(GeminiAttempt).where(
                GeminiAttempt.status == "SUCCESS", GeminiAttempt.kind == "GENERATE"
            )
        ).all()
    assert [row.budget_case_id for row in attempts] == [case_id]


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
            "project_binding": "GOOGLE_IAM",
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


def test_env_pool_cannot_authorize_inference_without_verified_entitlement(gateway_env: Settings):
    local = gateway_env.model_copy(update={"gemini_gateway_env_pool": True, "model_name": FAST})
    assert enroll_env_pool(local, [(1, KEY_A), (2, KEY_B), (3, KEY_C)])["ready"]
    calls = []

    def dispatch(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return success()

    with httpx.Client(transport=httpx.MockTransport(dispatch)) as remote:
        with pytest.raises(GatewayError, match="PROJECT_ENTITLEMENT_UNKNOWN"):
            GeminiGateway(local, remote).run(GeminiTask.STRUCTURED, 1, "System", "Message")
    assert calls == []


@pytest.mark.parametrize("count_strategy", ["LOCAL_BOUND", "PROVIDER_COUNT"])
def test_profile_bound_and_count_use_identical_payload(
    client: TestClient, gateway_env: Settings, count_strategy: str
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success
    cfg = gateway_env.model_copy(update={"gemini_gateway_count_strategy": count_strategy})
    wire: dict[str, Any] = {}

    def call(request):
        wire[request.url.path.rsplit(":", 1)[1]] = json.loads(request.content)
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 43})
        return success()

    with httpx.Client(transport=httpx.MockTransport(call)) as remote:
        GeminiGateway(cfg, remote).run(GeminiTask.STRUCTURED, 1, "Synthetic", "Question")
    sent = wire["generateContent"]
    assert sent["generationConfig"]["maxOutputTokens"] == 1024
    count = wire.get("countTokens")
    if count_strategy == "PROVIDER_COUNT":
        assert count == {"generateContentRequest": {"model": f"models/{FAST}", **sent}}
    else:
        assert count is None
    with get_sessionmaker()() as db:
        attempts = db.scalars(
            select(GeminiAttempt).where(GeminiAttempt.kind.in_(("COUNT", "GENERATE")))
        ).all()
        assert len(attempts) == (2 if count else 1)
        assert len({row.logical_turn_id for row in attempts}) == 1
        generation = next(row for row in attempts if row.kind == "GENERATE")
        assert generation.reserved_output == 4096
        if count:
            metering = next(row for row in attempts if row.kind == "COUNT")
            assert metering.input_tokens == 43 and metering.accounted_input == 0


def test_denial_precedes_count_and_generation(client: TestClient, gateway_env: Settings) -> None:
    from app.ai_core.telemetry import BudgetExhaustedError

    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success

    def forbidden(_request):
        pytest.fail("Denied request reached provider transport")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as remote:
        base = GeminiGateway(gateway_env, remote)
        with pytest.raises(GatewayError, match="PAYLOAD_CLASS_NOT_APPROVED"):
            base.run(GeminiTask.PLANNER, 1, "system", "authorization: fixture-secret")
        with pytest.raises(GatewayError, match="UNSUPPORTED_PROFILE"):
            base.run(GeminiTask.PLANNER, 4, "system", "ordinary")
        cfg = gateway_env.model_copy(update={"gemini_budget_global_generations": 0})
        with pytest.raises(BudgetExhaustedError):
            GeminiGateway(cfg, remote).run(GeminiTask.PLANNER, 1, "system", "ordinary")
        cfg = gateway_env.model_copy(update={"gemini_gateway_project_policies": {}})
        with pytest.raises(GatewayError, match="PROJECT_ENTITLEMENT_UNKNOWN"):
            GeminiGateway(cfg, remote).run(GeminiTask.PLANNER, 1, "system", "ordinary")


def test_queue_reserves_interactive_slot_and_ages_older_work(
    client: TestClient, gateway_env: Settings
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success
    store = GeminiStore(gateway_env.model_copy(update={"gemini_gateway_queue_size": 2}))
    route = store.routes(GeminiTask.CORRELATION, 1)[0]
    lower = store.enqueue(route, GeminiTask.CORRELATION, 1, 100)
    with pytest.raises(GatewayError, match="QUEUE_FULL"):
        store.enqueue(route, GeminiTask.CORRELATION, 1, 100)
    planner = store.enqueue(route, GeminiTask.PLANNER, 1, 100)
    assert store.try_admit(lower, route, GeminiTask.CORRELATION, 1)[0] is None
    with get_sessionmaker().begin() as db:
        db.get(GeminiAttempt, lower).queued_at -= 60
    assert store.try_admit(planner, route, GeminiTask.PLANNER, 1)[0] is None
    assert store.try_admit(lower, route, GeminiTask.CORRELATION, 1)[0] is not None


def test_late_reply_is_settled_without_returning_decision(
    client: TestClient, gateway_env: Settings
) -> None:
    import time

    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success and enable(client, account).is_success
    cfg = gateway_env.model_copy(update={"gemini_gateway_count_strategy": "LOCAL_BOUND"})
    seen = []

    def slow(request):
        seen.append(request.method)
        time.sleep(0.8)
        return success()

    with httpx.Client(transport=httpx.MockTransport(slow)) as remote:
        with pytest.raises(GatewayError, match="GATEWAY_DEADLINE"):
            GeminiGateway(cfg, remote).run(
                GeminiTask.PLANNER, 1, "Synthetic", "Question", timeout_seconds=0.7
            )
    assert seen == ["POST"]
    with get_sessionmaker()() as db:
        row = db.scalar(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE"))
        assert row.total_tokens == 32 and row.paid_estimate_usd is not None


def test_deep_profile_requires_matching_quota_and_model(
    client: TestClient, gateway_env: Settings
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST, STRONG])
    assert quota(client, PROJECT, FAST).is_success
    assert quota(client, PROJECT, STRONG, max_difficulty=3).is_success
    assert enable(client, account).is_success
    cfg = gateway_env.model_copy(update={"gemini_gateway_count_strategy": "LOCAL_BOUND"})
    requests = []

    def synthetic(request):
        requests.append((request.url.path, json.loads(request.content)))
        return success()

    with httpx.Client(transport=httpx.MockTransport(synthetic)) as remote:
        result = GeminiGateway(cfg, remote).run(GeminiTask.CORRELATION, 3, "Synthetic", "Question")
    assert result.route.model == STRONG and len(requests) == 1
    assert requests[0][1]["generationConfig"]["maxOutputTokens"] == 3072


def test_managed_registry_honors_parent_deadline(client: TestClient, gateway_env: Settings) -> None:
    import time

    from app.ai_core.agents.registry import build_default_agent_registry
    from app.ai_core.telemetry import investigation_deadline_scope

    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success

    def forbidden(_request):
        pytest.fail("Expired parent reached Gemini transport")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as remote:
        adapter = build_default_agent_registry().resolve_model_adapter(
            "finance_agent", settings=gateway_env, http_client=remote
        )
        assert isinstance(adapter, ManagedGeminiAdapter)
        with investigation_deadline_scope(time.monotonic() - 1):
            with pytest.raises(GatewayError, match="GATEWAY_DEADLINE"):
                adapter.generate_structured_json("Synthetic", "Question", timeout_seconds=20)


def test_legacy_quota_rejection_does_not_rotate(active_session) -> None:
    from app.ai_core.model_adapter import LLMModelAdapter
    from app.supervisor.service import session_budget_context

    calls = []

    def rejected(request):
        calls.append(request.url.path)
        return httpx.Response(429, headers={"Retry-After": "3"})

    from pydantic import SecretStr

    settings = get_settings().model_copy(
        update={
            "model_provider": "gemini",
            "model_name": "gemini-3.6-flash",
            "model_fallback_name": "gemini-fixture-fallback",
            "model_api_key": SecretStr("synthetic-fixture"),
        }
    )
    with httpx.Client(transport=httpx.MockTransport(rejected)) as remote:
        with session_budget_context(active_session["id"]):
            with pytest.raises(GatewayError, match="QUOTA_PROJECT"):
                LLMModelAdapter(settings, remote).generate_structured_json("Synthetic", "Question")
    assert len(calls) == 1 and "gemini-3.6-flash" in calls[0]


def test_paid_route_without_dated_or_approved_price_stops_before_count(
    client: TestClient, gateway_env: Settings
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST, input_rate=None, output_rate=None).is_success
    assert enable(client, account).is_success

    def forbidden(_request):
        pytest.fail("Unknown paid price reached provider transport")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as remote:
        with pytest.raises(GatewayError, match="PRICE_UNAVAILABLE"):
            GeminiGateway(gateway_env, remote).run(GeminiTask.STRUCTURED, 1, "Synthetic", "Fixture")


@pytest.mark.parametrize("status", [401, 403, None])
def test_key_rejection_and_tls_failure_fail_closed(
    client: TestClient, gateway_env: Settings, status: int | None
) -> None:
    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success
    cfg = gateway_env.model_copy(update={"gemini_gateway_count_strategy": "LOCAL_BOUND"})
    calls = []

    def response(request):
        calls.append(request.method)
        if status is None:
            raise httpx.ConnectError("synthetic certificate verification failed", request=request)
        return httpx.Response(status, json={"error": {"message": KEY_A}})

    with httpx.Client(transport=httpx.MockTransport(response)) as remote:
        with pytest.raises(
            GatewayError, match="KEY_REJECTED" if status else "PROVIDER_UNAVAILABLE"
        ) as error:
            GeminiGateway(cfg, remote).run(GeminiTask.STRUCTURED, 1, "Synthetic", "Fixture")
    assert calls == ["POST"] and KEY_A not in str(error.value)
    with get_sessionmaker()() as db:
        row = db.get(GeminiAccount, account)
        assert row.health == ("KEY_REJECTED" if status else "VERIFIED")


def test_reserved_footprint_crosses_pacific_midnight(client, gateway_env):
    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST, rpm=1, rpd=1).is_success
    assert enable(client, account).is_success
    now = datetime.now(UTC).timestamp()
    _, midnight = pacific_window(now)
    now = midnight - 65
    # Clock is only injected for quota boundaries. Fixture expiry covers the same trace.
    from app.models.gemini import GeminiLimit

    with get_sessionmaker().begin() as db:
        db.get(GeminiLimit, (PROJECT, FAST)).expires_at = midnight + 600
        db.get(GeminiAccount, account).checked_at = now
    store = GeminiStore(
        gateway_env.model_copy(update={"model_timeout_seconds": 120}), clock=lambda: now
    )
    task = GeminiTask.STRUCTURED
    route = store.routes(task, 1)[0]
    first = store.enqueue(route, task, 1, 12)
    assert store.try_admit(first, route, task, 1)[0]
    now = midnight + 1
    second = store.enqueue(route, task, 1, 12)
    assert store.try_admit(second, route, task, 1)[0] is None
    store.dispatch(route, first, task, 1)
    with get_sessionmaker()() as db:
        assert db.get(GeminiAttempt, first).started_at == now
    assert store.try_admit(second, route, task, 1)[0] is None


def _contending_generation(account, sid, barrier, denied):
    from dataclasses import replace

    from app.ai_core.telemetry import (
        BudgetExhaustedError,
        ModelTaskBudget,
        get_execution_context,
        reset_execution_context,
        set_execution_context,
    )
    from app.supervisor.service import session_budget_context

    calls = []

    def wire(request):
        calls.append(request.method)
        assert denied.wait(10), "other process did not reach a bounded denial during transport"
        return success()

    cfg = get_settings().model_copy(update={"gemini_gateway_count_strategy": "LOCAL_BOUND"})
    with (
        httpx.Client(transport=httpx.MockTransport(wire)) as client,
        session_budget_context(
            sid,
            subject="synthetic-shared-incident",
        ),
    ):
        context = get_execution_context()
        handle = set_execution_context(
            replace(
                context,
                task_budget=ModelTaskBudget(account, 1, 4000, 5000, 9000, 1.0),
            )
        )
        try:
            barrier.wait(10)
            GeminiGateway(cfg, client).run(
                GeminiTask.STRUCTURED,
                1,
                "Synthetic",
                "Fixture",
                account_id=account,
            )
        except (GatewayError, BudgetExhaustedError) as exc:
            denied.set()
            return getattr(exc, "code", "BUDGET"), len(calls)
        finally:
            reset_execution_context(handle)
    return "SUCCESS", len(calls)


@pytest.mark.parametrize(("quota_slots", "expected"), [(1, "QUEUE_TIMEOUT"), (2, "BUDGET")])
def test_budget_and_project_race_share_one_transaction(
    client, gateway_env, active_session, quota_slots, expected
):
    from app.supervisor.service import ensure_supervisor_state

    sid = active_session["id"]
    accounts = [add(client, PROJECT, key, [FAST]) for key in (KEY_A, KEY_B)]
    from app.ai_core.gemini_types import task_profile

    profile = task_profile(GeminiTask.STRUCTURED, 1)
    input_bound = provider.local_input_bound(
        provider.generation_payload(FAST, "Synthetic", "Fixture", profile)
    )
    assert quota(
        client, PROJECT, FAST, rpm=quota_slots, rpd=quota_slots, tpm=quota_slots * input_bound
    ).is_success
    assert all(enable(client, account).is_success for account in accounts)
    with get_sessionmaker().begin() as db:
        state = ensure_supervisor_state(db, sid)
        state.llm_budget_calls = 1
    ctx = multiprocessing.get_context("spawn")
    with ctx.Manager() as manager, ProcessPoolExecutor(max_workers=2, mp_context=ctx) as pool:
        barrier, denied = manager.Barrier(2), manager.Event()
        contenders = [
            pool.submit(_contending_generation, account, sid, barrier, denied)
            for account in accounts
        ]
        outcomes = {future.result(timeout=20) for future in contenders}
    assert outcomes == {("SUCCESS", 1), (expected, 0)}
    with get_sessionmaker()() as db:
        attempts = db.scalars(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE")).all()
        assert sorted(row.status for row in attempts) == ["RELEASED_UNSENT", "SUCCESS"]
        rejected = next(row for row in attempts if row.status == "RELEASED_UNSENT")
        assert rejected.started_at is None and rejected.accounted_cost_usd == 0


def test_research_denial_and_app_share_global_admission(client, gateway_env):
    from app.ai_core.telemetry import BudgetExhaustedError
    from app.supervisor.service import session_budget_context

    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success and enable(client, account).is_success
    cfg = gateway_env.model_copy(
        update={
            "gemini_gateway_count_strategy": "LOCAL_BOUND",
            "gemini_budget_global_generations": 1,
            "gemini_gateway_research_enabled": True,
        }
    )
    args = {
        "run_id": "run-synthetic",
        "trial_id": "trial-synthetic",
        "project": PROJECT,
        "system": "Synthetic system",
        "message": "Synthetic trial",
    }
    started, release = threading.Event(), threading.Event()
    calls = []

    def wire(request):
        calls.append(request.method)
        started.set()
        assert release.wait(10)
        return success()

    session = client.post("/api/v1/demo/sessions", json={"seed_fixtures": False})
    assert session.status_code == 201
    with (
        httpx.Client(transport=httpx.MockTransport(wire)) as http,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        gateway = GeminiGateway(cfg, http)
        with pytest.raises(GatewayError, match="RESEARCH_SCOPE_NOT_AUTHORIZED"):
            GeminiGateway(gateway_env, http).run_research(**args)
        future = pool.submit(gateway.run_research, **args)
        try:
            assert started.wait(8)
            with session_budget_context(session.json()["session_id"]):
                with pytest.raises(BudgetExhaustedError):
                    gateway.run(GeminiTask.STRUCTURED, 1, "Synthetic", "App")
        finally:
            release.set()
        assert future.result(timeout=10).generation.usage.total == 32
    assert calls == ["POST"]
    with get_sessionmaker()() as db:
        row = db.scalar(
            select(GeminiAttempt).where(
                GeminiAttempt.status == "SUCCESS", GeminiAttempt.kind == "GENERATE"
            )
        )
        assert (row.budget_subject, row.budget_task_id) == (
            "research:run-synthetic",
            "trial-synthetic",
        )


def test_saturated_permit_does_not_send_second_and_late_usage_is_retained(
    client, gateway_env, monkeypatch
):
    import time

    from app.models.supervisor import LlmConcurrencyLease

    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success and enable(client, account).is_success
    monkeypatch.setenv("MAX_CONCURRENT_LLM_CALLS", "1")
    get_settings.cache_clear()
    cfg = gateway_env.model_copy(update={"gemini_gateway_count_strategy": "LOCAL_BOUND"})
    started, release = threading.Event(), threading.Event()
    calls = []

    def wire(request):
        calls.append(request.method)
        started.set()
        assert release.wait(10)
        return success()

    with (
        httpx.Client(transport=httpx.MockTransport(wire)) as remote,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        gateway = GeminiGateway(cfg, remote)
        deadline = time.monotonic() + 2
        first = pool.submit(
            gateway.run, GeminiTask.STRUCTURED, 1, "Synthetic", "Late", deadline_monotonic=deadline
        )
        try:
            assert started.wait(2)
            with pytest.raises(GatewayError, match="CONCURRENCY_LIMIT"):
                gateway.run(GeminiTask.STRUCTURED, 1, "Synthetic", "Denied", timeout_seconds=3)
            with get_sessionmaker()() as db:
                assert db.scalar(select(func.count(LlmConcurrencyLease.id))) == 1
            time.sleep(max(0, deadline - time.monotonic()) + 0.01)
        finally:
            release.set()
        with pytest.raises(GatewayError, match="GATEWAY_DEADLINE"):
            first.result(timeout=5)
    assert calls == ["POST"]
    with get_sessionmaker()() as db:
        assert db.scalar(select(func.count(LlmConcurrencyLease.id))) == 0
        rows = db.scalars(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE")).all()
        assert {(row.status, row.total_tokens) for row in rows} == {
            ("SUCCESS", 32),
            ("RELEASED_UNSENT", None),
        }


@pytest.mark.parametrize(
    "kind",
    [
        "full",
        "zeros",
        "partial",
        "missing",
        "invalid_json",
        "truncated",
        "timeout",
        "auth",
        "quota",
    ],
)
def test_managed_and_legacy_record_matched_wire_metadata(client, gateway_env, kind):
    from pydantic import SecretStr

    from app.ai_core.model_adapter import LLMModelAdapter
    from app.core.config import GeminiProjectPolicy

    model = "gemini-3.6-flash"
    account = add(client, PROJECT, KEY_A, [model])
    assert quota(client, PROJECT, model, input_rate=None, output_rate=None).is_success
    assert enable(client, account).is_success
    policy = GeminiProjectPolicy(
        billing="FREE_ONLY", models={model}, evidence_ref="fixture/approval"
    )
    cfg = gateway_env.model_copy(
        update={
            "gemini_gateway_count_strategy": "LOCAL_BOUND",
            "gemini_gateway_project_policies": {PROJECT: policy, "legacy-env": policy},
            "model_provider": "gemini",
            "model_name": model,
            "model_api_key": SecretStr("synthetic-separate-legacy-credential"),
            "model_max_retries": 0,
        }
    )
    body = success().json()
    if kind == "zeros":
        body["usageMetadata"] = dict.fromkeys(body["usageMetadata"], 0)
    elif kind == "partial":
        del body["usageMetadata"]["cachedContentTokenCount"]
    elif kind == "missing":
        del body["usageMetadata"]
    elif kind == "invalid_json":
        body["candidates"][0]["content"]["parts"][0]["text"] = "not-json"
    elif kind == "truncated":
        body["candidates"][0]["finishReason"] = "MAX_TOKENS"
    requests = []

    def wire(req):
        requests.append(req.method)
        if kind == "timeout":
            raise httpx.ReadTimeout("wire response was lost", request=req)
        if kind in {"auth", "quota"}:
            return httpx.Response(403 if kind == "auth" else 429)
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(wire)) as http:
        adapters = (LLMModelAdapter(cfg, http), ManagedGeminiAdapter(cfg, http))
        for adapter in adapters:
            if kind in {"full", "zeros", "partial", "missing"}:
                assert adapter.generate_structured_json("Synthetic", "Fixture").data == {
                    "result": 1
                }
            else:
                with pytest.raises((GatewayError, ValueError)):
                    adapter.generate_structured_json("Synthetic", "Fixture")
    assert requests == ["POST", "POST"]
    with get_sessionmaker()() as db:
        rows = db.scalars(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE")).all()
        assert len(rows) == 2
        attrs = (
            "input_tokens",
            "cached_tokens",
            "output_tokens",
            "thinking_tokens",
            "total_tokens",
            "provider_status",
            "paid_estimate_usd",
            "status",
            "error",
        )
        assert tuple(getattr(rows[0], a) for a in attrs) == tuple(
            getattr(rows[1], a) for a in attrs
        )
        fields = ("coverage", "field_presence", "numeric_metadata", "structured_result")
        assert [rows[0].outcome_metadata[k] for k in fields] == [
            rows[1].outcome_metadata[k] for k in fields
        ]


def test_legacy_credential_cannot_split_managed_quota(client, gateway_env):
    import time

    from app.core.config import GeminiProjectPolicy

    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success and enable(client, account).is_success
    cfg = gateway_env.model_copy(
        update={
            "gemini_gateway_project_policies": {
                "legacy-env": GeminiProjectPolicy(
                    billing="FREE_ONLY", models={FAST}, evidence_ref="fixture"
                )
            }
        }
    )
    payload = provider.generation_payload(FAST, "Synthetic", "Fixture")

    def forbidden(_):
        pytest.fail("Managed credential reached legacy transport")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as http:
        with pytest.raises(GatewayError, match="LEGACY_CREDENTIAL_MANAGED"):
            GeminiGateway(cfg).run_legacy_once(
                http,
                KEY_A,
                FAST,
                payload,
                deadline=time.monotonic() + 5,
                logical_turn_id="overlap",
            )
    with get_sessionmaker()() as db:
        row = db.scalar(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE"))
        assert row.status == "RELEASED_UNSENT" and row.started_at is None


def test_quota_and_budget_reservation_roll_back_together(client, gateway_env, monkeypatch):
    from app.ai_core import gemini_budget

    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST, rpm=1).is_success
    assert enable(client, account).is_success
    reserve = gemini_budget.reserve

    def fail_after_reserve(*args, **kwargs):
        reserve(*args, **kwargs)
        raise RuntimeError("fixture failure before combined commit")

    cfg = gateway_env.model_copy(update={"gemini_gateway_count_strategy": "LOCAL_BOUND"})
    calls = []

    def wire(req):
        calls.append(req.method)
        return success()

    with httpx.Client(transport=httpx.MockTransport(wire)) as http:
        gateway = GeminiGateway(cfg, http)
        with monkeypatch.context() as patch:
            patch.setattr(gemini_budget, "reserve", fail_after_reserve)
            with pytest.raises(RuntimeError, match="fixture failure"):
                gateway.run(GeminiTask.STRUCTURED, 1, "Synthetic", "Fixture")
        assert calls == []
        assert (
            gateway.run(GeminiTask.STRUCTURED, 1, "Synthetic", "Fixture").generation.usage.total
            == 32
        )
    assert calls == ["POST"]
    with get_sessionmaker()() as db:
        attempts = db.scalars(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE")).all()
        assert sorted(row.status for row in attempts) == ["RELEASED_UNSENT", "SUCCESS"]
        assert sum(row.started_at is not None for row in attempts) == 1


def test_both_adapters_record_invalid_plan_separately_from_valid_json(
    client, gateway_env, monkeypatch
):
    from pydantic import SecretStr

    from app.ai_core.context import ContextBuilder, InvestigationContext
    from app.ai_core.model_adapter import LLMModelAdapter
    from app.core.config import GeminiProjectPolicy

    model = "gemini-3.6-flash"
    account = add(client, PROJECT, KEY_A, [model])
    assert quota(client, PROJECT, model, input_rate=None, output_rate=None).is_success
    assert enable(client, account).is_success
    policy = GeminiProjectPolicy(billing="FREE_ONLY", models={model}, evidence_ref="fixture")
    cfg = gateway_env.model_copy(
        update={
            "gemini_gateway_count_strategy": "LOCAL_BOUND",
            "gemini_gateway_project_policies": {PROJECT: policy, "legacy-env": policy},
            "model_provider": "gemini",
            "model_name": model,
            "model_api_key": SecretStr("synthetic-other-key"),
        }
    )
    context = InvestigationContext.model_construct(case_id="CASE-FIXTURE", step_number=1)
    monkeypatch.setattr(ContextBuilder, "build_llm_messages", lambda _: ("Synthetic", "Fixture"))
    with httpx.Client(transport=httpx.MockTransport(lambda _: success())) as http:
        for adapter in (LLMModelAdapter(cfg, http), ManagedGeminiAdapter(cfg, http)):
            with pytest.raises((GatewayError, ValueError)):
                adapter.generate_plan(context)
    with get_sessionmaker()() as db:
        rows = db.scalars(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE")).all()
        assert len(rows) == 2
        assert all(row.total_tokens == 32 and row.provider_status == 200 for row in rows)
        assert all(row.outcome_metadata["plan_validation"] == "INVALID_PLAN" for row in rows)
        assert all(row.outcome_metadata["structured_result"] == "JSON_VALID" for row in rows)


def test_newly_managed_key_preserves_legacy_quota_window(client, gateway_env):
    import time

    from app.core.config import GeminiProjectPolicy

    cfg = gateway_env.model_copy(
        update={
            "gemini_gateway_project_policies": {
                **gateway_env.gemini_gateway_project_policies,
                "legacy-env": GeminiProjectPolicy(
                    billing="FREE_ONLY", models={FAST}, evidence_ref="fixture"
                ),
            },
            "gemini_gateway_count_strategy": "LOCAL_BOUND",
        }
    )
    calls = []

    def wire(req):
        calls.append(req.method)
        return success()

    with httpx.Client(transport=httpx.MockTransport(wire)) as http:
        gateway = GeminiGateway(cfg, http)
        gateway.run_legacy_once(
            http,
            KEY_A,
            FAST,
            provider.generation_payload(FAST, "Synthetic", "Fixture"),
            deadline=time.monotonic() + 5,
            logical_turn_id="legacy-before-enrollment",
        )
        account = add(client, PROJECT, KEY_A, [FAST])
        assert quota(client, PROJECT, FAST).is_success and enable(client, account).is_success
        with pytest.raises(GatewayError, match="LEGACY_CREDENTIAL_QUOTA_ACTIVE"):
            gateway.run(GeminiTask.STRUCTURED, 1, "Synthetic", "Fixture")
    assert calls == ["POST"]


def test_dispatch_rechecks_expired_quota_after_reservation(client, gateway_env):
    from app.models.gemini import GeminiLimit

    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success and enable(client, account).is_success
    store = GeminiStore(gateway_env)
    task = GeminiTask.STRUCTURED
    route = store.routes(task, 1)[0]
    attempt = store.enqueue(route, task, 1, 12)
    assert store.try_admit(attempt, route, task, 1)[0]
    with get_sessionmaker().begin() as db:
        db.get(GeminiLimit, (PROJECT, FAST)).expires_at = 1
    with pytest.raises(GatewayError, match="LIMIT_NOT_VERIFIED"):
        store.dispatch(route, attempt, task, 1)
    store.finish(route, attempt, unsent=True)
    with get_sessionmaker()() as db:
        row = db.get(GeminiAttempt, attempt)
        assert row.status == "RELEASED_UNSENT" and row.started_at is None
