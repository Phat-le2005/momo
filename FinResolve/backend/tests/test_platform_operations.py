import json
from datetime import UTC, datetime, timedelta

import bcrypt
from fastapi.testclient import TestClient

from app.api.v1.portal_auth import ORIGIN
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import (
    AnomalyObservation,
    Case,
    CommerceSourceBinding,
    DemoSession,
    MerchantWorkspace,
    Verification,
)
from app.product_operations import admin
from app.product_operations.resources import resources

URL = "/api/v1/platform/status"
AUTH = ("platform", "isolated-test-platform-credential-long")


def test_platform_is_private_and_reports_database_cases(monkeypatch, client: TestClient):
    monkeypatch.setenv("PLATFORM_ADMIN_PASSWORD", AUTH[1])
    get_settings.cache_clear()
    assert client.get(URL, params={"view": "overview"}).status_code == 401
    assert client.get(URL, auth=("operator", AUTH[1])).status_code == 401
    assert client.get(URL, auth=AUTH, params={"days": "99"}).status_code == 422
    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        for name, managed in [("managed", True), ("guest", False)]:
            db.add(
                DemoSession(
                    id=name,
                    token=f"token-{name}",
                    managed_workspace=managed,
                    expires_at=now + timedelta(days=1),
                )
            )
            db.flush()
            db.add(
                Case(
                    id=f"case-{name}",
                    session_id=name,
                    goal="Synthetic fixture",
                    state="RESOLVED",
                    created_at=now - timedelta(seconds=10),
                )
            )
            db.flush()
            db.add(
                Verification(
                    id=f"check-{name}", case_id=f"case-{name}", verdict="PASSED", checked_at=now
                )
            )
        db.commit()
    result = client.get(URL, auth=AUTH, params={"view": "overview"})
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    assert sum(day["received"] for day in result.json()["series"]) == 1
    assert result.json()["p95"] == 10
    for view in (
        "resources",
        "cases",
        "agents",
        "commerce",
        "gateway",
        "benchmark",
        "costs",
        "safety",
        "audit",
        "settings",
    ):
        assert client.get(URL, auth=AUTH, params={"view": view}).status_code == 200


def test_portal_session_can_read_only_platform_summary(monkeypatch, client: TestClient, tmp_path):
    accounts = tmp_path / "operators.htpasswd"
    accounts.write_bytes(b"judge:" + bcrypt.hashpw(b"test-portal-password", bcrypt.gensalt(4)))
    monkeypatch.setenv("PORTAL_HTPASSWD_PATH", str(accounts))
    monkeypatch.setenv("PLATFORM_ADMIN_PASSWORD", AUTH[1])
    get_settings.cache_clear()

    now = datetime.now(UTC)

    def overview(_db, view, days, workspace):
        assert (view, days, workspace) == ("overview", 7, None)
        return {
            "series": [], "start": now, "days": days, "p95": None, "violations": 0,
            "internal_field": "not a portal field",
        }

    monkeypatch.setattr(admin, "operations", overview)
    monkeypatch.setattr(admin, "service_status", lambda _db: {
        "observed_at": now,
        "frontend": "READY",
        "backend": "READY",
        "commerce_readiness": "READY",
        "supervisor_healthy": True,
        "host": {"cpu_percent": 72},
    })

    url = "/api/v1/platform/summary"
    assert client.get(url, auth=AUTH).status_code == 401
    response = client.post(
        ORIGIN + "/api/v1/portal/auth/login",
        headers={"Origin": ORIGIN},
        json={"username": "judge", "password": "test-portal-password"},
    )
    assert response.status_code == 204
    summary = client.get(ORIGIN + url + "?view=resources")
    assert summary.status_code == 200
    assert summary.headers["Cache-Control"] == "no-store"
    body = summary.json()
    assert set(body) == {"overview", "services"}
    assert set(body["overview"]) == {"series", "start", "days", "p95", "violations"}
    assert set(body["services"]) == {
        "observed_at", "frontend", "backend", "commerce_readiness", "supervisor_healthy",
    }
    assert client.get(ORIGIN + URL + "?view=resources").status_code == 401


