"""Merchant obligations derived from persisted monitored observations."""

from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from sqlalchemy import distinct, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.ai_core.shared_reads import digest
from app.connectors.commerce import is_verified_hosted_payment
from app.models import (
    AnomalyObservation,
    CommerceSourceBinding,
    MerchantWorkEvent,
    MerchantWorkItem,
    RecoveryCommand,
)
from app.models.gemini import GeminiAttempt
from app.models.shared_reads import SharedReadConsumer
from app.models.supervisor import SupervisorActivity, SupervisorJob
from app.monitoring.detectors import DetectedAnomaly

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
    rows = db.execute(
        select(
            AnomalyObservation.id,
            AnomalyObservation.first_observed_at,
            AnomalyObservation.linked_case_id,
            AnomalyObservation.affected_payment_id,
            AnomalyObservation.evidence_refs_json,
            AnomalyObservation.verification_json["caro_report_payment"]
            .as_json()
            .label("delivery_payment"),
        ).where(*scope)
    ).all()
    now = datetime.now(UTC)
    overdue, due_soon = db.execute(
        select(
            func.count().filter(MerchantWorkItem.due_at < now),
            func.count().filter(MerchantWorkItem.due_at.between(now, now + timedelta(hours=1))),
        ).where(*work_scope(binding), MerchantWorkItem.state != "DONE")
    ).one()
    return {
        "scope": "CURRENT_FINRESOLVE_WORLD_OBSERVED",
        "world_epoch": binding.world_epoch,
        "first_observed_at": min((row.first_observed_at for row in rows), default=None),
        "report_as_of": now,
        "resources": _resource_metrics(
            db, binding, {row.linked_case_id for row in rows if row.linked_case_id}
        ),
        "first_decision_latency_ms": _first_decision(
            db, binding, {row.id: row.first_observed_at for row in rows}
        ),
        "transaction_values": _transaction_value(
            [
                (
                    row.affected_payment_id,
                    [*row.evidence_refs_json, row.delivery_payment]
                    if isinstance(row.delivery_payment, dict)
                    else row.evidence_refs_json,
                )
                for row in rows
            ]
        ),
        "work_overdue": overdue,
        "work_due_within_hour": due_soon,
        "verified_observations_by_source": verified_by_source,
        "unique_affected_orders": orders,
        "unique_affected_payments": payments,
        "verified_observations": recovered,
        "unique_command_verified_orders": verified_orders,
        "work_items_by_state": work_counts,
    }


