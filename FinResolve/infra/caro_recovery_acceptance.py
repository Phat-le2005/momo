"""Verify C03 through separate CARO-on Compose projects without live providers."""

import json
import os
import time
from collections import Counter
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from app.ai_core.commerce_investigation import (
    CommerceSnapshot,
    commerce_enabled,
    sync_preconditions,
)
from app.connectors.commerce_write import reconcile_unknown_recovery_command
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import (
    AgentTask,
    AnomalyObservation,
    CommerceSourceBinding,
    DemoSession,
    RecoveryCommand,
)
from app.monitoring.service import build_connector_for_binding
from app.supervisor.service import process_next_supervisor_job
from sqlalchemy import func, select

FIN = "http://api:8000/api/v1/experience"
SHOP = "http://commerce-api:8100/api/v1/store"
DISPATCH = "/api/v1/service/recovery/execute"


def request(client, method, url, headers=None, **kwargs):
    response = client.request(method, url, headers=headers, **kwargs)
    assert response.is_success, (method, response.url.path, response.status_code)
    return response.json()


def paid_order(client):
    customer = request(
        client,
        "POST",
        SHOP + "/customers/session",
        json={"display_name": "Synthetic C03", "phone": "0901234567"},
    )
    headers = {"X-Customer-Token": customer["session_token"]}
    products = request(client, "GET", SHOP + "/products", headers)
    variant = next(row["id"] for product in products for row in product["variants"])
    request(
        client,
        "POST",
        SHOP + "/cart/items",
        headers,
        json={"variant_id": variant, "quantity": 1},
    )
    order = request(
        client,
        "POST",
        SHOP + "/checkout",
        headers,
        json={
            "recipient_name": "Synthetic C03",
            "recipient_phone": "0901234567",
            "shipping_address": "Synthetic fixture only",
            "payment_method": "LOCAL_MOCK",
            "idempotency_key": f"CARO-C03-{uuid4().hex}",
        },
    )["order"]
    payment = request(
        client,
        "POST",
        SHOP + f"/orders/{order['id']}/mock-pay",
        headers,
        json={"outcome": "SUCCEEDED", "auto_sync_order": False},
    )["payment"]
    return order["id"], payment["id"], headers