def test_portal_commerce_overview_requires_login_and_uses_configured_workspace(
    monkeypatch, client: TestClient, tmp_path
):
    accounts = tmp_path / "operators.htpasswd"
    accounts.write_bytes(b"judge:" + bcrypt.hashpw(b"test-portal-password", bcrypt.gensalt(4)))
    monkeypatch.setenv("PORTAL_HTPASSWD_PATH", str(accounts))
    monkeypatch.setenv("CONTINUOUS_MONITOR_ENABLED", "true")
    get_settings.cache_clear()
    settings = get_settings()
    url = "/api/v1/platform/commerce-overview"
    live_url = "/api/v1/platform/live-overview"
    monitor_url = "/api/v1/platform/monitoring"
    assert client.get(monitor_url).status_code == 401
    assert client.get(url).status_code == 401
    assert client.get(live_url).status_code == 401
    assert (
        client.post(
            ORIGIN + "/api/v1/portal/auth/login",
            headers={"Origin": ORIGIN},
            json={"username": "judge", "password": "test-portal-password"},
        ).status_code
        == 204
    )
    assert client.get(ORIGIN + url).status_code == 503
    assert client.get(ORIGIN + live_url).status_code == 503

    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        for merchant, binding_id in ((settings.commerce_merchant_id, "target"), ("other", "other")):
            db.add(
                DemoSession(
                    id=binding_id,
                    token=binding_id,
                    managed_workspace=True,
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
            db.flush()
            db.add(
                CommerceSourceBinding(
                    id=binding_id,
                    session_id=binding_id,
                    merchant_id=merchant,
                    commerce_session_id=settings.commerce_session_id,
                    commerce_world_epoch=settings.commerce_world_epoch,
                    base_url="http://commerce-api:8100",
                    connectivity_status="CONNECTED",
                    last_successful_scan_at=now,
                    last_scan_coverage_json={
                        "orders_scanned": 2,
                        "open_world": {
                            "telemetry_available": True,
                            "signals": {"outbox_lag": 0, "p95_latency_ms": 19.4},
                        },
                    },
                )
            )
            db.flush()
            db.add(
                MerchantWorkspace(
                    id=binding_id,
                    merchant_id=merchant,
                    commerce_session_id=settings.commerce_session_id,
                    binding_id=binding_id,
                )
            )
        for idx in range(5):
            binding_id = "target" if idx < 4 else "other"
            merchant = settings.commerce_merchant_id if binding_id == "target" else "other"
            recovered = idx == 3
            db.add(
                AnomalyObservation(
                    id=f"incident-{idx}",
                    fingerprint=f"observation-{idx}",
                    session_id=binding_id,
                    source_binding_id=binding_id,
                    merchant_id=merchant,
                    detector_code="OPEN_STAT",
                    anomaly_type="UNKNOWN_OPERATIONAL_ANOMALY",
                    affected_entities_json={"deviating_metrics": ["outbox_lag"]},
                    lifecycle_state="RECOVERED" if recovered else "OBSERVED",
                    verification_verdict="VERIFIED_RECOVERY" if recovered else None,
                    verified_recovered_at=now if recovered else None,
                    last_observed_at=now + timedelta(seconds=idx),
                )
            )
        db.commit()

    expected = {
        "order_code": "FS-NEW",
        "status": "CONFIRMED",
        "payment_status": "PAID",
        "total_vnd": 274000,
    }

    class Connector:
        def with_timeout(self, timeout):
            assert timeout == 2
            return self

        def list_orders(self, *, limit, newest_first):
            assert limit == 8
            assert newest_first
            return [dict(expected, recipient_phone="private")], datetime.now(UTC)

    def connector_for_binding(binding):
        assert binding.id == "target"
        return Connector()

    monkeypatch.setattr(admin, "build_connector_for_binding", connector_for_binding)
    result = client.get(ORIGIN + url + "?merchant_id=other")
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    assert result.json() == [expected]

    live = client.get(ORIGIN + live_url + "?merchant_id=other")
    assert live.status_code == 200
    assert live.headers["Cache-Control"] == "no-store"
    overview = live.json()
    assert overview["source_status"] == "CURRENT"
    assert overview["orders_observed"] == 2
    assert overview["active_incidents"] == 3
    assert overview["verified_recoveries"] == 1
    assert overview["open_work"] == 0
    assert overview["business_health"] == {
        "rps": None,
        "p95_latency_ms": 19.4,
        "error_rate": None,
        "outbox_lag": 0,
    }
    incidents = overview["incidents"]
    assert [item["id"] for item in incidents] == ["incident-3", "incident-2", "incident-1"]
    assert incidents[0]["title_vi"] == "Hàng đợi đồng bộ tăng đột biến so với mức nền"
    assert incidents[0]["verified_at"]
    assert incidents[1]["verified_at"] is None

    monitored = client.get(ORIGIN + monitor_url).json()
    assert monitored["status"]["monitor_state"] == "ACTIVE"
    assert monitored["status"]["active_anomalies_count"] == 3
    assert monitored["status"]["last_successful_scan_at"]
    assert not monitored["status"]["live_test"]["available"]
    assert {item["id"] for item in monitored["anomalies"]} == {
        "incident-0", "incident-1", "incident-2", "incident-3",
    }
    assert "evidence_refs" not in monitored["anomalies"][0]


def test_host_unavailable_current_stale_and_invalid(tmp_path):
    path = tmp_path / "host.json"
    assert resources(str(path))["host"]["state"] == "UNAVAILABLE"
    now = datetime.now(UTC)
    data = {
        "source": "LINUX_HOST_PROCFS",
        "measured_at": now.isoformat(),
        "cpu_percent": 91,
        "ram_total": 200,
        "ram_available": 100,
        "disk_capacity": 200,
        "disk_available": 100,
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    path.with_name("history.json").write_text(
        json.dumps(
            [
                {"at": now.isoformat(), "cpu": 91, "ram": 50, "disk": 50},
                {"at": (now - timedelta(hours=2)).isoformat(), "cpu": 91, "ram": 50, "disk": 50},
            ]
        ),
        encoding="utf-8",
    )
    result = resources(str(path))
    assert result["host"]["state"] == "CURRENT"
    assert result["alerts"] == ["CPU"]
    assert result["host"]["gpus"] is None
    assert len(result["history"]) == 1
    data["measured_at"] = (now - timedelta(minutes=1)).isoformat()
    path.write_text(json.dumps(data), encoding="utf-8")
    result = resources(str(path))
    assert result["host"]["state"] == "STALE"
    assert result["alerts"] == []
    data["cpu_percent"] = 107
    path.write_text(json.dumps(data), encoding="utf-8")
    assert resources(str(path))["host"]["state"] == "UNAVAILABLE"


def test_service_status_cache_avoids_repeated_probes(monkeypatch):
    monkeypatch.setattr(admin, "_service_cache", (0, {}))
    calls = []

    class Probe:
        def __init__(self, **options):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def get(self, url):
            calls.append(url)
            return type("Result", (), {"status_code": 503})()

        head = get

    monkeypatch.setattr(admin.httpx, "Client", Probe)
    with get_sessionmaker()() as db:
        first = admin.service_status(db)
        assert admin.service_status(db) == first
    assert len(calls) == 2
    assert first["stripe"] is None
    assert first["finresolve_database"] == "READY"
