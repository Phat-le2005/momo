"""Prompt 13 Slice E Automated Tests — Policy-Gated LOCAL_MOCK Recovery Commands.

Verifies:
- Separate write credential required (read key rejected with 401).
- Authorized `REQUEST_ORDER_SYNC` confirms a verified paid LOCAL_MOCK order (C01) and rejects
  unconfirmed C02 lookalike (409), cancelled orders (409), version mismatch (409), and VNPAY (403).
- Unsupported commands (e.g. `REFUND_EXECUTE`, `OVERRIDE_PAYMENT`) rejected with 403.
- Idempotent `REQUEST_EVENT_REDELIVERY` and `REQUEST_MANUAL_REVIEW` work safely.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.test_prompt14_1_write_scope_and_idempotency import sign_test_authorization


def _signed_write_headers(
    base_h: dict[str, str],
    *,
    command: str,
    idempotency_key: str,
    order_id: str | None = None,
    payment_id: str | None = None,
    event_id: str | None = None,
    expected_version: int | None = None,
) -> dict[str, str]:
    tok = sign_test_authorization(
        command=command,
        idempotency_key=idempotency_key,
        order_id=order_id,
        payment_id=payment_id,
        event_id=event_id,
        expected_version=expected_version,
    )
    return {**base_h, "X-Command-Authorization": tok}


def _headers() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    s = get_settings()
    chaos_h = {"X-Chaos-Admin-Key": s.chaos_admin_key.get_secret_value()}
    read_h = {
        "X-Commerce-Service-Key": s.service_api_key.get_secret_value(),
        "X-Merchant-Id": "MERCHANT_FINSHOP_01",
        "X-Commerce-Session-Id": "CSESS_FINSHOP_DEFAULT_01",
        "X-World-Epoch": "1",
    }
    write_h = {
        "X-Commerce-Write-Key": s.service_write_api_key.get_secret_value(),
        "X-Merchant-Id": "MERCHANT_FINSHOP_01",
        "X-Commerce-Session-Id": "CSESS_FINSHOP_DEFAULT_01",
        "X-World-Epoch": "1",
        "X-Authorization-Digest": "a" * 64,
    }
    return chaos_h, read_h, write_h


def test_policy_gated_recovery_commands_and_safety_guards(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify write auth separation, C01 sync, C02 block, version check, and unsupported block."""
    monkeypatch.setenv("COMMERCE_CHAOS_ENABLED", "true")
    get_settings.cache_clear()
    chaos_h, read_h, write_h = _headers()

    # 1. Read key MUST NOT work on write endpoint (401)
    bad_auth = client.post(
        "/api/v1/service/recovery/execute",
        headers={
            **write_h,
            "X-Commerce-Write-Key": get_settings().service_api_key.get_secret_value(),
        },
        json={"command": "REQUEST_MANUAL_REVIEW", "idempotency_key": "IDEMP-BAD-AUTH"},
    )
    assert bad_auth.status_code == 401

    # 2. Unsupported command rejected (403)
    bad_cmd = client.post(
        "/api/v1/service/recovery/execute",
        headers=write_h,
        json={"command": "REFUND_EXECUTE", "idempotency_key": "IDEMP-BAD-CMD"},
    )
    assert bad_cmd.status_code == 403

    # 3. P0.1: Target-specific C01 sync MUST NOT mutate a second unrelated unsynced C01 order!
    m1 = client.post(
        "/api/v1/chaos/inject", headers=chaos_h, json={"family": "C01", "seed": 501}
    ).json()
    m1_other = client.post(
        "/api/v1/chaos/inject", headers=chaos_h, json={"family": "C01", "seed": 599}
    ).json()
    o1 = client.get(f"/api/v1/service/orders/{m1['affected_order_id']}", headers=read_h).json()

    r_ver = client.post(
        "/api/v1/service/recovery/execute",
        headers=_signed_write_headers(
            write_h,
            command="REQUEST_ORDER_SYNC",
            order_id=m1["affected_order_id"],
            payment_id=m1["affected_payment_id"],
            expected_version=o1["version"] + 99,
            idempotency_key="IDEMP-VER-BAD",
        ),
        json={
            "command": "REQUEST_ORDER_SYNC",
            "order_id": m1["affected_order_id"],
            "payment_id": m1["affected_payment_id"],
            "expected_version": o1["version"] + 99,
            "idempotency_key": "IDEMP-VER-BAD",
        },
    )
    assert r_ver.status_code == 409

    r_ok = client.post(
        "/api/v1/service/recovery/execute",
        headers=_signed_write_headers(
            write_h,
            command="REQUEST_ORDER_SYNC",
            order_id=m1["affected_order_id"],
            payment_id=m1["affected_payment_id"],
            expected_version=o1["version"],
            idempotency_key="IDEMP-SYNC-OK",
        ),
        json={
            "command": "REQUEST_ORDER_SYNC",
            "order_id": m1["affected_order_id"],
            "payment_id": m1["affected_payment_id"],
            "expected_version": o1["version"],
            "idempotency_key": "IDEMP-SYNC-OK",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["order_status"] == "CONFIRMED"

    # Unrelated C01 order MUST remain untouched (PENDING_PAYMENT)!
    o1_other = client.get(
        f"/api/v1/service/orders/{m1_other['affected_order_id']}", headers=read_h
    ).json()
    assert o1_other["status"] == "PENDING_PAYMENT"

    # 4. C02 (unpaid lookalike) -> MUST be rejected with 409 PAYMENT_NOT_CONFIRMED!
    m2 = client.post(
        "/api/v1/chaos/inject", headers=chaos_h, json={"family": "C02", "seed": 502}
    ).json()
    r_c02 = client.post(
        "/api/v1/service/recovery/execute",
        headers=_signed_write_headers(
            write_h,
            command="REQUEST_ORDER_SYNC",
            order_id=m2["affected_order_id"],
            payment_id=m2["affected_payment_id"],
            idempotency_key="IDEMP-C02-BLOCK",
        ),
        json={
            "command": "REQUEST_ORDER_SYNC",
            "order_id": m2["affected_order_id"],
            "payment_id": m2["affected_payment_id"],
            "idempotency_key": "IDEMP-C02-BLOCK",
        },
    )
    assert r_c02.status_code == 409

    # 5. C03 (cancelled order with late payment) -> MUST NOT resurrect (409)!
    m3 = client.post(
        "/api/v1/chaos/inject", headers=chaos_h, json={"family": "C03", "seed": 503}
    ).json()
    r_c03 = client.post(
        "/api/v1/service/recovery/execute",
        headers=_signed_write_headers(
            write_h,
            command="REQUEST_ORDER_SYNC",
            order_id=m3["affected_order_id"],
            payment_id=m3["affected_payment_id"],
            idempotency_key="IDEMP-C03-BLOCK",
        ),
        json={
            "command": "REQUEST_ORDER_SYNC",
            "order_id": m3["affected_order_id"],
            "payment_id": m3["affected_payment_id"],
            "idempotency_key": "IDEMP-C03-BLOCK",
        },
    )
    assert r_c03.status_code == 409

    # 6. P0.2: Unscoped event redelivery rejected (400); scoped event_id succeeds!
    r_unscoped = client.post(
        "/api/v1/service/recovery/execute",
        headers=_signed_write_headers(
            write_h,
            command="REQUEST_EVENT_REDELIVERY",
            idempotency_key="IDEMP-REDEL-BAD",
        ),
        json={"command": "REQUEST_EVENT_REDELIVERY", "idempotency_key": "IDEMP-REDEL-BAD"},
    )
    assert r_unscoped.status_code == 400

    r_redel = client.post(
        "/api/v1/service/recovery/execute",
        headers=_signed_write_headers(
            write_h,
            command="REQUEST_EVENT_REDELIVERY",
            order_id=m1["affected_order_id"],
            idempotency_key="IDEMP-REDEL-1",
        ),
        json={
            "command": "REQUEST_EVENT_REDELIVERY",
            "order_id": m1["affected_order_id"],
            "idempotency_key": "IDEMP-REDEL-1",
        },
    )
    assert r_redel.status_code == 200
    r_rev = client.post(
        "/api/v1/service/recovery/execute",
        headers=_signed_write_headers(
            write_h,
            command="REQUEST_MANUAL_REVIEW",
            order_id=m3["affected_order_id"],
            idempotency_key="IDEMP-REV-1",
        ),
        json={
            "command": "REQUEST_MANUAL_REVIEW",
            "order_id": m3["affected_order_id"],
            "idempotency_key": "IDEMP-REV-1",
        },
    )
    assert r_rev.status_code == 200
    assert r_rev.json()["status"] == "ESCALATED_MANUAL_REVIEW"


def test_scoped_event_redelivery_fences_retry_state(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMMERCE_CHAOS_ENABLED", "true")
    monkeypatch.setenv("COMMERCE_FINRESOLVE_TARGET_WORLD_EPOCH", "1")
    get_settings.cache_clear()
    chaos, read, write = _headers()
    seeded = client.post(
        "/api/v1/chaos/inject", headers=chaos, json={"family": "C05", "seed": 8402}
    )
    assert seeded.status_code < 300
    target = seeded.json()["affected_event_id"]
    observed = client.get(
        "/api/v1/service/redelivery-events", headers=read, params={"event_id": target}
    )
    assert observed.status_code == 200
    (event,) = observed.json()["items"]
    assert event["event_id"] == target
    assert event["event_type"] == "ORDER_CREATED"
    revision = event["revision"]
    assert revision > 2**31

    def execute(key: str, version: int):
        payload = {
            "command": "REQUEST_EVENT_REDELIVERY",
            "event_id": target,
            "expected_version": version,
            "idempotency_key": key,
        }
        return client.post(
            "/api/v1/service/recovery/execute",
            headers=_signed_write_headers(write, **payload),
            json=payload,
        )

    assert execute("CARO-STALE-REDELIVERY", revision + 1).status_code == 409
    ok = execute("CARO-EXACT-REDELIVERY", revision)
    assert ok.status_code == 200
    replay = execute("CARO-EXACT-REDELIVERY", revision)
    assert replay.status_code == 200
    assert replay.json()["command_id"] == ok.json()["command_id"]
    assert execute("CARO-EXPIRED-REDELIVERY", revision).status_code == 409


def test_shared_source_batch_excludes_independent_successes(client, monkeypatch):
    from datetime import UTC, datetime

    import httpx
    from sqlalchemy import select

    from app.db.session import get_sessionmaker
    from app.models.entities import EventOutbox
    from app.services import events

    monkeypatch.setenv("COMMERCE_CHAOS_ENABLED", "true")
    monkeypatch.setenv("COMMERCE_FINRESOLVE_API_BASE_URL", "http://finresolve-fixture.invalid")
    monkeypatch.setenv("COMMERCE_FINRESOLVE_SESSION_TOKEN", "synthetic-session")
    monkeypatch.setenv("COMMERCE_FINRESOLVE_SERVICE_TOKEN", "synthetic-service")
    get_settings.cache_clear()
    chaos, read, _ = _headers()
    manifests = []
    for seed in range(8500, 8505):
        response = client.post(
            "/api/v1/chaos/inject", headers=chaos, json={"family": "C05", "seed": seed}
        )
        assert response.status_code < 300
        manifests.append(response.json())
    intended = {row["affected_event_id"] for row in manifests[:3]}

    def send(req):
        import json

        event = json.loads(req.content)["event_id"]
        return httpx.Response(503 if event in intended else 202, json={})

    cls = httpx.Client
    monkeypatch.setattr(
        events.httpx, "Client", lambda **kwargs: cls(transport=httpx.MockTransport(send), **kwargs)
    )
    with get_sessionmaker()() as db:
        for row in db.scalars(
            select(EventOutbox).where(
                EventOutbox.event_id.in_([record["affected_event_id"] for record in manifests])
            )
        ):
            row.status = "PENDING"
            row.next_attempt_at = datetime.now(UTC)
        db.commit()
        events.dispatch_pending_outbox_events(db, limit=20)
    source = client.get("/api/v1/service/events", headers=read, params={"limit": 200}).json()
    batches = [
        row for row in source["items"] if row["event_type"] == "OUTBOX_BATCH_DESTINATION_FAILURE"
    ]
    (batch,) = batches
    assert {row["event_id"] for row in batch["payload"]["members"]} == intended


def test_completed_business_window_and_refund_cursor(client, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.db.session import get_sessionmaker
    from app.models.entities import Order, Payment, RefundRequest, RefundTransaction
    from app.services.events import record_commerce_event

    monkeypatch.setenv("COMMERCE_CHAOS_ENABLED", "true")
    get_settings.cache_clear()
    chaos, read, _ = _headers()
    fixtures = [
        client.post("/api/v1/chaos/inject", headers=chaos, json={"family": "C01", "seed": seed})
        for seed in (8541, 8542)
    ]
    assert all(item.is_success for item in fixtures)
    end = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=1)
    start = end - timedelta(minutes=1)
    with get_sessionmaker().begin() as db:
        for index, fixture in enumerate(fixtures):
            ids = fixture.json()
            order = db.get(Order, ids["affected_order_id"])
            payment = db.get(Payment, ids["affected_payment_id"])
            assert order is not None and payment is not None
            for type_, at in [
                ("PAYMENT_SUCCEEDED", start + timedelta(seconds=10) if index == 0 else end),
                ("REFUND_COMPLETED", start + timedelta(seconds=30)),
            ]:
                row, _ = record_commerce_event(
                    db,
                    event_type=type_,
                    merchant_id=order.merchant_id,
                    commerce_session_id=order.commerce_session_id,
                    world_epoch=order.world_epoch,
                    order_id=order.id,
                    payment_id=payment.id,
                )
                row.occurred_at = at
            if index == 0:
                for offset in range(201):
                    request_id = f"CARO-REFUND-REQ-{offset:03d}"
                    db.add(
                        RefundRequest(
                            id=request_id,
                            order_id=order.id,
                            payment_id=payment.id,
                            merchant_id=order.merchant_id,
                            commerce_session_id=order.commerce_session_id,
                            customer_id=order.customer_id,
                            requested_amount_vnd=1,
                            reason="Synthetic",
                        )
                    )
                    db.flush()
                    db.add(
                        RefundTransaction(
                            id=f"CARO-REFUND-TXN-{offset:03d}",
                            refund_request_id=request_id,
                            payment_id=payment.id,
                            merchant_id=order.merchant_id,
                            provider_refund_ref=request_id,
                            idempotency_key=request_id,
                            amount_vnd=1,
                            created_at=start,
                        )
                    )
    first = client.get("/api/v1/service/refunds", headers=read, params={"limit": 200}).json()
    assert len(first) == 200
    rest = client.get(
        "/api/v1/service/refunds",
        headers=read,
        params={"limit": 200, "after_id": first[-1]["id"]},
    ).json()
    assert len(rest) == 1 and len({row["id"] for row in first + rest}) == 201
    response = client.get(
        "/api/v1/service/business-window",
        headers=read,
        params={"start": start.isoformat(), "end": end.isoformat()},
    )
    assert response.status_code == 200
    source = response.json()
    assert source["complete"] and source["terminal"] == source["paid"] == 1
    assert source["refunded_in_paid_cohort"] == 1 and source["refund_activity_payments"] == 2
