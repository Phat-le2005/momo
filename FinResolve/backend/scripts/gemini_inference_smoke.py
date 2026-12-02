"""Operator-only, fixed SYNTHETIC Gemini probe, separate from managed routing."""

from __future__ import annotations

import argparse
import json
import os
import signal
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import current_thread, main_thread
from time import monotonic, perf_counter, sleep
from typing import Annotated, Any, Literal

import httpx
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai_core import gemini_provider as provider
from app.ai_core.gemini_env_pool import environment_keys, load_project_env
from app.ai_core.gemini_store import (
    ENV_CONFIG_BINDING,
    ENV_DISCOVERY_BINDING,
    ENV_SLOT_PREFIX,
    GeminiStore,
)
from app.ai_core.gemini_types import GatewayError, GeminiTask, task_profile
from app.ai_core.pricebook import standard_text_rates
from app.core.config import GeminiFreeProfile, get_settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiAttempt

SYSTEM = "This is a SYNTHETIC connectivity check. Return only one JSON object."
PROMPT = 'Add 9 and 8. Reply with {"synthetic":true,"sum":<integer>}.'
EXPECTED = {"synthetic": True, "sum": 17}
TIMEOUT_SECONDS = 8
OUTPUT_TOKENS = 128
MIN_INTERVAL_SECONDS = 4.1
SCHEMA = "finresolve.gemini-inference-smoke/1"

SmokeToken = Annotated[int, Field(ge=0, le=2_147_483_647)]


class SmokeResult(BaseModel):
    slot: int = Field(ge=1, le=9999)
    generation_attempted: bool
    inference_available: bool | None
    model: Annotated[str, StringConstraints(pattern=provider.MODEL_PATTERN)] | None
    latency_ms: float | None = Field(ge=0, le=60_000)
    http_status: int | None = Field(ge=100, le=599)
    error: Annotated[str, StringConstraints(pattern=r"^[A-Z_0-9]{1,64}$")] | None
    input_tokens: SmokeToken | None
    output_tokens: SmokeToken | None
    thinking_tokens: SmokeToken | None
    total_tokens: SmokeToken | None


class SmokeReport(BaseModel):
    schema_version: Literal["finresolve.gemini-inference-smoke/1"] = Field(alias="schema")
    generated_utc: AwareDatetime
    data_class: Literal["SYNTHETIC"]
    results: list[SmokeResult] = Field(max_length=32)


def record_smoke_report(db: Session, report: SmokeReport, keys: dict[int, str]) -> int:
    """Import operator-owned observations. This does not change account health or quota."""
    when = report.generated_utc.timestamp()
    if when > datetime.now(UTC).timestamp() + 60:
        raise ValueError("Smoke receipt timestamp is in the future")
    accounts = _gateway_accounts(db, keys)
    records = []
    for row in report.results:
        account = accounts.get(row.slot)
        if (
            account is None
            or account.project_binding not in (ENV_CONFIG_BINDING, ENV_DISCOVERY_BINDING)
            or account.checked_at > when
            or not row.generation_attempted
            or not row.model
            or not row.latency_ms
            or (row.error is not None and len(row.error) > 32)
            or "generateContent"
            not in (account.model_catalog or {}).get(row.model, {}).get("methods", ())
        ):
            continue
        if row.inference_available is True:
            if row.http_status != 200 or row.error is not None:
                raise ValueError("Inconsistent successful smoke observation")
            status = "SUCCESS"
        else:
            status = (
                "UNKNOWN"
                if row.http_status is None or row.error == "PROVIDER_TIMEOUT"
                else "FAILED"
            )
        observation_id = uuid.uuid5(
            uuid.NAMESPACE_URL, f"finresolve/gemini-smoke/{account.id}/{when}/{row.model}"
        )
        records.append(
            {
                "id": str(observation_id),
                "account_id": account.id,
                "project": account.project,
                "model": row.model,
                "task": "STRUCTURED",
                "kind": "SMOKE",
                "status": status,
                "queued_at": when,
                "deadline": when,
                "started_at": when,
                "reserved_input": 0,
                "input_tokens": row.input_tokens,
                "output_tokens": row.output_tokens,
                "thinking_tokens": row.thinking_tokens,
                "total_tokens": row.total_tokens,
                "latency_ms": round(row.latency_ms),
                "provider_status": row.http_status,
                "error": row.error,
            }
        )
    if not records:
        return 0
    return len(
        db.scalars(
            insert(GeminiAttempt)
            .values(records)
            .on_conflict_do_nothing(index_elements=[GeminiAttempt.id])
            .returning(GeminiAttempt.id)
        ).all()
    )


def _gateway_accounts(db: Session, keys: dict[int, str]) -> dict[int, GeminiAccount]:
    resources = {
        f"{ENV_SLOT_PREFIX}{slot}/{GeminiStore.credential_fingerprint(key)}": slot
        for slot, key in keys.items()
    }
    return {
        resources[row.key_resource]: row
        for row in db.scalars(
            select(GeminiAccount).where(GeminiAccount.key_resource.in_(resources))
        )
        if row.health != "REMOVED"
    }


