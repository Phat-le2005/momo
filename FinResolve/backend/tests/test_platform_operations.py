import json
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.db.session import get_sessionmaker
from app.models import Case, DemoSession, Verification
from app.product_operations import admin
from app.product_operations.resources import resources

URL = "/api/v1/platform/status"
AUTH = ("platform", "isolated-test-platform-credential-long")


def test_platform_is_private_and_reports_database_cases(monkeypatch, client: TestClient):
    monkeypatch.setenv("PLATFORM_ADMIN_PASSWORD", AUTH[1])
    from app.core.config import get_settings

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
