"""Browser sessions for the EC2 operator portal."""

import hashlib
import hmac
import re
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, SecretStr, ValidationError

from app.core.config import get_settings

router = APIRouter(prefix="/portal/auth", include_in_schema=False)

COOKIE = "__Host-finresolve_portal"
TTL_SECONDS = 8 * 60 * 60
ORIGIN = "https://admin.finresolve.online"
NO_STORE = {"Cache-Control": "no-store"}
_TOKEN = re.compile(r"(\d{1,12})\.[a-f0-9]{32}\.[a-f0-9]{64}")
_DUMMY_HASH = bcrypt.hashpw(secrets.token_bytes(24), bcrypt.gensalt(rounds=5))


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=72)


def _account_file() -> bytes:
    path = get_settings().portal_htpasswd_path
    if not path:
        raise HTTPException(404, "PORTAL_AUTH_DISABLED")
    try:
        return Path(path).read_bytes()
    except OSError:
        raise HTTPException(503, "PORTAL_AUTH_UNAVAILABLE") from None


def _sign(payload: str, accounts: bytes) -> str:
    master = get_settings().judge_admin_secret.get_secret_value().encode()
    key = hmac.digest(master, b"finresolve:operator-portal:v1", "sha256")
    message = payload.encode("ascii") + b":" + hashlib.sha256(accounts).digest()
    return hmac.new(key, message, "sha256").hexdigest()


def _same_origin(request: Request) -> None:
    if request.headers.get("origin") != ORIGIN:
        raise HTTPException(403, "PORTAL_ORIGIN_REQUIRED")


def _safe_destination(value: str) -> str:
    if (
        not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
        or len(value) > 2048
    ):
        return "/experience"
    return value


def _portal_token(body: Credentials) -> str:
    accounts = _account_file()
    username = body.username.strip().encode()
    password = body.password.get_secret_value().encode()
    if not username or b":" in username or len(password) > 72 or b"\x00" in password:
        raise HTTPException(401, "PORTAL_INVALID_CREDENTIALS")
    prefix = username + b":"
    password_hash = next(
        (line[len(prefix):] for line in accounts.splitlines() if line.startswith(prefix)),
        None,
    )
    try:
        verified = bcrypt.checkpw(password, password_hash or _DUMMY_HASH)
    except ValueError:
        verified = False
    if not password_hash or not verified:
        raise HTTPException(401, "PORTAL_INVALID_CREDENTIALS")
    payload = f"{int(time.time()) + TTL_SECONDS}.{secrets.token_hex(16)}"
    return f"{payload}.{_sign(payload, accounts)}"


def _with_session(response: Response, token: str) -> Response:
    response.set_cookie(
        COOKIE,
        token,
        max_age=TTL_SECONDS,
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return response


@router.post("/login", status_code=204)
def login(body: Credentials, request: Request) -> Response:
    _same_origin(request)
    return _with_session(Response(status_code=204, headers=NO_STORE), _portal_token(body))


@router.post("/form", status_code=303)
async def login_form(request: Request) -> Response:
    _same_origin(request)
    content_type = request.headers.get("content-type", "").split(";", 1)[0]
    raw = await request.body()
    if content_type != "application/x-www-form-urlencoded" or len(raw) > 4096:
        raise HTTPException(400, "PORTAL_INVALID_FORM")
    try:
        fields = parse_qs(raw.decode("ascii"), max_num_fields=4, errors="strict")
    except ValueError:
        raise HTTPException(400, "PORTAL_INVALID_FORM") from None
    destination = _safe_destination(fields.get("next", [""])[0])
    try:
        body = Credentials.model_validate({
            "username": fields.get("username", [""])[0],
            "password": fields.get("password", [""])[0],
        })
        token = await run_in_threadpool(_portal_token, body)
    except ValidationError:
        error = "credentials"
    except HTTPException as exc:
        error = "credentials" if exc.status_code == 401 else "unavailable"
    else:
        response = RedirectResponse(destination, status_code=303, headers=NO_STORE)
        return _with_session(response, token)
    return RedirectResponse(
        "/login?" + urlencode({"next": destination, "error": error}),
        status_code=303,
        headers=NO_STORE,
    )


@router.post("/logout", status_code=204)
def logout(request: Request) -> Response:
    _same_origin(request)
    response = Response(status_code=204, headers=NO_STORE)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
    return response


def require_portal_session(request: Request) -> None:
    accounts = _account_file()
    token = request.cookies.get(COOKIE, "")
    match = _TOKEN.fullmatch(token)
    if not match or int(match[1]) <= int(time.time()):
        raise HTTPException(401, "PORTAL_AUTH_REQUIRED", headers=NO_STORE)
    payload, _, signature = token.rpartition(".")
    if not hmac.compare_digest(signature, _sign(payload, accounts)):
        raise HTTPException(401, "PORTAL_AUTH_REQUIRED", headers=NO_STORE)


@router.get("/session", status_code=204, dependencies=[Depends(require_portal_session)])
def session() -> Response:
    return Response(status_code=204, headers=NO_STORE)


@router.api_route("/redirect", methods=["GET", "HEAD"])
def redirect(request: Request) -> RedirectResponse:
    destination = _safe_destination(request.headers.get("x-portal-next", ""))
    return RedirectResponse(
        "/login?" + urlencode({"next": destination}), status_code=302, headers=NO_STORE
    )
