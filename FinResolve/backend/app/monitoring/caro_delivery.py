"""The CARO delivery skill only acts on an exact, source-owned outbox failure."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.commerce import CommerceConnectorError, CommerceReadConnector
from app.models.monitoring import CommerceSourceBinding
from app.models.supervisor import NormalizedEvent
from app.monitoring.detectors import PUSH_EXPECTED_EVENT_TYPES, DetectedAnomaly
from app.policy.contracts import RedeliveryParams
from app.policy.recovery_skills import DEFAULT_RECOVERY_SKILLS

DELIVERY_SKILL = "COMMERCE_EVENT_REDELIVERY_V1"


def inbox_delivery(db: Session, binding: CommerceSourceBinding, event_id: str) -> str | None:
    row = db.scalar(
        select(NormalizedEvent).where(
            NormalizedEvent.session_id == binding.session_id,
            NormalizedEvent.world_epoch == binding.world_epoch,
            NormalizedEvent.merchant_id == binding.merchant_id,
            NormalizedEvent.event_id == event_id,
        )
    )
    if row is None:
        return None
    if (
        row.verified_source == "MINI_STORE_PULL_CONNECTOR"
        and row.provenance_json.get("source_binding_id") == binding.id
    ):
        return "PULL"
    if (
        row.verified_source == "MINI_STORE_COMMERCE"
        and row.provenance_json.get("service_authenticated") is True
    ):
        return "PUSH"
    return None


def delivery_args(event: dict[str, Any]) -> RedeliveryParams:
    if (
        event.get("event_type") not in PUSH_EXPECTED_EVENT_TYPES
        or DEFAULT_RECOVERY_SKILLS.resolve(
            DELIVERY_SKILL,
            action_type="REQUEST_EVENT_REDELIVERY",
            source_mode="MOCK",
            source_system="COMMERCE_HTTP",
        )
        is None
    ):
        raise ValueError("Not a supported delivery skill")
    return RedeliveryParams.model_validate(
        {"event_id": event.get("event_id"), "expected_version": event.get("revision")}
    )


def redelivery_candidates(
    db: Session, binding: CommerceSourceBinding, reader: CommerceReadConnector, *, now: datetime
) -> list[DetectedAnomaly]:
    try:
        events = reader.get_redelivery_events()
    except CommerceConnectorError as exc:
        if exc.status_code == 404:
            return []  # Older MiniStore during rolling upgrade.
        raise
    result = []
    for event in events:
        try:
            args = delivery_args(event)
            at = datetime.fromisoformat(event["occurred_at"])
            if at.utcoffset() is None or (now - at).total_seconds() < 5:
                continue
        except (ValueError, TypeError, KeyError):
            continue
        if inbox_delivery(db, binding, args.event_id):
            continue
        facts = {
            **args.model_dump(),
            "event_type": event["event_type"],
            "delivery_skill": DELIVERY_SKILL,
        }
        result.append(
            DetectedAnomaly(
                detector_code="D06",
                anomaly_type="MISSING_EVENT_DELIVERY",
                fingerprint=f"CARO-OUTBOX:{args.event_id}",
                severity="MEDIUM",
                affected_order_id=None,
                affected_payment_id=None,
                affected_entities=facts,
                evidence_refs=[{"source": "MINISTORE_OUTBOX", **facts}],
                rationale="Scoped failed outbox entry remains absent after pull.",
                case_type="OPERATIONAL_ANOMALY",
                recommended_action_hint="REQUEST_EVENT_REDELIVERY",
            )
        )
    return result
