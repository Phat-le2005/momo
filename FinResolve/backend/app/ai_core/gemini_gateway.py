"""Managed Gemini dispatch using the existing ModelAdapter and Supervisor budgets."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from functools import partial
from typing import Any

import httpx

from app.ai_core import gemini_provider as provider
from app.ai_core.context import ContextBuilder, InvestigationContext
from app.ai_core.gemini_store import FAILOVER_ERRORS, GeminiStore
from app.ai_core.gemini_types import (
    GatewayError,
    GatewayResult,
    GeminiTask,
    Generation,
    Route,
    Usage,
)
from app.ai_core.model_adapter import (
    LLMModelAdapter,
    ModelInvocationResult,
    StructuredJsonInvocationResult,
)
from app.ai_core.schemas import Plan
from app.ai_core.telemetry import (
    LlmInvocationRecord,
    LlmRequestDescriptor,
    get_execution_context,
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


class GeminiGateway:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.store = GeminiStore(settings)
        self.client = client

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
    ) -> GatewayResult:
        routes = self.store.routes(task, difficulty, project, account_id=account_id, model=model)
        if not routes:
            raise GatewayError("NO_VERIFIED_ROUTE")
        deadline = time.monotonic() + self.settings.model_timeout_seconds
        last_error: GatewayError | None = None
        unavailable: set[tuple[str, str]] = set()
        sends = 0
        probes = 0
        for route in routes:
            if probes > self.settings.model_max_retries or time.monotonic() >= deadline:
                break
            if (route.project, route.model) in unavailable:
                continue
            probes += 1
            client = self.client or httpx.Client(
                timeout=max(0.1, (deadline - time.monotonic()) / 2),
                trust_env=False,
            )
            try:
                reserved = self._count(client, route, task, difficulty, system, message, deadline)
                sends += 1
                return self._generate(
                    client,
                    route,
                    task,
                    difficulty,
                    system,
                    message,
                    reserved,
                    sends,
                    deadline,
                )
            except GatewayError as exc:
                last_error = exc
                if exc.code not in FAILOVER_ERRORS:
                    raise
                if exc.code in ("PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE"):
                    unavailable.add((route.project, route.model))
            finally:
                if self.client is None:
                    client.close()
        raise last_error or GatewayError("GATEWAY_DEADLINE")

    def _count(
        self,
        client: httpx.Client,
        route: Route,
        task: GeminiTask,
        difficulty: int,
        system: str,
        message: str,
        deadline: float,
    ) -> int:
        ctx = get_execution_context()
        wait_end = min(deadline, time.monotonic() + self.settings.gemini_gateway_queue_seconds)
        while True:
            if ctx is not None:
                ctx.check_guard("gemini_count_admission")
            try:
                attempt, key = self.store.count_lease(route, task, difficulty)
                break
            except GatewayError as exc:
                remaining = wait_end - time.monotonic()
                if exc.retry_after is None or exc.retry_after > remaining:
                    raise
                time.sleep(min(0.4, max(0.05, exc.retry_after)))
        if (record := GEMINI_ATTEMPT_RECORDER.get()) is not None:
            record(attempt)
        payload = provider.generation_payload(route.model, system, message)
        started = time.monotonic()
        try:
            count = provider.count_input(client, key, route.model, payload)
        except GatewayError as exc:
            self.store.finish(route, attempt, error=exc, latency_ms=_ms(started))
            raise
        self.store.finish(route, attempt, usage=Usage(input=count), latency_ms=_ms(started))
        # Allow for provider framing not represented by the preflight metadata.
        return count + 32

    def _generate(
        self,
        client: httpx.Client,
        route: Route,
        task: GeminiTask,
        difficulty: int,
        system: str,
        message: str,
        reserved: int,
        sends: int,
        deadline: float,
    ) -> GatewayResult:
        ctx = get_execution_context()
        budget_held = False
        reservation_id: str | None = None
        sent = False
        attempt = self.store.enqueue(route, task, difficulty, reserved)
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
                key, wait = self.store.try_admit(attempt, route, task, difficulty)
                if key is not None:
                    break
                time.sleep(min(wait, 0.4, max(0, queue_end - time.monotonic())))

            if time.monotonic() >= deadline:
                raise GatewayError("GATEWAY_DEADLINE")
            if ctx is not None:
                reservation_id = ctx.before_llm_call(
                    LlmRequestDescriptor(
                        provider="gemini",
                        model=route.model,
                        system_prompt=system,
                        user_message=message,
                        output_token_limit=provider.OUTPUT_LIMIT,
                        thinking_token_allowance=256,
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
                    sent = True
                    started = time.monotonic()
                    payload = provider.generation_payload(route.model, system, message)
                    try:
                        generation = provider.generate(client, key, route.model, payload)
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
                    if error:
                        raise error
                    return GatewayResult(generation, route, sends)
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
            self.store.finish(route, attempt, error=error, usage=usage, latency_ms=latency_ms)
        finally:
            if ctx is not None:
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
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        started = time.monotonic()
        result = self.gateway.run(task, difficulty, system, message, project=project)
        usage = result.generation.usage
        try:
            parsed = LLMModelAdapter._extract_json_dict(result.generation.text)
        except (TypeError, ValueError):
            raise GatewayError("INVALID_STRUCTURED_OUTPUT") from None
        return parsed, {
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
        try:
            plan = Plan.model_validate(parsed)
        except ValueError:
            raise GatewayError("INVALID_PLAN") from None
        if plan.case_id != context.case_id:
            raise GatewayError("PLAN_CASE_MISMATCH")
        return ModelInvocationResult(plan=plan, **meta)

    def generate_structured_json(
        self,
        system_prompt: str,
        user_message: str,
    ) -> StructuredJsonInvocationResult:
        task, difficulty = GEMINI_TASK.get()
        return self._structured(task, difficulty, system_prompt, user_message)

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
