from urllib.parse import parse_qs, urlsplit

import bcrypt
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import portal_auth

BASE = "/portal/auth"


def test_portal_login_cookie_and_expiration(monkeypatch, tmp_path):
    accounts = tmp_path / "operators.htpasswd"
    digest = bcrypt.hashpw(b"fixture-password", bcrypt.gensalt(rounds=4))
    accounts.write_bytes(b"operator:" + digest.replace(b"$2b$", b"$2y$", 1) + b"\n")
    monkeypatch.setenv("PORTAL_HTPASSWD_PATH", str(accounts))
    portal_auth.get_settings.cache_clear()
    app = FastAPI()
    app.include_router(portal_auth.router)
    with TestClient(app, base_url=portal_auth.ORIGIN) as client:
        credentials = {"username": "operator", "password": "fixture-password"}
        assert client.get(f"{BASE}/session").status_code == 401
        assert client.post(f"{BASE}/login", json=credentials).status_code == 403
        origin = {"Origin": portal_auth.ORIGIN}
        invalid = client.post(
            f"{BASE}/login", headers=origin, json=credentials | {"password": "wrong"}
        )
        assert invalid.status_code == 401
        assert "www-authenticate" not in invalid.headers
        assert not invalid.cookies

        login = client.post(f"{BASE}/login", headers=origin, json=credentials)
        assert login.status_code == 204
        cookie = login.headers["set-cookie"].lower()
        assert all(attr in cookie for attr in ("httponly", "secure", "samesite=lax", "path=/"))
        assert "domain=" not in cookie
        assert client.get(f"{BASE}/session").status_code == 204
        assert client.get(f"{BASE}/session", headers={
            "cookie": f"{portal_auth.COOKIE}={login.cookies[portal_auth.COOKIE][:-1]}z",
        }).status_code == 401

        logout = client.post(f"{BASE}/logout", headers=origin)
        assert logout.status_code == 204
        assert client.get(f"{BASE}/session").status_code == 401

        target = "/demo?tab=mission-control&source=workspace"
        form = credentials | {"next": target}
        rejected = client.post(f"{BASE}/form", headers={"Origin": "null"}, data=form)
        assert rejected.status_code == 403
        invalid_form = client.post(
            f"{BASE}/form",
            headers=origin,
            data=form | {"password": "wrong"},
            follow_redirects=False,
        )
        assert invalid_form.status_code == 303
        error_location = urlsplit(invalid_form.headers["location"])
        assert error_location.path == "/login"
        assert parse_qs(error_location.query) == {"next": [target], "error": ["credentials"]}
        native = client.post(f"{BASE}/form", headers=origin, data=form, follow_redirects=False)
        assert native.status_code == 303 and native.headers["location"] == target
        assert client.get(f"{BASE}/session").status_code == 204

        assert client.post(f"{BASE}/login", headers=origin, json=credentials).status_code == 204
        future = portal_auth.time.time() + portal_auth.TTL_SECONDS + 1
        monkeypatch.setattr(portal_auth.time, "time", lambda: future)
        assert client.get(f"{BASE}/session").status_code == 401


def test_redirect_preserves_query_and_falls_back_for_external_destinations():
    app = FastAPI()
    app.include_router(portal_auth.router)
    with TestClient(app, follow_redirects=False) as client:
        mission_control = "/demo?tab=mission-control&source=workspace"
        for requested, expected in [
            (mission_control, mission_control),
            ("//example.org", "/experience"),
            ("/\\example.org", "/experience"),
        ]:
            reply = client.get(f"{BASE}/redirect", headers={"x-portal-next": requested})
            assert reply.status_code == 302
            location = urlsplit(reply.headers["location"])
            assert location.path == "/login" and not location.netloc
            assert parse_qs(location.query)["next"] == [expected]
