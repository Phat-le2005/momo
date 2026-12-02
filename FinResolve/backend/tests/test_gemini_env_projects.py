"""Project-aware environment enrollment uses real PostgreSQL and a fixture transport."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import Response
from pydantic import ValidationError
from sqlalchemy import select

from app.ai_core.gemini_env_pool import environment_keys, sync_projects
from app.ai_core.gemini_gateway import GeminiGateway, pooled_client
from app.ai_core.gemini_store import ENV_DISCOVERY_BINDING, ENV_SHARED_PROJECT
from app.ai_core.gemini_types import GatewayError, GeminiTask
from app.api.v1.gemini_gateway import gateway_status
from app.core.config import Settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiAttempt, GeminiLimit

PROJECT = "env-project-fixture"
MODEL = "gemini-env-fixture"
KEY1 = "synthetic-key-for-env-slot-one"
KEY2 = "synthetic-key-for-env-slot-two"


def test_unmapped_slot_discovers_separately_and_reuses_cache_after_explicit_mapping() -> None:
    mapped, next_project = "profile-reference-check", "profile-slot-promoted"
    other_model = "gemini-catalog-only-fixture"
    keys = {51: "fixture-key-for-reference", 52: "fixture-key-for-catalog-only"}
    with get_sessionmaker().begin() as db:
        db.query(GeminiAccount).filter(GeminiAccount.priority.in_(keys)).delete()
        db.query(GeminiLimit).filter(GeminiLimit.project.in_([mapped, next_project])).delete()
    now = datetime.now(UTC) - timedelta(seconds=1)
    settings_args = {
        "gemini_gateway_enabled": True,
        "gemini_gateway_discover_unmapped": True,
        "gemini_gateway_count_strategy": "LOCAL_BOUND",
        "gemini_gateway_encryption_key": Fernet.generate_key().decode(),
        "gemini_gateway_free_profile": {
            "projects": [mapped, next_project],
            "observed_at": now,
            "evidence_ref": "test/reference-profile",
            "models": {MODEL: {"rpm": 5, "tpm": 6000, "rpd": 1}},
        },
    }
    calls = []

    def catalog(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        credential = request.headers["x-goog-api-key"]
        calls.append(credential)
        models = [MODEL] if credential == keys[51] else [MODEL, other_model]
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": f"models/{name}", "supportedGenerationMethods": ["generateContent"]}
                    for name in models
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(catalog)) as client:
        settings = Settings(**settings_args, gemini_gateway_project_ids={51: mapped})
        status = sync_projects(settings, keys, client)
        assert status["slots"][1]["reference_profile_matches"] == [MODEL]
        assert status["slots"][1]["discovered_models"] == 2 and not status["slots"][1]["enabled"]
        with get_sessionmaker()() as db:
            row = db.scalars(select(GeminiAccount).where(GeminiAccount.priority == 52)).one()
            account_id = row.id
            assert (
                row.project == ENV_SHARED_PROJECT and row.project_binding == ENV_DISCOVERY_BINDING
            )
            assert row.ciphertext is None and other_model in row.model_catalog
            assert db.get(GeminiLimit, (next_project, MODEL)) is None
        assert all(
            slot["catalog_cached"] for slot in sync_projects(settings, keys, client)["slots"]
        )

        settings = Settings(
            **settings_args, gemini_gateway_project_ids={51: mapped, 52: next_project}
        )
        status = sync_projects(settings, keys, client)
        assert status["slots"][1]["enabled"] and status["slots"][1]["catalog_cached"]
        assert (
            GeminiGateway(settings)
            .store.routes(GeminiTask.STRUCTURED, 1, next_project)[0]
            .account_id
            == account_id
        )
        assert not GeminiGateway(settings).store.routes(
            GeminiTask.STRUCTURED, 1, next_project, model=other_model
        )
        assert calls == [keys[51], keys[52]]


def test_free_profile_is_project_scoped_and_overrides_only_selected_models() -> None:
    other = "other-free-project"
    unmapped_profile = "catalog-only-project"
    second_model = "gemini-another-fixture"
    original = datetime(2026, 12, 1, tzinfo=UTC)
    observed = original + timedelta(hours=1)
    settings = Settings(
        gemini_gateway_project_ids={4: PROJECT, 14: other, 17: unmapped_profile, 18: PROJECT},
        gemini_gateway_free_profile={
            "projects": [PROJECT, other],
            "observed_at": original,
            "evidence_ref": "test/shared",
            "models": {
                MODEL: {"rpm": 5, "tpm": 6000, "rpd": 10},
                second_model: {"rpm": 6, "tpm": 7000, "rpd": 20},
            },
        },
        gemini_gateway_free_overrides={
            other: {
                "observed_at": observed,
                "evidence_ref": "test/override",
                "models": {MODEL: {"rpm": 3, "rpd": 2}},
            },
            PROJECT: {
                "observed_at": observed,
                "evidence_ref": "test/exclude",
                "models": {second_model: None},
            },
        },
    )
    primary = settings.env_gemini_projects[PROJECT]
    secondary = settings.env_gemini_projects[other]
    assert primary.slots == (4, 18) and primary.models[MODEL].rpd == 10
    assert primary.quota_evidence(MODEL) == (original, "test/shared")
    assert secondary.models[MODEL].rpd == 2 and secondary.models[MODEL].tpm == 6000
    assert secondary.quota_evidence(MODEL) == (observed, "test/override")
    assert secondary.quota_evidence(second_model) == (original, "test/shared")
    assert not settings.env_gemini_projects[unmapped_profile].models
    assert settings.gemini_gateway_project_policies[PROJECT].models == {MODEL}
    assert settings.gemini_gateway_project_policies[other].billing == "FREE_ONLY"
    assert Settings.model_validate(settings.model_dump()).env_gemini_projects == (
        settings.env_gemini_projects
    )
    with pytest.raises(ValidationError):
        Settings(gemini_gateway_project_ids={4: "0123456789"})


def test_catalog_without_quota_then_admit_two_projects_with_separate_ledgers() -> None:
    first, second = "free-profile-first", "free-profile-second"
    scoped = [first, second]
    with get_sessionmaker().begin() as db:
        db.query(GeminiAttempt).filter(GeminiAttempt.project.in_(scoped)).delete()
        db.query(GeminiAccount).filter(GeminiAccount.project.in_(scoped)).delete()
        db.query(GeminiLimit).filter(GeminiLimit.project.in_(scoped)).delete()
    keys = {14: "fixture-key-for-first-project", 19: "fixture-key-for-second-project"}
    options = {
        "gemini_gateway_enabled": True,
        "gemini_gateway_data_class": "SYNTHETIC",
        "gemini_gateway_count_strategy": "LOCAL_BOUND",
        "gemini_gateway_queue_seconds": 0.05,
        "gemini_gateway_encryption_key": Fernet.generate_key().decode(),
        "gemini_gateway_project_ids": {14: first, 19: second},
    }
    calls = {"GET": 0, "POST": 0}

    def transport(request: httpx.Request) -> httpx.Response:
        calls[request.method] += 1
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": f"models/{MODEL}",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"ok":true}'}]}}],
                "usageMetadata": {
                    "promptTokenCount": 12,
                    "candidatesTokenCount": 3,
                    "totalTokenCount": 15,
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        catalog_only = Settings(**options)
        discovered = sync_projects(catalog_only, keys, client)
        assert discovered["reason"] == "PROJECT_MODEL_QUOTA_OR_CAPABILITY_REQUIRED"
        assert not discovered["ready"]
        assert all(row["state"] == "VERIFIED" and not row["models"] for row in discovered["slots"])
        with pytest.raises(GatewayError, match="NO_VERIFIED_ROUTE"):
            GeminiGateway(catalog_only, client).run(GeminiTask.STRUCTURED, 1, "S", "U")
        assert calls == {"GET": 2, "POST": 0}
        with get_sessionmaker()() as db:
            accounts = db.scalars(
                select(GeminiAccount).where(GeminiAccount.project.in_(scoped))
            ).all()
            assert all(
                MODEL in account.model_catalog and not account.enabled for account in accounts
            )
            assert not db.scalars(select(GeminiLimit).where(GeminiLimit.project.in_(scoped))).all()

        configured = Settings(
            **options,
            gemini_gateway_free_profile={
                "projects": scoped,
                "observed_at": datetime.now(UTC) - timedelta(seconds=1),
                "evidence_ref": "test/shared-limit",
                "models": {MODEL: {"rpm": 5, "tpm": 6000, "rpd": 1}},
            },
        )
        synced = sync_projects(configured, keys, client)
        assert synced["ready"] and all(row["catalog_cached"] for row in synced["slots"])
        gateway = GeminiGateway(configured, client)
        assert gateway.run(GeminiTask.STRUCTURED, 1, "S", "U").route.project == first
        with pytest.raises(GatewayError):
            gateway.run(GeminiTask.STRUCTURED, 1, "S", "U")
        assert calls["POST"] == 1
        assert (
            gateway.run(GeminiTask.STRUCTURED, 1, "S", "U", project=second).route.project == second
        )
        assert calls == {"GET": 2, "POST": 2}
        ready = gateway_status(Response(), 24, configured)
        verified = [row for row in ready["accounts"] if row["project"] in scoped]
        assert len(verified) == 2
        assert all(
            row["catalog_available"] and row["inference_available"] and row["runtime_ready"]
            for row in verified
        )
        locked = configured.model_copy(update={"gemini_gateway_data_class": "UNCLASSIFIED"})
        locked_view = gateway_status(Response(), 24, locked)
        assert all(
            row["runtime_blocker"] == "PAYLOAD_CLASS_NOT_APPROVED"
            for row in locked_view["accounts"]
            if row["project"] in scoped
        )

        expired = Settings(
            **options,
            gemini_gateway_free_profile=configured.gemini_gateway_free_profile,
            gemini_gateway_free_overrides={
                second: {
                    "observed_at": datetime.now(UTC) - timedelta(days=8),
                    "evidence_ref": "test/old-override",
                    "models": {MODEL: {"rpd": 2}},
                }
            },
        )
        refreshed = sync_projects(expired, keys, client)
        assert [row["quota_models"] for row in refreshed["slots"]] == [[MODEL], []]
        assert not GeminiGateway(expired, client).store.routes(GeminiTask.STRUCTURED, 1, second)
        assert calls == {"GET": 2, "POST": 2}


def project_config(*slots: int) -> dict:
    return {
        "slots": slots,
        "billing": "FREE_ONLY",
        "observed_at": datetime.now(UTC) - timedelta(seconds=1),
        "evidence_ref": "test/ai-studio",
        "models": {MODEL: {"rpm": 4, "tpm": 6000, "rpd": 1}},
    }


def gateway_settings() -> Settings:
    return Settings(
        gemini_gateway_enabled=True,
        gemini_gateway_data_class="SYNTHETIC",
        gemini_gateway_count_strategy="LOCAL_BOUND",
        gemini_gateway_queue_seconds=0.05,
        gemini_gateway_encryption_key=Fernet.generate_key().decode(),
        gemini_gateway_projects={PROJECT: project_config(1, 17)},
    )


def test_environment_mapping_validation_and_client_reuse() -> None:
    assert environment_keys({"GEMINI_API_KEY_17": "  x ", "GEMINI_API_KEY_2": ""}) == {17: "x"}
    assert environment_keys(
        {
            "GEMINI_API_KEY_17": "old",
            "GEMINI_API_KEY_2": "legacy",
            "GEMINI_API_KEYS": '{"17":"active","801":"new"}',
        }
    ) == {2: "legacy", 17: "active", 801: "new"}
    with pytest.raises(ValueError, match="must be a JSON map"):
        environment_keys({"GEMINI_API_KEYS": '{"-1":"test"}'})
    assert pooled_client() is pooled_client()
    with pytest.raises(ValidationError, match="only one project"):
        Settings(
            gemini_gateway_projects={PROJECT: project_config(1), "other-project": project_config(1)}
        )
    with pytest.raises(ValidationError):
        Settings(gemini_gateway_projects={"env-shared": project_config(1)})


def test_env_enroll_cache_revocation_and_project_admission() -> None:
    settings = gateway_settings()
    # This suite reuses the fixture database. Commit only the state owned by this test.
    with get_sessionmaker().begin() as db:
        db.query(GeminiAttempt).filter_by(project=PROJECT).delete()
        db.query(GeminiAccount).filter_by(project=PROJECT).delete()
        db.query(GeminiLimit).filter_by(project=PROJECT).delete()
    metadata_headers: list[str] = []
    sends: list[str] = []
    checking = Event()
    release = Event()

    def respond(req: httpx.Request) -> httpx.Response:
        credential = req.headers["x-goog-api-key"]
        if req.method == "GET":
            metadata_headers.append(credential)
            if credential == KEY1:
                checking.set()
                assert release.wait(10)
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": f"models/{MODEL}",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-not-quota-approved",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )
        sends.append(credential)
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"ok":true}'}]}}],
                "usageMetadata": {
                    "promptTokenCount": 12,
                    "candidatesTokenCount": 3,
                    "totalTokenCount": 15,
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(GatewayError, match="DUPLICATE_ENV_KEY"):
            sync_projects(settings, {1: KEY1, 17: KEY1}, client)
        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(sync_projects, settings, {1: KEY1, 17: KEY2}, client)
            try:
                assert checking.wait(10)
                concurrent = sync_projects(settings, {1: KEY1, 17: KEY2}, client)
                assert concurrent["reason"] == "SYNC_IN_PROGRESS"
            finally:
                release.set()
            first = pending.result(timeout=15)
        second = sync_projects(settings, {1: KEY1, 17: KEY2}, client)
        assert first["ready"] and all(slot["catalog_cached"] for slot in second["slots"])
        assert metadata_headers == [KEY1, KEY2]
        gateway = GeminiGateway(settings, client)
        result = gateway.run(GeminiTask.STRUCTURED, 1, "S", "U", project=PROJECT, model=MODEL)
        assert result.route.project == PROJECT
        with pytest.raises(GatewayError):
            gateway.run(GeminiTask.STRUCTURED, 1, "S", "U", project=PROJECT, model=MODEL)
        assert sends == [KEY1]
        assert not gateway.store.routes(GeminiTask.STRUCTURED, 2, PROJECT)
        assert not gateway.store.routes(
            GeminiTask.STRUCTURED, 1, PROJECT, model="gemini-not-quota-approved"
        )
        sync_projects(settings, {17: KEY2}, client)
        with get_sessionmaker()() as db:
            removed = db.scalars(
                select(GeminiAccount).where(
                    GeminiAccount.project == PROJECT, GeminiAccount.priority == 1
                )
            ).one()
            assert (
                removed.health == "REMOVED" and not removed.enabled and removed.ciphertext is None
            )
