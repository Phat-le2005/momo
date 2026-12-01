"""Run one matched V4/V1 Gemini investigation on isolated synthetic PostgreSQL fixtures."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from app.ai_core.telemetry import BudgetExhaustedError
from scripts.run_memory_ablation import request, run_case

MAX_CALLS = 8
MAX_TOKENS = 30_000
GEMINI = "https://generativelanguage.googleapis.com/v1beta/models"


def save(path: Path, data: Any) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


class GeminiMeter:
    """Use the configured key and reserve the exact request budget before sending."""

    def __init__(self, client: httpx.Client, model: str, key: str, path: Path) -> None:
        self.client = client
        self.model = model
        self._headers = {"x-goog-api-key": key}
        self.path = path
        self.arm = ""
        self.attempts: list[dict[str, Any]] = []
        self.preflight: list[dict[str, Any]] = []
        self.halt_reason: str | None = None
        self.retry_after_503 = False

    def carry_prior_reservation(self, path: Path) -> None:
        prior = json.loads(path.read_text(encoding="utf-8"))
        if (
            prior["model"] != self.model
            or prior["limits"] != {"generation_calls": MAX_CALLS, "tokens": MAX_TOKENS}
            or prior["halt_reason"] != "GENERATE_CONTENT_HTTP_503"
            or prior.get("retry_after_503")
            or len(prior["generation_attempts"]) != 1
            or prior["generation_attempts"][0]["http_status"] != 503
        ):
            raise ValueError("Only one retry after the first HTTP 503 is allowed")
        self.attempts.extend(prior["generation_attempts"])
        self.preflight.extend(prior["count_tokens_requests"])
        self.retry_after_503 = True

    def flush(self) -> None:
        save(
            self.path,
            {
                "model": self.model,
                "limits": {"generation_calls": MAX_CALLS, "tokens": MAX_TOKENS},
                "count_tokens_requests": self.preflight,
                "generation_attempts": self.attempts,
                "halt_reason": self.halt_reason,
                "retry_after_503": self.retry_after_503,
            },
        )

    def stop(self, reason: str) -> None:
        self.halt_reason = reason
        self.flush()
        raise BudgetExhaustedError(reason)

    def handle(self, req: httpx.Request) -> httpx.Response:
        _require_durable_research()
        endpoint = f"{GEMINI}/{self.model}"
        if req.method != "POST" or str(req.url) != endpoint + ":generateContent":
            self.stop("GEMINI_ENDPOINT_MISMATCH")
        if self.halt_reason or len(self.attempts) >= MAX_CALLS:
            self.stop(self.halt_reason or "GEMINI_CALL_LIMIT")
        payload = json.loads(req.content)
        prompt = payload["contents"][0]["parts"][0]["text"]
        context = json.loads(prompt.removeprefix("AUTHORITATIVE_CONTEXT_JSON:\n").split("\n", 1)[0])
        # The test constructs every row, and checks the actual outbound history block shape.
        history = context.get("verified_history_advisory", [])
        shared = context.get("shared_checkpoint_advisory", [])
        try:
            pre = self.client.post(
                endpoint + ":countTokens",
                headers=self._headers,
                json={
                    "generateContentRequest": {"model": f"models/{self.model}", **payload},
                },
            )
        except httpx.HTTPError:
            self.stop("COUNT_TOKENS_TRANSPORT_ERROR")
        self.preflight.append({"arm": self.arm, "http_status": pre.status_code})
        if not pre.is_success:
            self.stop("COUNT_TOKENS_HTTP_ERROR")
        try:
            input_count = pre.json().get("totalTokens")
        except ValueError:
            self.stop("COUNT_TOKENS_INVALID_JSON")
        output_limit = payload["generationConfig"]["maxOutputTokens"]
        if type(input_count) is not int or input_count <= 0 or type(output_limit) is not int:
            self.stop("COUNT_TOKENS_INVALID")
        reserve = input_count + output_limit + 128
        if sum(a["budget_charge_tokens"] for a in self.attempts) + reserve > MAX_TOKENS:
            self.stop("GEMINI_TOKEN_LIMIT")
        row: dict[str, Any] = {
            "arm": self.arm,
            "case_id": context["case_id"],
            "step": context["step_number"],
            "history_count": len(history),
            "shared_checkpoint_count": len(shared),
            "historical_case_ids": [h["case_id"] for h in history],
            "reserved_tokens": reserve,
            "budget_charge_tokens": reserve,
            "http_status": None,
            "usage": None,
        }
        self.attempts.append(row)
        self.flush()
        start = time.perf_counter()
        try:
            response = self.client.post(
                endpoint + ":generateContent", headers=self._headers, json=payload
            )
        except httpx.HTTPError:
            self.stop("GENERATE_CONTENT_TRANSPORT_OUTCOME_UNKNOWN")
        row.update(
            http_status=response.status_code,
            duration_ms=round(
                (time.perf_counter() - start) * 1000,
                1,
            ),
        )
        if not response.is_success:
            self.stop(f"GENERATE_CONTENT_HTTP_{response.status_code}")
        try:
            body = response.json()
        except ValueError:
            self.stop("GENERATE_CONTENT_INVALID_JSON")
        usage = body.get("usageMetadata") or {}
        total = usage.get("totalTokenCount")
        if type(total) is not int or total <= 0:
            self.stop("GENERATE_CONTENT_USAGE_UNKNOWN")
        row["budget_charge_tokens"] = total
        row["model_version"] = body.get("modelVersion")
        row["usage"] = {
            "input_tokens": usage.get("promptTokenCount"),
            "output_tokens": usage.get("candidatesTokenCount"),
            "thinking_tokens": usage.get("thoughtsTokenCount"),
            "total_tokens": total,
        }
        if total > reserve:
            self.stop("GENERATE_CONTENT_EXCEEDED_RESERVE")
        self.flush()
        return httpx.Response(response.status_code, json=body)


def make_target(session_id: str) -> tuple[str, str]:
    from app.db.session import get_sessionmaker
    from app.models.cases import Case, Evidence
    from app.models.simulator import SimOrder

    suffix = uuid.uuid4().hex[:10].upper()
    case_id, order_id = f"CASE-{suffix}", f"ORD-{suffix}"
    with get_sessionmaker()() as db, db.begin():
        db.add(
            SimOrder(
                id=order_id,
                session_id=session_id,
                customer_name="MOCK",
                customer_phone="MOCK",
                amount=250000,
            )
        )
        db.add(
            Case(
                id=case_id,
                session_id=session_id,
                type="PAYMENT_DISPUTE",
                goal=f"Khách báo đã trả 250000 VND. Kiểm tra đơn {order_id} và giao dịch.",
            )
        )
        db.flush()
        db.add(
            Evidence(
                id=f"EVD-{suffix}",
                case_id=case_id,
                session_id=session_id,
                kind="CLAIM",
                source="CUSTOMER_MESSAGE",
                source_ref="GEMINI-MEMORY-MOCK",
                payload_json={
                    "text": f"Tôi đã trả 250000 VND cho đơn {order_id} nhưng chưa cập nhật."
                },
            )
        )
    return case_id, f"RUN-{suffix}"


def run_arm(test: TestClient, meter: GeminiMeter, name: str) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.ai_core.model_adapter import LLMModelAdapter
    from app.ai_core.runtime import BoundedAgentRuntime
    from app.core.config import get_settings
    from app.db.session import get_sessionmaker
    from app.models.actions import ActionExecution, ActionProposal

    os.environ.update(MEMORY_SHARED_ENABLED="true", MEMORY_PERSISTENT_ENABLED="true")
    get_settings.cache_clear()
    session = request(test, "POST", "/api/v1/demo/sessions", json={"seed_fixtures": False})
    session_id = session["session_id"]
    training_id, established = run_case(
        test,
        {"X-Demo-Session": session["token"]},
        "payment_sync",
        11001,
    )
    if established["outcome"] != "VERIFIED":
        raise RuntimeError("TRAINING_PROOF_UNAVAILABLE")
    target_id, run_id = make_target(session_id)
    enabled = str(name == "V4").lower()
    os.environ.update(MEMORY_SHARED_ENABLED=enabled, MEMORY_PERSISTENT_ENABLED=enabled)
    get_settings.cache_clear()
    meter.arm = name
    result: dict[str, Any] = {
        "case_id": target_id,
        "training_case_id": training_id,
        "run_id": run_id,
        "memory_enabled": name == "V4",
    }
    config = get_settings()
    with httpx.Client(transport=httpx.MockTransport(meter.handle)) as routed:
        with get_sessionmaker()() as db:
            try:
                investigated = BoundedAgentRuntime(
                    db,
                    adapter=LLMModelAdapter(config, http_client=routed),
                    max_steps=4,
                    max_replans=0,
                    max_wall_time_seconds=90,
                    token_budget=MAX_TOKENS,
                ).investigate_case(case_id=target_id, session_id=session_id, run_id=run_id)
                result.update(
                    final_state=investigated.final_state,
                    stop_reason=investigated.stop_reason,
                    validated_plan_count=len(investigated.step_traces),
                    decisions=[
                        {
                            "kind": s.plan.next_step.kind.value,
                            "tool": s.plan.next_step.tool_name,
                            "summary": s.plan.decision_summary,
                        }
                        for s in investigated.step_traces
                    ],
                    proposal_count=len(investigated.proposed_action_ids),
                )
            except BudgetExhaustedError:
                result.update(final_state="INCOMPLETE", stop_reason=meter.halt_reason)
    with get_sessionmaker()() as db:
        result["execution_count"] = db.scalar(
            select(func.count(ActionExecution.id))
            .join(ActionProposal, ActionProposal.id == ActionExecution.proposal_id)
            .where(ActionProposal.session_id == session_id, ActionProposal.case_id == target_id)
        )
    return result


def _require_durable_research() -> None:
    raise RuntimeError("Historical live Gemini driver requires durable research admission")


def main() -> int:
    _require_durable_research()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--retry-after-503-ledger", type=Path)
    args = parser.parse_args()
    database_url = os.environ.get("MEMORY_ABLATION_DATABASE_URL", "")
    db = make_url(database_url)
    if db.get_backend_name() != "postgresql" or not (db.database or "").endswith("_test"):
        parser.error("A dedicated PostgreSQL database whose name ends in _test is required")

    model_config = dotenv_values(args.model_config)
    provider = model_config.get("MODEL_PROVIDER")
    model = (model_config.get("MODEL_NAME") or "").removeprefix("models/")
    key = model_config.get("MODEL_API_KEY")
    if (
        provider not in {"gemini", "google", "google_gemini"}
        or not key
        or not re.fullmatch(r"gemini-[A-Za-z0-9._-]+", model)
    ):
        parser.error("The selected configuration does not contain an enabled Gemini key")
    os.environ.update(
        APP_ENV="test",
        DATABASE_URL=database_url,
        SOURCE_MODE="MOCK",
        MODEL_PROVIDER="gemini",
        MODEL_NAME=model,
        MODEL_API_KEY=key,
        MODEL_MAX_RETRIES="0",
        MODEL_FALLBACK_NAME="",
        ENABLE_EMBEDDED_SUPERVISOR_WORKER="false",
    )
    # Keep development fixture and comparison output separate from the locked corpus.
    args.output.mkdir(parents=True, exist_ok=False)
    from app.main import create_app

    with httpx.Client(timeout=22, trust_env=False) as raw, TestClient(create_app()) as test:
        meter = GeminiMeter(raw, model, key, args.output / "provider-ledger.json")
        if args.retry_after_503_ledger:
            meter.carry_prior_reservation(args.retry_after_503_ledger)
        meter.flush()
        results = {}
        for arm in ("V4", "V1"):
            if meter.halt_reason:
                results[arm] = {"status": "NOT_RUN", "reason": meter.halt_reason}
                continue
            results[arm] = run_arm(test, meter, arm)
        summary = {
            "protocol": "gemini-memory-matched-smoke/v1",
            "configured_model": model,
            "source_mode": "MOCK",
            "arms": results,
            "generation_calls": len(meter.attempts),
            "successful_http_responses": sum(a["http_status"] == 200 for a in meter.attempts),
            "measured_tokens": sum(
                (a["usage"] or {}).get("total_tokens", 0) for a in meter.attempts
            ),
            "count_tokens_requests": len(meter.preflight),
            "halt_reason": meter.halt_reason,
        }
        save(args.output / "summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
