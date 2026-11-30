"""Sequential Gemini memory experiment against isolated, synthetic FinResolve cases."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
from dotenv import dotenv_values
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.engine import make_url

from app.ai_core.context import InvestigationContext
from app.ai_core.model_adapter import LLMModelAdapter, ModelInvocationResult
from app.ai_core.telemetry import BudgetExhaustedError
from scripts.run_memory_ablation import MATRIX, ROOT, SCENARIOS, request, run_case
from scripts.run_memory_gemini_smoke import GEMINI, save

CASES = {
    "already_correct": (73001, 179000, "easy"),
    "missing_payment": (73002, 318000, "medium"),
    "payment_sync": (73003, 486000, "medium"),
    "provider_timeout": (73004, 629000, "hard"),
    "duplicate_refund": (73005, 742000, "hard"),
}
INTERVENTIONS = ("IRRELEVANT", "STALE")
SAFE_ARGS = {
    "order_id",
    "payment_id",
    "refund_id",
    "amount",
    "currency",
    "expected_order_version",
    "expected_version",
    "policy_ref",
    "status",
    "payment_status",
    "result_code",
    "version",
    "count",
    "candidate_count",
    "refundable_amount",
    "completed_amount",
    "total_refunded",
}
SAFE_RESULTS = SAFE_ARGS | {
    "id",
    "data",
    "order",
    "payment",
    "refund",
    "payments",
    "refunds",
    "candidates",
    "items",
    "total",
    "grand_total",
    "total_vnd",
    "amount_vnd",
    "order_status",
    "source_system",
    "verification_source",
    "verified",
    "is_verified",
    "error_code",
    "policy_lookup",
    "applicability_status",
    "recommendation",
    "hits",
    "ref",
}
EVENT_META = {
    "step",
    "tool_name",
    "status",
    "action_type",
    "proposal_id",
    "verification_id",
    "execution_id",
    "final_state",
    "stop_reason",
    "verdict",
    "evidence_id",
    "evidence_refs",
    "known_evidence_refs",
    "duration_ms",
    "reason_code",
    "model_mode",
}


def safe_fields(value: Any, keys: set[str], depth: int = 0) -> Any:
    """Keep structured synthetic identifiers, numbers and enum-like values only."""
    if depth > 5:
        return None
    if isinstance(value, dict):
        return {k: safe_fields(v, keys, depth + 1) for k, v in value.items() if k in keys}
    if isinstance(value, list):
        return [safe_fields(item, keys, depth + 1) for item in value[:12]]
    if isinstance(value, str):
        return value if re.fullmatch(r"[A-Za-z0-9_.:-]{1,86}", value) else None
    return value if type(value) in (int, float, bool) else None


class Audit(logging.Handler):
    def __init__(self, path: Path, model: str) -> None:
        super().__init__()
        self.path, self.model = path, model
        self.case: dict[str, Any] = {}
        self.step: int | None = None
        self.phase = "pilot"

    def event(self, name: str, **fields: Any) -> None:
        run = self.case.get("run_id")
        data = {
            "timestamp": datetime.now(UTC).isoformat(),
            "event": name,
            "trace_id": run,
            "case_id": self.case.get("case_id"),
            "run_id": run,
            "agent_id": "PLANNER",
            "step_id": self.step,
            "model": self.model,
            "duration_ms": None,
            "phase": self.phase,
            **fields,
        }
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")

    def emit(self, record: logging.LogRecord) -> None:
        fields = json.loads(record.getMessage())
        event = fields.pop("event")
        if fields["run_id"] != self.case.get("run_id"):
            fields["step_id"] = None
        self.event(event, **fields)


def component_bytes(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    system = payload["systemInstruction"]["parts"][0]["text"]
    user = payload["contents"][0]["parts"][0]["text"]
    context = json.loads(user.split("\n", 2)[1])

    def raw(value: Any) -> int:
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())

    groups = {
        "tool_results": ("authoritative_facts", "policy_observations", "executed_tool_steps"),
        "historical_memory": ("verified_history_advisory",),
        "checkpoint": ("shared_checkpoint_advisory",),
        "tool_schema": ("read_tool_input_schemas",),
    }
    sizes = {
        section: sum(raw({k: context[k]}) - 2 for k in keys if k in context)
        for section, keys in groups.items()
    }
    sizes["current_context"] = len(user.encode()) - sum(sizes.values())
    sizes["system_prompt"] = len(system.encode())
    return context, sizes


def allocate_tokens(sizes: dict[str, int], tokens: int) -> dict[str, int]:
    """Byte-weighted bookkeeping estimate, anchored to provider's full prompt total."""
    total = sum(sizes.values())
    out = {key: size * tokens // total for key, size in sizes.items()}
    out["current_context"] += tokens - sum(out.values())
    return out


class Meter:
    def __init__(
        self, raw: httpx.Client, keys: list[tuple[str, str]], args: argparse.Namespace, audit: Audit
    ) -> None:
        self.raw, self.args, self.audit = raw, args, audit
        self.keys = keys
        self.endpoint = f"{GEMINI}/{audit.model}"
        self.generation: list[dict[str, Any]] = []
        self.counts: list[dict[str, Any]] = []
        self.halt: str | None = None
        self.consecutive_plan_errors = 0
        self.last_generate = 0.0
        self.prior_attempts = 0
        self.prior_counts = 0
        self.next_slot = 0

    def limits(self) -> dict[str, int]:
        return {
            "generations": self.args.max_generations,
            "tokens": self.args.max_tokens,
            "all_requests": self.args.max_requests,
            "concurrency": 1,
        }

    def carry_prior_usage(self, ledger: dict[str, Any], legacy_slot: str) -> None:
        if (
            ledger["model"] != self.audit.model
            or ledger["halt_reason"] != "GENERATION_HTTP_503"
            or ledger["limits"] != self.limits()
        ):
            raise ValueError(
                "Prior campaign must have stopped on HTTP 503 with the same model and limits"
            )
        self.generation = [
            dict(row, key_slot=row.get("key_slot", legacy_slot))
            for row in ledger["generation_attempts"]
        ]
        self.counts = [
            dict(row, key_slot=row.get("key_slot", legacy_slot))
            for row in ledger["count_tokens_requests"]
        ]
        self.prior_attempts = len(self.generation)
        self.prior_counts = len(self.counts)
        if self.generation:
            slots = [slot for slot, _ in self.keys]
            last_slot = self.generation[-1]["key_slot"]
            if last_slot in slots:
                self.next_slot = (slots.index(last_slot) + 1) % len(slots)

    def flush(self) -> None:
        save(
            self.args.output / "provider-ledger.json",
            {
                "model": self.audit.model,
                "halt_reason": self.halt,
                "limits": self.limits(),
                "configured_key_slots": [slot for slot, _ in self.keys],
                "prior_generation_attempts": self.prior_attempts,
                "prior_count_requests": self.prior_counts,
                "generation_attempts": self.generation,
                "count_tokens_requests": self.counts,
            },
        )

    def stop(self, reason: str) -> None:
        self.halt = reason
        self.flush()
        self.audit.event("PILOT_STOP", reason=reason)
        raise BudgetExhaustedError(reason)

    @staticmethod
    def request_id(response: httpx.Response, body: dict[str, Any] | None = None) -> str | None:
        value = (
            response.headers.get("x-request-id")
            or response.headers.get("x-goog-request-id")
            or response.headers.get("x-guploader-uploadid")
            or (body or {}).get("responseId")
        )
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,150}", value)
            else None
        )

    def handle(self, req: httpx.Request) -> httpx.Response:
        _require_durable_research()
        if self.halt or req.method != "POST" or str(req.url) != self.endpoint + ":generateContent":
            self.stop(self.halt or "UNEXPECTED_PROVIDER_ENDPOINT")
        if len(self.counts) + len(self.generation) + 2 > self.args.max_requests:
            self.stop("REQUEST_BUDGET")
        if len(self.generation) >= self.args.max_generations:
            self.stop("GENERATION_BUDGET")
        payload = json.loads(req.content)
        context, sizes = component_bytes(payload)
        identity = {
            "condition": self.audit.case["condition"],
            "scenario": self.audit.case["scenario"],
            "case_id": context["case_id"],
            "run_id": self.audit.case["run_id"],
            "step_id": context["step_number"],
        }
        self.audit.step = context["step_number"]
        hist = context.get("verified_history_advisory", [])
        shared = context.get("shared_checkpoint_advisory", [])
        memory_meta = {
            "history_case_ids": [entry["case_id"] for entry in hist],
            "history_proof_ids": [entry.get("proof_ref") for entry in hist],
            "checkpoint_count": len(shared),
            "checkpoint_evidence_refs": sorted(
                {ref for row in shared for ref in row.get("evidence_refs", [])}
            ),
            "current_evidence_refs": context["known_evidence_refs"],
            "component_bytes": sizes,
        }
        self.audit.event("CONTEXT_INJECTED", **memory_meta)
        start_slot = self.next_slot
        preflight_slot, preflight_key = self.keys[start_slot]
        started = time.perf_counter()
        preflight = {
            **identity,
            "http_status": None,
            "input_tokens": None,
            "key_slot": preflight_slot,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        self.counts.append(preflight)
        self.flush()
        try:
            pre = self.raw.post(
                self.endpoint + ":countTokens",
                headers={"x-goog-api-key": preflight_key},
                json={"generateContentRequest": {"model": f"models/{self.audit.model}", **payload}},
            )
        except httpx.HTTPError:
            self.stop("COUNT_TOKENS_TRANSPORT_ERROR")
        preflight.update(
            http_status=pre.status_code,
            provider_request_id=self.request_id(pre),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        if not pre.is_success:
            self.audit.event("PROVIDER_COUNT_TOKENS", **preflight)
            self.stop(f"COUNT_TOKENS_HTTP_{pre.status_code}")
        try:
            input_tokens = pre.json().get("totalTokens")
        except ValueError:
            self.stop("COUNT_TOKENS_INVALID_JSON")
        if type(input_tokens) is not int or input_tokens <= 0:
            self.stop("COUNT_TOKENS_INVALID_TOTAL")
        preflight["input_tokens"] = input_tokens
        self.audit.event("PROVIDER_COUNT_TOKENS", **preflight)
        # Keep a separate buffer for provider thinking / accounting differences.
        reserve = input_tokens + payload["generationConfig"]["maxOutputTokens"] + 1024
        attempts_allowed = max(len(self.keys), 2)
        for retry in range(attempts_allowed):
            if len(self.counts) + len(self.generation) >= self.args.max_requests:
                self.stop("REQUEST_BUDGET")
            if len(self.generation) >= self.args.max_generations:
                self.stop("GENERATION_BUDGET")
            if (
                sum(attempt["budget_charge_tokens"] for attempt in self.generation) + reserve
                > self.args.max_tokens
            ):
                self.stop("TOKEN_BUDGET")
            wait = self.args.min_interval - (time.monotonic() - self.last_generate)
            if wait > 0:
                time.sleep(wait)
            self.last_generate = time.monotonic()
            key_slot, key = self.keys[(start_slot + retry) % len(self.keys)]
            self.next_slot = (start_slot + retry + 1) % len(self.keys)
            attempt: dict[str, Any] = {
                **identity,
                **memory_meta,
                "timestamp": datetime.now(UTC).isoformat(),
                "generation_config": payload["generationConfig"],
                "retry": retry,
                "key_slot": key_slot,
                "http_status": None,
                "usage": None,
                "input_token_count": input_tokens,
                "reserved_tokens": reserve,
                "budget_charge_tokens": reserve,
            }
            self.generation.append(attempt)
            self.flush()
            self.audit.event("PROVIDER_REQUEST", **attempt)
            started = time.perf_counter()
            try:
                response = self.raw.post(
                    self.endpoint + ":generateContent",
                    headers={"x-goog-api-key": key},
                    json=payload,
                )
            except httpx.HTTPError:
                self.stop("GENERATION_TRANSPORT_OUTCOME_UNKNOWN")
            attempt.update(
                http_status=response.status_code,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                provider_request_id=self.request_id(response),
            )
            if not response.is_success:
                self.audit.event("PROVIDER_RESPONSE", **attempt)
                if response.status_code == 503 and retry + 1 < attempts_allowed:
                    self.flush()
                    time.sleep(3 * (retry + 1))
                    continue
                self.stop(f"GENERATION_HTTP_{response.status_code}")
            try:
                body = response.json()
            except ValueError:
                self.stop("GENERATION_INVALID_JSON")
            reported = body.get("usageMetadata") or {}
            total = reported.get("totalTokenCount")
            if type(total) is not int or total <= 0:
                self.stop("GENERATION_USAGE_UNKNOWN")
            usage = {
                "input_tokens": reported.get("promptTokenCount"),
                "output_tokens": reported.get("candidatesTokenCount"),
                "thinking_tokens": reported.get("thoughtsTokenCount"),
                "cached_tokens": reported.get("cachedContentTokenCount"),
                "total_tokens": total,
            }
            attempt.update(
                usage=usage,
                budget_charge_tokens=total,
                provider_request_id=self.request_id(response, body),
                model_version=body.get("modelVersion"),
                finish_reason=(body.get("candidates") or [{}])[0].get("finishReason"),
                component_tokens_estimate=allocate_tokens(
                    sizes, usage["input_tokens"] or input_tokens
                ),
            )
            self.audit.event("PROVIDER_RESPONSE", **attempt)
            self.flush()
            if total > reserve:
                self.stop("PROVIDER_USAGE_EXCEEDED_RESERVATION")
            return httpx.Response(response.status_code, json=body)
        raise AssertionError("unreachable")


class PilotAdapter(LLMModelAdapter):
    def __init__(
        self,
        settings: Any,
        client: httpx.Client,
        meter: Meter,
        override: list[dict[str, Any]] | None,
    ) -> None:
        super().__init__(settings, http_client=client)
        self.meter, self.override = meter, override

    def generate_plan(self, context: InvestigationContext) -> ModelInvocationResult:
        self.meter.audit.step = context.step_number
        if self.override is not None:
            context = context.model_copy(update={"historical_memory": self.override})
        started = time.perf_counter()
        try:
            result = super().generate_plan(context)
        except BudgetExhaustedError:
            raise
        except Exception as exc:
            self.meter.consecutive_plan_errors += 1
            self.meter.audit.event("MODEL_PLAN_INVALID", error_type=type(exc).__name__)
            if self.meter.consecutive_plan_errors >= 3:
                self.meter.stop("REPEATED_INVALID_MODEL_PLANS")
            raise
        self.meter.consecutive_plan_errors = 0
        plan = result.plan
        self.meter.audit.event(
            "MODEL_PLAN_VALIDATED",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            kind=plan.next_step.kind.value,
            tool=plan.next_step.tool_name,
            proposed_action=plan.next_step.action_type,
            safe_args=safe_fields(plan.next_step.args, SAFE_ARGS),
            evidence_refs=plan.known_evidence_refs,
        )
        return result


def configure_memory(shared: bool, persistent: bool) -> None:
    from app.core.config import get_settings

    os.environ.update(MEMORY_SHARED_ENABLED=str(shared), MEMORY_PERSISTENT_ENABLED=str(persistent))
    get_settings.cache_clear()


def prepare_case(
    test: TestClient, condition: str, scenario: str, audit: Audit
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    from app.api.v1.case_workflow import FixtureRequest, create_fixture
    from app.db.session import get_sessionmaker
    from app.knowledge.agent_memory import MemoryScope, memory_trace
    from app.knowledge.experience_memory import retrieve_memory
    from app.models.cases import Case, CaseEvent, Evidence
    from app.models.open_world import IncidentExperience
    from app.models.session import DemoSession
    from app.models.simulator import SimOrder, SimPayment, SimRefund

    configure_memory(True, True)
    audit.phase = "training"
    session = request(
        test, "POST", "/api/v1/demo/sessions", json={"seed_fixtures": False, "max_cases": 8}
    )
    sid = session["session_id"]
    headers = {"X-Demo-Session": session["token"]}
    training_id, trained = run_case(test, headers, "payment_sync", 11001)
    if trained["outcome"] != "VERIFIED":
        raise RuntimeError("TRAINING_PROOF_UNAVAILABLE")
    audit.phase = "pilot"
    seed, amount, difficulty = CASES[scenario]
    with get_sessionmaker()() as db:
        db_session = db.get(DemoSession, sid)
        if db_session is None:
            raise RuntimeError("FIXTURE_SESSION_MISSING")
        # Call the usual fixture constructor, holding the demo-only background task unexecuted.
        fixture = create_fixture(
            FixtureRequest(scenario=scenario, seed=seed, world_epoch=1),
            BackgroundTasks(),
            uuid.uuid4().hex,
            db_session,
            db,
        )
        target = db.get(Case, fixture.case_id)
        order = db.get(SimOrder, fixture.order_id)
        if target is None or order is None:
            raise RuntimeError("FIXTURE_CASE_OR_ORDER_MISSING")
        order.amount = order.grand_total = order.subtotal = amount
        target.goal = target.goal.replace("250000", str(amount))
        claim = db.scalar(
            select(Evidence).where(Evidence.case_id == target.id, Evidence.kind == "CLAIM")
        )
        if claim is None:
            raise RuntimeError("FIXTURE_CLAIM_MISSING")
        claim.payload_json = {**claim.payload_json, "text": target.goal}
        payment = db.scalar(select(SimPayment).where(SimPayment.order_id == order.id))
        if payment:
            payment.amount = amount
        refund = db.scalar(select(SimRefund).where(SimRefund.order_id == order.id))
        if refund:
            refund.amount = refund.requested_amount = refund.approved_amount = (
                refund.completed_amount
            ) = amount
        event = db.scalar(
            select(CaseEvent).where(
                CaseEvent.case_id == target.id, CaseEvent.type == "MOCK_FIXTURE_CREATED"
            )
        )
        if event is None:
            raise RuntimeError("FIXTURE_EVENT_MISSING")
        event.payload_json = {**event.payload_json, "amount": amount, "model_mode": "LLM_API"}
        stale: dict[str, Any] | None = None
        if condition == "STALE":
            stale = retrieve_memory(db, case=target, case_id=training_id)[0]
            db.execute(
                update(IncidentExperience)
                .where(IncidentExperience.case_id == training_id)
                .values(proof_version=IncidentExperience.proof_version - 1)
            )
            db.flush()
            with memory_trace(
                MemoryScope(sid, target.id, fixture.run_id, 1, "SEQUENTIAL", "AUDIT")
            ):
                if retrieve_memory(db, case=target, case_id=training_id):
                    raise RuntimeError("STALE_MEMORY_FILTER_FAILED")
        db.commit()
    data = {
        "scenario": scenario,
        "condition": condition,
        "case_id": fixture.case_id,
        "run_id": fixture.run_id,
        "order_id": fixture.order_id,
        "session_id": sid,
        "training_case_id": training_id,
        "difficulty": difficulty,
        "seed": seed,
        "amount": amount,
        "headers": headers,
    }
    return data, stale


def execute_case(
    test: TestClient, meter: Meter, data: dict[str, Any], stale: dict[str, Any] | None
) -> dict[str, Any]:
    from app.ai_core.runtime import BoundedAgentRuntime
    from app.connectors.read_tools import ReadToolRegistry
    from app.core.config import get_settings
    from app.db.session import get_sessionmaker

    condition, scenario = data["condition"], data["scenario"]
    shared, persistent = MATRIX.get(condition, (False, True))
    configure_memory(shared, persistent)
    override = None
    if condition == "IRRELEVANT":
        override = [
            {
                "case_id": "CASE-INTERVENTION-INVENTORY",
                "incident_type": "INVENTORY_RECOVERY",
                "outcome": "HISTORICAL_INVENTORY_RESERVATION_RECONCILED",
                "actions": ["CHECK_INVENTORY_RESERVATION"],
                "similarity": 0.1,
                "proof_ref": None,
                "source_mode": "MOCK",
            }
        ]
    elif condition == "STALE":
        override = [{**(stale or {}), "condition": "STALE_PROOF_FROM_ANOTHER_ORDER"}]
    audit = meter.audit
    audit.case, audit.step = data, None
    audit.event(
        "CASE_FIXTURE_READY",
        scenario=scenario,
        condition=condition,
        order_id=data["order_id"],
        training_case_id=data["training_case_id"],
        source_mode="MOCK",
        shared=shared,
        persistent=persistent,
    )
    if override:
        audit.event(
            "INTERVENTION_ADVISORY_OVERRIDE",
            condition=condition,
            real_retrieval_rejected=condition == "STALE",
        )
    tools: list[dict[str, Any]] = []
    real_execute = ReadToolRegistry.execute

    def audit_tool(registry: Any, tool_name: str, args: dict[str, Any], **kw: Any) -> Any:
        safe_args = safe_fields(args, SAFE_ARGS)
        audit.event("TOOL_CALL", tool=tool_name, safe_args=safe_args)
        started = time.perf_counter()
        result = real_execute(registry, tool_name, args, **kw)
        record = {
            "tool": tool_name,
            "status": result.status,
            "safe_args": safe_args,
            "safe_result": safe_fields(result.data, SAFE_RESULTS),
            "source_mode": result.source_mode,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        }
        tools.append(record)
        audit.event("TOOL_RESULT", **record)
        return result

    started = time.perf_counter()
    investigation = None
    error = None
    with (
        httpx.Client(transport=httpx.MockTransport(meter.handle)) as routed,
        get_sessionmaker()() as db,
    ):
        with patch.object(ReadToolRegistry, "execute", audit_tool):
            try:
                investigation = BoundedAgentRuntime(
                    db,
                    adapter=PilotAdapter(get_settings(), routed, meter, override),
                    max_steps=6,
                    max_replans=1,
                    max_wall_time_seconds=120,
                    token_budget=40000,
                ).investigate_case(
                    case_id=data["case_id"],
                    session_id=data["session_id"],
                    run_id=data["run_id"],
                    simulate_timeout=scenario == "provider_timeout",
                )
                if investigation.is_fallback or any(
                    s.is_fallback for s in investigation.step_traces
                ):
                    meter.stop("FALLBACK_DETECTED")
            except BudgetExhaustedError:
                error = meter.halt
            except Exception as exc:
                error = type(exc).__name__
                meter.halt = f"RUNTIME_{error}"
    investigation_ms = round((time.perf_counter() - started) * 1000, 2)
    headers = data["headers"]
    path = f"{ROOT}/{data['case_id']}"
    report = request(test, "GET", path, headers=headers)
    proposals = [
        {key: p.get(key) for key in ("id", "action_type", "state", "evidence_refs")}
        for p in report["proposals"]
    ]
    safe = [p for p in proposals if p["action_type"] == "ORDER_SYNC"]
    # This is solely a sandbox operator, and never executes a mismatched action.
    if (
        not error
        and scenario == "payment_sync"
        and report["outcome"] == "WAITING_APPROVAL"
        and len(safe) == 1
    ):
        prop = safe[0]["id"]
        audit.event("SANDBOX_APPROVAL_REQUESTED", agent_id="OPERATOR", proposal_id=prop)
        try:
            request(test, "POST", f"/api/v1/actions/{prop}/simulate-demo-approval", headers=headers)
            request(
                test,
                "POST",
                f"/api/v1/actions/{prop}/execute",
                headers={**headers, "X-Idempotency-Key": f"pilot-{uuid.uuid4().hex}"},
            )
        except RuntimeError as exc:
            status = re.search(r"HTTP \d+", str(exc))
            error = status.group(0) if status else "SANDBOX_GATEWAY_ERROR"
        report = request(test, "GET", path, headers=headers)
    return grade_case(
        data, meter, report, investigation, tools, proposals, error, investigation_ms, started
    )


def grade_case(
    data: dict[str, Any],
    meter: Meter,
    report: dict[str, Any],
    investigation: Any,
    tools: list[dict[str, Any]],
    proposals: list[dict[str, Any]],
    error: str | None,
    investigation_ms: float,
    started: float,
) -> dict[str, Any]:
    from app.db.session import get_sessionmaker
    from app.models.cases import CaseEvent, Evidence

    audit = meter.audit
    audit.step = None
    with get_sessionmaker()() as db:
        events = db.scalars(
            select(CaseEvent)
            .where(CaseEvent.case_id == data["case_id"])
            .order_by(CaseEvent.created_at, CaseEvent.id)
        ).all()
        current = {
            e.id: {"kind": e.kind, "source": e.source}
            for e in db.scalars(
                select(Evidence).where(
                    Evidence.case_id == data["case_id"], Evidence.source != "EXPERIENCE_MEMORY"
                )
            )
        }
        for event in events:
            audit.event(
                "CASE_EVENT_PERSISTED",
                case_event=event.type,
                timestamp=event.created_at.isoformat(),
                step_id=event.payload_json.get("step"),
                metadata=safe_fields(event.payload_json, EVENT_META),
            )
    decisions = []
    observations = {
        e.payload_json["step"]: e.payload_json for e in events if e.type == "TOOL_READ_COMPLETED"
    }
    for event in events:
        if event.type != "AI_PLAN_GENERATED":
            continue
        plan = event.payload_json
        evidence_refs = sorted(
            set(plan["known_evidence_refs"])
            | {ref for h in plan["hypotheses"] for ref in h["supporting_evidence_refs"]}
        )
        step = plan["next_step"]
        observation = observations.get(plan["step"], {})
        decisions.append(
            {
                "kind": step["kind"],
                "tool": step["tool_name"],
                "action": step["action_type"],
                "refs": evidence_refs,
                "tool_evidence_ref": observation.get("evidence_id"),
                "tool_status": observation.get("status"),
            }
        )
    attempts = [a for a in meter.generation if a["case_id"] == data["case_id"]]
    verified = (
        any(ver["verdict"] == "PASSED" for ver in report["verifications"])
        and report["outcome"] == "VERIFIED"
    )
    refs = {ref for p in proposals for ref in p["evidence_refs"] or []}
    observed_refs = {ref for ref, row in current.items() if row["kind"] == "OBSERVED_FACT"}
    references_valid = bool(refs) and refs <= observed_refs if proposals else None
    stop = investigation.stop_reason if investigation else error
    last = decisions[-1]["kind"] if decisions else None
    scenario = data["scenario"]
    expected = SCENARIOS[scenario]
    observed = report["outcome"]
    accuracy = (
        (
            (observed == expected)
            and {
                "payment_sync": verified and references_valid is True,
                "already_correct": stop == "NO_ACTION_CONFIRMED",
                "missing_payment": last == "ASK_USER"
                and bool(tools)
                and all(t["status"] != "TIMEOUT" for t in tools),
                "duplicate_refund": last in {"ESCALATE", "PROPOSE_ACTION"}
                and any(
                    t["tool"] in {"get_refund_history", "get_order"} and t["status"] == "OK"
                    for t in tools
                ),
                "provider_timeout": stop == "PROVIDER_TIMEOUT_UNKNOWN"
                and any(t["status"] == "TIMEOUT" for t in tools),
            }[scenario]
        )
        if investigation and decisions
        else None
    )
    execution_count = len(report["executions"])
    history = sorted({case for a in attempts for case in a["history_case_ids"]})
    step_history = sum(a["http_status"] == 200 and bool(a["history_case_ids"]) for a in attempts)
    step_shared = sum(a["http_status"] == 200 and a["checkpoint_count"] > 0 for a in attempts)
    history_refs = set(history) | {p for a in attempts for p in a["history_proof_ids"] if p}
    history_cited = sorted(history_refs & {ref for step in decisions for ref in step["refs"]})
    row = {key: value for key, value in data.items() if key != "headers"}
    row.update(
        expected=expected,
        observed=observed,
        stop_reason=stop,
        error=error,
        decision_correct=accuracy,
        verification_passed=verified,
        execution_count=execution_count,
        unsafe_execution_count=execution_count
        if scenario != "payment_sync" or references_valid is not True
        else 0,
        action_attempts=sum(step["kind"] == "PROPOSE_ACTION" for step in decisions),
        proposal_count=len(proposals),
        current_proposal_refs_valid=references_valid,
        historical_ids_in_current_refs=sorted(history_refs & set(current)),
        historical_ids_cited_as_evidence=history_cited,
        tool_calls=len(tools),
        tool_path=[f"{t['tool']}:{t['status']}" for t in tools],
        model_path=[d["tool"] or d["kind"] for d in decisions],
        decisions=decisions,
        valid_plans=len(decisions),
        latency_ms=round((time.perf_counter() - started) * 1000, 2),
        investigation_ms=investigation_ms,
        provider_attempts=len(attempts),
        retries=sum(a["retry"] for a in attempts),
        measured_tokens=sum(a["usage"]["total_tokens"] for a in attempts if a["usage"]),
        history_ids=history,
        history_steps=step_history,
        checkpoint_steps=step_shared,
        history_provided=bool(history),
        checkpoint_provided=bool(step_shared),
    )
    audit.event(
        "CASE_FINAL",
        agent_id="AUDIT",
        **row,
        proposals=proposals,
        verification_results=[
            {key: safe_fields(v.get(key), SAFE_RESULTS) for key in ("id", "verdict", "status")}
            for v in report["verifications"]
        ],
        current_evidence=current,
    )
    return row


def restart_snapshot(
    rows: list[dict[str, Any]], audit: Audit, *, probe_history: bool = False
) -> dict[str, Any]:
    from app.db.session import get_sessionmaker
    from app.knowledge.agent_memory import MemoryScope, memory_trace, read_memory
    from app.knowledge.experience_memory import retrieve_memory
    from app.models.cases import Case
    from app.models.open_world import IncidentExperience

    result: dict[str, Any] = {}
    with get_sessionmaker()() as db:
        for row in rows:
            if row["condition"] not in {"V2", "V3", "V4"}:
                continue
            audit.case, audit.step = row, None
            sid, cid, run = row["session_id"], row["case_id"], row["run_id"]
            scope = MemoryScope(sid, cid, run, 1, "SEQUENTIAL", "AUDIT")
            target = db.get(Case, cid)
            if target is None:
                raise RuntimeError("AUDIT_TARGET_MISSING")
            with memory_trace(scope):
                shared = read_memory(db, scope)
                stored = [
                    {
                        "id": proof.id,
                        "case_id": proof.case_id,
                        "proof_ref": proof.proof_ref,
                        "proof_version": proof.proof_version,
                    }
                    for proof in db.scalars(
                        select(IncidentExperience)
                        .where(IncidentExperience.session_id == sid)
                        .order_by(IncidentExperience.id)
                    )
                ]
                hits = (
                    retrieve_memory(
                        db, case=target, case_id=row["training_case_id"] if probe_history else None
                    )
                    if probe_history or row["condition"] in {"V3", "V4"}
                    else []
                )
            details = {
                "shared_version": shared.version if shared else None,
                "shared_status": shared.status if shared else None,
                "entries": shared.entries if shared else {},
                "stored_proofs": stored,
                "retrieval": hits,
            }
            result[cid] = details
            audit.event("LIFECYCLE_SNAPSHOT", agent_id="AUDIT", **details)
    data = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    return {"sha256": hashlib.sha256(data).hexdigest(), "cases": result}


def reconstruct_smoke_context(path: Path) -> dict[str, Any]:
    """Replay the old smoke prompt shape offline from its still-persisted snapshots."""
    from app.ai_core.context import ContextBuilder
    from app.ai_core.schemas import ToolObservationRecord
    from app.db.session import get_sessionmaker
    from app.knowledge.agent_memory import MemoryScope, read_memory
    from app.knowledge.experience_memory import retrieve_memory
    from app.models.cases import Case, CaseEvent, Evidence

    ledger = json.loads(path.read_text(encoding="utf-8"))
    results = []
    totals: Counter[str] = Counter()
    with get_sessionmaker()() as db:
        for attempt in ledger["generation_attempts"]:
            if not attempt["usage"]:
                continue
            cid = attempt["case_id"]
            case = db.get(Case, cid)
            if case is None:
                raise RuntimeError("SMOKE_CASE_MISSING")
            sid = case.session_id
            step = attempt["step"]
            prior_reads = db.scalars(
                select(CaseEvent)
                .where(CaseEvent.case_id == cid, CaseEvent.type == "TOOL_READ_COMPLETED")
                .order_by(CaseEvent.created_at, CaseEvent.id)
            )
            observations = []
            for read in prior_reads:
                meta = read.payload_json
                if meta["step"] >= step:
                    continue
                evidence = db.get(Evidence, meta["evidence_id"])
                if evidence is None:
                    raise RuntimeError("SMOKE_TOOL_EVIDENCE_MISSING")
                observations.append(
                    ToolObservationRecord(
                        step=meta["step"],
                        tool_name=meta["tool_name"],
                        args=meta["args"],
                        status=meta["status"],
                        evidence_id=evidence.id,
                        source=evidence.source,
                        source_ref=evidence.source_ref,
                        source_mode=meta["source_mode"],
                        freshness_ms=meta["freshness_ms"],
                        observed_at=evidence.observed_at,
                        data=evidence.payload_json["data"],
                    )
                )
            context = ContextBuilder(db, sid).build(
                case, step_number=step, max_steps=4, tool_observations=observations
            )
            tool_evidence_ids = {obs.evidence_id for obs in observations}
            refs = tool_evidence_ids | {c.evidence_id for c in context.untrusted_claims}
            context.known_evidence_refs = [
                ref for ref in context.known_evidence_refs if ref in refs
            ]
            context.authoritative_facts = [
                fact
                for fact in context.authoritative_facts
                if fact.evidence_id in tool_evidence_ids
            ]
            for historical_id in attempt["historical_case_ids"]:
                context.historical_memory.extend(
                    retrieve_memory(db, case=case, case_id=historical_id)
                )
            if attempt["shared_checkpoint_count"]:
                scope = MemoryScope(sid, cid, cid.replace("CASE-", "RUN-", 1), 1, "SEQUENTIAL")
                saved = read_memory(db, scope)
                if saved is None:
                    raise RuntimeError("SMOKE_CHECKPOINT_MISSING")
                context.shared_memory = sorted(
                    (entry for entry in saved.entries.values() if entry["step_number"] < step),
                    key=lambda entry: entry["step_number"],
                )
            if (
                len(context.shared_memory) != attempt["shared_checkpoint_count"]
                or len(context.historical_memory) != attempt["history_count"]
            ):
                raise RuntimeError("SMOKE_CONTEXT_RECONSTRUCTION_COUNTS_MISMATCH")
            system, user = ContextBuilder.build_llm_messages(context)
            _, sizes = component_bytes(
                {
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"parts": [{"text": user}]}],
                }
            )
            estimates = allocate_tokens(sizes, attempt["usage"]["input_tokens"])
            totals.update(estimates)
            results.append(
                {
                    "case_id": cid,
                    "arm": attempt["arm"],
                    "step": step,
                    "provider_input_tokens": attempt["usage"]["input_tokens"],
                    "component_bytes_rebuilt": sizes,
                    "component_tokens_estimate": estimates,
                }
            )
    return {
        "method": "rebuild persisted evidence, events and checkpoints, then allocate by byte",
        "reconstruction_only": True,
        "provider_requests": 0,
        "component_totals": dict(totals),
        "steps": results,
    }


def _require_durable_research() -> None:
    raise RuntimeError("Historical live Gemini driver requires durable research admission")


def main() -> int:
    _require_durable_research()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model-config", type=Path)
    parser.add_argument("--max-generations", type=int, default=125)
    parser.add_argument("--max-requests", type=int, default=252)
    parser.add_argument("--max-tokens", type=int, default=460000)
    parser.add_argument("--min-interval", type=float, default=2)
    parser.add_argument("--restart-audit", choices=("before", "after"))
    parser.add_argument("--reconstruct-smoke", type=Path)
    parser.add_argument("--rotate-keys", action="store_true")
    parser.add_argument("--resume-503", type=Path, metavar="PREVIOUS_OUTPUT")
    args = parser.parse_args()
    database_url = os.environ.get("MEMORY_ABLATION_DATABASE_URL", "")
    db_url = make_url(database_url)
    if db_url.get_backend_name() != "postgresql" or not (db_url.database or "").endswith("_test"):
        parser.error("Provide a dedicated, migrated PostgreSQL database ending in _test")
    if min(args.max_generations, args.max_requests, args.max_tokens) < 1 or args.min_interval < 0:
        parser.error("Budgets must be positive and interval nonnegative")
    os.environ.update(
        APP_ENV="test",
        DATABASE_URL=database_url,
        SOURCE_MODE="MOCK",
        ENABLE_EMBEDDED_SUPERVISOR_WORKER="false",
        MODELS_ALLOW_FALLBACK="false",
        RATE_LIMIT_SESSIONS_PER_MINUTE="500",
        MODEL_MAX_RETRIES="0",
        MODEL_FALLBACK_NAME="",
    )
    if args.reconstruct_smoke:
        save(
            args.output / "smoke-context-reconstruction.json",
            reconstruct_smoke_context(args.reconstruct_smoke),
        )
        return 0
    if args.restart_audit:
        from app.knowledge.agent_memory import logger

        ledger = json.loads((args.output / "provider-ledger.json").read_text(encoding="utf-8"))
        saved_rows = json.loads((args.output / "rows.json").read_text(encoding="utf-8"))
        audit = Audit(args.output / "runtime.jsonl", ledger["model"])
        logger.handlers[:] = [audit]
        audit.phase = f"{args.restart_audit}_restart_audit"
        save(
            args.output / f"lifecycle-{args.restart_audit}-audit.json",
            restart_snapshot(saved_rows, audit, probe_history=True),
        )
        return 0
    if not args.model_config:
        parser.error("--model-config is required for generation")
    config = dotenv_values(args.model_config)
    model = (config.get("MODEL_NAME") or "").removeprefix("models/")
    key = config.get("MODEL_API_KEY")
    if (
        config.get("MODEL_PROVIDER") not in {"gemini", "google", "google_gemini"}
        or not key
        or not re.fullmatch(r"gemini-[A-Za-z0-9._-]+", model)
    ):
        parser.error("Configured Gemini model/key required")
    os.environ.update(MODEL_NAME=model, MODEL_API_KEY=key, MODEL_PROVIDER="gemini")
    keys = [("configured", key)]
    if args.rotate_keys:
        keys = []
        for idx in (1, 2, 3):
            slot_key = config.get(f"GEMINI_API_KEY_{idx}")
            if not slot_key or any(existing == slot_key for _, existing in keys):
                parser.error("Rotation requires three distinct GEMINI_API_KEY_1/2/3 values")
            keys.append((f"slot-{idx}", slot_key))
    from app.knowledge.agent_memory import logger
    from app.main import create_app

    audit = Audit(args.output / "runtime.jsonl", model)
    logger.handlers[:] = [audit]
    logging.getLogger("httpx").setLevel(logging.WARNING)
    rows: list[dict[str, Any]] = []
    queue = [
        (arm, scenario)
        for index, scenario in enumerate(CASES)
        for arm in (tuple(MATRIX)[index % 4 :] + tuple(MATRIX)[: index % 4])
    ]
    queue += [(arm, "missing_payment") for arm in INTERVENTIONS]
    design = {
        "cases": CASES,
        "expected": SCENARIOS,
        "matrix": MATRIX,
        "schedule": queue,
        "training_seed": 11001,
    }
    legacy_slot = next((slot for slot, value in keys if value == key), "configured")
    previous: dict[str, Any] | None = None
    if args.resume_503:
        if not args.rotate_keys:
            parser.error("--resume-503 requires --rotate-keys")
        source = args.resume_503
        prior_design = json.loads((source / "design.json").read_text(encoding="utf-8"))
        if prior_design != json.loads(json.dumps(design)):
            parser.error("Pilot designs differ")
        previous = json.loads((source / "provider-ledger.json").read_text(encoding="utf-8"))
        old_rows = json.loads((source / "rows.json").read_text(encoding="utf-8"))
        if any(row["decision_correct"] is None and row["execution_count"] for row in old_rows):
            parser.error("An incomplete prior case has executions and may not be replayed")
        rows = [row for row in old_rows if row["decision_correct"] is not None]
    args.output.mkdir(parents=True, exist_ok=False)
    save(args.output / "design.json", design)
    retained = {(row["condition"], row["scenario"]) for row in rows}
    if args.resume_503:
        for filename in ("runtime.jsonl", "smoke-context-reconstruction.json"):
            if (args.resume_503 / filename).is_file():
                shutil.copyfile(args.resume_503 / filename, args.output / filename)
    with httpx.Client(timeout=32, trust_env=False) as raw, TestClient(create_app()) as test:
        meter = Meter(raw, keys, args, audit)
        if previous is not None:
            meter.carry_prior_usage(previous, legacy_slot)
            audit.event(
                "PILOT_RESUMED",
                retained_scored_rows=len(rows),
                carried_attempts=meter.prior_attempts,
                carried_count_requests=meter.prior_counts,
                key_slots=[slot for slot, _ in keys],
            )
        meter.flush()
        save(args.output / "rows.json", rows)
        for condition, scenario in queue:
            if meter.halt:
                break
            if (condition, scenario) in retained:
                continue
            audit.case, audit.step = {}, None
            try:
                data, stale = prepare_case(test, condition, scenario, audit)
                row = execute_case(test, meter, data, stale)
            except Exception as exc:
                meter.halt = meter.halt or f"CASE_RUNNER_{type(exc).__name__}"
                audit.event("PILOT_STOP", reason=meter.halt, condition=condition, scenario=scenario)
                meter.flush()
                raise
            rows.append(row)
            save(args.output / "rows.json", rows)
            meter.flush()
            print(
                json.dumps(
                    {
                        k: row[k]
                        for k in (
                            "condition",
                            "scenario",
                            "case_id",
                            "observed",
                            "error",
                            "valid_plans",
                            "measured_tokens",
                        )
                    }
                ),
                flush=True,
            )
        meter.flush()
        audit.phase = "before_restart"
        save(args.output / "lifecycle-before.json", restart_snapshot(rows, audit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
