"""Verify production metadata and bootstrap labels avoid MOCK wording while keeping Judge demo routes working."""

from __future__ import annotations

import secrets

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings


def _configure_production_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEMO_APPROVAL_SECRET", secrets.token_hex(32))
    monkeypatch.setenv("JUDGE_ADMIN_SECRET", secrets.token_hex(32))
    monkeypatch.setenv("EXPERIENCE_OPERATOR_TOKEN", "OperatorTest!2026")
    monkeypatch.setenv("AUTONOMOUS_RECOVERY_ENABLED", "false")
    monkeypatch.setenv("COMMERCE_WRITE_KEY", "")
    monkeypatch.setenv("COMMAND_AUTH_SIGNING_SECRET", "")
    monkeypatch.setenv("WEB_ORIGIN", "https://admin.finresolve.online")
    get_settings.cache_clear()


def test_production_hides_mock_labels_and_keeps_judge_demo_routes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_production_env(monkeypatch)
    try:
        meta = client.get("/api/v1")
        assert meta.status_code == 200
        meta_body = meta.json()
        assert meta_body["synthetic_data_only"] is False
        assert "MOCK" not in meta_body["notice"]

        boot = client.post("/api/v1/experience/bootstrap", json={"ttl_minutes": 30})
        assert boot.status_code == 200
        boot_body = boot.json()
        assert "MOCK" not in boot_body["sandbox"]["environment_name"]
        assert "Sandbox" not in boot_body["sandbox"]["environment_name"]

        # Judge handbook Method 1 (/demo Challenge Lab) remains accessible behind Nginx Basic Auth
        assert client.get("/api/v1/demo/scenarios").status_code == 200
    finally:
        get_settings.cache_clear()
