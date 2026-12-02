"""Scoped views over the diagnostic projection published with a G2 physical read."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_core.commerce_investigation import (
    CommerceOrder,
    CommercePayment,
    CommerceRefundExposure,
)
from app.ai_core.shadow_safety import ShadowRead, ShadowRole, permits_shadow_read
from app.ai_core.shared_reads import digest
from app.connectors.read_tools import ReadScopeAttestation, ToolResult
from app.models import AgentTask, SharedReadAttempt, SharedReadConsumer
from app.models.enums import OrderPaymentStatus, OrderStatus, PaymentEventType, PaymentStatus

if TYPE_CHECKING:
    from app.ai_core.adaptive_tasks import InvestigationContract
    from app.ai_core.shadow_safety import PinnedShadowScope

Ref = Annotated[str, StringConstraints(min_length=1, max_length=96)]
Money = Annotated[int, Field(ge=0, le=10**15)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_:-]{1,64}$")]


class OrderProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    found: Literal[True]
    order_id: Ref
    status: OrderStatus
    payment_status: OrderPaymentStatus
    grand_total: Money
    currency: Currency
    version: int


class PaymentProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    found: Literal[True]
    order_id: Ref
    payment_id: Ref
    status: PaymentStatus
    amount: Money
    currency: Currency
    verified_at: datetime | None
    authoritative_success: bool
    provider: Literal["LOCAL_MOCK"]
    merchant_id: str | None = None


class RefundProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    order_id: Ref
    payment_id: Ref
    payment_found: Literal[True]
    refund_count: int = Field(ge=0)
    coverage: Literal["COMPLETE", "INCOMPLETE"]


class EventProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Ref
    event_type: PaymentEventType
    created_at: datetime


class DeliveryProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    order_id: Ref
    coverage: Literal["COMPLETE", "INCOMPLETE"]
    timeline: list[EventProjection] = Field(max_length=12)


_FIELDS: dict[ShadowRead, type[BaseModel]] = {
    ShadowRead.ORDER: OrderProjection,
    ShadowRead.PAYMENT: PaymentProjection,
    ShadowRead.REFUNDS: RefundProjection,
    ShadowRead.OPERATIONS: DeliveryProjection,
}
_SOURCES = {
    ShadowRead.ORDER: "SIM_ORDERS_DB",
    ShadowRead.PAYMENT: "PROVIDER_LEDGER_MOCK",
    ShadowRead.REFUNDS: "SIM_REFUNDS_DB",
    ShadowRead.OPERATIONS: "SIM_EVENTS_DB",
}


_COMMERCE_FIELDS: dict[ShadowRead, type[BaseModel]] = {
    ShadowRead.ORDER: CommerceOrder,
    ShadowRead.PAYMENT: CommercePayment,
    ShadowRead.REFUNDS: CommerceRefundExposure,
}
_COMMERCE_SOURCE = "MINI_STORE_COMMERCE_HTTP"


def _parse(tool: ShadowRead, data: object, *, commerce: bool = False) -> BaseModel:
    import json

    return (_COMMERCE_FIELDS if commerce else _FIELDS)[tool].model_validate_json(
        json.dumps(data), strict=True
    )


def _arguments(tool: ShadowRead, order: object, payment: object) -> dict[str, object]:
    if tool in {ShadowRead.PAYMENT, ShadowRead.REFUNDS}:
        return {"payment_id": payment}
    return {"order_id": order}


def publish_projection(
    scope: PinnedShadowScope,
    tool: str,
    args: dict[str, object],
    result: ToolResult,
) -> dict[str, object] | None:
    """Called only by the publisher of a complete G2 physical attempt."""
    read = ShadowRead(tool)
    data = result.data
    commerce = scope.commerce_source
    schemas = _COMMERCE_FIELDS if commerce else _FIELDS
    source = _COMMERCE_SOURCE if commerce else _SOURCES.get(read)
    if commerce and data.get("source_revision") != scope.material_revision:
        return None
    if (
        read not in schemas
        or result.tool_name != tool
        or tool not in scope.grants
        or args != _arguments(read, scope.order_id, scope.payment_id)
        or result.status != "OK"
        or result.source != source
        or result.source_mode != ("COMMERCE_HTTP" if commerce else "MOCK")
        or data.get("order_id") != scope.order_id
        or read in {ShadowRead.PAYMENT, ShadowRead.REFUNDS}
        and data.get("payment_id") != scope.payment_id
    ):
        return None
    if not commerce and read == ShadowRead.REFUNDS:
        items = data.get("refunds")
        complete = (
            isinstance(items, list)
            and type(data.get("refund_count")) is int
            and data["refund_count"] == len(items)
            and all(
                isinstance(x, dict)
                and x.get("payment_id") == scope.payment_id
                and x.get("order_id") == scope.order_id
                and x.get("source_mode") == "MOCK"
                for x in items
            )
        )
        data = {
            **data,
            "refund_count": len(items) if isinstance(items, list) else 0,
            "coverage": "COMPLETE" if complete else "INCOMPLETE",
        }
    if read == ShadowRead.OPERATIONS:
        events = data.get("payment_events")
        complete = data.get("found") is True and isinstance(events, list)
        timeline = []
        for item in events if isinstance(events, list) else []:
            if not isinstance(item, dict):
                complete = False
                continue
            if item.get("payment_id") != scope.payment_id:
                continue
            if (
                item.get("source_mode") != "MOCK"
                or item.get("provider") != "LOCAL_MOCK"
                or item.get("event_type") not in set(PaymentEventType)
            ):
                complete = False
                continue
            timeline.append({key: item.get(key) for key in EventProjection.model_fields})
        complete = complete and len(timeline) <= 12
        data = {
            **data,
            "coverage": "COMPLETE" if complete else "INCOMPLETE",
            "timeline": sorted(
                timeline, key=lambda event: (str(event["created_at"]), str(event["id"]))
            )
            if complete
            else [],
        }
    try:
        typed = _parse(
            read,
            {key: data[key] for key in schemas[read].model_fields if key in data},
            commerce=commerce is not None,
        )
    except (TypeError, ValueError):
        return None
    material = {
        "schema": 1,
        "session": scope.session_id,
        "epoch": scope.world_epoch,
        "incident": scope.incident_id,
        "case": scope.case_id,
        "case_revision": scope.case_version,
        "root": scope.knowledge_root,
        "task": scope.knowledge_task,
        "run": scope.run_id,
        "source_revision": scope.material_revision,
        **({"binding": commerce.binding_id} if commerce else {}),
        "tool": tool,
        "ordered_args_digest": digest(args),
        "grants": digest(sorted(scope.grants)),
        "observed_at": result.observed_at.isoformat(),
        "data": typed.model_dump(mode="json"),
    }
    return {**material, "digest": digest(material)}


@dataclass(frozen=True)
class Observation:
    ref: str
    tool: ShadowRead
    value: BaseModel
    record: ToolResult
    task_id: str

    @property
    def semantic_digest(self) -> str:
        return digest((self.tool, self.value.model_dump(mode="json")))


@dataclass(frozen=True)
class Knowledge:
    observations: tuple[Observation, ...]

    @property
    def conflicts(self) -> dict[str, list[str]]:
        return {
            tool: [item.ref for item in self.observations if item.tool == tool]
            for tool in {item.tool for item in self.observations}
            if len({item.semantic_digest for item in self.observations if item.tool == tool}) > 1
        }

    @property
    def facts(self) -> dict[ShadowRead, ToolResult]:
        conflicts = self.conflicts
        # Comparable equal observations are interchangeable; lineage still retains every ref.
        values: dict[ShadowRead, ToolResult] = {}
        for item in self.observations:
            if item.tool not in conflicts:
                values.setdefault(item.tool, item.record)
        return values


def _to_result(body: dict[str, object], tool: ShadowRead, ref: str, typed: BaseModel) -> ToolResult:
    data = typed.model_dump(mode="json")
    if isinstance(typed, PaymentProjection) and typed.verified_at is not None:
        data["verified_at"] = typed.verified_at.isoformat()
    if isinstance(typed, RefundProjection):
        if typed.coverage == "COMPLETE":
            data["refunds"] = [True] if typed.refund_count else []
    if isinstance(typed, CommerceRefundExposure):
        data["refunds"] = [] if typed.clear else [True]
    if isinstance(typed, DeliveryProjection):
        data["webhook"] = (
            next(
                (
                    event.id
                    for event in typed.timeline
                    if event.event_type == PaymentEventType.WEBHOOK_RECEIVED
                ),
                None,
            )
            if typed.coverage == "COMPLETE"
            else None
        )
    result = ToolResult.model_validate({**body, "data": data})
    result._scope = ReadScopeAttestation.model_validate(body.get("read_scope"))
    result._shared_attempt_id = ref
    result._shared_use = "PHYSICAL"
    return result


def load_knowledge(
    db: Session,
    root: AgentTask,
    children: dict[str, AgentTask],
    contract: InvestigationContract,
    order_id: object,
    payment_id: object,
) -> Knowledge:
    if contract.version not in {3, 4}:
        raise PermissionError("EGCR_CONTRACT_REQUIRED")
    from app.ai_core.adaptive_tasks import read_subject

    commerce = contract.commerce_source
    subject = read_subject(root.session_id, contract.world_epoch, root.incident_id, commerce)
    available = {}
    for task in children.values():
        if (
            task.state != "COMPLETED"
            or task.case_id != root.case_id
            or task.incident_id != root.incident_id
            or task.session_id != root.session_id
            or (task.adaptive_contract or {}).get("root_id") != root.id
        ):
            continue
        receipt = task.adaptive_receipt or {}
        for proof in receipt.get("observations", []):
            if not isinstance(proof, dict) or set(proof) != {"ref", "tool"}:
                continue
            ref, tool = proof["ref"], proof["tool"]
            if (
                not isinstance(ref, str)
                or ref not in task.evidence_refs
                or tool not in task.allowed_tools
            ):
                continue
            body = db.scalar(
                select(SharedReadAttempt.result_json)
                .join(SharedReadConsumer, SharedReadConsumer.attempt_id == SharedReadAttempt.id)
                .where(
                    SharedReadAttempt.id == ref,
                    SharedReadAttempt.session_id == root.session_id,
                    SharedReadAttempt.subject_key == subject,
                    SharedReadAttempt.state == "COMPLETE",
                    SharedReadConsumer.subject_key == subject,
                    SharedReadConsumer.case_id == root.case_id,
                    SharedReadConsumer.run_id == receipt.get("run_id"),
                    SharedReadConsumer.use_kind == "PHYSICAL",
                )
                .limit(1)
            )
            if (
                not isinstance(body, dict)
                or body.get("observation_kind") != "OBSERVED_FACT"
                or body.get("source_mode") != ("COMMERCE_HTTP" if commerce else "MOCK")
                or body.get("status") != "OK"
                or body.get("tool_name") != tool
                or body.get("source") != (_COMMERCE_SOURCE if commerce else _SOURCES.get(tool))
            ):
                continue
            projection = body.get("diagnostic_projection")
            if not isinstance(projection, dict):
                continue
            read = ShadowRead(tool)
            try:
                if not permits_shadow_read(ShadowRole(task.role), read):
                    continue
            except ValueError:
                continue
            expected = {
                "schema": 1,
                "session": root.session_id,
                "epoch": contract.world_epoch,
                "incident": root.incident_id,
                "case": root.case_id,
                "case_revision": contract.case_revision,
                "root": root.id,
                "task": task.id,
                "run": receipt.get("run_id"),
                "source_revision": contract.source_revision,
                **({"binding": commerce.binding_id} if commerce else {}),
                "tool": tool,
                "ordered_args_digest": digest(_arguments(read, order_id, payment_id)),
                "grants": digest([tool]),
            }
            if any(
                projection.get(key) != value for key, value in expected.items()
            ) or projection.get("digest") != digest(
                {k: v for k, v in projection.items() if k != "digest"}
            ):
                continue
            try:
                typed = _parse(read, projection.get("data"), commerce=commerce is not None)
                if (
                    getattr(typed, "order_id", None) != order_id
                    or read in {ShadowRead.PAYMENT, ShadowRead.REFUNDS}
                    and getattr(typed, "payment_id", None) != payment_id
                ):
                    continue
                result = _to_result(body, read, ref, typed)
                scope = result.read_scope
                if (
                    scope is None
                    or scope.session_id != root.session_id
                    or scope.source_system != ("COMMERCE_HTTP" if commerce else "SIMULATOR")
                    or scope.source_binding_id != (commerce.binding_id if commerce else None)
                    or (
                        commerce
                        and (
                            scope.merchant_id,
                            scope.commerce_session_id,
                            scope.commerce_world_epoch,
                        )
                        != (
                            commerce.merchant_id,
                            commerce.commerce_session_id,
                            commerce.commerce_epoch,
                        )
                    )
                    or datetime.fromisoformat(projection["observed_at"]).astimezone(UTC)
                    != result.observed_at
                ):
                    continue
            except (KeyError, ValidationError, TypeError, ValueError):
                continue
            available[ref] = Observation(ref, read, typed, result, task.id)
    return Knowledge(
        tuple(
            sorted(available.values(), key=lambda item: (item.tool, item.semantic_digest, item.ref))
        )
    )
