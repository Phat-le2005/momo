"""Source pins and exact MiniStore reads for the existing adaptive worker."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_core.task_graph import ScopeExpectation
from app.connectors.commerce import CommerceConnectorError
from app.connectors.read_tools import ReadScopeAttestation, ToolResult
from app.core.config import SourceMode, get_settings
from app.db.session import get_sessionmaker
from app.models import AnomalyObservation, Case, CommerceSourceBinding, Incident, IncidentCase

if TYPE_CHECKING:
    from app.ai_core.adaptive_obligations import Evaluation
    from app.ai_core.shadow_safety import ShadowRead

OBJECTIVES = {
    "PAYMENT_SYNC_MISMATCH": "COMMERCE_PAYMENT_SYNC",
    "LATE_PAYMENT_ON_CANCELLED_ORDER": "COMMERCE_PAYMENT_REVIEW",
    "FINANCIAL_EVIDENCE_CONFLICT": "COMMERCE_PAYMENT_REVIEW",
    "COMMERCE_COMPLAINT": "COMMERCE_PAYMENT_REVIEW",
}


class CommercePin(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    binding_id: str
    merchant_id: str
    commerce_session_id: str
    commerce_epoch: int = Field(ge=1)
    connector_id: str
    base_url: str
    order_id: str
    payment_id: str
    anomaly_id: str
    occurrence: int = Field(ge=1)
    complaint_id: str | None = None
    complaint_revision: str | None = None

    def partition(self) -> tuple[str | int, ...]:
        return (
            "COMMERCE_HTTP",
            self.binding_id,
            self.merchant_id,
            self.commerce_session_id,
            self.commerce_epoch,
            self.connector_id,
            self.base_url,
        )

    def expectation(self) -> ScopeExpectation:
        return ScopeExpectation(
            merchant_id=self.merchant_id,
            commerce_session_id=self.commerce_session_id,
            world_epoch=self.commerce_epoch,
            source_binding_id=self.binding_id,
        )


class Reservation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    status: Literal["ACTIVE", "CONFIRMED", "RELEASED", "EXPIRED"]
    quantity: int = Field(gt=0)
    expires_at: datetime


class CommerceOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order_id: str
    version: int = Field(ge=1)
    status: str
    payment_status: str
    reconciliation_status: str
    amount: int = Field(ge=0)
    currency: Literal["VND"]
    reservation_coverage: Literal["COMPLETE", "INCOMPLETE"]
    reservations: list[Reservation] = Field(max_length=32)


class CommercePayment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    payment_id: str
    order_id: str
    status: str
    amount_vnd: int = Field(ge=0)
    provider: Literal["LOCAL_MOCK"]
    provider_environment: Literal["LOCAL_MOCK"]
    confirmed_at: datetime | None
    is_synced_to_order: bool
    reconciliation_required: bool
    observation_source: str | None
    signature_verified: bool

    @property
    def confirmed(self) -> bool:
        return (
            self.status == "SUCCEEDED"
            and self.confirmed_at is not None
            and self.signature_verified
            and self.observation_source == "LOCAL_MOCK"
        )


class CommerceRefundExposure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order_id: str
    payment_id: str
    request_count: int = Field(ge=0)
    transaction_count: int = Field(ge=0)
    completed_minor: int = Field(ge=0)
    pending_minor: int = Field(ge=0)
    unknown_minor: int = Field(ge=0)

    @property
    def clear(self) -> bool:
        return not any(
            (
                self.request_count,
                self.transaction_count,
                self.completed_minor,
                self.pending_minor,
                self.unknown_minor,
            )
        )


class CommerceSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    merchant_id: str
    commerce_session_id: str
    world_epoch: int
    order: CommerceOrder
    payment: CommercePayment
    refunds: CommerceRefundExposure


def commerce_enabled() -> bool:
    s = get_settings()
    return (
        s.source_mode is SourceMode.MOCK
        and s.agent_commerce_adaptive_enabled
        and s.adaptive_coordinator_enabled
        and s.agent_egcr_enabled
        and s.agent_reasoning_admission_enabled
        and s.agent_specialist_b1_enabled
    )


def source_pin(db: Session, case: Case, epoch: int) -> CommercePin | None:
    if case.source_system != "COMMERCE_HTTP" or not case.source_binding_id:
        return None
    binding = db.get(CommerceSourceBinding, case.source_binding_id, populate_existing=True)
    if (
        binding is None
        or binding.session_id != case.session_id
        or binding.world_epoch != epoch
        or not binding.is_enabled
        or binding.world_reset_required
        or not binding.base_url
    ):
        return None
    observations = list(
        db.scalars(
            select(AnomalyObservation)
            .where(
                AnomalyObservation.linked_case_id == case.id,
                AnomalyObservation.session_id == case.session_id,
                AnomalyObservation.world_epoch == epoch,
                AnomalyObservation.source_binding_id == binding.id,
                AnomalyObservation.merchant_id == binding.merchant_id,
            )
            .order_by(AnomalyObservation.id)
            .limit(2)
        )
    )
    obs = observations[0] if len(observations) == 1 else None
    if (
        obs is None
        or obs.anomaly_type not in OBJECTIVES
        or not obs.affected_order_id
        or not obs.affected_payment_id
        or not any(
            item.get("source") == "MINI_STORE_COMMERCE_HTTP"
            and item.get("endpoint") == f"/api/v1/service/payments/{obs.affected_payment_id}"
            and item.get("provider") == "LOCAL_MOCK"
            for item in obs.evidence_refs_json
        )
    ):
        return None
    facts = obs.affected_entities_json or {}
    complaint_id = facts.get("complaint_id") if obs.anomaly_type == "COMMERCE_COMPLAINT" else None
    complaint_revision = facts.get("complaint_revision") if complaint_id else None
    if obs.anomaly_type == "COMMERCE_COMPLAINT" and not (
        isinstance(complaint_id, str) and isinstance(complaint_revision, str)
    ):
        return None
    return CommercePin(
        binding_id=binding.id,
        complaint_id=complaint_id,
        complaint_revision=complaint_revision,
        merchant_id=binding.merchant_id,
        commerce_session_id=binding.commerce_session_id,
        commerce_epoch=binding.commerce_world_epoch,
        connector_id=binding.connector_id,
        base_url=binding.base_url,
        order_id=obs.affected_order_id,
        payment_id=obs.affected_payment_id,
        anomaly_id=obs.id,
        occurrence=obs.occurrence_count,
    )


def ensure_membership(db: Session, case_id: str, session_id: str, epoch: int) -> None:
    """Give a supported ungrouped monitored anomaly an exclusive investigation scope."""
    if not commerce_enabled():
        return
    case = db.get(Case, case_id)
    if case is None or case.session_id != session_id or case.source_system != "COMMERCE_HTTP":
        return
    case = db.get(Case, case_id, with_for_update=True, populate_existing=True)
    if case is None or case.state not in {"NEW", "WAITING_EVIDENCE"}:
        return
    if db.scalar(select(IncidentCase.id).where(IncidentCase.case_id == case_id).limit(1)):
        return
    pin = source_pin(db, case, epoch)
    if pin is None:
        return
    obs = db.get(AnomalyObservation, pin.anomaly_id)
    if (
        obs is None
        or obs.verification_verdict == "VERIFIED_RECOVERY"
        or obs.lifecycle_state not in {"OBSERVED", "INVESTIGATING"}
    ):
        return
    from app.ai_core.shared_reads import digest

    key = digest((session_id, epoch, pin.binding_id, case.id))[:32]
    incident = Incident(
        id=f"INC-COM-{key}",
        session_id=session_id,
        title="Commerce payment investigation",
        hypothesis="Await exact scoped MiniStore evidence",
        confidence=0.0,
        correlation_key=f"commerce:{key}",
        correlation_trace="SINGLE_SCOPED_OBSERVATION",
    )
    db.add(incident)
    db.flush()
    db.add(
        IncidentCase(
            id=f"IC-COM-{key}",
            incident_id=incident.id,
            case_id=case_id,
            session_id=session_id,
            link_reason="Exact merchant-scoped payment observation",
            causal_factors_json={
                "order_id": pin.order_id,
                "payment_id": pin.payment_id,
                "commerce_objective": OBJECTIVES[obs.anomaly_type],
            },
        )
    )
    db.flush()


def fetch_snapshot(
    pin: CommercePin, session_id: str, timeout: float | None = None
) -> tuple[CommerceSnapshot, datetime]:
    from app.monitoring.service import build_connector_for_binding

    with get_sessionmaker()() as db:
        binding = db.get(CommerceSourceBinding, pin.binding_id)
        if (
            binding is None
            or not binding.is_enabled
            or binding.world_reset_required
            or (
                binding.session_id,
                binding.merchant_id,
                binding.commerce_session_id,
                binding.commerce_world_epoch,
                binding.connector_id,
                binding.base_url,
            )
            != (
                session_id,
                pin.merchant_id,
                pin.commerce_session_id,
                pin.commerce_epoch,
                pin.connector_id,
                pin.base_url,
            )
        ):
            raise PermissionError("COMMERCE_BINDING_CHANGED")
        reader = build_connector_for_binding(binding)
    if timeout is not None:
        reader = reader.with_timeout(timeout)
    try:
        if pin.complaint_id is not None:
            selection = reader.get_complaint_candidates(pin.complaint_id)["data"]
            if (
                selection.get("identity") != "EXACT"
                or selection.get("revision") != pin.complaint_revision
                or selection.get("exact")
                != {"order_id": pin.order_id, "payment_id": pin.payment_id}
            ):
                raise PermissionError("COMPLAINT_IDENTITY_REVISION_CHANGED")
        envelope = reader.get_investigation_snapshot(pin.payment_id)
        snapshot = CommerceSnapshot.model_validate_json(json.dumps(envelope["data"]))
    except (CommerceConnectorError, ValidationError) as error:
        raise PermissionError("COMMERCE_SNAPSHOT_UNAVAILABLE") from error
    if (
        not reader.has_service_credential
        or (snapshot.merchant_id, snapshot.commerce_session_id, snapshot.world_epoch)
        != (pin.merchant_id, pin.commerce_session_id, pin.commerce_epoch)
        or snapshot.order.order_id != pin.order_id
        or snapshot.payment.order_id != pin.order_id
        or snapshot.payment.payment_id != pin.payment_id
        or (snapshot.refunds.order_id, snapshot.refunds.payment_id)
        != (pin.order_id, pin.payment_id)
    ):
        raise PermissionError("COMMERCE_SNAPSHOT_SCOPE_MISMATCH")
    return snapshot, datetime.fromisoformat(envelope["observed_at"])


def snapshot_read(
    pin: CommercePin,
    session_id: str,
    revision: str,
    tool: str,
    args: dict[str, Any],
    timeout: float | None,
) -> ToolResult:
    target = {"order_id": pin.order_id} if tool == "get_order" else {"payment_id": pin.payment_id}
    allowed_fields = {
        "get_order": "order",
        "get_payment_record": "payment",
        "get_refund_history": "refunds",
    }
    if args != target or tool not in allowed_fields:
        raise PermissionError("COMMERCE_EXACT_READ_REQUIRED")
    snapshot, observed_at = fetch_snapshot(pin, session_id, timeout)
    if revision != snapshot.revision:
        raise PermissionError("COMMERCE_MATERIAL_CHANGED")
    data = snapshot.model_dump(mode="json")[allowed_fields[tool]]
    result = ToolResult(
        tool_name=tool,
        status="OK",
        source="MINI_STORE_COMMERCE_HTTP",
        source_ref="investigation-snapshot",
        source_mode="COMMERCE_HTTP",
        observed_at=observed_at,
        data={
            **data,
            "found": True,
            "source_revision": revision,
            "source_binding_id": pin.binding_id,
            "merchant_id": pin.merchant_id,
            "commerce_session_id": pin.commerce_session_id,
            "world_epoch": pin.commerce_epoch,
        },
    )
    result._scope = ReadScopeAttestation(
        session_id=session_id,
        source_system="COMMERCE_HTTP",
        source_binding_id=pin.binding_id,
        merchant_id=pin.merchant_id,
        commerce_session_id=pin.commerce_session_id,
        commerce_world_epoch=pin.commerce_epoch,
    )
    return result


def sync_preconditions(snapshot: CommerceSnapshot, now: datetime) -> bool:
    order, payment = snapshot.order, snapshot.payment
    return (
        payment.confirmed
        and payment.order_id == order.order_id
        and payment.amount_vnd == order.amount
        and not payment.is_synced_to_order
        and payment.reconciliation_required is False
        and order.status == "PENDING_PAYMENT"
        and order.payment_status in {"INITIATED", "PENDING", "SUCCEEDED"}
        and order.reconciliation_status == "NONE"
        and order.reservation_coverage == "COMPLETE"
        and bool(order.reservations)
        and all(row.status == "ACTIVE" and row.expires_at > now for row in order.reservations)
        and snapshot.refunds.clear
    )


def evaluate_commerce(
    facts: dict[ShadowRead, ToolResult], *, allow_sync: bool = False
) -> Evaluation:
    from app.ai_core.adaptive_obligations import Evaluation
    from app.ai_core.context_packet import DecisionObligation
    from app.ai_core.shadow_safety import ShadowRead

    reads = (
        ("order_identity", ShadowRead.ORDER, "order", CommerceOrder),
        ("payment_record", ShadowRead.PAYMENT, "payment", CommercePayment),
        ("refund_exposure", ShadowRead.REFUNDS, "refunds", CommerceRefundExposure),
    )
    items, models = [], {}
    for predicate, read, field, schema in reads:
        fact = facts.get(read)
        refs = (fact.shared_attempt_id,) if fact and fact.shared_attempt_id else ()
        items.append(DecisionObligation(predicate, "SATISFIED" if refs else "MISSING", refs))
        if fact and refs:
            models[field] = schema.model_validate_json(
                json.dumps({key: fact.data[key] for key in schema.model_fields})
            )
    if len(models) != len(reads):
        return Evaluation(tuple(items))
    order, payment, refunds = models["order"], models["payment"], models["refunds"]
    if not isinstance(order, CommerceOrder) or not isinstance(payment, CommercePayment):
        raise PermissionError("COMMERCE_PROJECTION_MISMATCH")
    if not isinstance(refunds, CommerceRefundExposure):
        raise PermissionError("COMMERCE_PROJECTION_MISMATCH")
    if order.amount != payment.amount_vnd:
        items.append(
            DecisionObligation(
                "payment_consistency", "CONFLICT", reason_code="AMOUNT_OR_CURRENCY_DISAGREES"
            )
        )
        return Evaluation(tuple(items), "REVIEW_REQUIRED", diagnosis_ready=True)
    if (
        payment.confirmed
        and payment.is_synced_to_order
        and order.status
        in {
            "CONFIRMED",
            "PROCESSING",
            "SHIPPED",
            "DELIVERED",
        }
        and refunds.clear
    ):
        return Evaluation(tuple(items), "NO_ACTION", diagnosis_ready=True)
    snapshot = CommerceSnapshot(
        revision="0" * 64,
        merchant_id="",
        commerce_session_id="",
        world_epoch=0,
        order=order,
        payment=payment,
        refunds=refunds,
    )
    action_ready = allow_sync and sync_preconditions(snapshot, datetime.now(UTC))
    return Evaluation(
        tuple(items),
        "WAITING_EVIDENCE" if action_ready else "REVIEW_REQUIRED",
        diagnosis_ready=True,
        action_ready=action_ready,
    )