def run() -> dict:
    lane = os.environ.get("CARO_C03_SCENARIO")
    if lane not in {"unknown", "drift"}:
        raise SystemExit("Choose an isolated C03 fixture")
    if os.environ.get("CARO_ACCEPTANCE_PROJECT") not in {
        f"finresolve-caro-c03-{lane}",
        f"finresolve-caro-c03-{lane}-rerun",
        f"finresolve-riec01-caro-{lane}",
        f"finresolve-prpe01-caro-{lane}",
        f"finresolve-uoi01-caro-{lane}",
    }:
        raise SystemExit("Requires dedicated C03 Compose project and fresh volumes")
    settings = get_settings()
    assert commerce_enabled() and not settings.gemini_gateway_enabled
    assert not settings.model_api_key.get_secret_value()
    maker = get_sessionmaker()
    with maker() as db:
        assert db.scalar(select(func.count()).select_from(DemoSession)) == 0

    with httpx.Client(timeout=10, trust_env=False) as client:
        controller = request(
            client,
            "POST",
            FIN + "/bootstrap",
            {"X-Operator-Token": os.environ["EXPERIENCE_OPERATOR_TOKEN"]},
            json={},
        )["session"]
        assert controller["workspace_role"] == "CONTROLLER"
        sid = controller["session_id"]
        user_headers = {"X-Demo-Session": controller["token"]}
        order, payment, customer = paid_order(client)
        with maker() as db:
            binding = db.scalars(
                select(CommerceSourceBinding).where(
                    CommerceSourceBinding.session_id == sid,
                    CommerceSourceBinding.is_enabled.is_(True),
                )
            ).one()
            binding_id = binding.id
            assert binding.base_url == "http://commerce-api:8100"
            source_read = build_connector_for_binding(binding)

        def snapshot() -> CommerceSnapshot:
            return CommerceSnapshot.model_validate_json(
                json.dumps(source_read.get_investigation_snapshot(payment)["data"])
            )

        before = snapshot()
        assert sync_preconditions(before, datetime.now(UTC))
        time.sleep(6)
        request(client, "POST", FIN + "/scan", user_headers)
        with maker() as db:
            obs = db.scalars(
                select(AnomalyObservation).where(
                    AnomalyObservation.session_id == sid,
                    AnomalyObservation.detector_code == "D01",
                    AnomalyObservation.affected_order_id == order,
                )
            ).one()
            assert obs.linked_case_id and obs.linked_job_id
            case_id, anomaly_id = obs.linked_case_id, obs.id

        calls: Counter[str] = Counter()

        def transport(wire: httpx.Request) -> httpx.Response:
            assert wire.url.host == "commerce-api"
            dispatch = wire.method == "POST" and wire.url.path == DISPATCH
            if dispatch:
                calls["send"] += 1
                assert calls["send"] == 1
                payload = json.loads(wire.content)
                assert payload["command"] == "REQUEST_ORDER_SYNC"
                assert payload["order_id"] == order and payload["payment_id"] == payment
                assert payload["expected_version"] == before.order.version
                assert wire.headers.get("X-Command-Authorization")
                with maker() as db:
                    command = db.scalars(
                        select(RecoveryCommand).where(
                            RecoveryCommand.idempotency_key
                            == payload["idempotency_key"],
                            RecoveryCommand.session_id == sid,
                        )
                    ).one()
                    root = db.scalars(
                        select(AgentTask).where(
                            AgentTask.case_id == case_id,
                            AgentTask.role == "COORDINATOR",
                        )
                    ).one()
                    assert command.state == "EXECUTING"
                    assert root.adaptive_contract["version"] == 4
                    assert root.adaptive_contract["source_revision"] == before.revision
                if lane == "drift":
                    drift = request(
                        client,
                        "POST",
                        SHOP + f"/orders/{order}/refund-requests",
                        customer,
                        json={
                            "requested_amount_vnd": 1000,
                            "reason": "Synthetic exposure after proposal",
                        },
                    )
                    assert drift["status"] == "REQUESTED"
                    current = snapshot()
                    assert (
                        current.order == before.order
                        and current.payment == before.payment
                    )
                    assert (
                        current.revision != before.revision
                        and current.refunds.request_count == 1
                    )
            elif wire.method == "GET" and "/recovery/commands/" in wire.url.path:
                calls["status"] += 1
            with httpx.HTTPTransport(trust_env=False) as upstream:
                response = upstream.handle_request(wire)
                response.read()
            if dispatch and lane == "unknown":
                assert response.status_code == 200
                assert response.json()["status"] == "EXECUTED"
                calls["received"] += 1
                raise httpx.ReadTimeout(
                    "Injected loss after receiver commit", request=wire
                )
            if dispatch and lane == "drift":
                assert response.status_code == 409
            return response

        fault = httpx.MockTransport(transport)
        for _ in range(18):
            result = process_next_supervisor_job(
                session_id=sid, commerce_transport=fault
            )
            assert result is not None, "Active D01 ran out of work before dispatch"
            if calls["send"]:
                break
        assert calls["send"] == 1
        with maker() as db:
            row = db.scalars(
                select(RecoveryCommand).where(
                    RecoveryCommand.session_id == sid,
                    RecoveryCommand.target_order_id == order,
                )
            ).one()
            terminal = snapshot()
            if lane == "unknown":
                assert row.state == "UNKNOWN_OUTCOME"
                assert row.execution_certainty == "COMMAND_EXECUTION_UNKNOWN"
                assert calls["received"] == 1 and calls["status"] == 0
                assert terminal.order.status == "CONFIRMED"
                assert terminal.order.version == before.order.version + 1
                assert terminal.payment.is_synced_to_order
                assert all(
                    item.status == "CONFIRMED" for item in terminal.order.reservations
                )
                result = reconcile_unknown_recovery_command(
                    db,
                    cmd_row=row,
                    binding=db.get(CommerceSourceBinding, binding_id),
                    obs=db.get(AnomalyObservation, anomaly_id),
                    transport=fault,
                )
                assert result.executed and result.verified_recovery
                assert calls["status"] == 1
                assert (
                    row.state == "VERIFIED"
                    and row.execution_certainty == "COMMAND_EXECUTION_VERIFIED"
                )
            else:
                assert (
                    row.state == "FAILED"
                    and row.execution_certainty == "CONFIRMED_REJECTED"
                ), (
                    row.state,
                    row.execution_certainty,
                    row.response_json.get("error", {}).get("details"),
                )
                assert row.http_status == 409
                assert (
                    row.response_json["error"]["details"]["reason_code"]
                    == "ORDER_SYNC_REQUIRES_MANUAL_REVIEW"
                )
                assert (
                    terminal.refunds.request_count == 1
                    and terminal.refunds.transaction_count == 0
                )
                assert (
                    terminal.order == before.order
                    and terminal.payment == before.payment
                )
            result = {
                "journey": "J-G",
                "scenario": lane,
                "send_count": calls["send"],
                "receiver_status_reads": calls["status"],
                "state": row.state,
                "certainty": row.execution_certainty,
                "order_status": terminal.order.status,
                "order_revision_delta": terminal.order.version - before.order.version,
                "refund_requests": terminal.refunds.request_count,
            }
        request(client, "POST", FIN + "/scan", user_headers)
        with maker() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(RecoveryCommand)
                    .where(
                        RecoveryCommand.session_id == sid,
                        RecoveryCommand.target_order_id == order,
                    )
                )
                == 1
            )
        assert snapshot() == terminal and calls["send"] == 1
        return result


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
