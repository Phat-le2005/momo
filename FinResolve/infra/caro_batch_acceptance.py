"""Controlled C05 case recovery and shared batch receipt on isolated Compose."""

import json
import os
import sys

import httpx

PROJECTS = {
    "finresolve-caro-c05",
    "finresolve-caro-integration-c05",
    "finresolve-caro-c05-final",
    "finresolve-riec01-caro-batch",
    "finresolve-prpe01-caro-batch",
    "finresolve-uoi01-caro-batch",
}


def seed():
    from datetime import UTC, datetime, timedelta

    from app.chaos.engine import inject_blind_challenge_fault
    from app.core.config import get_settings
    from app.db.session import get_sessionmaker
    from app.models.entities import CommerceEvent, EventOutbox, Order, RefundRequest
    from app.services import events
    from pydantic import SecretStr
    from sqlalchemy import select

    settings = get_settings()
    assert settings.chaos_enabled
    settings.finresolve_api_base_url = "http://fixture.invalid"
    settings.finresolve_session_token = SecretStr("synthetic")
    settings.finresolve_service_token = SecretStr("synthetic")
    with get_sessionmaker()() as db:
        orders = [
            inject_blind_challenge_fault(
                db, family=family, seed=100 + i, background_orders=0
            )
            for i, family in enumerate(("C01", "C01", "C01", "C02", "C02"))
        ]
        order_ids = [row.affected_order_id for row in orders]
        blocked = db.get(Order, order_ids[2])
        db.add(
            RefundRequest(
                id="REFUND-C05-EXPOSURE",
                order_id=blocked.id,
                payment_id=orders[2].affected_payment_id,
                merchant_id=blocked.merchant_id,
                commerce_session_id=blocked.commerce_session_id,
                customer_id=blocked.customer_id,
                requested_amount_vnd=1000,
                reason="Synthetic pending refund in an isolated scenario",
            )
        )
        db.commit()
        created = list(
            db.scalars(
                select(CommerceEvent).where(
                    CommerceEvent.event_type == "ORDER_CREATED",
                    CommerceEvent.order_id.in_(order_ids),
                )
            )
        )
        assert len(created) == 5
        failed = {row.event_id for row in created if row.order_id in order_ids[:3]}
        all_ids = {row.event_id for row in created}
        delivered_controls = set()

        def receiver(req):
            identity = json.loads(req.content)["event_id"]
            if identity in failed:
                return httpx.Response(503, json={})
            if identity in all_ids:
                delivered_controls.add(identity)
            return httpx.Response(202, json={})

        now = datetime.now(UTC)
        for row in db.scalars(
            select(EventOutbox).where(EventOutbox.status == "PENDING")
        ):
            row.next_attempt_at = (
                now if row.event_id in all_ids else now + timedelta(hours=1)
            )
        db.commit()
        original = httpx.Client
        try:
            events.httpx.Client = lambda **opts: original(
                transport=httpx.MockTransport(receiver), **opts
            )
            events.dispatch_pending_outbox_events(db, limit=5)
            if (
                db.scalar(
                    select(CommerceEvent.id)
                    .where(
                        CommerceEvent.event_type == "OUTBOX_BATCH_DESTINATION_FAILURE"
                    )
                    .limit(1)
                )
                is None
            ):
                # Move this isolated fixture's three pending retry deadlines forward.
                for pending in db.scalars(
                    select(EventOutbox).where(
                        EventOutbox.event_id.in_(failed),
                        EventOutbox.status == "PENDING",
                    )
                ):
                    pending.next_attempt_at = datetime.now(UTC)
                db.commit()
                events.dispatch_pending_outbox_events(db, limit=3)
        finally:
            events.httpx.Client = original
        assert delivered_controls == all_ids - failed
        (batch,) = db.scalars(
            select(CommerceEvent).where(
                CommerceEvent.event_type == "OUTBOX_BATCH_DESTINATION_FAILURE"
            )
        )
        return {
            "batch": batch.event_id,
            "members": order_ids[:3],
            "controls": order_ids[3:],
        }


