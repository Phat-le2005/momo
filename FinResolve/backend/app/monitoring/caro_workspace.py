"""Merchant obligations derived from persisted monitored observations."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import distinct, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.ai_core.shared_reads import digest
from app.models import (
    AnomalyObservation,
    CommerceSourceBinding,
    MerchantWorkEvent,
    MerchantWorkItem,
    RecoveryCommand,
)

WORK_TYPES = {
    "COMMERCE_COHORT_DEGRADATION": (
        "OPERATIONS_REVIEW",
        5,
        "Kiểm tra thanh toán và hàng chờ đồng bộ",
    ),
    "ORDER_STALLED": ("FULFILLMENT", 20, "Kiểm tra đơn và chuẩn bị giao hàng"),
    "LATE_PAYMENT_ON_CANCELLED_ORDER": ("FINANCE_REVIEW", 0, "Kiểm tra tiền đến sau khi hủy"),
    "FINANCIAL_EVIDENCE_CONFLICT": ("FINANCE_REVIEW", 0, "Đối chiếu bằng chứng thanh toán"),
    "REFUND_ANOMALY": ("FINANCE_REVIEW", 0, "Đối chiếu yêu cầu hoàn tiền"),
    "INVENTORY_INCONSISTENCY": ("INVENTORY_REVIEW", 10, "Kiểm tra giữ hàng và tồn kho"),
    "SUSPICIOUS_PAYMENT_RECEIPT_CLAIM": (
        "REQUEST_INFORMATION",
        15,
        "Bổ sung chứng từ và mã giao dịch",
    ),
}


def work_scope(binding: CommerceSourceBinding) -> tuple[ColumnElement[bool], ...]:
    return (
        MerchantWorkItem.source_binding_id == binding.id,
        MerchantWorkItem.world_epoch == binding.world_epoch,
    )


def ensure_work(
    db: Session,
    binding: CommerceSourceBinding,
    *,
    origin: tuple[object, ...],
    kind: str,
    priority: int,
    target: str,
    details: dict[str, Any],
    anomaly_id: str | None = None,
    due_at: datetime | None = None,
) -> str:
    key = digest((binding.id, binding.world_epoch, origin))
    db.execute(
        insert(MerchantWorkItem)
        .values(
            id=key,
            source_binding_id=binding.id,
            world_epoch=binding.world_epoch,
            kind=kind,
            state="OPEN",
            version=1,
            target_ref=target,
            anomaly_id=anomaly_id,
            priority=priority,
            due_at=due_at,
            details=details,
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    return key


def transition(db: Session, item: MerchantWorkItem, state: str, actor: str) -> None:
    if item.state == state:
        return
    item.version += 1
    db.add(
        MerchantWorkEvent(
            id=digest((item.id, item.version)),
            work_id=item.id,
            actor_session=actor,
            version=item.version,
            previous=item.state,
            current=state,
        )
    )
    item.state = state


def monitor_work(
    db: Session, binding: CommerceSourceBinding, observation: AnomalyObservation
) -> None:
    spec = WORK_TYPES.get(observation.anomaly_type)
    if spec is None:
        return
    if observation.lifecycle_state in {"RECOVERED", "DISMISSED"}:
        key = digest(
            (
                binding.id,
                binding.world_epoch,
                (observation.id, observation.occurrence_count, spec[0]),
            )
        )
        item = db.get(MerchantWorkItem, key, with_for_update=True)
        if item and observation.lifecycle_state == "RECOVERED" and observation.verification_verdict:
            transition(db, item, "DONE", "MONITOR")
        return
    kind, priority, instruction = spec
    due_at = None
    if kind == "FULFILLMENT":
        proposed = (observation.affected_entities_json or {}).get("sla_deadline_at")
        if isinstance(proposed, str):
            try:
                deadline = datetime.fromisoformat(proposed)
                due_at = deadline.astimezone(UTC) if deadline.utcoffset() is not None else None
            except ValueError:
                pass
        if (observation.affected_entities_json or {}).get("technically_blocked") is True:
            kind, priority = "OPERATIONS_REVIEW", 5
    ensure_work(
        db,
        binding,
        origin=(observation.id, observation.occurrence_count, spec[0]),
        kind=kind,
        priority=priority,
        target=observation.affected_order_id or observation.affected_payment_id or observation.id,
        anomaly_id=observation.id,
        due_at=due_at,
        details={
            "instruction": instruction,
            "reason": observation.anomaly_type,
            "source": "MINISTORE_MONITOR",
            "occurrence": observation.occurrence_count,
            "completion": "AUTHORITATIVE_BUSINESS_VERIFICATION",
        },
    )


def list_work(
    db: Session, binding: CommerceSourceBinding, limit: int, offset: int
) -> dict[str, Any]:
    rows = db.execute(
        select(MerchantWorkItem, AnomalyObservation)
        .outerjoin(AnomalyObservation, AnomalyObservation.id == MerchantWorkItem.anomaly_id)
        .where(*work_scope(binding))
        .order_by(
            (MerchantWorkItem.state == "DONE"),
            MerchantWorkItem.priority,
            MerchantWorkItem.due_at.asc().nulls_last(),
            MerchantWorkItem.created_at,
            MerchantWorkItem.id,
        )
        .limit(limit + 1)
        .offset(offset)
    ).all()
    return {
        "has_more": len(rows) > limit,
        "items": [
            {
                "id": work.id,
                "kind": work.kind,
                "state": work.state,
                "version": work.version,
                "target_ref": work.target_ref,
                "anomaly_id": work.anomaly_id,
                **work.details,
                "observed_at": work.created_at,
                "due_at": work.due_at,
                "business_outcome": (
                    obs.verification_verdict
                    if obs and work.details.get("occurrence") == obs.occurrence_count
                    else None
                ),
            }
            for work, obs in rows[:limit]
        ],
    }


def commerce_impact(db: Session, binding: CommerceSourceBinding) -> dict[str, Any]:
    scope = (
        AnomalyObservation.source_binding_id == binding.id,
        AnomalyObservation.world_epoch == binding.world_epoch,
    )
    orders, payments, recovered = db.execute(
        select(
            func.count(distinct(AnomalyObservation.affected_order_id)),
            func.count(distinct(AnomalyObservation.affected_payment_id)),
            func.count().filter(AnomalyObservation.verification_verdict == "VERIFIED_RECOVERY"),
        ).where(*scope)
    ).one()
    verified_orders = db.scalar(
        select(func.count(distinct(RecoveryCommand.target_order_id))).where(
            RecoveryCommand.source_binding_id == binding.id,
            RecoveryCommand.world_epoch == binding.world_epoch,
            RecoveryCommand.command == "REQUEST_ORDER_SYNC",
            RecoveryCommand.state == "VERIFIED",
            RecoveryCommand.execution_certainty == "COMMAND_EXECUTION_VERIFIED",
        )
    )
    work_counts = dict(
        db.execute(
            select(MerchantWorkItem.state, func.count())
            .where(*work_scope(binding))
            .group_by(MerchantWorkItem.state)
        )
        .tuples()
        .all()
    )
    verified_by_source = dict(
        db.execute(
            select(AnomalyObservation.recovery_source, func.count())
            .where(
                *scope,
                AnomalyObservation.verification_verdict == "VERIFIED_RECOVERY",
                AnomalyObservation.recovery_source.is_not(None),
            )
            .group_by(AnomalyObservation.recovery_source)
        )
        .tuples()
        .all()
    )
    return {
        "scope": "CURRENT_FINRESOLVE_WORLD_OBSERVED",
        "verified_observations_by_source": verified_by_source,
        "unique_affected_orders": orders,
        "unique_affected_payments": payments,
        "verified_observations": recovered,
        "unique_command_verified_orders": verified_orders,
        "work_items_by_state": work_counts,
    }