@contextmanager
def _generation_deadline(seconds: float) -> Iterator[None]:
    if not hasattr(signal, "setitimer") or current_thread() is not main_thread():
        yield
        return

    def expire(_signum: int, _frame: Any) -> None:
        raise GatewayError("PROVIDER_TIMEOUT")

    previous = signal.signal(signal.SIGALRM, expire)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _model_for_smoke(catalog: dict[str, Any], profile: GeminiFreeProfile) -> str | None:
    now = datetime.now(UTC)

    def score(model: str) -> tuple[Any, ...]:
        quota = profile.models[model]
        rates = standard_text_rates(model, now)
        return quota.max_difficulty, -quota.rpm, rates is None, rates.output if rates else 0, model

    return min(
        (
            model
            for model in profile.models
            if "generateContent" in catalog.get(model, {}).get("methods", ())
        ),
        key=score,
        default=None,
    )


def run_smoke(
    keys: dict[int, str],
    profile: GeminiFreeProfile,
    client: httpx.Client,
    max_requests: int,
    *,
    timeout_seconds: float = TIMEOUT_SECONDS,
    catalogs: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Use one budget across all catalog pages, model calls and keys."""
    remaining = max_requests
    requests = {"catalog": 0, "generation": 0}
    seen: set[str] = set()
    receipt: list[dict[str, Any]] = []
    stop: str | None = None
    last_generation: float | None = None
    interval = MIN_INTERVAL_SECONDS
    statuses: list[int] = []
    initial_time = perf_counter()

    def observe(response: httpx.Response) -> None:
        statuses.append(response.status_code)

    def reserve(kind: str) -> None:
        nonlocal remaining
        if remaining == 0:
            raise GatewayError("SMOKE_REQUEST_BUDGET_EXHAUSTED")
        remaining -= 1
        requests[kind] += 1
        statuses.clear()

    client.event_hooks["response"].append(observe)
    try:
        for slot, key in sorted(keys.items()):
            row: dict[str, Any] = {
                "slot": slot,
                "catalog_models": None,
                "catalog_cached": False,
                "catalog_http_status": None,
                "catalog_latency_ms": None,
                "model": None,
                "model_version": None,
                "generation_attempted": False,
                "inference_available": None,
                "http_status": None,
                "latency_ms": None,
                "input_tokens": None,
                "output_tokens": None,
                "thinking_tokens": None,
                "total_tokens": None,
                "finish_reason": None,
                "error": None,
            }
            receipt.append(row)
            if stop is not None:
                row["error"] = f"NOT_RUN_{stop}"
                continue
            if key in seen:
                row["error"] = "DUPLICATE_KEY"
                continue
            if not 16 <= len(key) <= 256 or any(c.isspace() for c in key):
                row["error"] = "KEY_FORMAT_INVALID"
                continue
            seen.add(key)
            catalog: dict[str, Any] = {}
            body_started = perf_counter()
            stage = "catalog"
            try:
                if catalogs is not None and slot in catalogs:
                    catalog = catalogs[slot]
                    row["catalog_cached"] = True
                else:
                    page = None
                    for _ in range(5):
                        reserve(stage)
                        models, page = provider.catalog_page(client, key, page)
                        catalog.update(models)
                        if page is None:
                            break
                    else:
                        raise GatewayError("CATALOG_PAGE_LIMIT")
                row["catalog_models"] = len(catalog)
                row["catalog_http_status"] = statuses[-1] if statuses else None
                row["catalog_latency_ms"] = round((perf_counter() - body_started) * 1000, 1)
                model = _model_for_smoke(catalog, profile)
                if model is None:
                    row["error"] = "NO_REFERENCE_TEXT_MODEL_IN_CATALOG"
                    continue
                row["model"] = model
                stage = "generation"
                reserve(stage)
                # Conservative pacing across the entire run, including keys
                # that might share a Project. Reference quota is not assigned.
                interval = max(interval, 60.0 / profile.models[model].rpm)
                if last_generation is not None:
                    sleep(max(0.0, last_generation + interval - monotonic()))
                payload = provider.generation_payload(
                    model,
                    SYSTEM,
                    PROMPT,
                    replace(task_profile(GeminiTask.STRUCTURED, 1), max_output=OUTPUT_TOKENS),
                    adaptive_thinking=True,
                )
                last_generation = monotonic()
                body_started = perf_counter()
                row["generation_attempted"] = True
                with _generation_deadline(timeout_seconds):
                    generation = provider.generate(
                        client, key, model, payload, timeout_seconds=timeout_seconds
                    )
                if perf_counter() - body_started >= timeout_seconds:
                    raise GatewayError("PROVIDER_TIMEOUT")
                valid = False
                if not generation.error and generation.finish_reason in (None, "STOP"):
                    try:
                        answer = json.loads(generation.text)
                    except ValueError:
                        answer = None
                    valid = (
                        isinstance(answer, dict)
                        and answer == EXPECTED
                        and answer["synthetic"] is True
                        and type(answer["sum"]) is int
                    )
                usage = generation.usage
                row.update(
                    inference_available=valid,
                    http_status=statuses[-1] if statuses else None,
                    latency_ms=round((perf_counter() - body_started) * 1000, 1),
                    model_version=generation.model_version,
                    input_tokens=usage.input,
                    output_tokens=usage.output,
                    thinking_tokens=usage.thinking,
                    total_tokens=usage.total,
                    finish_reason=generation.finish_reason,
                    error=None if valid else generation.error or "SMOKE_OUTPUT_MISMATCH",
                )
            except GatewayError as exc:
                row["error"] = exc.code
                if stage == "catalog":
                    row["catalog_http_status"] = exc.status or (statuses[-1] if statuses else None)
                    row["catalog_latency_ms"] = round((perf_counter() - body_started) * 1000, 1)
                elif row["generation_attempted"]:
                    row["inference_available"] = False
                    row["http_status"] = exc.status or (statuses[-1] if statuses else None)
                    row["latency_ms"] = round((perf_counter() - body_started) * 1000, 1)
                if exc.status == 429 or exc.code.startswith("QUOTA_"):
                    stop = "QUOTA_STOP"
                elif exc.code == "SMOKE_REQUEST_BUDGET_EXHAUSTED":
                    stop = "REQUEST_BUDGET_STOP"
    finally:
        client.event_hooks["response"].remove(observe)
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(UTC).isoformat(),
        "data_class": "SYNTHETIC",
        "managed_runtime_evaluated": False,
        "profile_observed_at": profile.observed_at.isoformat(),
        "profile_evidence_ref": profile.evidence_ref,
        "configured_slots": len(keys),
        "max_requests": max_requests,
        "max_concurrent_requests": 1,
        "max_output_tokens_per_generation": OUTPUT_TOKENS,
        "timeout_seconds": timeout_seconds,
        "retries": 0,
        "stop_reason": stop,
        "requests": requests,
        "elapsed_ms": round((perf_counter() - initial_time) * 1000, 1),
        "results": receipt,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--publish-report", nargs="+", type=Path)
    parser.add_argument("--max-requests", type=int, default=32)
    parser.add_argument("--slots", nargs="+", type=int)
    parser.add_argument("--timeout-seconds", type=float, default=TIMEOUT_SECONDS)
    parser.add_argument("--use-gateway-catalog", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.max_requests <= 32:
        parser.error("The shared request budget must be between 1 and 32")
    if not 0 < args.timeout_seconds <= 15:
        parser.error("The generation deadline must be above zero and at most 15 seconds")
    if args.env_file:
        if not args.env_file.is_file():
            parser.error("Env file not found")
        load_project_env(args.env_file)
    keys = environment_keys(os.environ)
    if args.slots:
        if set(args.slots) - keys.keys() or len(set(args.slots)) != len(args.slots):
            parser.error("Choose distinct, configured key slots")
        keys = {slot: keys[slot] for slot in args.slots}
    settings = get_settings()
    profile = settings.gemini_gateway_free_profile
    if not keys or profile is None:
        parser.error("The Gemini key pool and reference profile are required")
    if args.publish_report:
        try:
            reports = [
                SmokeReport.model_validate_json(path.read_text(encoding="utf-8"))
                for path in args.publish_report
            ]
            with get_sessionmaker().begin() as db:
                count = sum(record_smoke_report(db, report, keys) for report in reports)
        except (ValueError, OSError):
            parser.error("A smoke report is invalid or unreadable")
        print(json.dumps({"health_observations_published": count}))
        return 0
    if args.output.exists():
        parser.error("Output already exists")
    catalogs = None
    if args.use_gateway_catalog:
        with get_sessionmaker()() as db:
            current = datetime.now(UTC).timestamp() - settings.gemini_gateway_health_ttl_seconds
            catalogs = {
                slot: row.model_catalog
                for slot, row in _gateway_accounts(db, keys).items()
                if row.health == "VERIFIED" and row.checked_at > current and row.model_catalog
            }
    with (
        args.output.open("x", encoding="utf-8") as output,
        httpx.Client(
            timeout=TIMEOUT_SECONDS,
            transport=httpx.HTTPTransport(retries=0, trust_env=False),
            trust_env=False,
        ) as client,
    ):
        result = run_smoke(
            keys,
            profile,
            client,
            args.max_requests,
            timeout_seconds=args.timeout_seconds,
            catalogs=catalogs,
        )
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    succeeded = sum(row["inference_available"] is True for row in result["results"])
    print(json.dumps({"tested_slots": result["requests"]["generation"], "succeeded": succeeded}))
    return 0 if succeeded == len(keys) else 2


if __name__ == "__main__":
    raise SystemExit(main())
