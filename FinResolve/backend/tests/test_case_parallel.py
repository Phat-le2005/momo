"""Case-only A/B/C regression through the public investigation endpoint."""

from __future__ import annotations

import json
from threading import Barrier, current_thread
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai_core.case_parallel import ParallelCaseReview
from app.ai_core.telemetry import (
    LlmInvocationRecord,
    get_execution_context,
    get_investigation_deadline,
)
from app.db.session import get_sessionmaker
from app.models.cases import Case
from app.models.supervisor import SupervisorState
from scripts.benchmark_case_parallel import offline_review, run_arm


def test_parallel_case_reviews_can_overlap_with_identical_inputs(client: TestClient) -> None:
    sequential = run_arm(client, "payment_sync", "A", offline_review, None)
    ready = Barrier(2, timeout=5)

    def synchronized_review(system: str, prompt: str) -> dict[str, Any]:
        ready.wait()
        return offline_review(system, prompt)

    concurrent = run_arm(client, "payment_sync", "B", synchronized_review, None)
    assert sequential["business_pass"] and concurrent["business_pass"]
    assert sequential["review_pass"] and concurrent["review_pass"]
    assert sequential["prompt_hashes"] == concurrent["prompt_hashes"]
    assert sequential["execution_count"] == concurrent["execution_count"] == 1


def test_optimization_skips_model_for_bound_verified_payment(client: TestClient) -> None:
    def unexpected(_system: str, _prompt: str) -> dict[str, Any]:
        raise AssertionError("This fixture should need no model reviews")

    result = run_arm(client, "already_correct", "C", unexpected, None)
    assert result["business_pass"] and result["review_pass"]
    assert result["branches"]["requested_reviews"] == 0
    assert result["actual"] == "NO_ACTION" and not result["execution_count"]


def test_unavailable_payment_keeps_status_and_omits_candidate_absence(client: TestClient) -> None:
    seen = []

    def inspect_review(system: str, prompt: str) -> dict[str, Any]:
        seen.extend(json.loads(prompt)["evidence"])
        return offline_review(system, prompt)

    result = run_arm(client, "provider_timeout", "A", inspect_review, None)
    payment = next(row for row in seen if row["ref"] == "PAYMENT")
    assert payment["status"] == "TIMEOUT" and payment["observations"] == {}
    assert result["business_pass"] and result["review_pass"]
    assert result["actual"] == "UNKNOWN" and result["execution_count"] == 0


@pytest.mark.parametrize("deadline", [3.0, 1e-9])
def test_bounded_joint_review_checks_both_evidence_records(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, deadline: float
) -> None:
    from scripts import benchmark_case_parallel as benchmark

    sent = []

    def review(system: str, prompt: str) -> dict[str, Any]:
        assert get_investigation_deadline() is not None
        sent.append({record["ref"] for record in json.loads(prompt)["evidence"]})
        return offline_review(system, prompt)

    monkeypatch.setattr(
        benchmark,
        "ParallelCaseReview",
        lambda arm, callback: ParallelCaseReview(arm, callback, max_review_seconds=deadline),
    )
    result = run_arm(client, "ambiguous_payment", "C", review, None)
    assert result["business_pass"] and result["actual"] == "WAITING_EVIDENCE"
    assert result["execution_count"] == 0
    if deadline == 3.0:
        assert result["branches"]["reviews"] == ["REVIEWED"]
        assert sent == [{"ORDER", "PAYMENT"}]
    else:
        assert result["branches"]["reviews"] == ["REVIEW_DEADLINE"]
        assert sent == []


def test_ambiguous_case_keeps_waiting_with_fabricated_model_review(client: TestClient) -> None:
    def fabricate(_system: str, _prompt: str) -> dict[str, Any]:
        return {
            "evidence": [
                {"ref": "ORDER", "status": "OK", "finding": "OPEN"},
                {"ref": "PAYMENT", "status": "OK", "finding": "VERIFIED"},
            ]
        }

    result = run_arm(client, "ambiguous_payment", "C", fabricate, None)
    assert result["business_pass"] and not result["review_pass"]
    assert result["actual"] == "WAITING_EVIDENCE" and not result["execution_count"]
    assert result["branches"]["reviews"] == ["EVIDENCE_MISMATCH"]


def test_first_parallel_llm_budget_reservations_share_one_state(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    both_missing = Barrier(2, timeout=5)
    original_get = Session.get

    def concurrent_missing(session: Session, entity: Any, *args: Any, **kwargs: Any) -> Any:
        value = original_get(session, entity, *args, **kwargs)
        if (
            entity is SupervisorState
            and value is None
            and current_thread().name.startswith("case-review")
        ):
            both_missing.wait()
        return value

    monkeypatch.setattr(Session, "get", concurrent_missing)

    def budgeted_review(system: str, prompt: str) -> dict[str, Any]:
        context = get_execution_context()
        assert context is not None
        context.before_llm_call()
        reply = offline_review(system, prompt)
        context.record_llm_outcome(
            LlmInvocationRecord("gemini", "test", succeeded=True, total_tokens=50)
        )
        return reply

    report = run_arm(client, "ambiguous_payment", "B", budgeted_review, None)
    assert report["business_pass"] and report["review_pass"]
    with get_sessionmaker()() as db:
        case = db.get(Case, report["case_id"])
        assert case is not None
        state = db.get(SupervisorState, case.session_id)
        assert state is not None
        assert state.llm_attempts_count == 2
        assert state.llm_tokens_used == 100 and state.llm_reserved_calls == 0
