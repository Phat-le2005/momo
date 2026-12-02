"""Report scoped shared event traces without merging financial authority."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.ai_core.schemas import ReadTaskSpec
from app.ai_core.shared_reads import SharedReadAdmission, SharedReadScope, digest
from app.ai_core.task_graph import validate_read_task_graph
from app.ai_core.task_scheduler import ReadTaskScheduler
from app.connectors.commerce import CommerceReadConnector
from app.connectors.read_tools import ReadScopeAttestation, ToolResult
from app.core.config import get_settings
from app.db.session import get_engine
from app.models import AnomalyObservation, CommerceSourceBinding, NormalizedEvent
from app.models.shared_reads import SharedReadAttempt, SharedReadConsumer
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
        if not isinstance(payload, dict):
            continue
        members = _batch_members(payload)
        if len(members) < 2:
            continue
        result.append(
            {
                "level": "OBSERVED_SHARED_DELIVERY_FAILURE",
                "basis": "MINISTORE_OUTBOX_BATCH_HTTP_RECEIPT",
                "verified_cause": None,
                "member_count": len(members),
                "source_event_refs": [event["event_id"]],
                "member_event_refs": sorted(event_id for _, event_id, _ in members),
                "order_refs": [order for order, _, _ in members],
                "http_status": payload["http_status"],
            }
        )
    return result[:20]


BATCH_TYPE = "OUTBOX_BATCH_DESTINATION_FAILURE"
BATCH_TOOL = "get_delivery_batch_receipt"
EXACT_DETECTORS = frozenset({"D01", "D02", "D07"})


class DeliveryBatchRead(ReadTaskSpec):
    """Server-created task admitted only through an exact batch grant."""

    allowed_tools = frozenset({BATCH_TOOL})
    server_only = True


def _batch_members(payload: dict[str, Any]) -> tuple[tuple[str, str, str | None], ...]:
    members = payload.get("members")
    code = payload.get("http_status")
    if (
        payload.get("signature") != "FINRESOLVE_INBOX_HTTP_5XX"
        or type(code) is not int
        or not 500 <= code <= 599
        or not isinstance(members, list)
        or not 2 <= len(members) <= 20
    ):
        return ()
    result: dict[str, tuple[str, str | None]] = {}
    for item in members:
        if not isinstance(item, dict):
            return ()
        order, event, payment = (item.get(k) for k in ("order_id", "event_id", "payment_id"))
        if (
            not isinstance(order, str)
            or not order
            or not isinstance(event, str)
            or not event
            or (payment is not None and (not isinstance(payment, str) or not payment))
        ):
            return ()
        previous = result.get(order)
        if previous is not None and previous[1] != payment:
            return ()
        result[order] = min(previous, (event, payment)) if previous else (event, payment)
    return tuple((order, event, payment) for order, (event, payment) in sorted(result.items()))


def _revision(payload: dict[str, Any]) -> str:
    return digest((payload.get("signature"), payload.get("http_status"), payload.get("members")))


def _batch_query(binding: CommerceSourceBinding) -> Select[NormalizedEvent]:
    return select(NormalizedEvent).where(
        NormalizedEvent.session_id == binding.session_id,
        NormalizedEvent.world_epoch == binding.world_epoch,
        NormalizedEvent.merchant_id == binding.merchant_id,
        NormalizedEvent.verified_source == "MINI_STORE_PULL_CONNECTOR",
        NormalizedEvent.provenance_json["source_binding_id"].as_string() == binding.id,
        NormalizedEvent.source_mode == "MOCK",
        NormalizedEvent.event_type == BATCH_TYPE,
        NormalizedEvent.occurred_at >= datetime.now(UTC) - timedelta(hours=24),
    )


@dataclass(frozen=True)
class DeliveryReceiptScope(SharedReadScope):
    batch_id: str = ""
    revision: str = ""
    commerce_world_epoch: int = 0
    observation_id: str = ""
    http_status: int = 0
    connector_id: str = ""
    base_url: str = ""

    def validate(self, db: Session, *, lock: bool = False) -> str:
        subject = super().validate(db, lock=lock)
        binding = db.get(CommerceSourceBinding, self.source_binding_id)
        if (
            binding is None
            or binding.commerce_world_epoch != self.commerce_world_epoch
            or binding.connector_id != self.connector_id
            or binding.base_url != self.base_url
        ):
            raise PermissionError("BATCH_BINDING_CHANGED")
        mode = {"read": True} if lock else None
        obs = db.get(AnomalyObservation, self.observation_id, with_for_update=mode)
        query = _batch_query(binding).where(NormalizedEvent.event_id == self.batch_id)
        anchor = db.scalar(query.with_for_update(read=True) if lock else query)
        payload = anchor.payload_json.get("event_payload", {}) if anchor else {}
        if (
            obs is None
            or obs.linked_case_id != self.case_id
            or obs.source_binding_id != binding.id
            or obs.world_epoch != self.world_epoch
            or obs.detector_code not in EXACT_DETECTORS
            or not obs.affected_payment_id
            or self.revision != _revision(payload)
            or self.http_status != payload.get("http_status")
            or not any(
                order == obs.affected_order_id
                and (payment is None or payment == obs.affected_payment_id)
                for order, _, payment in _batch_members(payload)
            )
        ):
            raise PermissionError("BATCH_MEMBERSHIP_UNAVAILABLE")
        return subject

    def receipt_partition(self, tool: str, args: dict[str, object]) -> tuple[object, ...] | None:
        if tool != BATCH_TOOL or args != {"batch_id": self.batch_id, "revision": self.revision}:
            raise PermissionError("BATCH_MATERIAL_NOT_GRANTED")
        return (
            "commerce-delivery-batch",
            self.session_id,
            self.world_epoch,
            self.source_binding_id,
            self.merchant_id,
            self.commerce_session_id,
            self.commerce_world_epoch,
            self.connector_id,
            self.base_url,
        )

    def receipt_projection(
        self, tool: str, args: dict[str, object], result: ToolResult
    ) -> dict[str, object] | None:
        self.receipt_partition(tool, args)
        scope = ReadScopeAttestation(
            session_id=self.session_id,
            source_system="COMMERCE_HTTP",
            source_binding_id=self.source_binding_id,
            merchant_id=self.merchant_id,
            commerce_session_id=self.commerce_session_id,
            commerce_world_epoch=self.commerce_world_epoch,
        )
        facts = {
            **args,
            "http_status": self.http_status,
            "merchant_id": self.merchant_id,
            "commerce_session_id": self.commerce_session_id,
            "world_epoch": self.commerce_world_epoch,
            "source_binding_id": self.source_binding_id,
        }
        if (
            result.status != "OK"
            or result.tool_name != tool
            or result.read_scope != scope
            or result.source != "MINI_STORE_COMMERCE_HTTP"
            or result.source_mode != "COMMERCE_HTTP"
            or result.data != facts
        ):
            return None
        return facts


def _read_batch(
    scope: DeliveryReceiptScope, connector: CommerceReadConnector, tool: str, args: dict[str, Any]
) -> ToolResult:
    scope.receipt_partition(tool, args)
    receipt, observed_at = connector.get_delivery_batch_receipt(scope.batch_id)
    payload = receipt.get("payload")
    if (
        receipt.get("event_id") != scope.batch_id
        or receipt.get("event_type") != BATCH_TYPE
        or receipt.get("source_mode") != "MOCK"
        or receipt.get("world_epoch") != scope.commerce_world_epoch
        or not isinstance(payload, dict)
        or not _batch_members(payload)
        or _revision(payload) != scope.revision
    ):
        raise PermissionError("BATCH_SOURCE_REVISION_MISMATCH")
    result = ToolResult(
        tool_name=tool,
        status="OK",
        source="MINI_STORE_COMMERCE_HTTP",
        source_mode="COMMERCE_HTTP",
        source_ref=f"/api/v1/service/delivery-batch-receipts/{scope.batch_id}",
        observed_at=observed_at,
        data={
            **args,
            "http_status": payload["http_status"],
            "merchant_id": scope.merchant_id,
            "commerce_session_id": scope.commerce_session_id,
            "world_epoch": scope.commerce_world_epoch,
            "source_binding_id": scope.source_binding_id,
        },
    )
    result._scope = ReadScopeAttestation(
        session_id=scope.session_id,
        source_system="COMMERCE_HTTP",
        source_binding_id=scope.source_binding_id,
        merchant_id=scope.merchant_id,
        commerce_session_id=scope.commerce_session_id,
        commerce_world_epoch=scope.commerce_world_epoch,
    )
    return result


def _consumer_receipt(
    db: Session, scope: DeliveryReceiptScope, connector: CommerceReadConnector
) -> str | None:
    try:
        scope.validate(db)
    except PermissionError:
        return None
    previous = db.scalar(
        select(SharedReadAttempt.id)
        .join(SharedReadConsumer, SharedReadConsumer.attempt_id == SharedReadAttempt.id)
        .where(
            SharedReadConsumer.case_id == scope.case_id,
            SharedReadConsumer.run_id == scope.run_id,
            SharedReadAttempt.state == "COMPLETE",
            SharedReadAttempt.expires_at > datetime.now(UTC),
        )
        .limit(1)
    )
    if previous:
        return previous
    args = {"batch_id": scope.batch_id, "revision": scope.revision}
    graph = validate_read_task_graph(
        [DeliveryBatchRead(task_id="delivery-receipt", tool_name=BATCH_TOOL, args=args)],
        source_system="COMMERCE_HTTP",
    )

    def read(tool: str, values: dict[str, Any]) -> ToolResult:
        return _read_batch(scope, connector, tool, values)

    scheduler = ReadTaskScheduler(
        session_id=scope.session_id,
        case_id=scope.case_id,
        source_system="COMMERCE_HTTP",
        source_binding_id=scope.source_binding_id,
        tool_executor_factory=lambda: read,
        shared_admission=SharedReadAdmission(
            get_engine(),
            scope,
            logical_limit=get_settings().agent_max_total_read_tools,
        ),
    )
    outcome = scheduler.execute_graph(graph).task_outcomes[0].tool_result
    return outcome.shared_attempt_id if outcome and outcome.status == "OK" else None


def reconcile_delivery_batches(
    db: Session,
    binding: CommerceSourceBinding,
    connector: CommerceReadConnector,
) -> list[dict[str, Any]]:
    """Attach service receipts to exact cases without changing their recovery ownership."""
    if not connector.has_service_credential:
        return []
    batches = list(
        db.scalars(_batch_query(binding).order_by(NormalizedEvent.occurred_at.desc()).limit(20))
    )
    result = []
    for batch in batches:
        payload = batch.payload_json.get("event_payload", {})
        members = _batch_members(payload)
        if len(members) < 2:
            continue
        revision = _revision(payload)
        observations = list(
            db.scalars(
                select(AnomalyObservation)
                .where(
                    AnomalyObservation.source_binding_id == binding.id,
                    AnomalyObservation.world_epoch == binding.world_epoch,
                    AnomalyObservation.detector_code.in_(EXACT_DETECTORS),
                    AnomalyObservation.affected_order_id.in_([order for order, _, _ in members]),
                )
                .order_by(AnomalyObservation.last_observed_at.desc(), AnomalyObservation.id)
            )
        )
        states = []
        for order, _, payment in members:
            case_obs = next(
                (
                    row
                    for row in observations
                    if row.affected_order_id == order
                    and row.affected_payment_id
                    and (payment is None or row.affected_payment_id == payment)
                ),
                None,
            )
            case_id = case_obs.linked_case_id if case_obs else None
            receipt = None
            if case_obs and case_id:
                scope = DeliveryReceiptScope(
                    session_id=binding.session_id,
                    case_id=case_id,
                    world_epoch=binding.world_epoch,
                    run_id="delivery:"
                    + digest((batch.event_id, revision, binding.connector_id, binding.base_url)),
                    grants=frozenset({BATCH_TOOL}),
                    source_system="COMMERCE_HTTP",
                    source_binding_id=binding.id,
                    merchant_id=binding.merchant_id,
                    commerce_session_id=binding.commerce_session_id,
                    commerce_world_epoch=binding.commerce_world_epoch,
                    batch_id=batch.event_id,
                    revision=revision,
                    observation_id=case_obs.id,
                    http_status=payload["http_status"],
                    connector_id=binding.connector_id,
                    base_url=binding.base_url,
                )
                receipt = _consumer_receipt(db, scope, connector)
            verified = bool(
                case_obs
                and case_obs.lifecycle_state == "RECOVERED"
                and case_obs.verification_verdict == "VERIFIED_RECOVERY"
            )
            states.append(
                {
                    "order_ref": order,
                    "case_id": case_id,
                    "receipt": receipt,
                    "state": "VERIFIED" if verified else "REVIEW" if case_obs else "UNKNOWN",
                }
            )
        confirmed = any(member["receipt"] for member in states)
        unresolved = sum(member["state"] != "VERIFIED" for member in states)
        result.append(
            {
                "batch_id": batch.event_id,
                "revision": revision,
                "level": "OBSERVED_SHARED_DELIVERY_FAILURE",
                "basis": "MINISTORE_OUTBOX_BATCH_HTTP_RECEIPT",
                "delivery_status": "CONFIRMED" if confirmed else "UNVERIFIED",
                "status": "PARTIAL" if unresolved or not confirmed else "RESOLVED",
                "verified_cause": None,
                "member_count": len(states),
                "unresolved_count": unresolved,
                "members": states,
                "order_refs": [order for order, _, _ in members],
                "source_event_refs": [batch.event_id],
                "http_status": payload["http_status"],
            }
        )
    return result