def proof(fixture):
    from dataclasses import replace

    from app.db.session import get_sessionmaker
    from app.models import (
        AgentTask,
        AnomalyObservation,
        CommerceSourceBinding,
        DemoSession,
        RecoveryCommand,
    )
    from app.models.shared_reads import SharedReadAttempt, SharedReadConsumer
    from app.monitoring.caro_correlation import BATCH_TOOL, DeliveryReceiptScope
    from app.supervisor.service import process_next_supervisor_job
    from sqlalchemy import select

    fin = "http://api:8000/api/v1/experience"
    bootstrap = {"X-Operator-Token": os.environ["EXPERIENCE_OPERATOR_TOKEN"]}
    with get_sessionmaker()() as db:
        sessions = db.scalars(
            select(DemoSession)
            .join(
                CommerceSourceBinding,
                CommerceSourceBinding.session_id == DemoSession.id,
            )
            .where(CommerceSourceBinding.is_enabled.is_(True))
        )
        active = next((session for session in sessions if session.is_active), None)
        if active:
            bootstrap["X-Demo-Session"] = active.token
    with httpx.Client(timeout=30) as client:
        controller = (
            client.post(
                fin + "/bootstrap",
                json={},
                headers=bootstrap,
            )
            .raise_for_status()
            .json()["session"]
        )
        sid = controller["session_id"]
        headers = {"X-Demo-Session": controller["token"]}
        client.post(fin + "/scan", headers=headers).raise_for_status()
        for _ in range(30):
            if not process_next_supervisor_job(session_id=sid):
                break
        client.post(fin + "/scan", headers=headers).raise_for_status()
        health = (
            client.get(fin + "/caro/health", headers=headers).raise_for_status().json()
        )
    group = next(
        group
        for group in health["correlation_candidates"]
        if group.get("batch_id") == fixture["batch"]
    )
    assert set(group["order_refs"]) == set(fixture["members"])
    assert group["delivery_status"] == "CONFIRMED" and group["status"] == "PARTIAL", (
        group
    )
    assert group["verified_cause"] is None
    states = {member["order_ref"]: member["state"] for member in group["members"]}
    assert [states[item] for item in fixture["members"]] == [
        "VERIFIED",
        "VERIFIED",
        "REVIEW",
    ], states
    refs = {member["receipt"] for member in group["members"]}
    assert len(refs) == 1 and None not in refs
    with get_sessionmaker()() as db:
        member_cases = {member["case_id"] for member in group["members"]}
        roots = list(
            db.scalars(
                select(AgentTask).where(
                    AgentTask.case_id.in_(member_cases), AgentTask.role == "COORDINATOR"
                )
            )
        )
        assert len(roots) == 3 and all(
            root.adaptive_contract["version"] == 4 for root in roots
        )
        assert sorted(root.adaptive_receipt["stop_reason"] for root in roots) == [
            "REVIEW_REQUIRED",
            "VERIFIED_RECOVERY",
            "VERIFIED_RECOVERY",
        ]
        receipt = db.get(SharedReadAttempt, next(iter(refs)))
        rows = list(
            db.scalars(
                select(SharedReadConsumer).where(
                    SharedReadConsumer.attempt_id == receipt.id
                )
            )
        )
        assert len({row.case_id for row in rows}) == 3
        assert sorted(row.use_kind for row in rows) == [
            "CACHE_HIT",
            "CACHE_HIT",
            "PHYSICAL",
        ]
        assert receipt.result_json["data"].get("http_status") == 503
        assert "members" not in receipt.result_json["data"]
        orders = set(
            db.scalars(
                select(RecoveryCommand.target_order_id).where(
                    RecoveryCommand.session_id == sid,
                    RecoveryCommand.command == "REQUEST_ORDER_SYNC",
                    RecoveryCommand.state == "VERIFIED",
                )
            )
        )
        assert orders == set(fixture["members"][:2])
        binding = db.scalar(
            select(CommerceSourceBinding).where(CommerceSourceBinding.session_id == sid)
        )
        member = group["members"][0]
        observation = db.scalar(
            select(AnomalyObservation).where(
                AnomalyObservation.linked_case_id == member["case_id"]
            )
        )
        grant = DeliveryReceiptScope(
            session_id=sid,
            case_id=member["case_id"],
            world_epoch=binding.world_epoch,
            run_id=rows[0].run_id,
            grants=frozenset({BATCH_TOOL}),
            source_system="COMMERCE_HTTP",
            source_binding_id=binding.id,
            merchant_id=binding.merchant_id,
            commerce_session_id=binding.commerce_session_id,
            commerce_world_epoch=binding.commerce_world_epoch,
            batch_id=fixture["batch"],
            revision=group["revision"],
            observation_id=observation.id,
            http_status=503,
            connector_id=binding.connector_id,
            base_url=binding.base_url,
        )
        grant.validate(db)
        for denied in (
            replace(grant, revision="stale"),
            replace(grant, merchant_id="foreign"),
            replace(grant, commerce_world_epoch=binding.commerce_world_epoch + 1),
            replace(grant, observation_id="unlinked"),
        ):
            try:
                denied.validate(db)
            except PermissionError:
                pass
            else:
                raise AssertionError("Invalid batch grant accepted")
    return {
        "physical": 1,
        "logical": len(rows),
        "verified": len(orders),
        "review": 1,
        "controls": 2,
    }


if __name__ == "__main__":
    if os.environ.get("CARO_ACCEPTANCE_PROJECT") not in PROJECTS:
        raise SystemExit("Run only in the isolated C05 Compose project")
    operation = sys.argv[1]
    result = (
        seed()
        if operation == "seed"
        else proof(json.loads(sys.stdin.read().lstrip("\ufeff")))
    )
    print(json.dumps(result))
