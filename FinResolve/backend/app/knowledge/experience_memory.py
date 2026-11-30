"""Merchant-Scoped Verified Incident Experience Memory (Prompt 14 Section 21).

Invariants:
- Only VERIFIED incident outcomes are stored as trusted experience (`is_verified=True`).
- Strictly scoped by `(session_id, merchant_id)` to prevent cross-merchant leakage.
- Retrieval explicitly warns that similar symptoms do NOT guarantee identical root cause!
"""

from __future__ import annotations

import math
import re
import time
import unicodedata
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session, aliased

from app.cases.verification import covers_case_version
from app.knowledge.agent_memory import emit_memory_log, safe_refs
from app.models.actions import ActionExecution, ActionProposal, Verification
from app.models.cases import Case, CaseEvent
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.open_world import IncidentExperience, RecoveryCommand


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]+", text.lower()) if len(t) >= 2}


def record_verified_experience(
    db: Session,
    *,
    session_id: str,
    merchant_id: str,
    case_id: str | None,
    symptom_summary: str,
    symptom_tags: list[str],
    validated_root_cause: str,
    evidence_refs: list[str],
    actions_attempted: list[str],
    verified_recovery_steps: list[str],
    policy_version: str = "2.0",
) -> IncidentExperience:
    """Persist a verified incident resolution for future merchant-scoped retrieval."""
    row = IncidentExperience(
        id=f"EXP-{uuid.uuid4().hex[:10].upper()}",
        session_id=session_id,
        merchant_id=merchant_id,
        case_id=case_id,
        symptom_summary=symptom_summary[:1000],
        symptom_tags_json=list(symptom_tags[:20]),
        validated_root_cause=validated_root_cause[:255],
        evidence_refs_json=list(evidence_refs[:20]),
        actions_attempted_json=list(actions_attempted[:20]),
        verified_recovery_steps_json=list(verified_recovery_steps[:20]),
        policy_version=policy_version[:32],
        is_verified=True,
        created_at=datetime.now(UTC),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def retrieve_similar_experiences(
    db: Session,
    *,
    session_id: str,
    merchant_id: str,
    symptom_query: str,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Retrieve similar VERIFIED past incidents strictly within the same merchant."""
    q_toks = _tokens(symptom_query)
    rows = list(
        db.scalars(
            select(IncidentExperience)
            .where(
                IncidentExperience.session_id == session_id,
                IncidentExperience.merchant_id == merchant_id,
                IncidentExperience.is_verified.is_(True),
                IncidentExperience.invalidated_at.is_(None),
            )
            .order_by(IncidentExperience.created_at.desc())
            .limit(100)
        ).all()
    )

    scored: list[tuple[float, IncidentExperience]] = []
    for r in rows:
        r_toks = _tokens(
            f"{r.symptom_summary} {' '.join(r.symptom_tags_json or [])} {r.validated_root_cause}"
        )
        overlap = len(q_toks.intersection(r_toks))
        if overlap > 0:
            sim = round(overlap / max(1.0, float(len(q_toks | r_toks))), 3)
            scored.append((sim, r))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "experience_id": r.id,
            "similarity": sim,
            "symptom_summary": r.symptom_summary,
            "validated_root_cause": r.validated_root_cause,
            "verified_recovery_steps": list(r.verified_recovery_steps_json or []),
            "policy_version": r.policy_version,
            "caution": (
                "Historical similarity is advisory only; verify current evidence before diagnosing."
            ),
        }
        for sim, r in scored[: max(1, min(limit, 10))]
    ]


def memory_partition(db: Session, case: Case) -> tuple[str, str] | None:
    if case.source_binding_id:
        binding = db.get(CommerceSourceBinding, case.source_binding_id)
        if binding is not None and binding.session_id == case.session_id:
            return binding.merchant_id, "COMMERCE"
        return None
    return f"sim:{case.session_id}", "MOCK"


def consolidate_memory(
    db: Session, case: Case, verification: Verification, execution: ActionExecution
) -> IncidentExperience | None:
    """Build a compact experience only from the actual current verification and execution."""
    proposal = db.get(ActionProposal, execution.proposal_id)
    partition = memory_partition(db, case)
    if (
        partition is None
        or proposal is None
        or case.state != "RESOLVED"
        or verification.verdict != "PASSED"
        or execution.state != "EXECUTED"
        or execution.id != verification.action_execution_id
        or proposal.session_id != case.session_id
        or proposal.case_id != case.id
        or verification.case_id != case.id
    ):
        emit_memory_log("MEMORY_REJECTED", error_code="UNVERIFIED_OUTCOME")
        return None
    events = db.scalars(
        select(CaseEvent).where(
            CaseEvent.case_id == case.id,
            CaseEvent.session_id == case.session_id,
            CaseEvent.type == "STATE_TRANSITION",
        )
    ).all()
    if not covers_case_version(verification, case, events):
        emit_memory_log("MEMORY_REJECTED", error_code="STALE_VERIFICATION")
        return None
    merchant_id, source_mode = partition
    action = proposal.action_type
    # User/LLM text is intentionally excluded from trusted historical memory.
    cause = {
        "ORDER_SYNC": "VERIFIED_PAYMENT_ORDER_SYNC",
        "REFUND_EXECUTE": "VERIFIED_REFUND_EXECUTION",
    }.get(action)
    if not cause:
        return None
    emit_memory_log("MEMORY_VALIDATED", verification_status="PASSED", decision=action)
    return IncidentExperience(
        id=f"EXP-{uuid.uuid4().hex[:10].upper()}",
        session_id=case.session_id,
        merchant_id=merchant_id,
        case_id=case.id,
        symptom_summary=case.type,
        symptom_tags_json=[case.type, action],
        validated_root_cause=cause,
        evidence_refs_json=safe_refs(list(proposal.evidence_refs or [])),
        actions_attempted_json=[action],
        verified_recovery_steps_json=[action],
        policy_version=proposal.approval.policy_version[:32] if proposal.approval else "unknown",
        is_verified=True,
        proof_ref=verification.id,
        proof_version=case.version,
        incident_type=case.type,
        source_mode=source_mode,
    )


def persist_memory(db: Session, entry: IncidentExperience) -> IncidentExperience:
    """Idempotent by verification ID. The caller commits the verification transaction."""
    if not entry.proof_ref or not entry.is_verified:
        raise ValueError("VERIFIED_PROOF_REQUIRED")
    existing = db.scalar(
        select(IncidentExperience).where(
            IncidentExperience.proof_ref == entry.proof_ref,
        )
    )
    if existing is not None:
        return existing
    db.add(entry)
    db.flush()
    return entry


def consolidate_commerce_memory(
    db: Session, observation: AnomalyObservation, command_id: str | None, policy_version: str
) -> IncidentExperience | None:
    """Build experience from a verified external command, never the model's proposed cause."""
    command = db.get(RecoveryCommand, command_id) if command_id else None
    if (
        command is None
        or command.state != "VERIFIED"
        or not command.case_id
        or command.anomaly_id != observation.id
        or command.case_id != observation.linked_case_id
        or command.source_binding_id != observation.source_binding_id
        or command.session_id != observation.session_id
        or command.merchant_id != observation.merchant_id
        or command.world_epoch != observation.world_epoch
        or observation.lifecycle_state != "RECOVERED"
        or observation.verification_verdict != "VERIFIED_RECOVERY"
    ):
        return None
    case = db.get(Case, command.case_id)
    if (
        case is None
        or case.session_id != command.session_id
        or case.source_binding_id != command.source_binding_id
        or memory_partition(db, case) != (command.merchant_id, "COMMERCE")
    ):
        return None
    return IncidentExperience(
        id=f"EXP-{uuid.uuid4().hex[:10].upper()}",
        session_id=command.session_id,
        merchant_id=command.merchant_id,
        case_id=case.id,
        symptom_summary=observation.anomaly_type,
        symptom_tags_json=[case.type, observation.anomaly_type, command.command],
        validated_root_cause="VERIFIED_COMMERCE_RECOVERY",
        evidence_refs_json=[observation.id],
        actions_attempted_json=[command.command],
        verified_recovery_steps_json=[command.command],
        policy_version=policy_version[:32],
        is_verified=True,
        proof_ref=command.id,
        proof_version=case.version,
        incident_type=case.type,
        source_mode="COMMERCE",
    )


def invalidate_experience(db: Session, *, session_id: str, case_id: str) -> None:
    db.execute(
        update(IncidentExperience)
        .where(
            IncidentExperience.session_id == session_id,
            IncidentExperience.case_id == case_id,
            IncidentExperience.invalidated_at.is_(None),
        )
        .values(invalidated_at=datetime.now(UTC))
    )


def _concepts(text: str) -> set[str]:
    folded = "".join(
        char
        for char in unicodedata.normalize("NFKD", text.lower().replace("đ", "d"))
        if not unicodedata.combining(char)
    ).replace("_", " ")
    words = " ".join(re.findall(r"[a-z0-9]+", folded))
    categories = {
        "payment": ("payment", "thanh toan", "da tra", "da chuyen"),
        "sync": ("order sync", "dong bo", "chua cap nhat", "payment sync mismatch"),
        "refund": ("refund", "hoan tien"),
        "receipt": ("receipt", "bien lai"),
        "delivery": ("fulfillment", "order stalled", "giao hang"),
        "event": ("event redelivery", "missing event delivery", "su kien", "webhook"),
    }
    return {
        name
        for name, aliases in categories.items()
        if any(f" {alias} " in f" {words} " for alias in aliases)
    }


def _similarity(query: set[str], known: set[str], *, same_type: bool) -> float:
    """Cosine over bounded bilingual concepts plus incident-type agreement."""
    domain_score = len(query & known) / math.sqrt(len(query) * len(known)) if query and known else 0
    return 0.50 * int(same_type) + 0.50 * domain_score


def retrieve_memory(
    db: Session,
    *,
    case: Case,
    case_id: str | None = None,
    incident_type: str | None = None,
    policy_version: str | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Rank scoped, still valid proof snapshots using incident type and domain concepts."""
    started = time.perf_counter()
    partition = memory_partition(db, case)
    if partition is None:
        return []
    merchant_id, source_mode = partition
    newer = aliased(Verification)
    newer_check = (
        select(newer.id)
        .where(
            newer.case_id == Case.id,
            newer.checked_at > Verification.checked_at,
        )
        .correlate(Case, Verification)
        .exists()
    )
    stmt = (
        select(IncidentExperience, ActionProposal.action_type, RecoveryCommand.command)
        .select_from(IncidentExperience)
        .join(Case, Case.id == IncidentExperience.case_id)
        .outerjoin(Verification, Verification.id == IncidentExperience.proof_ref)
        .outerjoin(ActionExecution, ActionExecution.id == Verification.action_execution_id)
        .outerjoin(ActionProposal, ActionProposal.id == ActionExecution.proposal_id)
        .outerjoin(RecoveryCommand, RecoveryCommand.id == IncidentExperience.proof_ref)
        .outerjoin(AnomalyObservation, AnomalyObservation.id == RecoveryCommand.anomaly_id)
        .where(
            IncidentExperience.session_id == case.session_id,
            IncidentExperience.merchant_id == merchant_id,
            IncidentExperience.source_mode == source_mode,
            IncidentExperience.is_verified.is_(True),
            IncidentExperience.invalidated_at.is_(None),
            Case.session_id == case.session_id,
            Case.id != case.id,
            or_(
                and_(
                    Verification.verdict == "PASSED",
                    Verification.case_id == Case.id,
                    ActionExecution.state == "EXECUTED",
                    ActionProposal.case_id == Case.id,
                    Case.state == "RESOLVED",
                    Case.version == IncidentExperience.proof_version,
                    ~newer_check,
                ),
                and_(
                    RecoveryCommand.state == "VERIFIED",
                    RecoveryCommand.case_id == Case.id,
                    RecoveryCommand.source_binding_id == Case.source_binding_id,
                    RecoveryCommand.session_id == case.session_id,
                    RecoveryCommand.merchant_id == merchant_id,
                    AnomalyObservation.linked_case_id == Case.id,
                    AnomalyObservation.source_binding_id == RecoveryCommand.source_binding_id,
                    AnomalyObservation.lifecycle_state == "RECOVERED",
                    AnomalyObservation.verification_verdict == "VERIFIED_RECOVERY",
                ),
            ),
        )
    )
    if case_id is not None:
        stmt = stmt.where(IncidentExperience.case_id == case_id)
    if incident_type is not None:
        stmt = stmt.where(IncidentExperience.incident_type == incident_type)
    if policy_version is not None:
        stmt = stmt.where(IncidentExperience.policy_version == policy_version)
    rows = db.execute(stmt.order_by(IncidentExperience.created_at.desc()).limit(100)).all()
    query = _concepts(f"{case.type} {case.goal}")
    hits: list[dict[str, Any]] = []
    for row, action, command in rows:
        outcome = {
            "ORDER_SYNC": "VERIFIED_PAYMENT_ORDER_SYNC",
            "REFUND_EXECUTE": "VERIFIED_REFUND_EXECUTION",
        }.get(action)
        if command in {"REQUEST_ORDER_SYNC", "REQUEST_EVENT_REDELIVERY"}:
            outcome = "VERIFIED_COMMERCE_RECOVERY"
        if not outcome:
            continue
        # Use only the independent action and type from the scoped source joins.
        # Saved free-form tags can never affect ranking or be sent to a planner.
        known = _concepts(f"{row.incident_type} {command or action}")
        similarity = _similarity(
            query,
            known,
            same_type=case.type == row.incident_type,
        )
        if similarity < 0.35 and case_id is None:
            continue
        hits.append(
            {
                "case_id": row.case_id,
                "similarity": round(similarity, 3),
                "incident_type": row.incident_type,
                "outcome": outcome,
                "actions": [command or action],
                "proof_ref": row.proof_ref,
                "policy_version": row.policy_version,
                "source_mode": source_mode,
            }
        )
    hits.sort(key=lambda item: item["similarity"], reverse=True)
    result = hits[: max(1, min(limit, 5))]
    emit_memory_log("MEMORY_RETRIEVED", retrieved_count=len(result), memory_operation="RETRIEVE")
    emit_memory_log(
        "MEMORY_HIT" if result else "MEMORY_MISS",
        memory_operation="RETRIEVE",
        memory_source="VERIFIED_HISTORY",
        retrieved_count=len(result),
        retrieved_case_ids=[item["case_id"] for item in result],
        similarity_scores=[item["similarity"] for item in result],
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
    )
    return result
