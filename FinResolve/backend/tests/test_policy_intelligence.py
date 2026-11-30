"""Targeted acceptance for contextual advice and the existing investigation boundary."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.ai_core.context import InvestigationContext
from app.ai_core.model_adapter import DeterministicDemoAdapter, ModelInvocationResult
from app.ai_core.runtime import BoundedAgentRuntime
from app.ai_core.understanding import analyze_vietnamese_complaint
from app.connectors.commerce import CommerceReadConnector
from app.connectors.read_tools import ReadToolRegistry
from app.connectors.tool_contracts import argument_errors, read_tool_input_schemas
from app.db.session import get_sessionmaker
from app.knowledge.policy_demo import run_policy_demo
from app.knowledge.policy_lookup import PolicyContext, PolicyLookupArgs, lookup_policy
from app.knowledge.policy_registry import DATA, get_registry, load_registry
from app.models.actions import ActionProposal
from app.models.cases import Case


def test_curated_registry_and_reject_corruption(tmp_path: Path) -> None:
    registry = get_registry()
    assert (len(registry.records), len(registry.sources)) == (60, 40)
    assert len({record.policy_id for record in registry.records}) == 59
    assert sum(record.pack == "MOMO" for record in registry.records) == 33
    assert all(record.advisory_only for record in registry.records)
    shutil.copytree(DATA, tmp_path / "corrupt")
    seed = tmp_path / "corrupt" / "policy_seed.jsonl"
    records = seed.read_text(encoding="utf-8").splitlines()
    records[0] = records[0].replace('"enforcement_mode":"ADVISORY"', '"enforcement_mode":"WRITE"')
    seed.write_text("\n".join(records), encoding="utf-8")
    with pytest.raises(ValueError, match="enforcement_mode"):
        load_registry(seed.parent)
    assert get_registry() is registry


def test_vietnamese_scope_conflict_and_reference_profiles() -> None:
    context = PolicyContext(
        operation="REFUND_REVIEW",
        payment_provider="MOMO",
        product="PAYMENT_GATEWAY",
        payment_method="DOMESTIC_ATM",
    )
    with_accents = lookup_policy(context, PolicyLookupArgs(query="hoàn tiền thẻ ATM"))
    plain = lookup_policy(context, PolicyLookupArgs(query="hoan tien the ATM"))
    assert [hit.ref for hit in with_accents.hits] == [hit.ref for hit in plain.hits]
    assert "MOMO-REFUND-ATM" in {hit.policy_id for hit in plain.hits}
    assert "MOMO-REFUND-AUTO" not in {hit.policy_id for hit in plain.hits}
    conflict = run_policy_demo("lazada-conflict")
    assert conflict.recommendation == "REVIEW_CONFLICT"
    assert {hit.policy_id for hit in conflict.hits if hit.lane == "CONFLICT"} == {
        "MOMO-LAZADA-24",
        "MOMO-LAZADA-48",
    }
    pending = run_policy_demo("momo-pending")
    capture = run_policy_demo("momo-capture")
    assert pending.scope["payment_provider"] == capture.scope["payment_provider"] == "LOCAL_MOCK"
    assert pending.recommendation == "WAIT_OBSERVATION"
    assert capture.recommendation == "WAIT_CAPTURE_EVIDENCE"
    assert capture.consulted_refs == ["MOMO-AUTH-CAPTURE@research-2026-11-29"]
    assert all(hit.lane == "REFERENCE_ONLY" for hit in pending.hits if hit.pack == "MOMO")
    unclear = lookup_policy(
        PolicyContext(operation="PAYMENT_VERIFY"), PolicyLookupArgs(query="MoMo")
    )
    assert "payment_provider" in unclear.missing_context
    assert not any(hit.pack == "MOMO" for hit in unclear.hits)


def test_temporal_order_anchor_and_boundary() -> None:
    assert run_policy_demo("return-v1").hits[0].version == "1.0"
    assert run_policy_demo("return-v1").recommendation == "WITHIN_SYNTHETIC_WINDOW"
    assert run_policy_demo("return-v2").hits[0].version == "2.0"
    assert run_policy_demo("return-v2").recommendation == "REVIEW_SYNTHETIC_WINDOW"
    context = PolicyContext(
        operation="RETURN_REVIEW",
        commerce_platform="FINSHOP_DEMO",
        product="DEMO_STANDARD_GOODS",
        environment="LOCAL_MOCK",
        reference_profile="FINSHOP_DEMO_RETURN",
    )
    result = lookup_policy(context, PolicyLookupArgs(query="đổi trả"))
    assert result.applicability_status == "NEEDS_CONTEXT"
    assert all(hit.lane == "NEEDS_CONTEXT" for hit in result.hits)


def test_bundle_reference_expectations() -> None:
    fixture = Path(__file__).with_name("fixtures") / "policy_intelligence_cases.jsonl"
    cases = [json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()]
    violations = []
    gold = matched = 0
    for case in cases:
        trusted = case["trusted_context"]
        expected = case["expected"]
        if trusted.get("requested_merchant_id", trusted.get("merchant_id")) != trusted.get(
            "merchant_id"
        ):
            # Authorization rejects this before resolver. Exercised via HTTP in the E2E below.
            continue
        context = PolicyContext(
            **{k: v for k, v in trusted.items() if k in PolicyContext.__dataclass_fields__},
            facts=trusted,
        )
        result = lookup_policy(context, PolicyLookupArgs(query=case["query_vi"], top_k=5))
        observed = {hit.policy_id for hit in result.hits}
        forbidden = set(expected["forbidden_reference_ids"]) & {
            hit.policy_id for hit in result.hits if hit.lane in {"APPLICABLE", "OBSERVATION_ONLY"}
        }
        for hit in result.hits:
            if hit.lane == "APPLICABLE" and hit.policy_id in expected["versions"]:
                assert hit.version == expected["versions"][hit.policy_id]
        if forbidden:
            violations.append((case["case_id"], sorted(forbidden)))
        gold += len(expected["required_reference_ids"])
        matched += len(set(expected["required_reference_ids"]) & observed)
    assert len(cases) == 48
    assert not violations
    assert matched / gold >= 0.80
    print(f"Gold reference recall: {matched}/{gold}, forbidden applicability: {len(violations)}")


def test_policy_tool_contract_uses_business_intent_and_rejects_authority_args() -> None:
    schema = read_tool_input_schemas()["get_policy"]
    assert set(schema["properties"]) == {"query", "category", "topic", "top_k"}
    assert schema["additionalProperties"] is False
    for key in ("provider", "payment_provider", "merchant_id", "authority", "scope", "operation"):
        assert argument_errors("get_policy", {key: None})
    for args in ({"top_k": True}, {"top_k": 6}, {"query": "x" * 321}, {"topic": "invalid"}):
        assert argument_errors("get_policy", args)

    with get_sessionmaker()() as db:
        registry = ReadToolRegistry(db, "policy-tool-test")
        case = Case(source_system="SIMULATOR", type="PAYMENT_DISPUTE")
        for complaint, operation in (
            ("Đề nghị hoàn 10000 VND cho đơn ORD-PI.", "REFUND_REVIEW"),
            ("Đơn ORD-PI chưa xác nhận đã thanh toán.", "PAYMENT_VERIFY"),
        ):
            intent = analyze_vietnamese_complaint(complaint, case_type=case.type).intent
            BoundedAgentRuntime._set_policy_context(registry, case, [], intent=intent)
            result = registry.execute(
                "get_policy",
                {
                    "query": "hoàn tiền",
                    "category": "PAYMENT_SYNC",
                    "topic": "REFUND_ELIGIBILITY",
                    "top_k": 2,
                },
            )
            assert result.status == "OK"
            lookup = result.data["policy_lookup"]
            assert lookup["scope"]["operation"] == operation
            assert lookup["scope"]["payment_provider"] == "LOCAL_MOCK"
            assert lookup["advisory_only"] is True
        bad = registry.execute("get_policy", {"merchant_id": None})
        assert bad.status == "ERROR" and bad.data["error_code"] == "INVALID_TOOL_ARGUMENTS"


@pytest.mark.parametrize("with_guidance", [True, False])
def test_vnpay_run_persists_advice_and_asks_for_ipn(
    client: TestClient,
    active_session: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    with_guidance: bool,
) -> None:
    headers = {"X-Demo-Session": active_session["token"]}
    demo = client.get("/api/v1/demo/policy-reference/momo-capture", headers=headers)
    assert demo.status_code == 200
    assert demo.json()["recommendation"] == "WAIT_CAPTURE_EVIDENCE"
    assert client.get("/api/v1/demo/policy-reference/momo-capture").status_code == 401
    created = client.post(
        "/api/v1/cases",
        headers=headers,
        json={"text": "Tôi đã thanh toán đơn ORD-PI-2026 nhưng chưa xác nhận."},
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]
    calls: list[str] = []
    order = {
        "id": "ORD-PI-2026",
        "status": "PENDING_PAYMENT",
        "total_vnd": 700000,
        "version": 1,
        "merchant_id": "fixture-merchant",
    }
    payment = {
        "payment_id": "PAY-PI-2026",
        "amount_vnd": 700000,
        "order_id": order["id"],
        "merchant_id": "fixture-merchant",
        "status": "PENDING",
        "provider": "VNPAY_SANDBOX",
        "provider_environment": "VNPAY_SANDBOX",
        "signature_verified": False,
    }

    def responder(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        path = request.url.path
        calls.append(path)
        data: Any
        if path.endswith("/" + order["id"]):
            data = order
        elif path.endswith("/payments"):
            data = [payment]
        elif path.endswith("/payment-capabilities"):
            data = {"vnpay_configured": True, "vnpay_querydr_available": False}
        else:
            return httpx.Response(404)
        return httpx.Response(200, json=data)

    connector = CommerceReadConnector(
        base_url="http://127.0.0.1:8100",
        service_key="fixture-only",
        merchant_id="fixture-merchant",
        commerce_session_id="fixture-session",
        world_epoch=1,
        transport=httpx.MockTransport(responder),
    )
    monkeypatch.setattr(ReadToolRegistry, "_resolve_commerce_connector", lambda self: connector)

    class ComparisonPlanner(DeterministicDemoAdapter):
        def generate_plan(self, context: InvestigationContext) -> ModelInvocationResult:
            if not with_guidance:
                context = context.model_copy(
                    update={
                        "tool_observations": [
                            item.model_copy(
                                update={
                                    "data": {
                                        key: value
                                        for key, value in item.data.items()
                                        if key != "policy_lookup"
                                    }
                                }
                            )
                            if item.tool_name == "get_policy"
                            else item
                            for item in context.tool_observations
                        ]
                    }
                )
            invocation = super().generate_plan(context)
            if invocation.plan.policy_refs:
                invocation.plan.policy_refs.append("MOMO-UNOBSERVED@0")
            return invocation

    with get_sessionmaker()() as db:
        case = db.get(Case, case_id)
        assert case is not None
        case.source_system = "COMMERCE_HTTP"
        db.commit()
        result = BoundedAgentRuntime(db, adapter=ComparisonPlanner()).investigate_case(
            case_id=case_id,
            session_id=active_session["id"],
        )
        if with_guidance:
            assert result.stop_reason == "ESCALATED_BY_PLANNER"
            assert "IPN" in result.decision_summary
        else:
            assert result.stop_reason == "WAITING_FOR_USER_EVIDENCE"
            assert "IPN" not in result.decision_summary
        assert db.scalar(select(ActionProposal).where(ActionProposal.case_id == case_id)) is None
    timeline = client.get(f"/api/v1/cases/{case_id}/events", headers=headers).json()
    lookup_event = next(
        event["payload_json"] for event in timeline if "policy_lookup" in event["payload_json"]
    )
    assert lookup_event["evidence_kind"] == "HYPOTHESIS"
    assert lookup_event["policy_lookup"]["scope"]["payment_provider"] == "VNPAY"
    assert lookup_event["policy_lookup"]["recommendation"] == "REVIEW_SIGNED_IPN"
    plans = [event["payload_json"] for event in timeline if event["type"] == "AI_PLAN_GENERATED"]
    assert plans[-1]["cited_policy_refs"] == (
        lookup_event["policy_lookup"]["consulted_refs"] if with_guidance else []
    )
    assert plans[-1]["rejected_policy_reference_count"] == int(with_guidance)
    assert all("/api/v1/service/" in call for call in calls)
    assert len([call for call in calls if call.endswith("/payment-capabilities")]) == 1

    other = client.post("/api/v1/demo/sessions", json={"ttl_minutes": 60, "max_cases": 10})
    other_headers = {"X-Demo-Session": other.json()["token"]}
    assert client.get(f"/api/v1/cases/{case_id}/events", headers=other_headers).status_code == 404
    with get_sessionmaker()() as db:
        registry = ReadToolRegistry(db, active_session["id"])
        assert registry.execute("get_policy", {"payment_provider": "MOMO"}).status == "ERROR"
