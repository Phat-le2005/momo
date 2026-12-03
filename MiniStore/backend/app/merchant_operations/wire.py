"""Signed, bounded Commerce delegation. The wire schema is pinned in both APIs."""

import hashlib
import hmac
import json
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Delegation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience: Literal["finresolve-merchant-operations/v1"]
    operation: Literal["summary", "connection", "work", "incident", "order", "acknowledge"]
    merchant: str = Field(min_length=1, max_length=64)
    commerce_session: str = Field(min_length=1, max_length=64)
    commerce_epoch: int = Field(ge=1)
    account: str = Field(min_length=1, max_length=64)
    actor_session: str = Field(min_length=1, max_length=64)
    operator: str = Field(min_length=1, max_length=64)
    role: Literal["MERCHANT_OWNER"]
    issued: int
    expires: int
    target: str = Field(default="", max_length=64)
    revision: int | None = Field(default=None, ge=1)
    version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(default="", max_length=80)
    offset: int = Field(default=0, ge=0, le=10000)


def sign(secret: str, claim: Delegation, purpose: str = "request") -> str:
    body = json.dumps(claim.model_dump(), sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(secret.encode(), purpose.encode() + b"\n" + body, hashlib.sha256).hexdigest()


def valid(secret: str, claim: Delegation, signature: str, purpose: str = "request") -> bool:
    now = int(time.time())
    return (
        len(secret) >= 32
        and 0 < claim.expires - claim.issued <= 15
        and claim.issued <= now + 2
        and now < claim.expires
        and hmac.compare_digest(sign(secret, claim, purpose), signature)
    )
