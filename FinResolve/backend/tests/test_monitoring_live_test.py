from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1 import monitoring
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models.monitoring import CommerceSourceBinding

STATUS = "/api/v1/monitoring/status"
TRIGGER = "/api/v1/monitoring/live-test"


def test_missing_monitor_configuration_is_reported_without_healthy_status(
    client: TestClient, active_session: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONTINUOUS_MONITOR_ENABLED", "true")
    monkeypatch.setenv("COMMERCE_SERVICE_BASE_URL", "")
    get_settings.cache_clear()
    headers = {"X-Demo-Session": active_session["token"]}
    status = client.get(STATUS, headers=headers)
    assert status.status_code == 200
    assert status.json()["monitor_state"] == "UNCONFIGURED"
    assert status.json()["last_successful_scan_at"] is None
    assert status.json()["last_heartbeat_at"] is None
    assert not status.json()["live_test"]["available"]

    denied = client.post(TRIGGER, headers=headers, json={"family": "C01"})
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "LIVE_TEST_UNAVAILABLE"
    assert "COMMERCE_URL_MISSING" in denied.json()["error"]["details"]["blockers"]


def test_only_a_recent_successful_scan_is_active(
    client: TestClient, active_session: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONTINUOUS_MONITOR_ENABLED", "true")
    monkeypatch.setenv("COMMERCE_SERVICE_BASE_URL", "http://commerce-api:8100")
    get_settings.cache_clear()
    headers = {"X-Demo-Session": active_session["token"]}
    status = client.get(STATUS, headers=headers)
    assert status.json()["monitor_state"] == "AWAITING_FIRST_SCAN"
    assert status.json()["connectivity_status"] == "AWAITING_FIRST_SCAN"
    assert status.json()["last_successful_scan_at"] is None

    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        binding = db.scalars(
            select(CommerceSourceBinding).where(
                CommerceSourceBinding.session_id == active_session["id"]
            )
        ).one()
        binding.last_successful_scan_at = now
        binding.last_heartbeat_at = now
        db.commit()
        assert client.get(STATUS, headers=headers).json()["monitor_state"] == "ACTIVE"
        binding.last_successful_scan_at = now - timedelta(minutes=6)
        db.commit()
    status = client.get(STATUS, headers=headers).json()
    assert status["monitor_state"] == "STALE"
    assert status["last_heartbeat_at"]
    assert status["last_successful_scan_at"]


def test_production_refuses_sandbox_changes_even_with_opt_in_settings(
    client: TestClient, active_session: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = {"X-Demo-Session": active_session["token"]}
    settings = get_settings().model_copy(
        update={
            "app_env": "production",
            "continuous_monitor_enabled": True,
            "commerce_chaos_enabled": True,
            "sandbox_dedicated_mode": True,
            "commerce_service_base_url": "http://commerce-api:8100",
        }
    )
    monkeypatch.setattr(monitoring, "get_settings", lambda: settings)

    def no_remote_call() -> None:
        pytest.fail("Production must not call Commerce chaos endpoints")

    monkeypatch.setattr(monitoring, "resolve_registered_connector_url", no_remote_call)
    for family in ("C01", "RESTORE"):
        denied = client.post(TRIGGER, headers=headers, json={"family": family})
        assert denied.status_code == 403
        error = denied.json()["error"]
        assert error["code"] == "LIVE_TEST_UNAVAILABLE"
        assert error["details"]["blockers"] == ["ENVIRONMENT_READ_ONLY"]
    status = client.get(STATUS, headers=headers).json()
    assert status["bindings"] == []
    assert not status["live_test"]["available"]
