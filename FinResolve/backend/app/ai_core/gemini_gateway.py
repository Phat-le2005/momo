"""Managed Gemini dispatch using the existing ModelAdapter and Supervisor budgets."""

from __future__ import annotations

import atexit
import os
import re
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from dataclasses import replace
from datetime import UTC, datetime
from functools import lru_cache, partial
from typing import Any

import httpx

from app.ai_core import gemini_provider as provider
from app.ai_core.context import ContextBuilder, InvestigationContext
from app.ai_core.gemini_budget import RESEARCH_SCOPE
from app.ai_core.gemini_routing import RoutingWorkload
from app.ai_core.gemini_store import (
    ENV_SHARED_PROJECT,
    FAILOVER_ERRORS,
    LEGACY_PROJECT,
    GeminiStore,
)
from app.ai_core.gemini_types import (
    GatewayError,
    GatewayResult,
    GeminiTask,
    Generation,
    Route,
    Usage,
    is_managed_project,
    task_profile,
)
from app.ai_core.model_adapter import (
    LLMModelAdapter,
    ModelInvocationResult,
    StructuredJsonInvocationResult,
)
from app.ai_core.pricebook import FLASH_25_RETIREMENT, standard_text_rates
from app.ai_core.schemas import Plan
from app.ai_core.telemetry import (
    BudgetExhaustedError,
    LlmInvocationRecord,
    LlmRequestDescriptor,
    get_execution_context,
    get_investigation_deadline,
)
from app.core.config import ModelMode, Settings
from app.core.errors import AppError
from app.core.rate_limit import llm_concurrency_guard

GEMINI_TASK: ContextVar[tuple[GeminiTask, int]] = ContextVar(
    "gemini_task", default=(GeminiTask.STRUCTURED, 1)
)

GEMINI_ATTEMPT_RECORDER: ContextVar[Callable[[str], None] | None] = ContextVar(
    "gemini_attempt_recorder", default=None
)
_client_lock = threading.Lock()