def payment_report_evidence(
    candidate: DetectedAnomaly | AnomalyObservation, payment: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Report the exact amount from the authenticated MiniStore payment page."""
    if (
        payment is None
        or not candidate.affected_payment_id
        or not candidate.affected_order_id
        or payment.get("payment_id") != candidate.affected_payment_id
        or payment.get("order_id") != candidate.affected_order_id
    ):
        return None
    amount = payment.get("amount_vnd")
    if type(amount) is not int or amount <= 0:
        return None
    verified = is_verified_hosted_payment(payment) or (
        payment.get("provider") == "LOCAL_MOCK"
        and payment.get("observation_source") == "LOCAL_MOCK"
        and payment.get("signature_verified") is True
        and payment.get("status") in {"SUCCEEDED", "REFUNDED", "PARTIALLY_REFUNDED"}
    )
    return {
        "source": "CARO_REPORT_PAYMENT_PROJECTION",
        "payment_id": candidate.affected_payment_id,
        "amount_vnd": amount,
        "payment_verified": verified,
    }


def _transaction_value(
    observations: list[tuple[str | None, list[dict[str, Any]]]],
) -> dict[str, Any]:
    amounts: dict[str, dict[int, bool]] = {}
    for payment_id, refs in observations:
        if not payment_id:
            continue
        facts = amounts.setdefault(payment_id, {})
        for ref in refs:
            amount = ref.get("amount_vnd")
            if (
                ref.get("source") == "CARO_REPORT_PAYMENT_PROJECTION"
                and ref.get("payment_id") == payment_id
                and type(amount) is int
                and amount > 0
            ):
                facts[amount] = facts.get(amount, False) or ref.get("payment_verified") is True

    verified: list[int] = []
    unverified: list[int] = []
    missing = 0
    for facts in amounts.values():
        if len(facts) != 1:
            missing += 1
            continue
        value, authorized = next(iter(facts.items()))
        (verified if authorized else unverified).append(value)
    known = len(verified) + len(unverified)
    return {
        "unit": "VND",
        "coverage": "UNKNOWN" if not known else "PARTIAL" if missing else "COMPLETE",
        "total_vnd": sum(verified) + sum(unverified) if known and not missing else None,
        "verified_vnd": sum(verified) if verified or (known and not missing) else None,
        "unverified_vnd": sum(unverified) if unverified or (known and not missing) else None,
        "verified_payment_count": len(verified),
        "unverified_payment_count": len(unverified),
        "unknown_value_payment_count": missing,
    }


def _resource_metrics(
    db: Session, binding: CommerceSourceBinding, case_ids: set[str]
) -> dict[str, Any]:
    consumer = SharedReadConsumer
    consumer_count, logical, physical = db.execute(
        select(
            func.count(),
            func.count().filter(consumer.use_kind != "REFUNDED_NOT_STARTED"),
            func.count(consumer.attempt_id).filter(consumer.use_kind == "PHYSICAL"),
        ).where(consumer.case_id.in_(case_ids))
    ).one()
    g2_available = consumer_count > 0
    jobs = select(SupervisorJob.id).where(
        SupervisorJob.session_id == binding.session_id,
        SupervisorJob.world_epoch == binding.world_epoch,
        SupervisorJob.target_case_id.in_(case_ids),
    )
    kind, status, usage = GeminiAttempt.kind, GeminiAttempt.status, GeminiAttempt.total_tokens
    attempts = db.execute(
        select(kind, status, func.count(), func.count(usage), func.sum(usage))
        .where(
            GeminiAttempt.budget_session_id == binding.session_id,
            GeminiAttempt.budget_epoch == binding.world_epoch,
            GeminiAttempt.job_id.in_(jobs),
            kind.in_(("COUNT", "GENERATE")),
        )
        .group_by(kind, status)
    ).all()
    counted = sum(total for k, _, total, _, _ in attempts if k == "COUNT")
    generations = [row for row in attempts if row[0] == "GENERATE"]
    generated = sum(total for _, _, total, _, _ in generations)
    missing = sum(total - with_usage for _, _, total, with_usage, _ in generations)
    observed_tokens = sum(int(tokens or 0) for _, _, _, _, tokens in generations)
    demo_runs = db.scalar(
        select(SupervisorJob.id)
        .where(
            SupervisorJob.id.in_(jobs),
            SupervisorJob.status == "COMPLETED",
            SupervisorJob.result_json["model_mode"].as_string() == "DEMO_RULES",
        )
        .limit(1)
    )
    g1_available = bool(attempts or demo_runs)
    return {
        "logical_reads": logical if g2_available else None,
        "physical_reads": physical if g2_available else None,
        "count_attempts": counted if g1_available else None,
        "generate_attempts": generated if g1_available else None,
        "generate_usage_tokens": observed_tokens if g1_available and not missing else None,
        "generate_usage_unknown_attempts": missing if g1_available else None,
        "gateway_statuses": {f"{k}:{s}": n for k, s, n, _, _ in attempts},
        "mode": "GATEWAY_RECORDED" if attempts else "DEMO_RULES" if demo_runs else "UNKNOWN",
    }


def _first_decision(
    db: Session, binding: CommerceSourceBinding, observed: dict[str, datetime]
) -> dict[str, Any]:
    """Measure the first persisted triage decision from the monitor's observation event."""
    activity = SupervisorActivity
    anomaly_id = activity.metadata_json["anomaly_id"].as_string()
    decisions = db.execute(
        select(anomaly_id, func.min(activity.created_at))
        .where(
            activity.session_id == binding.session_id,
            activity.world_epoch == binding.world_epoch,
            activity.kind == "TRIAGE_DECISION",
            anomaly_id.in_(observed),
        )
        .group_by(anomaly_id)
    ).all()
    durations = [
        (at - observed[key]).total_seconds() * 1000 for key, at in decisions if at >= observed[key]
    ]
    return {
        "scope": "FIRST_OBSERVED_TO_FIRST_TRIAGE_DECISION",
        "samples": len(durations),
        "without_sample": len(observed) - len(durations),
        "median_ms": round(median(durations), 2) if durations else None,
    }


def enrich_delivery_value_reports(
    db: Session,
    binding: CommerceSourceBinding,
    observations: list[AnomalyObservation],
    payments: dict[str, dict[str, Any]],
) -> None:
    """Attach scoped report metadata after the early D06 path has completed."""
    reports = {
        obs.id: projection
        for obs in observations
        if obs.detector_code == "D06"
        and (
            projection := payment_report_evidence(obs, payments.get(obs.affected_payment_id or ""))
        )
        is not None
        and projection != (obs.verification_json or {}).get("caro_report_payment")
    }
    if not reports:
        return
    locked = db.scalars(
        select(AnomalyObservation)
        .where(
            AnomalyObservation.id.in_(reports),
            AnomalyObservation.source_binding_id == binding.id,
            AnomalyObservation.session_id == binding.session_id,
            AnomalyObservation.world_epoch == binding.world_epoch,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for obs in locked:
        projection = reports[obs.id]
        if obs.affected_payment_id == projection["payment_id"]:
            obs.verification_json = {
                **(obs.verification_json or {}),
                "caro_report_payment": projection,
            }
