"""Read contracts for external Sandbox evidence and policy scope."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.connectors.commerce import CommerceReadConnector
from app.connectors.read_tools import ReadToolRegistry
from app.db.session import get_sessionmaker
from app.knowledge.policy_context import context_from_payment
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.monitoring.detectors import CommerceSnapshot, detect_d01_payment_sync_mismatch
from app.monitoring.recovery_planner import build_evidence_driven_recovery_plan


@pytest.mark.parametrize(
    ("provider", "source", "expected_scope", "product"),
    [
        ("STRIPE_SANDBOX", "STRIPE_QUERY", "STRIPE", None),
        ("ZALOPAY_SANDBOX", "ZALOPAY_QUERY", "ZALOPAY", "V2_CHECKOUT"),
    ],
)
def test_scoped_query_evidence_reaches_agent_and_guardian(
    provider: str, source: str, expected_scope: str, product: str | None
) -> None:
    now = datetime.now(UTC)
    order = {"id": "ORD-FIXTURE", "merchant_id": "M-FIXTURE", "status": "PENDING_PAYMENT"}
    payment = {
        "merchant_id": "M-FIXTURE",
        "order_id": "ORD-FIXTURE",
        "payment_id": "PAY-FIXTURE",
        "provider": provider,
        "provider_environment": provider,
        "observation_source": source,
        "verification_method": "AUTHENTICATED_PROVIDER_API",
        "credential_scope": "OWNED_SANDBOX",
        "signature_verified": False,
        "authority_verified": True,
        "status": "SUCCEEDED",
        "confirmed_at": (now - timedelta(minutes=3)).isoformat(),
    }
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.headers["x-merchant-id"] == "M-FIXTURE"
        assert request.headers["x-world-epoch"] == "2"
        requests.append(request.url.path)
        if request.url.path.endswith("/payment-capabilities"):
            return httpx.Response(
                200,
                json={
                    "hosted_sandbox": {
                        provider: {
                            "configured": True,
                            "checkout_enabled": True,
                            "query_enabled": True,
                            "callback_enabled": False,
                            "verified_sources": [source],
                            "refund_enabled": False,
                        }
                    }
                },
            )
        return httpx.Response(200, json=order if "/orders/" in request.url.path else payment)

    connector = CommerceReadConnector(
        base_url="http://commerce-mock.local:8100",
        service_key="fixture",
        merchant_id="M-FIXTURE",
        commerce_session_id="S-FIXTURE",
        world_epoch=2,
        transport=httpx.MockTransport(handler),
    )
    snapshot = CommerceSnapshot("M-FIXTURE", "S-FIXTURE", now, orders=[order], payments=[payment])
    assert detect_d01_payment_sync_mismatch(snapshot)[0].recommended_action_hint == (
        "REVIEW_EXTERNAL_PAYMENT_SYNC"
    )
    with get_sessionmaker()() as db:
        tools = ReadToolRegistry(
            db, "session-fixture", source_system="COMMERCE_HTTP", commerce_connector=connector
        )
        read = tools.execute("get_payment_record", {"payment_id": "PAY-FIXTURE"})
        assert read.status == "OK" and read.source_mode == provider
        assert read.data["payment"]["authoritative_success"] is True
        tools.policy_context = context_from_payment(
            operation="PAYMENT_VERIFY", simulator=False, order=order, payment=read.data["payment"]
        )
        assert tools.policy_context.product == product
        assert tools.policy_context.facts["verified_payment"] is True
        policy = tools.execute("get_policy", {"query": "MoMo ZaloPay refund"})
        lookup = policy.data["policy_lookup"]
        assert lookup["scope"]["payment_provider"] == expected_scope
        assert not any(hit["pack"] == "MOMO" for hit in lookup["hits"])
        obs = AnomalyObservation(
            id="ANOMALY-FIXTURE",
            affected_order_id="ORD-FIXTURE",
            affected_payment_id="PAY-FIXTURE",
            detector_code="D01",
            anomaly_type="PAYMENT_SYNC_MISMATCH",
            rationale="fixture",
            session_id="session-fixture",
            merchant_id="M-FIXTURE",
        )
        plan = build_evidence_driven_recovery_plan(
            db, binding=CommerceSourceBinding(), obs=obs, connector=connector
        )
        assert plan.proposed_command == "REQUEST_MANUAL_REVIEW"
        assert plan.preconditions_met
        payment["credential_scope"] = "SHARED_DEMO"
        assert not detect_d01_payment_sync_mismatch(snapshot)
        assert (
            tools.execute("get_payment_record", {"payment_id": "PAY-FIXTURE"}).data["payment"][
                "authoritative_success"
            ]
            is False
        )
        plan = build_evidence_driven_recovery_plan(
            db, binding=CommerceSourceBinding(), obs=obs, connector=connector
        )
        assert not plan.preconditions_met
        assert "authoritative_provider_confirmation" in plan.missing_evidence
    assert "/api/v1/service/payment-capabilities" in requests