_SENSITIVE_TEXT = re.compile(
    r"AIza[A-Za-z0-9_-]{30,}|(?:sk_(?:test|live)_)[A-Za-z0-9]{12,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:authorization|x-goog-api-key|hashsecret)"
    r"\s*[:=]\s*\S+|\b(?:\d[ -]?){13,19}\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _client_for_process(pid: int) -> httpx.Client:
    client = httpx.Client(
        timeout=8,
        limits=httpx.Limits(max_connections=12, max_keepalive_connections=6, keepalive_expiry=30),
        trust_env=False,
    )
    atexit.register(client.close)
    return client


def pooled_client() -> httpx.Client:
    with _client_lock:
        return _client_for_process(os.getpid())


class GeminiGateway:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.store = GeminiStore(settings)
        self.client = client

    def _admin_call(self, route: Route, kind: str, operation: Callable[[], Any]) -> Any:
        try:
            self.store.recover_expired(route)
            attempt = self.store.reserve_catalog(route, kind)
        except BudgetExhaustedError:
            raise GatewayError("ADMIN_REQUEST_BUDGET_EXHAUSTED") from None
        sent = False
        start = time.monotonic()
        try:
            with llm_concurrency_guard(provider="gemini", session_factory=self.store.maker):
                self.store.dispatch(route, attempt)
                sent = True
                result = operation()
        except GatewayError as exc:
            self.store.finish(route, attempt, error=exc, unsent=not sent, latency_ms=_ms(start))
            raise
        except BaseException:
            if not sent:
                self.store.finish(route, attempt, unsent=True)
            raise
        self.store.finish(route, attempt, latency_ms=_ms(start))
        return result

    def check_catalog(
        self, client: httpx.Client, key: str, project: str, models: list[str]
    ) -> None:
        for model in models:
            if not re.fullmatch(provider.MODEL_PATTERN, model) or model.endswith("-latest"):
                raise GatewayError("INVALID_MODEL")
            route = Route("catalog-probe", project, model, False, None, None, None)
            self._admin_call(route, "CATALOG", partial(provider.check_models, client, key, [model]))

    def discover_catalog(
        self, client: httpx.Client, key: str, *, project: str, account_id: str
    ) -> dict[str, Any]:
        """Discover capability facts without certifying entitlement, cost or quota."""
        route = Route(account_id, project, "model-catalog", False, None, None, None)
        catalog: dict[str, Any] = {}
        next_page = None
        for _ in range(5):
            models, next_page = self._admin_call(
                route, "CATALOG", partial(provider.catalog_page, client, key, next_page)
            )
            catalog.update(models)
            if not next_page:
                return catalog
        raise GatewayError("CATALOG_PAGE_LIMIT")

    def lookup_project(self, key: str, expected_project: str) -> tuple[str, str]:
        route = Route("key-lookup", expected_project, "control-plane", False, None, None, None)
        project, resource = self._admin_call(
            route, "KEY_LOOKUP", partial(provider.project_for_key, key)
        )
        if project != expected_project:
            raise GatewayError("PROJECT_MISMATCH")
        return str(project), str(resource)

    def _authorize(
        self, route: Route, payload: dict[str, Any], dispatch_time: float | None = None
    ) -> int:
        now = (
            datetime.now(UTC)
            if dispatch_time is None
            else datetime.fromtimestamp(dispatch_time, UTC)
        )
        key_only = route.project == ENV_SHARED_PROJECT
        if key_only and not self.settings.gemini_key_only_active:
            raise GatewayError("PROJECT_ENTITLEMENT_UNKNOWN")
        if (
            not re.fullmatch(provider.MODEL_PATTERN, route.model)
            or route.model.endswith("-latest")
            or (route.model == "gemini-2.5-flash" and now >= FLASH_25_RETIREMENT)
        ):
            raise GatewayError("MODEL_CAPABILITY_UNAPPROVED")
        policy = self.settings.gemini_gateway_project_policies.get(route.project)
        if key_only:
            policy = None
            if standard_text_rates(route.model, now) is None:
                raise GatewayError("MODEL_CAPABILITY_UNAPPROVED")
        elif policy is None or route.model not in policy.models:
            raise GatewayError("PROJECT_ENTITLEMENT_UNKNOWN")
        data_class = self.settings.gemini_gateway_data_class
        billing = policy.billing if policy is not None else "FREE_ONLY"
        if (
            data_class == "UNCLASSIFIED"
            or (
                data_class == "REDACTED_TEXT"
                and (policy is None or policy.data_class != "REDACTED_TEXT")
            )
            or (billing == "FREE_ONLY" and data_class != "SYNTHETIC")
            or _SENSITIVE_TEXT.search(str(payload))
        ):
            raise GatewayError("PAYLOAD_CLASS_NOT_APPROVED")
        if route.project == LEGACY_PROJECT and billing != "FREE_ONLY":
            raise GatewayError("PROJECT_ENTITLEMENT_UNKNOWN")
        if billing == "PAID_APPROVED" and (
            standard_text_rates(route.model, now) is None
            and (route.input_rate is None or route.output_rate is None)
        ):
            raise GatewayError("PRICE_UNAVAILABLE")

        config = payload["generationConfig"]
        output = int(config["maxOutputTokens"])
        thinking = config.get("thinkingConfig", {})
        if policy is not None and policy.max_output_exposure_tokens is not None:
            if policy.max_output_exposure_tokens < output:
                raise GatewayError("OUTPUT_EXPOSURE_NOT_APPROVED")
            return policy.max_output_exposure_tokens
        if billing == "PAID_APPROVED":
            raise GatewayError("OUTPUT_EXPOSURE_NOT_APPROVED")
        # An estimate for local admission only. A qualitative Level is not a token limit.
        if "thinkingLevel" in thinking:
            return output * 2
        return output + int(thinking.get("thinkingBudget", 0))

    def run_research(
        self,
        *,
        run_id: str,
        trial_id: str,
        project: str,
        system: str,
        message: str,
        task: GeminiTask = GeminiTask.STRUCTURED,
        difficulty: int = 1,
        model: str | None = None,
        dynamic_routing: bool | None = None,
    ) -> GatewayResult:
        """Trusted evaluator entry point. The sandbox worker never receives credentials."""
        if (
            not self.settings.gemini_gateway_research_enabled
            or not self.settings.gemini_gateway_enabled
            or get_execution_context() is not None
            or self.settings.gemini_gateway_data_class != "SYNTHETIC"
            or not is_managed_project(project)
        ):
            raise GatewayError("RESEARCH_SCOPE_NOT_AUTHORIZED")
        ids = (run_id, trial_id)
        if not all(re.fullmatch(r"[A-Za-z0-9_-]{1,48}", value) for value in ids):
            raise GatewayError("INVALID_RESEARCH_IDENTITY")
        token = RESEARCH_SCOPE.set((f"research:{run_id}", trial_id))
        try:
            return self.run(
                task,
                difficulty,
                system,
                message,
                project=project,
                model=model,
                dynamic_routing=dynamic_routing,
                allow_fallback=False,
                max_retries_override=0,
            )
        finally:
            RESEARCH_SCOPE.reset(token)

    def run(
        self,
        task: GeminiTask,
        difficulty: int,
        system: str,
        message: str,
        *,
        project: str | None = None,
        account_id: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
        max_retries_override: int | None = None,
        allow_fallback: bool = True,
        dynamic_routing: bool | None = None,
    ) -> GatewayResult:
        profile = task_profile(task, difficulty)
        workload = None
        if self.settings.gemini_gateway_key_only and not self.settings.gemini_key_only_active:
            raise GatewayError("PAYLOAD_CLASS_NOT_APPROVED")
        key_only = self.settings.gemini_key_only_active
        provider_count = (
            not key_only and self.settings.gemini_gateway_count_strategy == "PROVIDER_COUNT"
        )
        use_dynamic = (
            (
                self.settings.gemini_dynamic_routing_enabled
                or bool(self.settings.env_gemini_projects)
            )
            if dynamic_routing is None
            else dynamic_routing
        )
        if use_dynamic or key_only:
            # Use the same prompt envelope used for dispatch. Thinking flags for known
            # models are added later, so use the per-candidate check before any request.
            input_bound = provider.local_input_bound(
                provider.generation_payload("", system, message, profile)
            )
            if input_bound > profile.max_input:
                raise GatewayError("INPUT_EXCEEDS_PROFILE_BOUND")
            workload = RoutingWorkload(
                difficulty,
                input_bound,
                profile.max_output,
                provider_count,
                high_risk=difficulty == 3,
                thinking_budget=profile.thinking_budget,
            )
        routes = self.store.routes(
            task, difficulty, project, account_id=account_id, model=model, workload=workload
        )
        if not routes:
            raise GatewayError("NO_VERIFIED_ROUTE")
        deadline = min(
            time.monotonic()
            + min(
                self.settings.model_timeout_seconds,
                timeout_seconds or float("inf"),
                profile.max_seconds,
            ),
            deadline_monotonic or float("inf"),
            get_investigation_deadline() or float("inf"),
        )
        # Key-only allows one retry on the same route or one replacement for a rejected credential.
        retries = 1 if key_only else self.settings.model_max_retries
        if max_retries_override is not None:
            retries = min(retries, max_retries_override)
        logical_turn_id = str(uuid.uuid4())
        last_error: GatewayError | None = None
        unavailable: set[tuple[str, str]] = set()
        rejected_accounts: set[str] = set()
        sends = 0
        probes = 0
        transient_retries = 0
        raw_max_retries = self.settings.model_max_retries
        if max_retries_override is not None:
            raw_max_retries = min(raw_max_retries, max_retries_override)
        max_transient_retries = min(2, max(0, raw_max_retries))
        client = self.client or pooled_client()
        max_probes = min(profile.max_attempts, retries + 1) if allow_fallback else 1
        route_idx = 0
        while route_idx < len(routes):
            route = routes[route_idx]
            if probes >= max_probes or time.monotonic() >= deadline:
                break
            if (route.project, route.model) in unavailable or route.account_id in rejected_accounts:
                route_idx += 1
                continue
            probes += 1
            try:
                payload = provider.generation_payload(
                    route.model, system, message, profile, adaptive_thinking=use_dynamic
                )
                output_bound = self._authorize(route, payload)
                local = provider.local_input_bound(payload)
                if local > profile.max_input:
                    raise GatewayError("INPUT_EXCEEDS_PROFILE_BOUND")
                self.store.recover_expired(route)
                reserved = local
                if provider_count:
                    reserved = self._count(
                        client, route, task, difficulty, payload, deadline, logical_turn_id
                    )
                if reserved > profile.max_input:
                    raise GatewayError("INPUT_EXCEEDS_PROFILE_BOUND")
                sends += 1
                return self._generate(
                    client,
                    route,
                    task,
                    difficulty,
                    system,
                    message,
                    payload,
                    reserved,
                    output_bound,
                    sends,
                    deadline,
                    logical_turn_id,
                    allocation="KEY_ONLY" if key_only else "DYNAMIC" if use_dynamic else "STATIC",
                )
            except BudgetExhaustedError:
                self.store.note_budget_denial()
                raise
            except GatewayError as exc:
                last_error = exc
                is_transient = exc.code in {"PROVIDER_UNAVAILABLE", "QUOTA_RPM"} and (
                    exc.status in {429, 500, 502, 503, 504}
                )
                remaining_sec = deadline - time.monotonic()
                if (
                    is_transient
                    and transient_retries < max_transient_retries
                    and remaining_sec > 2.0
                    and (key_only or route_idx + 1 >= len(routes))
                ):
                    jitter = 0.05 + (int(logical_turn_id[:4], 16) % 200) / 1000.0
                    backoff = (
                        float(exc.retry_after)
                        if exc.retry_after is not None and exc.retry_after > 0
                        else (0.35 * (2**transient_retries) + jitter)
                    )
                    if backoff < remaining_sec - 1.5:
                        transient_retries += 1
                        time.sleep(min(backoff, 1.0))
                        continue
                if key_only:
                    if exc.status == 503 and probes < max_probes:
                        delay = max(0.25, exc.retry_after or 0)
                        if time.monotonic() + delay < deadline:
                            time.sleep(delay)
                            continue
                    if not exc.invalid_credential:
                        raise
                    rejected_accounts.add(route.account_id)
                    route_idx += 1
                    continue
                if exc.code not in FAILOVER_ERRORS or exc.status is None:
                    raise
                if exc.code in ("PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE"):
                    unavailable.add((route.project, route.model))
                route_idx += 1
        raise last_error or GatewayError("GATEWAY_DEADLINE")

    def _count(
        self,
        client: httpx.Client,
        route: Route,
        task: GeminiTask,
        difficulty: int,
        payload: dict[str, Any],
        deadline: float,
        logical_turn_id: str,
    ) -> int:
        ctx = get_execution_context()
        wait_end = min(deadline, time.monotonic() + self.settings.gemini_gateway_queue_seconds)
        while True:
            if ctx is not None:
                ctx.check_guard("gemini_count_admission")
            _remaining(deadline)
            try:
                attempt, key = self.store.count_lease(
                    route, task, difficulty, logical_turn_id=logical_turn_id
                )
                break
            except GatewayError as exc:
                remaining = wait_end - time.monotonic()
                if exc.retry_after is None or exc.retry_after > remaining:
                    raise
                time.sleep(min(0.4, max(0.05, exc.retry_after)))
        if (record := GEMINI_ATTEMPT_RECORDER.get()) is not None:
            record(attempt)
        started = time.monotonic()
        sent = False
        try:
            with llm_concurrency_guard(
                session_id=ctx.session_id if ctx and ctx.durable_scope else None,
                provider="gemini",
                session_factory=self.store.maker,
            ):
                if ctx is not None:
                    ctx.check_guard("gemini_count_dispatch")
                dispatch_key = self.store.dispatch(
                    route,
                    attempt,
                    task,
                    difficulty,
                    deadline_monotonic=deadline,
                    authorize=lambda candidate, now: self._authorize(candidate, payload, now),
                )
                key = dispatch_key or key
                sent = True
                timeout = _remaining(deadline)
                count = provider.count_input(
                    client, key, route.model, payload, timeout_seconds=timeout
                )
        except GatewayError as exc:
            self.store.finish(route, attempt, error=exc, unsent=not sent, latency_ms=_ms(started))
            raise
        except BaseException:
            if not sent:
                self.store.finish(route, attempt, unsent=True)
            raise
        self.store.finish(route, attempt, usage=Usage(input=count), latency_ms=_ms(started))
        if ctx is not None:
            ctx.check_guard("gemini_count_response")
        _remaining(deadline)
        return count + 32

    def _generate(
        self,
        client: httpx.Client,
        route: Route,
        task: GeminiTask,
        difficulty: int,
        system: str,
        message: str,
        payload: dict[str, Any],
        reserved: int,
        output_bound: int,
        sends: int,
        deadline: float,
        logical_turn_id: str,
        *,
        allocation: str,
    ) -> GatewayResult:
        ctx = get_execution_context()
        budget_held = False
        reservation_id: str | None = None
        sent = False
        attempt = self.store.enqueue(
            route,
            task,
            difficulty,
            reserved,
            logical_turn_id=logical_turn_id,
            allocation=allocation,
        )
        if (record := GEMINI_ATTEMPT_RECORDER.get()) is not None:
            record(attempt)
        unsent_error = GatewayError("NOT_DISPATCHED")
        try:
            queue_end = min(deadline, time.monotonic() + self.settings.gemini_gateway_queue_seconds)
            while True:
                if ctx is not None:
                    ctx.check_guard("gemini_generation_admission")
                if time.monotonic() >= queue_end:
                    raise GatewayError("QUEUE_TIMEOUT")
                key, wait = self.store.try_admit(
                    attempt, route, task, difficulty, output_bound=output_bound
                )
                if key is not None:
                    break
                time.sleep(min(wait, 0.4, max(0, queue_end - time.monotonic())))

            if time.monotonic() >= deadline:
                raise GatewayError("GATEWAY_DEADLINE")
            if ctx is not None and not ctx.durable_scope:
                reservation_id = ctx.before_llm_call(
                    LlmRequestDescriptor(
                        provider="gemini",
                        model=route.model,
                        system_prompt=system,
                        user_message=message,
                        output_token_limit=output_bound,
                        thinking_token_allowance=None,
                        attempt_number=sends,
                        is_fallback_model=sends > 1,
                    )
                )
                budget_held = True

            try:
                with llm_concurrency_guard(
                    session_id=ctx.session_id if ctx else None,
                    provider="gemini",
                    session_factory=self.store.maker,
                ):
                    started = time.monotonic()
                    timeout, dispatch_key = self._dispatch(
                        route, attempt, task, difficulty, deadline, payload
                    )
                    key = dispatch_key or key
                    sent = True
                    try:
                        generation = provider.generate(
                            client, key, route.model, payload, timeout_seconds=timeout
                        )
                    except GatewayError as exc:
                        self._record(
                            route,
                            attempt,
                            exc,
                            Usage(),
                            _ms(started),
                            reservation_id=reservation_id,
                        )
                        raise
                    error = GatewayError(generation.error, 200) if generation.error else None
                    if error is None:
                        try:
                            LLMModelAdapter._extract_json_dict(generation.text)
                        except (TypeError, ValueError):
                            error = GatewayError("INVALID_STRUCTURED_OUTPUT", 200)
                    self._record(
                        route,
                        attempt,
                        error,
                        generation.usage,
                        _ms(started),
                        reservation_id=reservation_id,
                        generation=generation,
                    )
                    if ctx is not None:
                        ctx.check_guard("gemini_generation_response")
                    _remaining(deadline)
                    if error:
                        raise error
                    return GatewayResult(replace(generation, attempt_id=attempt), route, sends)
            except AppError as exc:
                if not sent and exc.status_code == 429:
                    raise GatewayError("CONCURRENCY_LIMIT") from None
                raise
        except GatewayError as exc:
            unsent_error = exc
            raise
        finally:
            if not sent:
                self.store.finish(route, attempt, error=unsent_error, unsent=True)
                if budget_held and ctx is not None and ctx.release_llm_reservation is not None:
                    ctx.release_llm_reservation(reservation_id)

    def _dispatch(
        self,
        route: Route,
        attempt: str,
        task: GeminiTask,
        difficulty: int,
        deadline: float,
        payload: dict[str, Any],
        *,
        legacy_key: str | None = None,
    ) -> tuple[float, str | None]:
        ctx = get_execution_context()
        if ctx is not None:
            ctx.check_guard("gemini_generation_dispatch")
        _remaining(deadline)
        key = self.store.dispatch(
            route,
            attempt,
            task,
            difficulty,
            deadline_monotonic=deadline,
            authorize=lambda candidate, now: self._authorize(candidate, payload, now),
            legacy_key=legacy_key,
        )
        return _remaining(deadline), key

    def run_legacy_once(
        self,
        client: httpx.Client,
        key: str,
        model: str,
        payload: dict[str, Any],
        *,
        deadline: float,
        logical_turn_id: str,
    ) -> Generation:
        # The legacy credential is never copied into the Gateway store.
        route = Route("legacy", LEGACY_PROJECT, model, False, None, None, None)
        output = self._authorize(route, payload)
        self.store.recover_expired(route)
        reserved = provider.local_input_bound(payload)
        try:
            attempt = self.store.reserve_legacy(route, reserved, output, logical_turn_id)
        except BudgetExhaustedError:
            self.store.note_budget_denial()
            raise
        start = time.monotonic()
        sent = False
        try:
            ctx = get_execution_context()
            with llm_concurrency_guard(
                session_id=ctx.session_id if ctx and ctx.durable_scope else None,
                provider="gemini",
                session_factory=self.store.maker,
            ):
                timeout, _ = self._dispatch(
                    route,
                    attempt,
                    GeminiTask.STRUCTURED,
                    1,
                    deadline,
                    payload,
                    legacy_key=key,
                )
                sent = True
                generation = provider.generate(client, key, model, payload, timeout_seconds=timeout)
        except GatewayError as exc:
            self.store.finish(route, attempt, error=exc, unsent=not sent, latency_ms=_ms(start))
            raise
        except BaseException as exc:
            if not sent:
                self.store.finish(route, attempt, unsent=True)
                if isinstance(exc, AppError) and exc.status_code == 429:
                    raise GatewayError("CONCURRENCY_LIMIT") from None
            raise
        error = GatewayError(generation.error, 200) if generation.error else None
        if error is None:
            try:
                LLMModelAdapter._extract_json_dict(generation.text)
            except (TypeError, ValueError):
                error = GatewayError("INVALID_STRUCTURED_OUTPUT", 200)
        self.store.finish(
            route,
            attempt,
            error=error,
            usage=generation.usage,
            latency_ms=_ms(start),
            model_version=generation.model_version,
            finish_reason=generation.finish_reason,
            structured_result="JSON_VALID"
            if error is None
            else "JSON_INVALID"
            if error.code == "INVALID_STRUCTURED_OUTPUT"
            else None,
        )
        if ctx is not None:
            ctx.check_guard("gemini_generation_response")
        _remaining(deadline)
        return replace(generation, attempt_id=attempt)

    def _record(
        self,
        route: Route,
        attempt: str,
        error: GatewayError | None,
        usage: Usage,
        latency_ms: int,
        *,
        reservation_id: str | None,
        generation: Generation | None = None,
    ) -> None:
        ctx = get_execution_context()
        try:
            self.store.finish(
                route,
                attempt,
                error=error,
                usage=usage,
                latency_ms=latency_ms,
                model_version=generation.model_version if generation else None,
                finish_reason=generation.finish_reason if generation else None,
                structured_result="JSON_VALID"
                if error is None
                else "JSON_INVALID"
                if error.code == "INVALID_STRUCTURED_OUTPUT"
                else None,
            )
        finally:
            if ctx is not None and not ctx.durable_scope:
                ctx.record_llm_outcome(
                    LlmInvocationRecord(
                        provider="gemini",
                        model_name=route.model,
                        succeeded=error is None,
                        timed_out=error is not None and error.code == "PROVIDER_TIMEOUT",
                        reservation_id=reservation_id,
                        usage=usage,
                        model_version=generation.model_version if generation else None,
                        finish_reason=generation.finish_reason if generation else None,
                        structured_result=(
                            "JSON_VALID"
                            if error is None
                            else "JSON_INVALID"
                            if error.code == "INVALID_STRUCTURED_OUTPUT"
                            else None
                        ),
                        prompt_tokens=usage.input,
                        completion_tokens=usage.output,
                        thinking_tokens=usage.thinking,
                        total_tokens=usage.total,
                        tokens_unknown=usage.total is None,
                        output_truncated=error is not None and error.code == "OUTPUT_TRUNCATED",
                        failure_category=error.code if error else None,
                        error_summary=error.code if error else None,
                    )
                )


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise GatewayError("GATEWAY_DEADLINE")
    return remaining


def _ms(start: float) -> int:
    return round((time.monotonic() - start) * 1000)


class ManagedGeminiAdapter:
    """Adapter instances have no shared mutable per-call state or attached provider key."""

    mode = ModelMode.LLM_API
    adapter_name = "ManagedGeminiGateway"

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.gateway = GeminiGateway(settings, client)

    def _result(
        self,
        task: GeminiTask,
        difficulty: int,
        system: str,
        message: str,
        *,
        project: str | None = None,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
        max_retries_override: int | None = None,
        allow_fallback: bool = True,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        started = time.monotonic()
        result = self.gateway.run(
            task,
            difficulty,
            system,
            message,
            project=project,
            timeout_seconds=timeout_seconds,
            deadline_monotonic=deadline_monotonic,
            max_retries_override=max_retries_override,
            allow_fallback=allow_fallback,
        )
        usage = result.generation.usage
        try:
            parsed = LLMModelAdapter._extract_json_dict(result.generation.text)
        except (TypeError, ValueError):
            raise GatewayError("INVALID_STRUCTURED_OUTPUT") from None
        return parsed, {
            "_attempt_id": result.generation.attempt_id,
            "model_mode": self.mode,
            "adapter_name": self.adapter_name,
            "provider": "gemini",
            "model_name": result.route.model,
            "is_fallback": False,
            "prompt_tokens": usage.input or 0,
            "completion_tokens": usage.output or 0,
            "total_tokens": usage.total
            or sum((usage.input or 0, usage.output or 0, usage.thinking or 0)),
            "latency_ms": _ms(started),
            "retry_count": result.attempts - 1,
            "fallback_reason": "GATEWAY_FAILOVER" if result.attempts > 1 else None,
        }

    def generate_plan(self, context: InvestigationContext) -> ModelInvocationResult:
        system, message = ContextBuilder.build_llm_messages(context)
        difficulty = 2 if context.step_number >= 3 or context.validation_error_feedback else 1
        parsed, meta = self._result(GeminiTask.PLANNER, difficulty, system, message)
        attempt = meta.pop("_attempt_id")
        try:
            plan = Plan.model_validate(parsed)
        except ValueError:
            self.gateway.store.record_plan_status(attempt, "INVALID_PLAN")
            raise GatewayError("INVALID_PLAN") from None
        if plan.case_id != context.case_id:
            self.gateway.store.record_plan_status(attempt, "PLAN_CASE_MISMATCH")
            raise GatewayError("PLAN_CASE_MISMATCH")
        self.gateway.store.record_plan_status(attempt, "PLAN_SCHEMA_VALID")
        return ModelInvocationResult(plan=plan, **meta)

    def generate_structured_json(
        self,
        system_prompt: str,
        user_message: str,
        *,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
        max_retries_override: int | None = None,
        allow_fallback: bool = True,
    ) -> StructuredJsonInvocationResult:
        task, difficulty = GEMINI_TASK.get()
        data, meta = self._result(
            task,
            difficulty,
            system_prompt,
            user_message,
            timeout_seconds=timeout_seconds,
            deadline_monotonic=deadline_monotonic,
            max_retries_override=max_retries_override,
            allow_fallback=allow_fallback,
        )
        return StructuredJsonInvocationResult(data=data, **meta)

    def _structured(
        self,
        task: GeminiTask,
        difficulty: int,
        system: str,
        message: str,
        *,
        project: str | None = None,
    ) -> StructuredJsonInvocationResult:
        data, meta = self._result(task, difficulty, system, message, project=project)
        return StructuredJsonInvocationResult(data=data, **meta)

    def generate_independent(
        self,
        requests: Sequence[tuple[GeminiTask, int, str, str]],
        *,
        project: str,
        concurrency: int = 2,
    ) -> list[StructuredJsonInvocationResult]:
        """Run independent, read-only model tasks in a single authorized Project."""
        if not 1 <= len(requests) <= 8 or not 1 <= concurrency <= 4:
            raise ValueError("Pass 1–8 independent requests with concurrency 1–4")
        if concurrency == 1:
            return [self._structured(*request, project=project) for request in requests]
        with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="gemini") as pool:
            futures = [
                pool.submit(
                    copy_context().run, partial(self._structured, *request, project=project)
                )
                for request in requests
            ]
            return [future.result() for future in futures]
