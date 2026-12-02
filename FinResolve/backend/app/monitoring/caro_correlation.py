"""Report scoped shared event traces without merging financial authority."""

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from app.monitoring.detectors import DetectedAnomaly


def correlated_payment_candidates(
    candidates: list[DetectedAnomaly],
    events: list[dict[str, Any]],
    *,
    epoch: int,
) -> list[dict[str, Any]]:
    targets = {
        (item.affected_order_id, item.affected_payment_id)
        for item in candidates
        if item.anomaly_type == "PAYMENT_SYNC_MISMATCH"
    }
    traces: dict[str, dict[tuple[str, str], tuple[str, datetime]]] = defaultdict(dict)
    target_traces: dict[tuple[str, str], set[str]] = defaultdict(set)
    for event in events:
        order, payment, trace, ref = (
            event.get(key) for key in ("order_id", "payment_id", "correlation_id", "event_id")
        )
        if not (
            isinstance(order, str)
            and order
            and isinstance(payment, str)
            and payment
            and isinstance(trace, str)
            and trace
            and isinstance(ref, str)
            and ref
        ):
            continue
        if (
            (order, payment) not in targets
            or event.get("world_epoch") != epoch
            or event.get("source_mode") != "MOCK"
            or event.get("event_type") not in {"DEMO_PAYMENT_CONFIRMED", "PAYMENT_SUCCEEDED"}
        ):
            continue
        try:
            occurred = datetime.fromisoformat(event["occurred_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if occurred.utcoffset() is None:
            continue
        traces[trace][(order, payment)] = (ref, occurred)
        target_traces[(order, payment)].add(trace)
    related = []
    for trace, all_members in sorted(traces.items()):
        members = {
            key: value for key, value in all_members.items() if target_traces[key] == {trace}
        }
        if len(members) < 2 or len({order for order, _ in members}) != len(members):
            continue
        times = [stamp for _, stamp in members.values()]
        if max(times) - min(times) > timedelta(minutes=5):
            continue
        related.append(
            {
                "level": "CANDIDATE_COMMON_CAUSE",
                "basis": "SHARED_SOURCE_TRACE",
                "verified_cause": None,
                "member_count": len(members),
                "source_event_refs": sorted(ref for ref, _ in members.values()),
                "order_refs": sorted(order for order, _ in members),
            }
        )
    return related[:20]


def observed_delivery_batches(events: list[dict[str, Any]], *, epoch: int) -> list[dict[str, Any]]:
    """Report same-batch destination failures; financial cause stays unverified."""
    result = []
    for event in events:
        if (
            event.get("event_type") != "OUTBOX_BATCH_DESTINATION_FAILURE"
            or event.get("source_mode") != "MOCK"
            or event.get("world_epoch") != epoch
            or not isinstance(event.get("event_id"), str)
        ):
            continue
        payload = event.get("payload")
        if not isinstance(payload, dict) or payload.get("signature") != "FINRESOLVE_INBOX_HTTP_5XX":
            continue
        members, status = payload.get("members"), payload.get("http_status")
        if (
            not isinstance(members, list)
            or not 2 <= len(members) <= 20
            or type(status) is not int
            or not 500 <= status <= 599
        ):
            continue
        refs = {
            (member["order_id"], member["event_id"])
            for member in members
            if isinstance(member, dict)
            and isinstance(member.get("order_id"), str)
            and isinstance(member.get("event_id"), str)
        }
        orders = sorted({order for order, _ in refs})
        if len(orders) < 2:
            continue
        result.append(
            {
                "level": "OBSERVED_SHARED_DELIVERY_FAILURE",
                "basis": "MINISTORE_OUTBOX_BATCH_HTTP_RECEIPT",
                "verified_cause": None,
                "member_count": len(orders),
                "source_event_refs": [event["event_id"]],
                "member_event_refs": sorted(ref for _, ref in refs),
                "order_refs": orders,
                "http_status": status,
            }
        )
    return result[:20]
