"""Resolve complaint candidate identity before granting exact investigation reads."""

from collections.abc import Iterable
from typing import Any

from sqlalchemy.orm import Session

from app.ai_core.shared_reads import digest
from app.connectors.commerce import CommerceConnectorError, CommerceReadConnector
from app.models import CommerceSourceBinding, MerchantWorkItem
from app.monitoring.caro_workspace import ensure_work, transition
from app.monitoring.detectors import DetectedAnomaly


def resolve_complaint_candidates(
    db: Session,
    binding: CommerceSourceBinding,
    connector: CommerceReadConnector,
    events: Iterable[dict[str, Any]],
) -> list[DetectedAnomaly]:
    result = []
    seen: set[str] = set()
    for event in events:
        if event.get("event_type") not in {"COMPLAINT_SUBMITTED", "COMPLAINT_EVIDENCE_UPDATED"}:
            continue
        fields = event.get("payload")
        if not isinstance(fields, dict) or fields.get("category") != "PAYMENT_OR_ORDER":
            continue
        complaint = fields.get("complaint_id")
        if not isinstance(complaint, str) or complaint in seen:
            continue
        seen.add(complaint)
        try:
            data = connector.get_complaint_candidates(complaint)["data"]
        except CommerceConnectorError:
            continue
        origin = ("COMMERCE_COMPLAINT_IDENTITY", complaint)
        exact = data.get("exact")
        if data.get("identity") != "EXACT" or not isinstance(exact, dict):
            work_id = ensure_work(
                db,
                binding,
                origin=origin,
                kind="REQUEST_INFORMATION",
                priority=15,
                target=complaint,
                details={
                    "instruction": "Bổ sung mã giao dịch cho khiếu nại",
                    "reason": "INSUFFICIENT_COMPLAINT_IDENTITY",
                    "source": "MINISTORE_COMPLAINT_CANDIDATES",
                    "completion": "SOURCE_CONFIRMED_IDENTITY",
                },
            )
            work = db.get(MerchantWorkItem, work_id, with_for_update=True)
            if work and work.state == "DONE":
                transition(db, work, "OPEN", "MONITOR")
            if data.get("coverage") == "COMPLETE" and 2 <= len(data.get("candidates", [])) <= 4:
                result.append(
                    DetectedAnomaly(
                        detector_code="CARO_CANDIDATES",
                        anomaly_type="COMMERCE_COMPLAINT_CANDIDATES",
                        fingerprint=f"CARO-AMBIGUOUS:{complaint}:{data.get('revision')}",
                        severity="MEDIUM",
                        affected_order_id=None,
                        affected_payment_id=None,
                        affected_entities={"complaint_candidate_scope": complaint},
                        evidence_refs=[{"source": "MINISTORE_COMPLAINT_CANDIDATES"}],
                        rationale="Determine what scoped evidence can clarify the complaint.",
                        case_type="PAYMENT_DISPUTE",
                        recommended_action_hint="COLLECT_EVIDENCE",
                    )
                )
            continue
        order_id, payment_id = exact.get("order_id"), exact.get("payment_id")
        if not isinstance(order_id, str) or not isinstance(payment_id, str):
            continue
        try:
            payment = connector.get_payment(payment_id)["data"]
        except CommerceConnectorError:
            continue
        if payment.get("order_id") != order_id or payment.get("provider") != "LOCAL_MOCK":
            continue
        key = digest((binding.id, binding.world_epoch, origin))
        work = db.get(MerchantWorkItem, key, with_for_update=True)
        if work:
            transition(db, work, "DONE", "MONITOR")
        result.append(
            DetectedAnomaly(
                detector_code="D02",
                anomaly_type="COMMERCE_COMPLAINT",
                fingerprint=f"CARO-COMPLAINT:{complaint}:{data.get('revision')}",
                severity="MEDIUM",
                affected_order_id=order_id,
                affected_payment_id=payment_id,
                affected_entities={
                    "complaint_id": complaint,
                    "identity": "EXACT",
                    "complaint_revision": data.get("revision"),
                },
                evidence_refs=[
                    {
                        "source": "MINI_STORE_COMMERCE_HTTP",
                        "endpoint": f"/api/v1/service/payments/{payment_id}",
                        "provider": "LOCAL_MOCK",
                        "complaint_revision": data.get("revision"),
                    }
                ],
                rationale="The authorized complaint selector resolved one exact payment.",
                case_type="PAYMENT_DISPUTE",
                recommended_action_hint="VERIFY_EVIDENCE",
            )
        )
    return result
