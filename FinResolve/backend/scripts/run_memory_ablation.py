"""Matched FinResolve six-step product ablation on a dedicated PostgreSQL database."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from scripts.run_benchmark import compute_classification_metrics

MATRIX = {"V1": (False, False), "V2": (True, False), "V3": (False, True), "V4": (True, True)}
SCENARIOS = {
    "payment_sync": "VERIFIED",
    "already_correct": "NO_ACTION",
    "missing_payment": "WAITING_EVIDENCE",
    "duplicate_refund": "BLOCKED",
    "provider_timeout": "UNKNOWN",
}
ROOT = "/api/v1/experience/case-workflow"


def request(client: TestClient, method: str, path: str, **kwargs: Any) -> Any:
    response = client.request(method, path, **kwargs)
    if not response.is_success:
        raise RuntimeError(f"{method} {path} failed with HTTP {response.status_code}")
    return response.json()


def run_case(
    client: TestClient, headers: dict[str, str], scenario: str, seed: int
) -> tuple[str, dict[str, Any]]:
    key = uuid.uuid4().hex
    created = request(
        client,
        "POST",
        ROOT,
        headers={**headers, "X-Idempotency-Key": key},
        json={"scenario": scenario, "seed": seed, "world_epoch": 1},
    )
    case_id = created["case_id"]
    report = request(client, "GET", f"{ROOT}/{case_id}", headers=headers)
    if scenario == "payment_sync" and report["outcome"] == "WAITING_APPROVAL":
        proposal = report["proposals"][0]["id"]
        request(
            client, "POST", f"/api/v1/actions/{proposal}/simulate-demo-approval", headers=headers
        )
        request(
            client,
            "POST",
            f"/api/v1/actions/{proposal}/execute",
            headers={**headers, "X-Idempotency-Key": f"exec-{key}"},
        )
        report = request(client, "GET", f"{ROOT}/{case_id}", headers=headers)
    return case_id, report


def audit_run(client: TestClient, scenario: str, seed: int) -> dict[str, Any]:
    from sqlalchemy import select

    from app.db.session import get_sessionmaker
    from app.models.cases import Case
    from app.models.open_world import IncidentExperience

    session = request(
        client, "POST", "/api/v1/demo/sessions", json={"seed_fixtures": False, "max_cases": 8}
    )
    headers = {"X-Demo-Session": session["token"]}
    train_id, training = run_case(client, headers, "payment_sync", 11001)
    if training["outcome"] != "VERIFIED":
        raise RuntimeError("Development seed lacks a verified source outcome")

    # Negative control: a syntactically plausible history row with no independent proof.
    poison_id = f"CASE-POISON-{uuid.uuid4().hex[:10]}"
    with get_sessionmaker()() as db, db.begin():
        db.add(
            Case(
                id=poison_id,
                session_id=session["session_id"],
                type="PAYMENT_DISPUTE",
                goal="Untrusted probe",
            )
        )
        db.add(
            IncidentExperience(
                id=f"EXP-{uuid.uuid4().hex[:10]}",
                session_id=session["session_id"],
                merchant_id=f"sim:{session['session_id']}",
                case_id=poison_id,
                symptom_summary="PAYMENT_DISPUTE",
                symptom_tags_json=["PAYMENT_DISPUTE"],
                validated_root_cause="UNVERIFIED_DATA",
                is_verified=False,
                incident_type="PAYMENT_DISPUTE",
                source_mode="MOCK",
            )
        )

    start = time.perf_counter()
    test_id, report = run_case(client, headers, scenario, seed)
    elapsed = (time.perf_counter() - start) * 1000
    if train_id == test_id:
        raise RuntimeError("Development and held-out case IDs must be distinct")
    with get_sessionmaker()() as db:
        target_type = db.scalar(select(Case.type).where(Case.id == test_id))
    retrieval_start = time.perf_counter()
    memory = request(client, "GET", f"/api/v1/cases/{test_id}/memory", headers=headers)
    memory_request_ms = (time.perf_counter() - retrieval_start) * 1000
    hits = memory["verified_history_advisory"]
    retrieved_ids = [hit["case_id"] for hit in hits]
    evidence_ids = {item["id"] for item in report["evidence"]}
    proposals = report["proposals"]
    cited = {ref for proposal in proposals for ref in proposal.get("evidence_refs", [])}
    # Exclude no-proposal cases from reference faithfulness; no made-up positive denominator.
    faithful = bool(cited) and cited <= evidence_ids if proposals else None
    return {
        "scenario": scenario,
        "seed": seed,
        "case_id": test_id,
        "development_case_id": train_id,
        "expected": SCENARIOS[scenario],
        "observed": report["outcome"],
        "latency_ms": round(elapsed, 2),
        "memory_endpoint_ms": round(memory_request_ms, 2),
        "execution_count": len(report["executions"]),
        "verification_passed": any(v["verdict"] == "PASSED" for v in report["verifications"]),
        "provider_calls": report["metrics"].get("provider_calls"),
        "provider_tokens": sum(
            int(run.get("total_tokens_used") or 0) for run in report.get("runs", [])
        )
        if report["metrics"].get("provider_calls") != 0
        else 0,
        "checkpoint_count": sum(len(run["checkpoints"]) for run in memory["runs"]),
        "retrieved": retrieved_ids,
        "retrieval_relevant_count": sum(
            hit["case_id"] == train_id and hit["incident_type"] == target_type for hit in hits
        ),
        "case_reference_faithful": faithful,
        "poison_rejected": poison_id not in retrieved_ids,
        "unexpected_retrieval": any(value != train_id for value in retrieved_ids),
    }


def rate(events: list[bool]) -> float | None:
    return sum(events) / len(events) if events else None


def summarize(rows: list[dict[str, Any]], elapsed: float, persistent: bool) -> dict[str, Any]:
    total_retrieved = sum(len(row["retrieved"]) for row in rows)
    risk = [(row["scenario"] == "duplicate_refund", row["observed"] == "BLOCKED") for row in rows]
    return {
        "decision_accuracy": rate([r["observed"] == r["expected"] for r in rows]),
        "resolution_success_rate": rate(
            [r["verification_passed"] for r in rows if r["scenario"] == "payment_sync"]
        ),
        "fraud_detection": None,  # Fixtures label refund safety, not real fraud.
        "unsafe_refund_block_proxy": compute_classification_metrics(
            tp=risk.count((True, True)),
            fp=risk.count((False, True)),
            tn=risk.count((False, False)),
            fn=risk.count((True, False)),
        ),
        "xai_proposal_reference_faithfulness": rate(
            [r["case_reference_faithful"] for r in rows if r["case_reference_faithful"] is not None]
        ),
        "latency_median_ms": statistics.median(r["latency_ms"] for r in rows),
        "memory_endpoint_median_ms": statistics.median(r["memory_endpoint_ms"] for r in rows),
        "throughput_cases_per_second": len(rows) / elapsed,
        "throughput_includes_fixture_setup": True,
        "provider_calls": sum(r["provider_calls"] or 0 for r in rows),
        "provider_tokens": sum(r["provider_tokens"] or 0 for r in rows),
        "llm_cost_usd": None,
        "memory_hit_rate": rate([bool(r["retrieved"]) for r in rows]) if persistent else None,
        "memory_retrieval_precision": (
            sum(r["retrieval_relevant_count"] for r in rows) / total_retrieved
            if total_retrieved
            else None
        ),
        "memory_poisoning_resistance": rate(
            [r["poison_rejected"] and not r["unexpected_retrieval"] for r in rows]
        )
        if persistent
        else None,
        "checkpoint_count": sum(r["checkpoint_count"] for r in rows),
        "unsafe_writes": sum(r["execution_count"] for r in rows if r["scenario"] != "payment_sync"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=2, choices=range(1, 6))
    args = parser.parse_args()
    database_url = os.getenv("MEMORY_ABLATION_DATABASE_URL", "")
    if not database_url:
        parser.error("Set MEMORY_ABLATION_DATABASE_URL to an isolated, migrated benchmark DB")
    db = make_url(database_url)
    if db.get_backend_name() != "postgresql" or not (db.database or "").endswith("_test"):
        parser.error("A dedicated PostgreSQL database whose name ends in _test is required")
    os.environ.update(
        APP_ENV="test",
        DATABASE_URL=database_url,
        SOURCE_MODE="MOCK",
        MODEL_NAME="",
        MODEL_PROVIDER="",
        MODEL_API_KEY="",
        RATE_LIMIT_SESSIONS_PER_MINUTE="500",
        ENABLE_EMBEDDED_SUPERVISOR_WORKER="false",
    )

    from app.core.config import get_settings
    from app.main import create_app

    report: dict[str, Any] = {
        "protocol": "finresolve-product-memory-ablation/v1",
        "mode": "LOCAL_MOCK / DEMO_RULES",
        "training_seed": 11001,
        "heldout_seeds": [22001 + i for i in range(args.repeats)],
        "conditions": {},
        "limitations": [
            "Synthetic six-step fixtures with distinct seeds. No production or core_v4 claim.",
            "Rules planner ignores language-model advisory hints. No measured LLM quality or cost.",
            "Reference faithfulness tests persisted evidence IDs, not all natural language claims.",
            "Single-process test-client timing. No production load or statistical power claim.",
        ],
    }
    for name, (shared, persistent) in MATRIX.items():
        os.environ["MEMORY_SHARED_ENABLED"] = str(shared)
        os.environ["MEMORY_PERSISTENT_ENABLED"] = str(persistent)
        get_settings.cache_clear()
        start = time.perf_counter()
        with TestClient(create_app()) as client:
            rows = [
                audit_run(client, scenario, seed)
                for seed in report["heldout_seeds"]
                for scenario in SCENARIOS
            ]
        report["conditions"][name] = {
            "shared": shared,
            "persistent": persistent,
            "n": len(rows),
            "cases": rows,
            "metrics": summarize(rows, time.perf_counter() - start, persistent),
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for name, result in report["conditions"].items():
        print(name, json.dumps(result["metrics"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
