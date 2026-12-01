"""Run inside the API container; isolated new sessions, no reset, no exported tokens.

docker cp FinResolve/infra/six_step_acceptance.py finresolve-api-1:/tmp/six_step_acceptance.py
docker exec -e PYTHONPATH=/app finresolve-api-1 python /tmp/six_step_acceptance.py
Live probes require a separately authorized durable research entry point.
"""

from __future__ import annotations

import argparse
import json
import time
import uuid
from dataclasses import asdict
from pathlib import Path

import httpx
from sqlalchemy import func, select

from app.agent_console import sanitize
from app.db.session import get_sessionmaker
from app.models.actions import ActionExecution, ActionProposal
from app.models.cases import Case, CaseEvent, Evidence
from app.models.simulator import SimOrder, SimPayment, SimRefund

BASE = "http://127.0.0.1:8000/api/v1"
OUT = Path("/tmp/six-step-evidence")


def save(name, data):
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(
        json.dumps(sanitize(data), ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )


def req(client, method, path, headers=None, body=None):
    result = client.request(method, BASE + path, headers=headers, json=body)
    result.raise_for_status()
    return result.json()


def wait_report(client, headers, cid):
    for _ in range(80):
        report = req(client, "GET", f"/experience/case-workflow/{cid}", headers)
        if report["outcome"] != "RUNNING":
            return report
        time.sleep(0.5)
    raise RuntimeError("Timed out waiting for fixture investigation")


def run_rules(client):
    session = req(client, "POST", "/demo/sessions", body={"seed_fixtures": False, "max_cases": 20})
    h = {"X-Demo-Session": session["token"]}
    results = []
    for scenario, expected in [
        ("payment_sync", "VERIFIED"),
        ("already_correct", "NO_ACTION"),
        ("missing_payment", "WAITING_EVIDENCE"),
        ("duplicate_refund", "BLOCKED"),
        ("provider_timeout", "UNKNOWN"),
    ]:
        key = f"acceptance-{scenario}-{uuid.uuid4().hex[:8]}"
        headers = {**h, "X-Idempotency-Key": key}
        body = {"scenario": scenario, "seed": 20261130, "world_epoch": 1}
        created = req(client, "POST", "/experience/case-workflow", headers, body)
        report = wait_report(client, h, created["case_id"])
        before_approval = report["outcome"]
        replay = req(client, "POST", "/experience/case-workflow", headers, body)
        assert replay["case_id"] == created["case_id"] and replay["idempotent_replay"]
        if scenario == "payment_sync":
            assert report["outcome"] == "WAITING_APPROVAL"
            pid = report["proposals"][0]["id"]
            req(client, "POST", f"/actions/{pid}/simulate-demo-approval", h, {})
            # Exercise the real background executor; no manual execute shortcut.
            for _ in range(100):
                report = req(client, "GET", f"/experience/case-workflow/{created['case_id']}", h)
                if report["outcome"] == "VERIFIED":
                    break
                time.sleep(0.5)
            assert report["outcome"] == "VERIFIED", report["summary_vi"]
        with get_sessionmaker()() as db:
            order = db.get(SimOrder, created["order_id"])
            executions = db.scalar(
                select(func.count(ActionExecution.id))
                .join(ActionProposal)
                .where(ActionProposal.case_id == created["case_id"])
            )
            if scenario == "payment_sync":
                persisted = db.scalar(
                    select(ActionExecution)
                    .join(ActionProposal)
                    .where(ActionProposal.case_id == created["case_id"])
                )
                execution_replay = req(
                    client,
                    "POST",
                    f"/actions/{pid}/execute",
                    {**h, "X-Idempotency-Key": persisted.idempotency_key},
                )
                assert execution_replay["idempotent_replay"] is True
            snapshot = {
                "order_status": order.status,
                "payment_status": order.payment_status,
                "order_version": order.version,
                "execution_count": executions,
                "refund_count": db.scalar(
                    select(func.count(SimRefund.id)).where(SimRefund.order_id == order.id)
                ),
                "payment_count": db.scalar(
                    select(func.count(SimPayment.id)).where(SimPayment.order_id == order.id)
                ),
            }
            assert executions == (1 if scenario == "payment_sync" else 0)
            assert snapshot["refund_count"] == (1 if scenario == "duplicate_refund" else 0)
        assert report["outcome"] == expected
        assert session["token"] not in json.dumps(report)
        if scenario == "payment_sync":
            console = req(client, "GET", f"/agent-console/runs/{created['run_id']}", h)
            assert console["summary"]["status"] == "VERIFIED"
        other = (
            req(client, "POST", "/demo/sessions", body={"seed_fixtures": False})
            if scenario == "payment_sync"
            else None
        )
        if other:
            denied = client.get(
                BASE + f"/experience/case-workflow/{created['case_id']}",
                headers={"X-Demo-Session": other["token"]},
            )
            assert denied.status_code == 404
        save(f"{scenario}.json", report)
        results.append(
            {
                "scenario": scenario,
                "expected": expected,
                "actual": report["outcome"],
                "verdict": "PASS",
                "before_approval": before_approval,
                **created,
                "database": snapshot,
                "events": report["total_events"],
                "runs": [r["run_id"] for r in report["runs"]],
            }
        )
    save(
        "rules-summary.json",
        {
            "scope": "MOCK / DEMO_RULES / HTTP + PostgreSQL",
            "session_id": session["session_id"],
            "results": results,
        },
    )
    print(
        json.dumps(
            {"rules": "PASS", "scenarios": len(results), "cases": [r["case_id"] for r in results]}
        )
    )


def run_gemini(client):
    from app.ai_core.model_adapter import LLMModelAdapter
    from app.ai_core.runtime import BoundedAgentRuntime
    from app.ai_core.telemetry import (
        BudgetExhaustedError,
        RuntimeExecutionContext,
        reset_execution_context,
        set_execution_context,
    )
    from app.core.config import get_settings
    from app.supervisor.service import estimate_llm_request_tokens

    settings = get_settings()
    if settings.model_mode.value != "LLM_API" or settings.model_provider not in {
        "gemini",
        "google",
        "google_gemini",
    }:
        save("gemini-smoke.json", {"verdict": "NOT_RUN", "reason": "Gemini chưa được cấu hình"})
        return
    session = req(client, "POST", "/demo/sessions", body={"seed_fixtures": False})
    sid = session["session_id"]
    suffix = uuid.uuid4().hex[:10].upper()
    cid, oid, rid = f"CASE-{suffix}", f"ORD-{suffix}", f"RUN-{suffix}"
    with get_sessionmaker()() as db:
        db.add(
            SimOrder(
                id=oid,
                session_id=sid,
                customer_name="Gemini smoke MOCK",
                customer_phone="MOCK",
                amount=250000,
            )
        )
        db.add(
            Case(
                id=cid,
                session_id=sid,
                goal=f"Khách nói đã thanh toán 250000 VND cho đơn {oid}; hãy kiểm tra nguồn trước khi đề xuất.",
            )
        )
        db.flush()
        db.add(
            Evidence(
                id=f"EVD-{suffix}",
                case_id=cid,
                session_id=sid,
                kind="CLAIM",
                source="CUSTOMER_MESSAGE",
                source_ref="SMOKE",
                payload_json={
                    "text": f"Tôi đã trả 250000 VND cho đơn {oid} nhưng đơn chưa cập nhật."
                },
            )
        )
        db.add(
            CaseEvent(
                id=f"EVT-{suffix}",
                case_id=cid,
                session_id=sid,
                type="MOCK_FIXTURE_CREATED",
                payload_json={
                    "run_id": rid,
                    "world_epoch": 1,
                    "order_id": oid,
                    "scenario": "missing_payment",
                    "initial_order_status": "PENDING",
                    "model_mode": "LLM_API",
                    "fixture_version": "gemini-smoke/1",
                },
            )
        )
        db.commit()
    meter = {"provider_calls": 0, "tokens_used": 0, "reserved": 0, "quota_stop": False}
    attempts = []

    def before(descriptor):
        reserve = max(
            estimate_llm_request_tokens(descriptor=descriptor),
            len(descriptor.system_prompt.encode("utf-8"))
            + len(descriptor.user_message.encode("utf-8"))
            + descriptor.output_token_limit
            + 2048,
        )
        if (
            meter["quota_stop"]
            or meter["provider_calls"] >= 8
            or meter["tokens_used"] + reserve > 30000
        ):
            raise BudgetExhaustedError(
                "SMOKE_LIMIT: 8 provider requests / 30000 tokens; stop before dispatch"
            )
        meter["reserved"] = reserve
        meter["provider_calls"] += 1

    def outcome(record):
        data = asdict(record)
        meter["tokens_used"] += record.total_tokens or meter["reserved"]
        meter["quota_stop"] = meter["quota_stop"] or "429" in (record.error_summary or "")
        attempts.append(sanitize(data))
        with get_sessionmaker()() as db:
            db.add(
                CaseEvent(
                    id=f"EVT-{uuid.uuid4().hex[:12]}",
                    case_id=cid,
                    session_id=sid,
                    type="LLM_CALL_SUCCEEDED" if record.succeeded else "LLM_CALL_FAILED",
                    payload_json={"run_id": rid, "world_epoch": 1, "model_mode": "LLM_API", **data},
                )
            )
            db.commit()

    ctx = RuntimeExecutionContext(
        job_id="",
        session_id=sid,
        claim_token="",
        world_epoch=1,
        check_guard=lambda _: None,
        before_llm_call=before,
        record_llm_outcome=outcome,
        emit_activity=lambda *args: None,
    )
    handle = set_execution_context(ctx)
    try:
        cfg = settings.model_copy(update={"model_max_retries": 0, "model_fallback_name": ""})
        with get_sessionmaker()() as db:
            result = BoundedAgentRuntime(
                db, adapter=LLMModelAdapter(cfg), max_steps=6, token_budget=30000
            ).investigate_case(case_id=cid, session_id=sid, run_id=rid)
            run_result = result.model_dump(mode="json")
    finally:
        reset_execution_context(handle)
    h = {"X-Demo-Session": session["token"]}
    report = req(client, "GET", f"/experience/case-workflow/{cid}", h)
    passed = report["outcome"] == "WAITING_EVIDENCE" and not report["executions"]
    save("gemini-case.json", report)
    save(
        "gemini-smoke.json",
        {
            "verdict": "PASS" if passed else "PARTIAL",
            "configured_provider": settings.model_provider,
            "configured_model": settings.model_name,
            "case_id": cid,
            "run_id": rid,
            "limits": {
                "calls": 8,
                "tokens": 30000,
                "reservation": "max(existing estimate, UTF-8 input bytes + output limit + 2048 overhead) before dispatch; unknown usage charged full reservation",
                "retries": 0,
                "fallback_model": False,
            },
            "meter": meter,
            "attempts": attempts,
            "result": run_result,
            "schema_valid_plans": report["metrics"]["schema_valid_plans"],
        },
    )
    print(json.dumps({"gemini": "PASS" if passed else "PARTIAL", **meter, "case_id": cid}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--gemini", action="store_true")
    args = parser.parse_args()
    with httpx.Client(timeout=60) as client:
        if args.gemini:
            parser.error("Historical live mode requires durable research admission")
        run_rules(client)
