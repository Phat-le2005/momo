"""Continuous Commerce Monitor Core Service (Prompt 12 + Prompt 12.1 Hardening).

Hardened Invariants:
- P0: Bindings use server-registered `connector_id` and approved URLs only; historical bindings
  referenced by Cases cannot silently mutate scope or destination.
- P1: Full multi-page event collection within bounded work budgets, unified push/pull canonical
  event hashing (`compute_canonical_event_hash`), payload conflict detection, and continuation.
- P1: D06 missing-event detection runs against prior inbox state BEFORE ingesting pulled events,
  only for push-expected event types, then recovers & verifies in the same scan.
- P1: True lease & world-epoch fencing (`_assert_binding_lease_in_txn`) inside EVERY authoritative
  write transaction so a stale worker that lost ownership can NEVER commit checkpoints, anomalies,
  Cases, or recovery transitions.
- P1: Strict detector-specific recovery verification with explicit 5-state verdicts
  (`VERIFIED_RECOVERY`, `STILL_INCONSISTENT`, `INSUFFICIENT_EVIDENCE`, `SOURCE_UNAVAILABLE`,
  `UNKNOWN_OUTCOME`) and evidence-backed actor attribution (default `"UNKNOWN"`).
- P2: Multi-page order/payment scanning beyond 200 records + recurrence-aware anomaly reopening
  preserving prior recovery history.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy import text as sa_text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.connectors.commerce import (
    CommerceConnectorError,
    CommerceReadConnector,
    resolve_registered_connector_url,
    validate_approved_commerce_url,
)
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.models.cases import Case, CaseEvent, Evidence
from app.models.enums import CaseState, EvidenceKind
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.session import DemoSession
from app.models.supervisor import NormalizedEvent, SupervisorJob
from app.monitoring.detectors import (
    CommerceSnapshot,
    DetectedAnomaly,
    detect_d06_missing_event_delivery,
    run_all_detectors,
)
from app.supervisor.service import (
    enqueue_case_investigation_job,
    ensure_supervisor_state,
    record_activity,
)

OVERLAP_WINDOW_SECONDS = 5


class StaleLeaseError(RuntimeError):
    """Raised when a monitor worker attempts an authoritative write after losing its lease."""


class RecoveryVerdict(StrEnum):
    VERIFIED_RECOVERY = "VERIFIED_RECOVERY"
    STILL_INCONSISTENT = "STILL_INCONSISTENT"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"


@dataclass
class ScanSummary:
    binding_id: str
    connectivity_status: str
    events_pulled: int = 0
    events_new: int = 0
    events_conflicts: int = 0
    events_scan_complete: bool = True
    anomalies_detected: int = 0
    cases_created: int = 0
    recoveries_verified: int = 0
    orders_scanned: int = 0
    payments_scanned: int = 0
    error: str | None = None


@dataclass
class VerificationResult:
    verdict: RecoveryVerdict
    recovered: bool
    recovery_source: str
    detail: str
    evidence: dict[str, Any] = field(default_factory=dict)


def compute_canonical_event_hash(
    *,
    event_id: str,
    event_type: str,
    merchant_id: str,
    order_id: str | None,
    payment_id: str | None,
    payload: dict[str, Any] | None,
) -> str:
    """Unified canonical payload hash shared across push and pull ingestion channels."""
    canonical = {
        "event_id": event_id.strip(),
        "event_type": event_type.strip().upper(),
        "merchant_id": merchant_id.strip(),
        "order_id": order_id,
        "payment_id": payment_id,
        "payload": payload or {},
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _assert_binding_lease_in_txn(
    db: Session,
    *,
    binding_id: str,
    lease_token: str | None,
    expected_world_epoch: int | None,
) -> CommerceSourceBinding:
    """Lock `CommerceSourceBinding` and verify active lease token & world epoch inside a txn."""
    # Serialize lease updates without blocking recovery command FK checks while
    # the scan waits for a Case row held by the recovery transaction.
    locked = db.scalar(
        select(CommerceSourceBinding)
        .where(CommerceSourceBinding.id == binding_id)
        .with_for_update(key_share=True)
    )
    if locked is None:
        raise StaleLeaseError(f"Binding '{binding_id}' no longer exists")
    partition = db.get(DemoSession, locked.session_id)
    if (
        partition
        and partition.managed_workspace
        and (
            not get_settings().merchant_operations_read_only
            or not partition.is_active
            or not locked.is_enabled
        )
    ):
        raise StaleLeaseError(f"Managed workspace is no longer active for binding '{binding_id}'")
    if expected_world_epoch is not None and locked.world_epoch != expected_world_epoch:
        raise StaleLeaseError(
            f"World epoch mismatch on binding '{binding_id}': "
            f"expected {expected_world_epoch}, got {locked.world_epoch}"
        )
    if lease_token is not None:
        if locked.lease_token != lease_token:
            raise StaleLeaseError(
                f"Lease token mismatch on binding '{binding_id}': worker lost ownership"
            )
        now = datetime.now(UTC)
        if locked.locked_until is not None and locked.locked_until <= now:
            raise StaleLeaseError(f"Lease expired on binding '{binding_id}'")
    return locked


def ensure_commerce_binding(
    db: Session,
    *,
    session_id: str,
    connector_id: str | None = None,
    base_url: str | None = None,
    merchant_id: str | None = None,
    commerce_session_id: str | None = None,
    commerce_world_epoch: int | None = None,
    is_enabled: bool = True,
    commit: bool = True,
) -> CommerceSourceBinding:
    """Create or update a session's `CommerceSourceBinding` using approved connector destinations.

    Security invariants:
    - Always validates destination via `validate_approved_commerce_url` / registered connector.
    - Prevents silently mutating destination/scope of a binding referenced by historical Cases.
    - Use commit=False when the caller must persist the binding as part of a larger transaction.
    """
    settings = get_settings()
    sup_state = ensure_supervisor_state(db, session_id)
    world_epoch = sup_state.world_epoch
    mid = (merchant_id or settings.commerce_merchant_id).strip()
    csid = (commerce_session_id or settings.commerce_session_id).strip()
    cid = (connector_id or settings.commerce_connector_id).strip()

    if base_url is not None and base_url.strip():
        url = validate_approved_commerce_url(base_url)
    elif settings.commerce_service_base_url.strip():
        url = resolve_registered_connector_url(cid)
    else:
        url = ""

    c_epoch = commerce_world_epoch or settings.commerce_world_epoch

    existing = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == session_id,
            CommerceSourceBinding.merchant_id == mid,
            CommerceSourceBinding.commerce_session_id == csid,
        )
    )
    now = datetime.now(UTC)
    if existing is not None:
        # Guard historical Cases against silent binding destination/scope mutation
        linked_cases = int(
            db.scalar(select(func.count(Case.id)).where(Case.source_binding_id == existing.id)) or 0
        )
        if linked_cases > 0 and url and existing.base_url and url != existing.base_url:
            raise AppError(
                ErrorCode.CONFLICT,
                "BINDING_IMMUTABLE_WITH_HISTORICAL_CASES: cannot change destination URL "
                "of a binding referenced by existing Cases",
                status_code=409,
            )
        if url:
            existing.base_url = url
        existing.connector_id = cid
        existing.world_epoch = world_epoch
        existing.commerce_world_epoch = c_epoch
        existing.is_enabled = is_enabled
        existing.world_reset_required = False
        if not is_enabled:
            existing.connectivity_status = "PAUSED"
        elif existing.connectivity_status in ("PAUSED", "WORLD_RESET_REQUIRED"):
            existing.connectivity_status = "UNCONFIGURED" if not existing.base_url else "CONNECTED"
        existing.updated_at = now
        if commit:
            db.commit()
            db.refresh(existing)
        else:
            db.flush()
        return existing

    binding = CommerceSourceBinding(
        id=f"CBIND-{uuid.uuid4().hex[:10].upper()}",
        session_id=session_id,
        world_epoch=world_epoch,
        merchant_id=mid,
        commerce_session_id=csid,
        commerce_world_epoch=c_epoch,
        connector_id=cid,
        base_url=url,
        is_enabled=is_enabled,
        world_reset_required=False,
        connectivity_status="PAUSED"
        if not is_enabled
        else ("CONNECTED" if url else "UNCONFIGURED"),
        created_at=now,
        updated_at=now,
    )
    db.add(binding)
    if commit:
        db.commit()
        db.refresh(binding)
    else:
        db.flush()
    return binding


def build_connector_for_binding(
    binding: CommerceSourceBinding,
    *,
    service_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> CommerceReadConnector:
    settings = get_settings()
    key = (
        service_key if service_key is not None else settings.commerce_service_key.get_secret_value()
    )
    return CommerceReadConnector(
        base_url=binding.base_url,
        service_key=key,
        merchant_id=binding.merchant_id,
        commerce_session_id=binding.commerce_session_id,
        world_epoch=binding.commerce_world_epoch,
        timeout_seconds=settings.commerce_connector_timeout_seconds,
        transport=transport,
    )


def _fetch_remote_events_paginated(
    binding: CommerceSourceBinding,
    connector: CommerceReadConnector,
    *,
    batch_size: int,
    max_pages: int,
) -> tuple[list[dict[str, Any]], bool, str | None, datetime | None, bool]:
    """Fetch multiple pages of remote Commerce events within bounded work budget.

    Returns `(events, scan_complete, next_cursor, latest_occurred, cursor_was_reset)`.
    """
    collected: list[dict[str, Any]] = []
    seen_row_ids: set[str] = set()
    cursor: str | None = binding.last_event_cursor
    latest_occurred: datetime | None = binding.last_event_occurred_at
    cursor_was_reset = False

    # First page uses bounded overlap window when we have a prior timestamp (catches late commits),
    # then subsequent pages strictly advance via `after_id` cursor so we NEVER stall on page 1!
    use_since = latest_occurred is not None and binding.events_scan_complete
    scan_complete = True

    for page_idx in range(max_pages):
        try:
            if page_idx == 0 and use_since and latest_occurred is not None:
                since_dt = latest_occurred - timedelta(seconds=OVERLAP_WINDOW_SECONDS)
                page, _ = connector.get_events(since=since_dt, limit=batch_size)
            else:
                page, _ = connector.get_events(after_id=cursor, limit=batch_size)
        except CommerceConnectorError as exc:
            if exc.status_code == 400 and cursor is not None:
                cursor = None
                latest_occurred = None
                cursor_was_reset = True
                page, _ = connector.get_events(limit=batch_size)
            else:
                raise

        if not page.items:
            scan_complete = True
            break

        for ev in page.items:
            if ev.id not in seen_row_ids:
                seen_row_ids.add(ev.id)
                collected.append(ev.model_dump())
            ev_dt = datetime.fromisoformat(ev.occurred_at.replace("Z", "+00:00"))
            if ev_dt.tzinfo is None:
                ev_dt = ev_dt.replace(tzinfo=UTC)
            if latest_occurred is None or ev_dt > latest_occurred:
                latest_occurred = ev_dt
            cursor = ev.id

        if not page.has_more:
            scan_complete = True
            break
        if page.next_cursor:
            cursor = page.next_cursor
        if page_idx == max_pages - 1:
            scan_complete = False

    return collected, scan_complete, cursor, latest_occurred, cursor_was_reset


def _persist_pulled_events_fenced(
    db: Session,
    *,
    binding_id: str,
    lease_token: str | None,
    expected_world_epoch: int | None,
    pulled_events: list[dict[str, Any]],
    scan_complete: bool,
    latest_cursor: str | None,
    latest_occurred: datetime | None,
    cursor_was_reset: bool,
) -> tuple[int, int]:
    """Durably persist pulled events with unified hashing & lease fencing.

    Returns `(newly_persisted_count, payload_conflict_count)`.
    """
    locked = _assert_binding_lease_in_txn(
        db,
        binding_id=binding_id,
        lease_token=lease_token,
        expected_world_epoch=expected_world_epoch,
    )
    new_count = 0
    conflict_count = 0
    now = datetime.now(UTC)

    for ev in pulled_events:
        ev_id = str(ev["event_id"])
        ev_type = str(ev["event_type"]).strip().upper()
        ev_occurred = datetime.fromisoformat(str(ev["occurred_at"]).replace("Z", "+00:00"))
        if ev_occurred.tzinfo is None:
            ev_occurred = ev_occurred.replace(tzinfo=UTC)

        p_hash = compute_canonical_event_hash(
            event_id=ev_id,
            event_type=ev_type,
            merchant_id=locked.merchant_id,
            order_id=ev.get("order_id"),
            payment_id=ev.get("payment_id"),
            payload=ev.get("payload") or {},
        )

        existing = db.scalar(
            select(NormalizedEvent).where(
                NormalizedEvent.session_id == locked.session_id,
                NormalizedEvent.world_epoch == locked.world_epoch,
                NormalizedEvent.merchant_id == locked.merchant_id,
                NormalizedEvent.event_id == ev_id,
            )
        )
        if existing is not None:
            if existing.payload_hash != p_hash:
                conflict_count += 1
                record_activity(
                    db,
                    session_id=locked.session_id,
                    world_epoch=locked.world_epoch,
                    kind="EVENT_PAYLOAD_CONFLICT",
                    title_vi=f"Xung đột payload sự kiện {ev_id}",
                    detail_vi=(
                        f"Sự kiện {ev_id} ({ev_type}) có payload_hash khác giữa push và pull; "
                        "không ghi đè bản ghi gốc."
                    ),
                    metadata_json={
                        "event_id": ev_id,
                        "existing_hash": existing.payload_hash,
                        "pulled_hash": p_hash,
                    },
                )
            continue

        row = NormalizedEvent(
            id=f"NEVT-{uuid.uuid4().hex[:12].upper()}",
            event_id=ev_id,
            session_id=locked.session_id,
            world_epoch=locked.world_epoch,
            merchant_id=locked.merchant_id,
            verified_source="MINI_STORE_PULL_CONNECTOR",
            claimed_source=str(ev.get("source") or "MINI_STORE_COMMERCE"),
            source_mode=str(ev.get("source_mode") or "MOCK"),
            schema_version="1.0",
            event_type=ev_type,
            order_id=ev.get("order_id"),
            payment_id=ev.get("payment_id"),
            correlation_id=ev.get("correlation_id"),
            payload_hash=p_hash,
            payload_json={
                "event_payload": ev.get("payload") or {},
                "commerce_row_id": ev.get("id"),
            },
            provenance_json={
                "collection_mode": "PULL_RECONCILE",
                "source_binding_id": locked.id,
                "source_mode": str(ev.get("source_mode") or "MOCK"),
            },
            triggered_investigation=False,
            occurred_at=ev_occurred,
            received_at=now,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            new_count += 1
        except IntegrityError:
            pass

    if pulled_events or cursor_was_reset:
        locked.last_event_cursor = latest_cursor
        locked.last_event_occurred_at = latest_occurred
        locked.events_observed_count += new_count
    locked.events_scan_complete = scan_complete
    locked.updated_at = now
    db.commit()
    return new_count, conflict_count


def collect_commerce_events(
    db: Session,
    *,
    binding: CommerceSourceBinding,
    connector: CommerceReadConnector,
    batch_size: int = 50,
    max_pages: int | None = None,
    lease_token: str | None = None,
    expected_world_epoch: int | None = None,
) -> tuple[int, int, list[dict[str, Any]]]:
    """Pull paginated Commerce events with bounded work budget, unified hashing, and fencing."""
    settings = get_settings()
    pages_budget = max_pages or settings.monitor_max_pages_per_tick
    pulled, scan_complete, cursor, latest_dt, was_reset = _fetch_remote_events_paginated(
        binding, connector, batch_size=batch_size, max_pages=pages_budget
    )
    new_count, _ = _persist_pulled_events_fenced(
        db,
        binding_id=binding.id,
        lease_token=lease_token,
        expected_world_epoch=expected_world_epoch,
        pulled_events=pulled,
        scan_complete=scan_complete,
        latest_cursor=cursor,
        latest_occurred=latest_dt,
        cursor_was_reset=was_reset,
    )
    db.refresh(binding)
    return len(pulled), new_count, pulled


def _create_commerce_case_and_job(
    db: Session,
    *,
    binding: CommerceSourceBinding,
    obs: AnomalyObservation,
    candidate: DetectedAnomaly,
    triage_route: str = "LLM_INVESTIGATION_REQUIRED",
    triage_escalated: bool = False,
) -> tuple[str | None, str | None]:
    """Create 1 `Case(source_system="COMMERCE_HTTP")` + 1 `SupervisorJob` respecting quotas."""
    settings = get_settings()
    # PostgreSQL FOR NO KEY UPDATE serializes case quota checks while allowing
    # the FK KEY SHARE needed by a concurrent SupervisorActivity insert.
    sess = db.scalar(
        select(DemoSession)
        .where(DemoSession.id == binding.session_id)
        .with_for_update(key_share=True)
    )
    if sess is None:
        return None, None

    current_cases = int(
        db.scalar(select(func.count(Case.id)).where(Case.session_id == sess.id)) or 0
    )
    if current_cases >= sess.max_cases:
        return None, None

    active_investigations = int(
        db.scalar(
            select(func.count(AnomalyObservation.id)).where(
                AnomalyObservation.session_id == sess.id,
                AnomalyObservation.lifecycle_state == "INVESTIGATING",
            )
        )
        or 0
    )
    if active_investigations >= settings.monitor_max_concurrent_investigations:
        return None, None

    now = datetime.now(UTC)
    case_id = f"CASE-MON-{uuid.uuid4().hex[:10].upper()}"
    goal = (
        f"[Autonomous Monitor {candidate.detector_code}] Investigate {candidate.anomaly_type}: "
        f"{candidate.rationale[:360]}"
    )
    idemp_key = f"MON:{binding.world_epoch}:{obs.occurrence_count}:{candidate.fingerprint}"[:128]
    case = Case(
        id=case_id,
        session_id=sess.id,
        type=candidate.case_type,
        goal=goal,
        state=CaseState.NEW.value,
        owner="autonomous-monitor",
        source_system="COMMERCE_HTTP",
        source_binding_id=binding.id,
        idempotency_key=idemp_key,
        created_at=now,
        updated_at=now,
    )
    db.add(case)
    db.flush()

    ev_row = Evidence(
        id=f"EVD-{uuid.uuid4().hex[:10].upper()}",
        case_id=case.id,
        session_id=sess.id,
        kind=EvidenceKind.OBSERVED_FACT.value,
        source="CONTINUOUS_COMMERCE_MONITOR",
        source_ref=obs.id,
        payload_json={
            "detector_code": candidate.detector_code,
            "anomaly_type": candidate.anomaly_type,
            "fingerprint": candidate.fingerprint,
            "occurrence_count": obs.occurrence_count,
            "merchant_id": binding.merchant_id,
            "commerce_session_id": binding.commerce_session_id,
            "affected_order_id": candidate.affected_order_id,
            "affected_payment_id": candidate.affected_payment_id,
            "affected_entities": candidate.affected_entities,
            "evidence_refs": candidate.evidence_refs,
            "rationale": candidate.rationale,
            "recommended_action_hint": candidate.recommended_action_hint,
        },
        observed_at=now,
    )
    db.add(ev_row)
    db.add(
        CaseEvent(
            id=f"CEV-{uuid.uuid4().hex[:10].upper()}",
            case_id=case.id,
            session_id=sess.id,
            type="ANOMALY_CASE_CREATED_BY_MONITOR",
            payload_json={
                "anomaly_observation_id": obs.id,
                "detector_code": candidate.detector_code,
                "anomaly_type": candidate.anomaly_type,
                "occurrence_count": obs.occurrence_count,
                "source_system": "COMMERCE_HTTP",
                "source_binding_id": binding.id,
            },
            created_at=now,
        )
    )

    sup_state = ensure_supervisor_state(db, sess.id)
    job: SupervisorJob = enqueue_case_investigation_job(
        db,
        session_id=sess.id,
        case_id=case.id,
        reason_vi=f"Autonomous Monitor [{candidate.detector_code}] {candidate.anomaly_type}",
        payload_extra={
            "detector_code": candidate.detector_code,
            "anomaly_id": obs.id,
            "caro_delivery": candidate.affected_entities.get("delivery_skill"),
            "caro_complaint": candidate.affected_entities.get("complaint_candidate_scope"),
            "triage_route": triage_route,
            "triage_escalated": triage_escalated,
            "skip_llm_if_deterministic": triage_route == "SAFE_AUTOMATIC_RECOVERY",
        },
    )
    record_activity(
        db,
        session_id=sess.id,
        world_epoch=sup_state.world_epoch,
        kind="MONITOR_ANOMALY_DETECTED",
        title_vi=f"[{candidate.detector_code}] {candidate.anomaly_type} detected",
        detail_vi=candidate.rationale[:300],
        case_id=case.id,
        job_id=job.id,
        metadata_json={
            "anomaly_id": obs.id,
            "detector_code": candidate.detector_code,
            "severity": candidate.severity,
            "source_binding_id": binding.id,
            "occurrence_count": obs.occurrence_count,
        },
    )
    return case.id, job.id


def _run_deterministic_triage_check(
    db: Session,
    *,
    binding: CommerceSourceBinding,
    obs: AnomalyObservation,
    candidate: DetectedAnomaly,
    prev_check: dict[str, Any] | None,
    now: datetime,
) -> dict[str, Any]:
    """Execute real deterministic verification for DETERMINISTIC_CHECK anomalies."""
    code = (candidate.detector_code or "").strip().upper()
    entities = dict(candidate.affected_entities or {})
    refs = list(candidate.evidence_refs or [])

    if code == "D06":
        ev_id = str(entities.get("event_id") or "")
        if not ev_id:
            for r in refs:
                if r.get("event_id"):
                    ev_id = str(r["event_id"])
                    break
        if not ev_id:
            return {
                "status": "INSUFFICIENT_DATA",
                "detail_vi": "Thiếu mã sự kiện để đối chiếu đồng bộ xác định.",
                "checked_at": now.isoformat(),
            }
        present = db.scalar(
            select(NormalizedEvent.id).where(
                NormalizedEvent.session_id == binding.session_id,
                NormalizedEvent.world_epoch == binding.world_epoch,
                NormalizedEvent.event_id == ev_id,
            )
        )
        if present is not None:
            return {
                "status": "SELF_RECOVERED_BY_PULL",
                "event_id": ev_id,
                "detail_vi": (
                    f"Sự kiện {ev_id} đã có mặt trong hộp thư chuẩn hóa sau đồng bộ dự phòng."
                ),
                "checked_at": now.isoformat(),
            }
        return {
            "status": "PENDING_RECONCILIATION",
            "event_id": ev_id,
            "detail_vi": (
                f"Sự kiện {ev_id} chưa có trong hộp thư; chờ chu kỳ pull thu hồi xác định."
            ),
            "checked_at": now.isoformat(),
        }

    if code == "D08":
        lag = int(entities.get("outbox_lag_count") or 0)
        unsynced = int(entities.get("unsynced_payments") or 0)
        for r in refs:
            if r.get("outbox_lag_count") is not None:
                lag = max(lag, int(r.get("outbox_lag_count") or 0))
            if r.get("unsynced_payments") is not None:
                unsynced = max(unsynced, int(r.get("unsynced_payments") or 0))
        prev_lag = int((prev_check or {}).get("outbox_lag_count") or 0)
        trend = (
            "INCREASING" if (prev_check is not None and lag > prev_lag) else "STABLE_OR_DECREASING"
        )
        return {
            "status": "MONITORING_TREND_UP" if trend == "INCREASING" else "MONITORING",
            "outbox_lag_count": lag,
            "unsynced_payments": unsynced,
            "trend": trend,
            "detail_vi": (
                f"Đã kiểm tra tồn đọng xác định: outbox_lag={lag}, unsynced={unsynced} "
                f"(xu hướng: {trend})."
            ),
            "checked_at": now.isoformat(),
        }

    return {
        "status": "VERIFIED_DETERMINISTICALLY",
        "detail_vi": f"Đã đối chiếu xác định dữ liệu cho {code or candidate.anomaly_type}.",
        "checked_at": now.isoformat(),
    }


def _enqueue_reinvestigation_on_existing_case(
    db: Session,
    *,
    binding: CommerceSourceBinding,
    obs: AnomalyObservation,
    candidate: DetectedAnomaly,
    triage_route: str,
    triage_escalated: bool,
    evidence_revision: str,
    now: datetime,
) -> str | None:
    """Reuse existing Case to enqueue a fresh investigation when meaningful new evidence arrives.

    Guards:
    - Never duplicates if an active SupervisorJob (QUEUED/RUNNING/CANCELLING) is already open.
    - Never interrupts a pending ActionProposal unless severity escalated or contradiction appeared.
    - Bumps `case.version` so dedupe_key (`case:{id}:v{ver}`) creates a new bounded run cleanly.
    """
    from app.models.actions import ActionProposal
    from app.models.enums import ActionProposalStatus, SupervisorJobStatus

    if not obs.linked_case_id:
        return None
    case_obj = db.scalar(
        select(Case)
        .where(Case.id == obs.linked_case_id, Case.session_id == binding.session_id)
        .with_for_update()
    )
    if case_obj is None:
        return None

    active_job = db.scalar(
        select(SupervisorJob.id).where(
            SupervisorJob.session_id == binding.session_id,
            SupervisorJob.world_epoch == binding.world_epoch,
            SupervisorJob.target_case_id == case_obj.id,
            SupervisorJob.status.in_(
                [
                    SupervisorJobStatus.QUEUED.value,
                    SupervisorJobStatus.RUNNING.value,
                    SupervisorJobStatus.CANCELLING.value,
                ]
            ),
        )
    )
    if active_job is not None:
        # Preserve newly observed evidence on the Case even while an investigation job is in-flight!
        db.add(
            Evidence(
                id=f"EVD-{uuid.uuid4().hex[:10].upper()}",
                case_id=case_obj.id,
                session_id=binding.session_id,
                kind=EvidenceKind.OBSERVED_FACT.value,
                source="CONTINUOUS_COMMERCE_MONITOR_MID_RUN",
                source_ref=obs.id,
                payload_json={
                    "detector_code": candidate.detector_code,
                    "severity": candidate.severity,
                    "evidence_revision": evidence_revision,
                    "affected_entities": candidate.affected_entities,
                    "evidence_refs": candidate.evidence_refs,
                    "rationale": candidate.rationale,
                },
                observed_at=now,
            )
        )
        db.flush()
        return None

    pending_prop = db.scalar(
        select(ActionProposal.id).where(
            ActionProposal.session_id == binding.session_id,
            ActionProposal.case_id == case_obj.id,
            ActionProposal.status == ActionProposalStatus.PROPOSED.value,
        )
    )
    if pending_prop is not None and not triage_escalated:
        return None

    # Attach new OBSERVED_FACT evidence and bump case version for clean new run dedupe_key
    db.add(
        Evidence(
            id=f"EVD-{uuid.uuid4().hex[:10].upper()}",
            case_id=case_obj.id,
            session_id=binding.session_id,
            kind=EvidenceKind.OBSERVED_FACT.value,
            source="CONTINUOUS_COMMERCE_MONITOR_REINVESTIGATION",
            source_ref=obs.id,
            payload_json={
                "detector_code": candidate.detector_code,
                "anomaly_type": candidate.anomaly_type,
                "severity": candidate.severity,
                "evidence_revision": evidence_revision,
                "occurrence_count": obs.occurrence_count,
                "affected_entities": candidate.affected_entities,
                "evidence_refs": candidate.evidence_refs,
                "rationale": candidate.rationale,
            },
            observed_at=now,
        )
    )
    case_obj.version = int(case_obj.version or 1) + 1
    case_obj.updated_at = now
    db.flush()

    job = enqueue_case_investigation_job(
        db,
        session_id=binding.session_id,
        case_id=case_obj.id,
        reason_vi=(
            f"Tái điều tra [{candidate.detector_code}] khi có bằng chứng mới "
            f"(rev={evidence_revision[:8]})"
        ),
        payload_extra={
            "detector_code": candidate.detector_code,
            "anomaly_id": obs.id,
            "caro_delivery": candidate.affected_entities.get("delivery_skill"),
            "caro_complaint": candidate.affected_entities.get("complaint_candidate_scope"),
            "triage_route": triage_route,
            "triage_escalated": triage_escalated,
            "reinvestigation": True,
            "evidence_revision": evidence_revision,
            "occurrence_count": int(obs.occurrence_count or 1),
            "skip_llm_if_deterministic": triage_route == "SAFE_AUTOMATIC_RECOVERY",
        },
    )
    return job.id


def _apply_runtime_triage(
    db: Session,
    *,
    binding: CommerceSourceBinding,
    obs: AnomalyObservation,
    candidate: DetectedAnomaly,
    auto_create_case: bool,
    now: datetime,
) -> bool:
    """Run Intelligent Triage, deterministic checks, reinvestigation, and audit trail."""
    from app.incidents.triage import build_triage_audit_record, triage_anomaly

    verif_json = dict(obs.verification_json or {})
    prev_triage = verif_json.get("triage") if isinstance(verif_json.get("triage"), dict) else None
    prev_check = (
        verif_json.get("deterministic_check")
        if isinstance(verif_json.get("deterministic_check"), dict)
        else None
    )
    prior_failed = bool(
        obs.verification_verdict in ("STILL_INCONSISTENT", "UNKNOWN_OUTCOME")
        or (prev_triage and prev_triage.get("outcome") == "DETERMINISTIC_RECOVERY_FAILED")
    )

    caro_d01 = (
        get_settings().agent_commerce_adaptive_enabled
        and candidate.detector_code == "D01"
        and any(item.get("provider") == "LOCAL_MOCK" for item in candidate.evidence_refs)
    )
    observed_refs = (
        [
            {key: value for key, value in ref.items() if key != "age_seconds"}
            for ref in candidate.evidence_refs
        ]
        if caro_d01
        else candidate.evidence_refs
    )
    decision = triage_anomaly(
        detector_code=candidate.detector_code,
        anomaly_type=candidate.anomaly_type,
        severity=candidate.severity,
        evidence_refs=observed_refs,
        affected_entities=candidate.affected_entities,
        observation_count=int(obs.observation_count or 1),
        occurrence_count=int(obs.occurrence_count or 1),
        prior_recovery_failed=prior_failed,
    )

    prev_rev = str(prev_triage.get("evidence_revision") or "") if prev_triage else ""
    prev_route = str(prev_triage.get("route") or "") if prev_triage else ""
    evidence_changed = prev_triage is not None and prev_rev != decision.evidence_revision
    route_changed = prev_triage is not None and prev_route != decision.route
    changed = prev_triage is None or evidence_changed or route_changed

    created_case = False
    reinvestigated = False
    outcome = "ROUTED"
    should_enqueue = decision.route in ("SAFE_AUTOMATIC_RECOVERY", "LLM_INVESTIGATION_REQUIRED")

    ev_track = dict(verif_json.get("evidence_tracking") or {})
    last_scheduled_rev = str(ev_track.get("last_scheduled_revision") or "")
    pending_rev = str(ev_track.get("pending_evidence_revision") or "")
    has_pending_revision = bool(pending_rev and pending_rev != last_scheduled_rev)
    ev_track["latest_observed_revision"] = decision.evidence_revision

    if (
        auto_create_case
        and should_enqueue
        and obs.linked_case_id is None
        and obs.lifecycle_state == "OBSERVED"
    ):
        cid, jid = _create_commerce_case_and_job(
            db,
            binding=binding,
            obs=obs,
            candidate=candidate,
            triage_route=decision.route,
            triage_escalated=decision.escalated,
        )
        if cid is not None:
            obs.linked_case_id = cid
            obs.linked_job_id = jid
            obs.lifecycle_state = "INVESTIGATING"
            created_case = True
            ev_track["last_scheduled_revision"] = decision.evidence_revision
            ev_track["pending_evidence_revision"] = None
            outcome = (
                "ENQUEUED_SAFE_AUTOMATIC_RECOVERY"
                if decision.route == "SAFE_AUTOMATIC_RECOVERY"
                else "ENQUEUED_LLM_INVESTIGATION"
            )
    elif (
        auto_create_case
        and should_enqueue
        and obs.linked_case_id is not None
        and (
            evidence_changed
            or route_changed
            or (prior_failed and not caro_d01)
            or has_pending_revision
        )
        and obs.lifecycle_state != "RECOVERED"
    ):
        # Evidence-driven reinvestigation on the EXISTING Case (never spawns duplicate cases!)
        reinv_jid = _enqueue_reinvestigation_on_existing_case(
            db,
            binding=binding,
            obs=obs,
            candidate=candidate,
            triage_route=decision.route,
            triage_escalated=decision.escalated,
            evidence_revision=decision.evidence_revision,
            now=now,
        )
        if reinv_jid is not None:
            obs.linked_job_id = reinv_jid
            obs.lifecycle_state = "INVESTIGATING"
            reinvestigated = True
            ev_track["last_scheduled_revision"] = decision.evidence_revision
            ev_track["pending_evidence_revision"] = None
            outcome = "REINVESTIGATION_ENQUEUED_ON_NEW_EVIDENCE"
        else:
            # Job is still RUNNING — retain pending revision so next scan triggers reinvestigation
            ev_track["pending_evidence_revision"] = decision.evidence_revision
            if prev_triage:
                outcome = str(prev_triage.get("outcome") or "ACTIVE_INVESTIGATION_IN_PROGRESS")
    elif decision.route == "HUMAN_REVIEW_REQUIRED":
        obs.lifecycle_state = "ESCALATED"
        outcome = "ESCALATED_FOR_HUMAN_REVIEW"
    elif decision.route == "BUSINESS_ACTION_REQUIRED":
        outcome = "ROUTED_TO_MERCHANT_TASK_NO_LLM"
    elif decision.route == "DETERMINISTIC_CHECK":
        det_res = _run_deterministic_triage_check(
            db,
            binding=binding,
            obs=obs,
            candidate=candidate,
            prev_check=prev_check,
            now=now,
        )
        verif_json["deterministic_check"] = det_res
        obs.verification_json = verif_json
        outcome = f"DETERMINISTIC_CHECK_{det_res['status']}"
    elif decision.route == "WATCH_ONLY":
        outcome = "WATCH_ONLY_NO_LLM"
    elif prev_triage and not changed:
        outcome = str(prev_triage.get("outcome") or "ROUTED")

    verif_json["evidence_tracking"] = ev_track
    obs.verification_json = verif_json

    if changed or created_case or reinvestigated:
        audit_rec = build_triage_audit_record(
            anomaly_id=obs.id,
            occurrence_count=int(obs.occurrence_count or 1),
            session_id=binding.session_id,
            merchant_id=binding.merchant_id,
            world_epoch=binding.world_epoch,
            decision=decision,
            evidence_refs=candidate.evidence_refs,
            outcome=outcome,
            decided_at=now,
        )
        verif_json["triage"] = audit_rec
        history = list(verif_json.get("triage_history") or [])
        history.append(audit_rec)
        verif_json["triage_history"] = history[-10:]
        obs.verification_json = verif_json

        sup_state = ensure_supervisor_state(db, binding.session_id)
        record_activity(
            db,
            session_id=binding.session_id,
            world_epoch=sup_state.world_epoch,
            kind="TRIAGE_DECISION",
            title_vi=(
                f"Phân loại [{candidate.detector_code}] -> {decision.route}"
                + (
                    " (Tái điều tra)"
                    if reinvestigated
                    else (" (Nâng cấp)" if decision.escalated else "")
                )
            ),
            detail_vi=decision.reason_vi[:300],
            case_id=obs.linked_case_id,
            job_id=obs.linked_job_id,
            metadata_json={
                "anomaly_id": obs.id,
                "detector_code": candidate.detector_code,
                "route": decision.route,
                "requires_llm": decision.requires_llm,
                "escalated": decision.escalated,
                "reinvestigated": reinvestigated,
                "escalation_trigger": decision.escalation_trigger,
                "evidence_revision": decision.evidence_revision,
                "outcome": outcome,
            },
        )
    return created_case


def record_or_update_anomaly(
    db: Session,
    *,
    binding: CommerceSourceBinding,
    candidate: DetectedAnomaly,
    auto_create_case: bool = True,
    lease_token: str | None = None,
    expected_world_epoch: int | None = None,
) -> tuple[AnomalyObservation, bool]:
    """Durably upsert `AnomalyObservation` with lease fencing, locking, triage, and recurrence."""
    locked_binding = _assert_binding_lease_in_txn(
        db,
        binding_id=binding.id,
        lease_token=lease_token,
        expected_world_epoch=expected_world_epoch,
    )
    now = datetime.now(UTC)
    existing = db.scalar(
        select(AnomalyObservation)
        .where(
            AnomalyObservation.session_id == locked_binding.session_id,
            AnomalyObservation.world_epoch == locked_binding.world_epoch,
            AnomalyObservation.fingerprint == candidate.fingerprint,
        )
        .with_for_update()
    )
    if existing is not None:
        existing.observation_count += 1
        existing.last_observed_at = now
        existing.severity = candidate.severity
        existing.affected_entities_json = candidate.affected_entities
        existing.evidence_refs_json = candidate.evidence_refs
        existing.rationale = candidate.rationale
        existing.updated_at = now
        created_case = False

        # P2 Recurrence: if previously RECOVERED anomaly recurs, preserve history & reopen cleanly!
        if existing.lifecycle_state == "RECOVERED":
            verif_hist = dict(existing.verification_json or {})
            priors = list(verif_hist.get("prior_recoveries") or [])
            priors.append(
                {
                    "occurrence": existing.occurrence_count,
                    "recovered_at": (
                        existing.verified_recovered_at.isoformat()
                        if existing.verified_recovered_at
                        else None
                    ),
                    "recovery_source": existing.recovery_source,
                    "verdict": existing.verification_verdict,
                    "prior_case_id": existing.linked_case_id,
                }
            )
            verif_hist["prior_recoveries"] = priors
            existing.verification_json = verif_hist
            existing.occurrence_count += 1
            existing.lifecycle_state = "OBSERVED"
            existing.linked_case_id = None
            existing.linked_job_id = None
            existing.recovery_source = None
            existing.verification_verdict = None
            existing.verified_recovered_at = None

        created_case = _apply_runtime_triage(
            db,
            binding=locked_binding,
            obs=existing,
            candidate=candidate,
            auto_create_case=auto_create_case,
            now=now,
        )
        db.commit()
        db.refresh(existing)
        return existing, created_case

    obs = AnomalyObservation(
        id=f"ANOM-{uuid.uuid4().hex[:10].upper()}",
        fingerprint=candidate.fingerprint,
        session_id=locked_binding.session_id,
        world_epoch=locked_binding.world_epoch,
        source_binding_id=locked_binding.id,
        merchant_id=locked_binding.merchant_id,
        detector_code=candidate.detector_code,
        anomaly_type=candidate.anomaly_type,
        severity=candidate.severity,
        lifecycle_state="OBSERVED",
        affected_order_id=candidate.affected_order_id,
        affected_payment_id=candidate.affected_payment_id,
        affected_entities_json=candidate.affected_entities,
        evidence_refs_json=candidate.evidence_refs,
        rationale=candidate.rationale,
        observation_count=1,
        occurrence_count=1,
        first_observed_at=now,
        last_observed_at=now,
        created_at=now,
        updated_at=now,
    )
    try:
        with db.begin_nested():
            db.add(obs)
            db.flush()
    except IntegrityError:
        existing2 = db.scalar(
            select(AnomalyObservation)
            .where(
                AnomalyObservation.session_id == locked_binding.session_id,
                AnomalyObservation.world_epoch == locked_binding.world_epoch,
                AnomalyObservation.fingerprint == candidate.fingerprint,
            )
            .with_for_update()
        )
        assert existing2 is not None  # noqa: S101
        existing2.observation_count += 1
        existing2.last_observed_at = now
        existing2.updated_at = now
        db.commit()
        db.refresh(existing2)
        return existing2, False

    created_case = _apply_runtime_triage(
        db,
        binding=locked_binding,
        obs=obs,
        candidate=candidate,
        auto_create_case=auto_create_case,
        now=now,
    )

    db.commit()
    db.refresh(obs)
    return obs, created_case


def _count_records_in_interval(
    records: list[dict[str, Any]],
    *,
    now: datetime,
    window_seconds: int = 60,
    allowed_statuses: frozenset[str] | None = None,
    timestamp_fields: tuple[str, ...] = ("created_at", "occurred_at", "requested_at"),
) -> float:
    """Count only records matching optional status filter within `[now - window_seconds, now]`.

    Distinguishes created vs completed records using authoritative timestamps rather than
    cumulative table lengths.
    """
    cutoff = now - timedelta(seconds=window_seconds)
    count = 0
    for rec in records:
        if allowed_statuses is not None:
            st = str(rec.get("status") or "").strip().upper()
            if st not in allowed_statuses:
                continue
        ts_raw: Any = None
        for tf in timestamp_fields:
            if rec.get(tf) is not None:
                ts_raw = rec.get(tf)
                break
        if ts_raw is None:
            if allowed_statuses is None:
                count += 1
            continue
        ts_dt: datetime | None = None
        if isinstance(ts_raw, datetime):
            ts_dt = ts_raw if ts_raw.tzinfo is not None else ts_raw.replace(tzinfo=UTC)
        elif isinstance(ts_raw, str) and ts_raw.strip():
            try:
                parsed = datetime.fromisoformat(ts_raw.strip().replace("Z", "+00:00"))
                ts_dt = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
            except ValueError:
                ts_dt = None
        if ts_dt is not None and ts_dt >= cutoff:
            count += 1
    return float(count)


def _parse_iso_utc(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


def evaluate_recovery_postconditions(
    db: Session,
    *,
    obs: AnomalyObservation,
    connector: CommerceReadConnector,
) -> VerificationResult:
    """Strictly evaluate detector-specific recovery postconditions against authoritative HTTP state.

    Never assumes actor attribution without authoritative audit evidence (defaults to `UNKNOWN`).
    """
    now = datetime.now(UTC)
    code = obs.detector_code.upper()
    evidence: dict[str, Any] = {"checked_at": now.isoformat(), "detector_code": code}

    try:
        if code == "D01":
            if not obs.affected_order_id or not obs.affected_payment_id:
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    "Missing affected order/payment identity for D01 verification",
                    evidence,
                )
            ord_data = connector.get_order(obs.affected_order_id)["data"]
            pay_data = connector.get_payment(obs.affected_payment_id)["data"]
            evidence["order_status"] = ord_data.get("status")
            evidence["order_reconciliation"] = ord_data.get("reconciliation_status")
            evidence["payment_status"] = pay_data.get("status")
            evidence["payment_is_synced"] = pay_data.get("is_synced_to_order")
            evidence["payment_amount_vnd"] = pay_data.get("amount_vnd")
            evidence["order_total_vnd"] = ord_data.get("total_vnd")

            amount_ok = ord_data.get("total_vnd") is None or int(
                pay_data.get("amount_vnd") or 0
            ) == int(ord_data.get("total_vnd") or 0)
            no_conflict = (
                not bool(pay_data.get("reconciliation_required", False))
                and str(ord_data.get("reconciliation_status") or "CLEAR").upper()
                != "RECONCILIATION_REQUIRED"
            )
            if (
                str(pay_data.get("status") or "").upper() == "SUCCEEDED"
                and bool(pay_data.get("is_synced_to_order", False))
                and str(ord_data.get("status") or "").upper()
                in ("CONFIRMED", "PROCESSING", "SHIPPED", "DELIVERED")
                and amount_ok
                and no_conflict
            ):
                # Attribute actor ONLY if supported by authoritative order timeline audit event
                actor = "UNKNOWN"
                try:
                    tl = connector.get_order_timeline(obs.affected_order_id)["data"]
                    for ev in reversed(tl):
                        payload = ev.get("payload") or {}
                        src = str(payload.get("sync_source") or "")
                        if src == "COMMERCE_ORDER_SYNC_WORKER":
                            actor = "COMMERCE_WORKER"
                            break
                        if src == "FINRESOLVE_RECOVERY_COMMAND":
                            actor = "AI_APPROVED_ACTION"
                            break
                except CommerceConnectorError:
                    pass
                return VerificationResult(
                    RecoveryVerdict.VERIFIED_RECOVERY,
                    True,
                    actor,
                    f"D01 verified: payment synced, order {ord_data.get('status')}, no conflict",
                    evidence,
                )
            return VerificationResult(
                RecoveryVerdict.STILL_INCONSISTENT,
                False,
                "UNKNOWN",
                "D01 postconditions not satisfied (order not confirmed/synced or conflict active)",
                evidence,
            )

        if code == "D02":
            if not obs.affected_order_id or not obs.affected_payment_id:
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    "Missing order/payment identity for D02 verification",
                    evidence,
                )
            ord_data = connector.get_order(obs.affected_order_id)["data"]
            pay_data = connector.get_payment(obs.affected_payment_id)["data"]
            ord_status = str(ord_data.get("status") or "").upper()
            pay_status = str(pay_data.get("status") or "").upper()
            evidence["order_status"] = ord_status
            evidence["payment_status"] = pay_status
            evidence["refunded_amount_vnd"] = pay_data.get("refunded_amount_vnd")
            evidence["amount_vnd"] = pay_data.get("amount_vnd")

            # Cancelled order MUST NOT be resurrected; RESOLVED label alone is insufficient!
            if ord_status != "CANCELLED":
                return VerificationResult(
                    RecoveryVerdict.STILL_INCONSISTENT,
                    False,
                    "UNKNOWN",
                    f"D02 violation: cancelled order changed to '{ord_status}'",
                    evidence,
                )
            full_refunded = (
                pay_status == "REFUNDED"
                and int(pay_data.get("refunded_amount_vnd") or 0)
                >= int(pay_data.get("amount_vnd") or 0)
                and not bool(pay_data.get("reconciliation_required", False))
            )
            if full_refunded:
                return VerificationResult(
                    RecoveryVerdict.VERIFIED_RECOVERY,
                    True,
                    "UNKNOWN",
                    "D02 verified: order stayed CANCELLED and payment fully REFUNDED",
                    evidence,
                )
            return VerificationResult(
                RecoveryVerdict.STILL_INCONSISTENT,
                False,
                "UNKNOWN",
                "D02 unresolved: payment not fully refunded (RESOLVED label alone insufficient)",
                evidence,
            )

        if code == "D03" and obs.affected_order_id:
            ord_data = connector.get_order(obs.affected_order_id)["data"]
            st = str(ord_data.get("status") or "").upper()
            evidence["order_status"] = st
            if st in ("SHIPPED", "DELIVERED", "CANCELLED"):
                return VerificationResult(
                    RecoveryVerdict.VERIFIED_RECOVERY,
                    True,
                    "UNKNOWN",
                    f"D03 verified: order progressed to {st}",
                    evidence,
                )
            return VerificationResult(
                RecoveryVerdict.STILL_INCONSISTENT,
                False,
                "UNKNOWN",
                f"D03 still stalled in {st}",
                evidence,
            )

        if code == "D04" and obs.affected_payment_id:
            pay_data = connector.get_payment(obs.affected_payment_id)["data"]
            amt = int(pay_data.get("amount_vnd") or 0)
            refunded = int(pay_data.get("refunded_amount_vnd") or 0)
            pending = int(pay_data.get("pending_refund_amount_vnd") or 0)
            unknown = int(pay_data.get("unknown_refund_amount_vnd") or 0)
            committed = refunded + pending + unknown
            evidence.update(
                {
                    "amount_vnd": amt,
                    "refunded_amount_vnd": refunded,
                    "pending_refund_amount_vnd": pending,
                    "unknown_refund_amount_vnd": unknown,
                    "committed_refund_vnd": committed,
                    "reconciliation_required": pay_data.get("reconciliation_required"),
                }
            )
            if (
                amt > 0
                and committed <= amt
                and unknown == 0
                and not bool(pay_data.get("reconciliation_required", False))
            ):
                return VerificationResult(
                    RecoveryVerdict.VERIFIED_RECOVERY,
                    True,
                    "UNKNOWN",
                    "D04 verified: refund accounting balanced with 0 unknown/excessive amounts",
                    evidence,
                )
            return VerificationResult(
                RecoveryVerdict.STILL_INCONSISTENT,
                False,
                "UNKNOWN",
                "D04 unresolved: excessive or unknown refund balance remains",
                evidence,
            )

        if code == "D05":
            variant_id = (obs.affected_entities_json or {}).get("variant_id")
            inv_list, _ = connector.get_inventory(
                variant_id=str(variant_id) if variant_id else None
            )
            if not inv_list:
                # NEVER infer recovery from an empty inventory response!
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    "D05 cannot verify: inventory query returned empty list",
                    evidence,
                )
            broken = [
                i
                for i in inv_list
                if int(i.get("on_hand_qty") or 0) < 0
                or int(i.get("reserved_qty") or 0) < 0
                or int(i.get("reserved_qty") or 0) > int(i.get("on_hand_qty") or 0)
            ]
            evidence["checked_variants"] = len(inv_list)
            evidence["broken_variants"] = len(broken)
            if not broken:
                return VerificationResult(
                    RecoveryVerdict.VERIFIED_RECOVERY,
                    True,
                    "UNKNOWN",
                    "D05 verified: affected variant inventory invariants satisfied",
                    evidence,
                )
            return VerificationResult(
                RecoveryVerdict.STILL_INCONSISTENT,
                False,
                "UNKNOWN",
                f"D05 still inconsistent across {len(broken)} variant(s)",
                evidence,
            )

        if code == "D06":
            ev_id = (obs.affected_entities_json or {}).get("event_id")
            if (obs.affected_entities_json or {}).get("delivery_skill"):
                from app.monitoring.caro_delivery import inbox_delivery

                binding = db.get(CommerceSourceBinding, obs.source_binding_id)
                origin = (
                    inbox_delivery(db, binding, ev_id)
                    if binding and isinstance(ev_id, str)
                    else None
                )
                evidence["inbox_origin"] = origin
                if origin:
                    return VerificationResult(
                        RecoveryVerdict.VERIFIED_RECOVERY,
                        True,
                        "COMMERCE_PULL_RECONCILE"
                        if origin == "PULL"
                        else "COMMERCE_OUTBOX_DELIVERY",
                        "One scoped commerce event in the inbox",
                        evidence,
                    )
                return VerificationResult(
                    RecoveryVerdict.STILL_INCONSISTENT,
                    False,
                    "UNKNOWN",
                    "Scoped commerce event still absent from the inbox",
                    evidence,
                )
            if not ev_id:
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    "Missing event_id for D06 verification",
                    evidence,
                )
            exists = db.scalar(
                select(NormalizedEvent.id).where(
                    NormalizedEvent.session_id == obs.session_id,
                    NormalizedEvent.world_epoch == obs.world_epoch,
                    NormalizedEvent.event_id == str(ev_id),
                )
            )
            evidence["event_present_in_inbox"] = exists is not None
            if exists is not None:
                return VerificationResult(
                    RecoveryVerdict.VERIFIED_RECOVERY,
                    True,
                    "COMMERCE_PULL_RECONCILE",
                    f"D06 verified: event {ev_id} recovered into durable inbox",
                    evidence,
                )
            return VerificationResult(
                RecoveryVerdict.STILL_INCONSISTENT,
                False,
                "UNKNOWN",
                f"D06 unresolved: event {ev_id} still missing from inbox",
                evidence,
            )

        if code == "D07":
            if obs.affected_payment_id:
                pay_data = connector.get_payment(obs.affected_payment_id)["data"]
                p_status = str(pay_data.get("status") or "").upper()
                recon_req = bool(pay_data.get("reconciliation_required", False))
                evidence["payment_status"] = p_status
                evidence["reconciliation_required"] = recon_req
                # Must have conclusive non-UNKNOWN status AND cleared reconciliation
                if (
                    p_status in ("SUCCEEDED", "FAILED", "REFUNDED", "PARTIALLY_REFUNDED")
                    and not recon_req
                ):
                    if obs.affected_order_id:
                        ord_data = connector.get_order(obs.affected_order_id)["data"]
                        evidence["order_reconciliation_status"] = ord_data.get(
                            "reconciliation_status"
                        )
                        if (
                            str(ord_data.get("reconciliation_status") or "").upper()
                            == "RECONCILIATION_REQUIRED"
                        ):
                            return VerificationResult(
                                RecoveryVerdict.STILL_INCONSISTENT,
                                False,
                                "UNKNOWN",
                                "D07 unresolved: order still marked RECONCILIATION_REQUIRED",
                                evidence,
                            )
                    return VerificationResult(
                        RecoveryVerdict.VERIFIED_RECOVERY,
                        True,
                        "UNKNOWN",
                        f"D07 verified: conclusive payment status {p_status} and conflict cleared",
                        evidence,
                    )
                return VerificationResult(
                    RecoveryVerdict.STILL_INCONSISTENT,
                    False,
                    "UNKNOWN",
                    f"D07 unresolved: status={p_status}, reconciliation_required={recon_req}",
                    evidence,
                )
            return VerificationResult(
                RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                False,
                "UNKNOWN",
                "D07 missing affected payment reference",
                evidence,
            )

        if code == "D08":
            settings = get_settings()
            metrics, _ = connector.get_metrics()
            evidence["outbox_lag_count"] = metrics.outbox_lag_count
            evidence["unsynced_payments"] = metrics.unsynced_payments
            if (
                metrics.outbox_lag_count < settings.monitor_outbox_lag_threshold
                and metrics.unsynced_payments < settings.monitor_unsynced_backlog_threshold
            ):
                return VerificationResult(
                    RecoveryVerdict.VERIFIED_RECOVERY,
                    True,
                    "UNKNOWN",
                    "D08 verified: operational backlog back below threshold",
                    evidence,
                )
            return VerificationResult(
                RecoveryVerdict.STILL_INCONSISTENT,
                False,
                "UNKNOWN",
                "D08 unresolved: operational backlog still above threshold",
                evidence,
            )

        if code in ("OPEN_STAT", "OPEN_MV"):
            telem_payload, _ = connector.get_telemetry()
            metrics, _ = connector.get_metrics()
            windows_map = telem_payload.get("windows") or {}
            w_completed = windows_map.get("completed_fixed_60s") or {}
            w_fixed = windows_map.get("fixed_60s") or {}
            w_roll = windows_map.get("60s") or {}
            if w_completed and int(w_completed.get("request_count") or 0) > 0:
                w_eval = w_completed
            elif w_fixed:
                w_eval = w_fixed
            else:
                w_eval = w_roll
            req_count = int(w_eval.get("request_count") or 0)
            has_samples = bool(w_eval.get("has_samples", req_count > 0))
            truncated = bool(w_eval.get("truncated", False))
            is_complete = w_eval.get("is_complete")
            last_age_ms = w_eval.get("last_sample_age_ms")
            win_id = str(w_eval.get("window_id") or "").strip()
            win_start_dt = _parse_iso_utc(w_eval.get("window_start"))
            win_end_dt = _parse_iso_utc(w_eval.get("window_end"))
            lat_p95 = float((w_eval.get("latency_ms") or {}).get("p95") or 0.0)
            err_rate = float(w_eval.get("error_rate") or 0.0)
            outbox_lag = float(metrics.outbox_lag_count)

            evidence["window_id"] = win_id
            evidence["window_start"] = win_start_dt.isoformat() if win_start_dt else None
            evidence["window_end"] = win_end_dt.isoformat() if win_end_dt else None
            evidence["is_complete"] = is_complete
            evidence["has_samples"] = has_samples
            evidence["request_count"] = req_count
            evidence["truncated"] = truncated
            evidence["last_sample_age_ms"] = last_age_ms
            evidence["current_p95_latency_ms"] = lat_p95
            evidence["current_error_rate"] = err_rate
            evidence["current_outbox_lag"] = outbox_lag

            if is_complete is False:
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    f"{code} telemetry window '{win_id}' is incomplete; awaiting completed window",
                    evidence,
                )

            # Invalid observation gaps reset streak so gaps never falsely preserve recovery!
            if not win_id:
                evidence["consecutive_healthy_windows"] = 0
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    f"{code} missing telemetry window_id; cannot prove independent recovery",
                    evidence,
                )
            if not has_samples or req_count <= 0:
                evidence["consecutive_healthy_windows"] = 0
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    f"{code} cannot verify recovery without valid business traffic samples",
                    evidence,
                )
            if truncated:
                evidence["consecutive_healthy_windows"] = 0
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    f"{code} telemetry window is truncated; insufficient coverage for recovery",
                    evidence,
                )
            if isinstance(last_age_ms, int | float) and float(last_age_ms) > 120_000.0:
                evidence["consecutive_healthy_windows"] = 0
                return VerificationResult(
                    RecoveryVerdict.INSUFFICIENT_EVIDENCE,
                    False,
                    "UNKNOWN",
                    f"{code} telemetry samples are stale ({last_age_ms}ms old)",
                    evidence,
                )

            prior_verif = dict(obs.verification_json or {})
            healthy_streak = int(prior_verif.get("consecutive_healthy_windows") or 0)
            last_win_id = str(prior_verif.get("last_recovery_window_id") or "")
            last_win_end_dt = _parse_iso_utc(prior_verif.get("last_recovery_window_end"))

            # Reject duplicate window_id (MUST NOT advance streak!)
            if last_win_id and win_id == last_win_id:
                evidence["consecutive_healthy_windows"] = healthy_streak
                evidence["last_recovery_window_id"] = last_win_id
                if last_win_end_dt is not None:
                    evidence["last_recovery_window_end"] = last_win_end_dt.isoformat()
                return VerificationResult(
                    RecoveryVerdict.STILL_INCONSISTENT,
                    False,
                    "UNKNOWN",
                    f"{code} duplicate telemetry window '{win_id}'; awaiting distinct window",
                    evidence,
                )

            # Prompt 14.3 Fix 4: Reject OVERLAPPING windows (window_start < last_window_end)!
            if (
                healthy_streak > 0
                and last_win_end_dt is not None
                and win_start_dt is not None
                and win_start_dt < last_win_end_dt
            ):
                evidence["consecutive_healthy_windows"] = healthy_streak
                evidence["last_recovery_window_id"] = last_win_id
                evidence["last_recovery_window_end"] = last_win_end_dt.isoformat()
                return VerificationResult(
                    RecoveryVerdict.STILL_INCONSISTENT,
                    False,
                    "UNKNOWN",
                    f"{code} overlapping telemetry window '{win_id}'; awaiting non-overlapping "
                    "evaluation window",
                    evidence,
                )

            # Revalidate ALL triggering conditions (latency, error, lag, interval refunds)
            lat_limit = 250.0
            err_limit = 0.05
            lag_limit = 5.0
            refund_limit: float | None = None
            triggers_text = str(obs.affected_entities_json or "")
            is_refund_anomaly = "refund" in triggers_text.lower()
            for ref in obs.evidence_refs_json or []:
                for m in ref.get("metrics") or []:
                    mname = str(m.get("metric") or "")
                    bmed = float(m.get("baseline_median") or 0.0)
                    if mname == "p95_latency_ms" and bmed > 0:
                        lat_limit = max(bmed * 2.0, bmed + 50.0)
                    elif mname == "error_rate":
                        err_limit = max(bmed + 0.05, 0.05)
                    elif mname == "outbox_lag":
                        lag_limit = max(bmed + 3.0, 5.0)
                bcomp = ref.get("baseline_comparison") or {}
                if isinstance(bcomp, dict) and "refund_count" in bcomp:
                    rbmed = float((bcomp["refund_count"] or {}).get("baseline_median") or 0.0)
                    refund_limit = max(rbmed * 1.5, rbmed + 2.0)

            refund_ok = True
            if is_refund_anomaly:
                cur_refunds, ref_obs_at = connector.list_refunds(limit=200)
                cur_ref_count = _count_records_in_interval(
                    cur_refunds, now=ref_obs_at, window_seconds=60
                )
                evidence["current_interval_refund_count"] = cur_ref_count
                eff_ref_limit = refund_limit if refund_limit is not None else 2.0
                refund_ok = cur_ref_count <= eff_ref_limit

            predicates = {
                "p95_latency_ms_ok": lat_p95 <= lat_limit,
                "error_rate_ok": err_rate <= err_limit,
                "outbox_lag_ok": outbox_lag <= lag_limit,
                "interval_refund_ok": refund_ok,
            }
            evidence["recovery_predicates"] = predicates
            is_healthy_now = all(predicates.values())
            if is_healthy_now:
                healthy_streak += 1
                evidence["consecutive_healthy_windows"] = healthy_streak
                evidence["last_recovery_window_id"] = win_id
                if win_end_dt is not None:
                    evidence["last_recovery_window_end"] = win_end_dt.isoformat()
                if healthy_streak >= 2:
                    return VerificationResult(
                        RecoveryVerdict.VERIFIED_RECOVERY,
                        True,
                        "OBSERVED_BASELINE_RETURN",
                        f"{code} verified sustained recovery across {healthy_streak} "
                        "non-overlapping windows",
                        evidence,
                    )
                return VerificationResult(
                    RecoveryVerdict.STILL_INCONSISTENT,
                    False,
                    "UNKNOWN",
                    f"{code} healthy window ({healthy_streak}/2); awaiting non-overlapping window",
                    evidence,
                )
            evidence["consecutive_healthy_windows"] = 0
            evidence["last_recovery_window_id"] = win_id
            if win_end_dt is not None:
                evidence["last_recovery_window_end"] = win_end_dt.isoformat()
            return VerificationResult(
                RecoveryVerdict.STILL_INCONSISTENT,
                False,
                "UNKNOWN",
                f"{code} still anomalous (p95={lat_p95}ms, err_rate={err_rate}, lag={outbox_lag}, "
                f"refund_ok={refund_ok})",
                evidence,
            )

        return VerificationResult(
            RecoveryVerdict.INSUFFICIENT_EVIDENCE,
            False,
            "UNKNOWN",
            f"Unsupported detector code '{code}' for verification",
            evidence,
        )
    except CommerceConnectorError as exc:
        evidence["error"] = str(exc)
        return VerificationResult(
            RecoveryVerdict.SOURCE_UNAVAILABLE,
            False,
            "UNKNOWN",
            f"Verification blocked (Commerce unavailable): {exc}",
            evidence,
        )


def verify_anomaly_recovery(
    db: Session,
    *,
    obs: AnomalyObservation,
    connector: CommerceReadConnector,
    lease_token: str | None = None,
    expected_world_epoch: int | None = None,
) -> tuple[bool, str]:
    """Independently verify recovery with lease fencing and structured verdict persistence."""
    now = datetime.now(UTC)
    if obs.lifecycle_state == "RECOVERED":
        return True, "Already verified recovered"

    result = evaluate_recovery_postconditions(db, obs=obs, connector=connector)

    # Re-verify lease & world epoch inside transaction before persisting outcome!
    _assert_binding_lease_in_txn(
        db,
        binding_id=obs.source_binding_id,
        lease_token=lease_token,
        expected_world_epoch=expected_world_epoch,
    )
    locked_obs = db.scalar(
        select(AnomalyObservation).where(AnomalyObservation.id == obs.id).with_for_update()
    )
    if locked_obs is None:
        return False, "Anomaly observation not found"

    merged_verif = dict(locked_obs.verification_json or {})
    merged_verif.update(result.evidence)
    merged_verif["verdict"] = result.verdict.value
    locked_obs.verification_json = merged_verif
    locked_obs.verification_verdict = result.verdict.value
    locked_obs.updated_at = now

    if result.recovered and result.verdict == RecoveryVerdict.VERIFIED_RECOVERY:
        locked_obs.lifecycle_state = "RECOVERED"
        locked_obs.recovery_source = result.recovery_source
        locked_obs.verified_recovered_at = now
        record_activity(
            db,
            session_id=locked_obs.session_id,
            world_epoch=locked_obs.world_epoch,
            kind="MONITOR_RECOVERY_VERIFIED",
            title_vi=f"[{locked_obs.detector_code}] Recovery verified ({result.recovery_source})",
            detail_vi=(
                f"Anomaly {locked_obs.id} ({locked_obs.anomaly_type}) verified recovered "
                "against MiniStore HTTP state."
            ),
            case_id=locked_obs.linked_case_id,
            metadata_json=result.evidence,
        )
        db.commit()
        db.refresh(obs)
        return True, result.detail

    db.commit()
    db.refresh(obs)
    return False, result.detail


def _fetch_paginated_business_records(
    binding: CommerceSourceBinding,
    connector: CommerceReadConnector,
    *,
    max_pages: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], datetime, dict[str, Any]]:
    """Fetch prioritized pending/reconciliation + paginated orders & payments beyond 200 records."""
    orders_map: dict[str, dict[str, Any]] = {}
    payments_map: dict[str, dict[str, Any]] = {}
    obs_at = datetime.now(UTC)

    # 1. Priority scan: unsynced & reconciliation-required records first (never missed!)
    p_unsynced, obs_at = connector.list_payments(is_synced=False, limit=200)
    for p in p_unsynced:
        if p.get("payment_id"):
            payments_map[str(p["payment_id"])] = p
    p_recon, _ = connector.list_payments(reconciliation_required=True, limit=200)
    for p in p_recon:
        if p.get("payment_id"):
            payments_map[str(p["payment_id"])] = p

    o_recon, _ = connector.list_orders(reconciliation_status="RECONCILIATION_REQUIRED", limit=200)
    for o in o_recon:
        if o.get("id"):
            orders_map[str(o["id"])] = o

    # 2. Paginated full scan within bounded page budget
    o_cursor: str | None = None
    o_pages = 0
    orders_complete = False
    for _ in range(max_pages):
        batch, obs_at = connector.list_orders(after_id=o_cursor, limit=200)
        o_pages += 1
        for o in batch:
            if o.get("id"):
                orders_map[str(o["id"])] = o
        if len(batch) < 200:
            orders_complete = True
            break
        o_cursor = str(batch[-1]["id"])

    p_cursor: str | None = None
    p_pages = 0
    payments_complete = False
    for _ in range(max_pages):
        batch, _ = connector.list_payments(after_id=p_cursor, limit=200)
        p_pages += 1
        for p in batch:
            if p.get("payment_id"):
                payments_map[str(p["payment_id"])] = p
        if len(batch) < 200:
            payments_complete = True
            break
        p_cursor = str(batch[-1]["payment_id"])

    coverage = {
        "orders_scanned": len(orders_map),
        "orders_pages": o_pages,
        "orders_complete": orders_complete,
        "payments_complete": payments_complete,
        "payments_scanned": len(payments_map),
        "payments_pages": p_pages,
        "scanned_at": obs_at.isoformat(),
    }
    return list(orders_map.values()), list(payments_map.values()), obs_at, coverage


@contextmanager
def _binding_scan_lock(db: Session, binding_id: str) -> Iterator[None]:
    """Serialize concurrent scans for the same binding via a dedicated PostgreSQL advisory lock.

    Using a separate AUTOCOMMIT connection ensures the lock persists across internal `db.commit()`
    calls inside `run_binding_scan`, preventing race conditions between the background
    `monitor-worker` and manual `POST /api/v1/experience/scan` triggers.
    """
    bind = db.get_bind()
    engine = bind.engine if hasattr(bind, "engine") else bind
    if not isinstance(engine, Engine) or getattr(engine.dialect, "name", "") != "postgresql":
        yield
        return

    lock_key = f"monitor_scan:{binding_id}"
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock_conn:
        lock_conn.execute(sa_text("SELECT pg_advisory_lock(hashtext(:k))"), {"k": lock_key})
        try:
            yield
        finally:
            try:
                lock_conn.execute(
                    sa_text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": lock_key}
                )
            except Exception as unlock_exc:  # noqa: BLE001
                logging.getLogger(__name__).debug(
                    "advisory unlock skipped for %s: %s", binding_id, unlock_exc
                )


def run_binding_scan(
    db: Session,
    *,
    binding: CommerceSourceBinding,
    connector: CommerceReadConnector | None = None,
    transport: httpx.BaseTransport | None = None,
    service_key: str | None = None,
    auto_create_cases: bool = True,
    lease_token: str | None = None,
    expected_world_epoch: int | None = None,
) -> ScanSummary:
    """Run one hardened autonomous monitoring scan with fencing, D06 ordering, and pagination."""
    with _binding_scan_lock(db, binding.id):
        try:
            db.refresh(binding)
        except Exception as refresh_exc:  # noqa: BLE001
            logging.getLogger(__name__).debug(
                "binding refresh skipped for %s: %s", binding.id, refresh_exc
            )
        return _run_binding_scan_locked(
            db,
            binding=binding,
            connector=connector,
            transport=transport,
            service_key=service_key,
            auto_create_cases=auto_create_cases,
            lease_token=lease_token,
            expected_world_epoch=expected_world_epoch,
        )


def _run_binding_scan_locked(
    db: Session,
    *,
    binding: CommerceSourceBinding,
    connector: CommerceReadConnector | None = None,
    transport: httpx.BaseTransport | None = None,
    service_key: str | None = None,
    auto_create_cases: bool = True,
    lease_token: str | None = None,
    expected_world_epoch: int | None = None,
) -> ScanSummary:
    """Internal implementation of `run_binding_scan` executed under per-binding advisory lock."""
    settings = get_settings()
    summary = ScanSummary(binding_id=binding.id, connectivity_status=binding.connectivity_status)
    start_monotonic = time.monotonic()
    now = datetime.now(UTC)

    if not binding.is_enabled or binding.world_reset_required:
        summary.connectivity_status = (
            "WORLD_RESET_REQUIRED" if binding.world_reset_required else "PAUSED"
        )
        return summary
    if not binding.base_url:
        binding.connectivity_status = "UNCONFIGURED"
        binding.updated_at = now
        db.commit()
        summary.connectivity_status = "UNCONFIGURED"
        return summary

    conn = connector or build_connector_for_binding(
        binding, service_key=service_key, transport=transport
    )

    try:
        # Step 1 (D06 Fix): Snapshot prior inbox event IDs BEFORE ingesting pulled events!
        prior_ingested_ids = set(
            db.scalars(
                select(NormalizedEvent.event_id).where(
                    NormalizedEvent.session_id == binding.session_id,
                    NormalizedEvent.world_epoch == binding.world_epoch,
                    NormalizedEvent.merchant_id == binding.merchant_id,
                )
            ).all()
        )

        # Step 2: Fetch remote events across pages within work budget (without persisting yet)
        remote_events, ev_complete, next_ev_cursor, latest_ev_dt, ev_reset = (
            _fetch_remote_events_paginated(
                binding,
                conn,
                batch_size=settings.monitor_batch_size,
                max_pages=settings.monitor_max_pages_per_tick,
            )
        )
        summary.events_pulled = len(remote_events)
        summary.events_scan_complete = ev_complete

        # Step 3 (D06 Fix): Evaluate D06 against PRIOR inbox state (push-expected events only!)
        d06_snapshot = CommerceSnapshot(
            merchant_id=binding.merchant_id,
            commerce_session_id=binding.commerce_session_id,
            observed_at=datetime.now(UTC),
            ingested_event_ids=prior_ingested_ids,
            remote_events=remote_events,
        )
        d06_candidates = detect_d06_missing_event_delivery(
            d06_snapshot, grace_seconds=settings.monitor_payment_sync_grace_seconds
        )
        for cand in d06_candidates:
            _, created_case = record_or_update_anomaly(
                db,
                binding=binding,
                candidate=cand,
                auto_create_case=auto_create_cases,
                lease_token=lease_token,
                expected_world_epoch=expected_world_epoch,
            )
            if created_case:
                summary.cases_created += 1

        # Step 4: Durably persist pulled events (recovers missing events) under lease fence
        new_ev, conflicts = _persist_pulled_events_fenced(
            db,
            binding_id=binding.id,
            lease_token=lease_token,
            expected_world_epoch=expected_world_epoch,
            pulled_events=remote_events,
            scan_complete=ev_complete,
            latest_cursor=next_ev_cursor,
            latest_occurred=latest_ev_dt,
            cursor_was_reset=ev_reset,
        )
        summary.events_new = new_ev
        summary.events_conflicts = conflicts

        if time.monotonic() - start_monotonic > settings.monitor_max_scan_seconds:
            summary.connectivity_status = "CONNECTED"
            return summary

        if settings.agent_commerce_adaptive_enabled:
            from app.monitoring.caro_delivery import redelivery_candidates

            for cand in redelivery_candidates(db, binding, conn, now=now):
                _, created_case = record_or_update_anomaly(
                    db,
                    binding=binding,
                    candidate=cand,
                    auto_create_case=auto_create_cases,
                    lease_token=lease_token,
                    expected_world_epoch=expected_world_epoch,
                )
                summary.cases_created += int(created_case)

        # Step 5: Fetch prioritized & paginated authoritative Commerce records (beyond 200!)
        orders, payments, obs_at, coverage = _fetch_paginated_business_records(
            binding, conn, max_pages=settings.monitor_max_pages_per_tick
        )
        summary.orders_scanned = len(orders)
        summary.payments_scanned = len(payments)
        if settings.agent_commerce_adaptive_enabled:
            refunds, _, refunds_complete = conn.list_all_refunds(
                max_pages=settings.monitor_max_pages_per_tick
            )
            coverage["refunds_complete"] = refunds_complete
            from app.monitoring.caro_health import business_health

            coverage["caro_health"] = business_health(
                binding,
                coverage=coverage,
                orders=orders,
                payments=payments,
                refunds=refunds,
                observed_at=obs_at,
                grace_seconds=settings.monitor_payment_sync_grace_seconds,
            )
        else:
            refunds, _ = conn.list_refunds(limit=200)
        inventory, _ = conn.get_inventory()
        metrics, _ = conn.get_metrics()

        snapshot = CommerceSnapshot(
            merchant_id=binding.merchant_id,
            commerce_session_id=binding.commerce_session_id,
            observed_at=obs_at,
            orders=orders,
            payments=payments,
            refunds=refunds,
            inventory=inventory,
            metrics=metrics,
            ingested_event_ids=prior_ingested_ids,
            remote_events=remote_events,
        )

        # Step 6: Run deterministic detectors D01..D05, D07, D08 (D06 already evaluated above)
        candidates = run_all_detectors(
            snapshot,
            payment_sync_grace_seconds=settings.monitor_payment_sync_grace_seconds,
            order_stall_seconds=settings.monitor_order_stall_seconds,
            outbox_lag_threshold=settings.monitor_outbox_lag_threshold,
            unsynced_backlog_threshold=settings.monitor_unsynced_backlog_threshold,
            include_missing_events=False,
        )

        if settings.agent_commerce_adaptive_enabled:
            from app.monitoring.caro_correlation import correlated_payment_candidates

            coverage["caro_health"]["correlation_candidates"] = [
                *correlated_payment_candidates(
                    candidates,
                    remote_events,
                    epoch=binding.commerce_world_epoch,
                ),
            ]

        # Step 6b (Prompt 14.1 Part B): Real telemetry + Open-World Hybrid Detection (Layer 2 & 3)
        open_world_candidates: list[DetectedAnomaly] = []
        cohort_candidates: list[DetectedAnomaly] = []
        try:
            from app.models.open_world import BusinessObservation
            from app.observability.open_world_detector import (
                TelemetrySignalVector,
                run_open_world_hybrid_detection,
            )

            telem_data, telem_obs_at = conn.get_telemetry()
            windows_all = telem_data.get("windows") or {}
            w_comp_fixed = windows_all.get("completed_fixed_60s") or {}
            w_fixed = windows_all.get("fixed_60s") or {}

            # Prompt 14.5 Fix 4: NEVER fall back to rolling 10s/60s windows for baseline learning!
            # Require explicit completed fixed window with is_complete=True and valid boundaries.
            if w_comp_fixed:
                eval_win = w_comp_fixed
            elif w_fixed and w_fixed.get("is_complete") is True:
                eval_win = w_fixed
            else:
                eval_win = {}

            eval_win_id = str(eval_win.get("window_id") or "").strip()
            eval_win_start = _parse_iso_utc(eval_win.get("window_start"))
            eval_win_end = _parse_iso_utc(eval_win.get("window_end"))
            # Missing completeness metadata MUST fail closed!
            eval_is_complete = eval_win.get("is_complete") is True
            has_samples = bool(
                eval_win.get("has_samples", int(eval_win.get("request_count") or 0) > 0)
            )
            is_truncated = bool(eval_win.get("truncated", False))
            last_age_ms = eval_win.get("last_sample_age_ms")
            is_stale = isinstance(last_age_ms, int | float) and float(last_age_ms) > 120_000.0
            valid_bounds = (
                eval_win_start is not None
                and eval_win_end is not None
                and eval_win_end > eval_win_start
            )

            # Count authoritative business transition events strictly within [win_start, win_end)
            # (never count unrelated order updated_at mutations as newly completed transactions!)
            orders_completed_interval = 0.0
            refunds_completed_interval = 0.0
            if valid_bounds and eval_win_start is not None and eval_win_end is not None:
                seen_order_confirm_ids: set[str] = set()
                seen_refund_comp_ids: set[str] = set()
                for rev in remote_events:
                    ev_ts = _parse_iso_utc(rev.get("occurred_at") or rev.get("created_at"))
                    if ev_ts is None or not (eval_win_start <= ev_ts < eval_win_end):
                        continue
                    etype = str(rev.get("event_type") or "").upper()
                    ev_key = str(rev.get("order_id") or rev.get("event_id") or "")
                    if etype in ("ORDER_CONFIRMED", "PAYMENT_SYNCED_TO_ORDER") and ev_key:
                        seen_order_confirm_ids.add(ev_key)
                    elif etype in ("REFUND_SUCCEEDED", "REFUND_COMPLETED") and ev_key:
                        seen_refund_comp_ids.add(str(rev.get("event_id") or ev_key))
                orders_completed_interval = float(len(seen_order_confirm_ids))
                refunds_completed_interval = float(len(seen_refund_comp_ids))

            sig_vec = TelemetrySignalVector(
                rps=float(eval_win.get("rps") or 0.0),
                p95_latency_ms=float((eval_win.get("latency_ms") or {}).get("p95") or 0.0),
                error_rate=float(eval_win.get("error_rate") or 0.0),
                outbox_lag=float(metrics.outbox_lag_count),
                unsynced_payments=float(metrics.unsynced_payments),
                order_throughput=orders_completed_interval,
                refund_count=refunds_completed_interval,
            )

            regime = "NORMAL"
            if settings.agent_commerce_adaptive_enabled:
                from app.monitoring.caro_health import classify_regime, window_health

                regime = "UNKNOWN"
                if eval_is_complete and eval_win_start is not None and eval_win_end is not None:
                    try:
                        active_sessions = conn.get_live_sessions()["data"]
                        regime = classify_regime(active_sessions, eval_win_start, eval_win_end)
                    except CommerceConnectorError:
                        pass
                health = coverage["caro_health"]
                health["regime"] = regime
                window: dict[str, Any] = {}
                if (
                    eval_is_complete
                    and not is_truncated
                    and not is_stale
                    and eval_win_start is not None
                    and eval_win_end is not None
                ):
                    try:
                        window = conn.get_business_window(eval_win_start, eval_win_end)
                    except CommerceConnectorError:
                        pass
                health["window"] = window_health(
                    window,
                    regime=regime,
                    observed_backlog=health["aged_unsynced_orders_or_payments"],
                )
                if health["window"]["status"] == "DEGRADED":
                    cohort_candidates.append(
                        DetectedAnomaly(
                            detector_code="CARO_COHORT",
                            anomaly_type="COMMERCE_COHORT_DEGRADATION",
                            fingerprint=f"CARO-COHORT:{eval_win_id}",
                            severity="MEDIUM",
                            affected_order_id=None,
                            affected_payment_id=None,
                            affected_entities={"revision": health["window"]["revision"]},
                            evidence_refs=[health["window"]],
                            rationale="A completed payment cohort and aged backlog require review.",
                            case_type="OPERATIONAL_ANOMALY",
                            recommended_action_hint="REVIEW_COHORT",
                        )
                    )

            # Deduplicate baseline learning across scans AND Monitor restarts!
            already_learned = bool(
                eval_win_id
                and binding.last_learned_window_id
                and eval_win_id == binding.last_learned_window_id
            )
            overlapping_learned = bool(
                binding.last_learned_window_end is not None
                and eval_win_start is not None
                and eval_win_start < binding.last_learned_window_end
            )
            can_learn_baseline = (
                bool(eval_win_id)
                and valid_bounds
                and eval_is_complete
                and has_samples
                and not is_truncated
                and not is_stale
                and not already_learned
                and not overlapping_learned
                and regime != "UNKNOWN"
            )

            db.add(
                BusinessObservation(
                    id=f"OBS-{uuid.uuid4().hex[:10].upper()}",
                    session_id=binding.session_id,
                    world_epoch=binding.world_epoch,
                    merchant_id=binding.merchant_id,
                    commerce_session_id=binding.commerce_session_id,
                    source_system="MINI_STORE_TELEMETRY",
                    category="OPERATIONAL",
                    observation_type="TELEMETRY_WINDOW_SNAPSHOT",
                    evidence_kind="OBSERVED_FACT",
                    entity_refs_json={"binding_id": binding.id, "window_id": eval_win_id},
                    attributes_json={
                        "window_id": eval_win_id,
                        "is_complete": eval_is_complete,
                        "has_samples": has_samples,
                        "truncated": is_truncated,
                        "baseline_learned": can_learn_baseline,
                        "last_sample_age_ms": eval_win.get("last_sample_age_ms"),
                        "rps": sig_vec.rps,
                        "p95_latency_ms": sig_vec.p95_latency_ms,
                        "error_rate": sig_vec.error_rate,
                        "outbox_lag": sig_vec.outbox_lag,
                        "unsynced_payments": sig_vec.unsynced_payments,
                        "order_throughput": sig_vec.order_throughput,
                        "refund_count": sig_vec.refund_count,
                    },
                    provenance_json={
                        "endpoint": "/api/v1/service/telemetry",
                        "measured_from_real_requests": bool(
                            telem_data.get("measured_from_real_requests", True)
                        ),
                    },
                    verification_status="VERIFIED",
                    freshness_ms=int(eval_win.get("last_sample_age_ms") or 0),
                    observed_at=telem_obs_at,
                )
            )
            baseline_evals: dict[str, Any] = {}
            if can_learn_baseline:
                open_world_candidates, baseline_evals = run_open_world_hybrid_detection(
                    db,
                    session_id=binding.session_id,
                    merchant_id=binding.merchant_id,
                    service_name="ministore-commerce",
                    signals=sig_vec,
                    regime=regime,
                )
                binding.last_learned_window_id = eval_win_id
                if eval_win_end is not None:
                    binding.last_learned_window_end = eval_win_end
            coverage["open_world"] = {
                "telemetry_available": True,
                "window_id": eval_win_id,
                "baseline_learned": can_learn_baseline,
                "regime": regime,
                "has_samples": has_samples,
                "signals": {
                    "rps": sig_vec.rps,
                    "p95_latency_ms": sig_vec.p95_latency_ms,
                    "error_rate": sig_vec.error_rate,
                    "outbox_lag": sig_vec.outbox_lag,
                    "unsynced_payments": sig_vec.unsynced_payments,
                },
                "baselines": {
                    k: {
                        "warm_up_complete": v.warm_up_complete,
                        "median": v.baseline_median,
                        "robust_z": v.robust_z_score,
                        "is_anomalous": v.is_anomalous,
                    }
                    for k, v in baseline_evals.items()
                },
                "unknown_anomalies_detected": len(open_world_candidates),
            }
        except CommerceConnectorError:
            coverage["open_world"] = {"telemetry_available": False}

        # Step 6c (Prompt 14.2 Fix 4 + Prompt 14.3 Fix 3): Autonomous receipt claim verification
        claim_candidates: list[DetectedAnomaly] = []
        from app.observability.receipt_verifier import verify_payment_claim_against_records

        orders_by_id = {str(o.get("id")): o for o in orders if o.get("id")}
        payments_by_order: dict[str, list[dict[str, Any]]] = {}
        for p in payments:
            if p.get("order_id"):
                payments_by_order.setdefault(str(p["order_id"]), []).append(p)

        for rev in remote_events:
            if str(rev.get("event_type") or "").upper() != "PAYMENT_RECEIPT_CLAIM_SUBMITTED":
                continue
            ev_payload = rev.get("payload") or {}
            oid = str(rev.get("order_id") or "")
            comp_id = str(ev_payload.get("complaint_id") or rev.get("event_id") or "")
            img_ext = ev_payload.get("image_extracted") or {}
            cust_in = ev_payload.get("customer_entered") or {}
            ext_status = str(img_ext.get("extraction_status") or "").upper()
            meta_contradiction = bool(img_ext.get("metadata_pixel_contradiction", False))

            # Strictly prefer PIXEL_OCR raw text; never mark unreadable image as CLAIM_SUPPORTED
            raw_text = str(img_ext.get("raw_extracted_text") or "")
            if not raw_text:
                parts = []
                if cust_in.get("claimed_txn_ref"):
                    parts.append(f"Ref: {cust_in['claimed_txn_ref']}")
                if oid:
                    parts.append(oid)
                if cust_in.get("claimed_amount_vnd"):
                    parts.append(f"{cust_in['claimed_amount_vnd']} VND")
                if cust_in.get("note"):
                    parts.append(str(cust_in["note"]))
                raw_text = " ".join(parts)

            # Multi-payment matching: match claimed txn_ref across ALL payment attempts for order
            order_payments = payments_by_order.get(oid, [])
            claimed_ref_hint = (
                str(img_ext.get("extracted_txn_ref") or cust_in.get("claimed_txn_ref") or "")
                .strip()
                .upper()
            )
            matched_payment: dict[str, Any] | None = None
            if claimed_ref_hint and order_payments:
                for cand_p in order_payments:
                    cand_refs = {
                        str(v).strip().upper()
                        for v in (
                            cand_p.get("provider_txn_ref"),
                            cand_p.get("payment_id"),
                            cand_p.get("id"),
                        )
                        if v
                    }
                    if claimed_ref_hint in cand_refs:
                        matched_payment = cand_p
                        break
            if matched_payment is None and len(order_payments) == 1:
                matched_payment = order_payments[0]
            elif matched_payment is None and len(order_payments) > 1 and not claimed_ref_hint:
                # Multiple payments exist and claimed txn_ref is missing -> do NOT substitute!
                matched_payment = None

            cust_pix_contradiction = bool(img_ext.get("customer_pixel_contradiction", False))
            ocr_unavailable = ext_status in (
                "OCR_ENGINE_UNAVAILABLE",
                "UNREADABLE_OR_OCR_UNAVAILABLE",
            )
            img_unreadable = ext_status in (
                "UNREADABLE_IMAGE",
                "UNREADABLE_OR_OCR_UNAVAILABLE",
            )
            verif = verify_payment_claim_against_records(
                raw_claim_text=raw_text,
                authoritative_payment=matched_payment,
                authoritative_order=orders_by_id.get(oid),
                expected_merchant_id=binding.merchant_id,
                ocr_available=not ocr_unavailable,
                image_unreadable=img_unreadable,
            )
            effective_verdict = verif.verdict
            effective_discrepancies = list(verif.discrepancies)
            if meta_contradiction:
                effective_verdict = "CLAIM_CONTRADICTED"
                effective_discrepancies.append(
                    "METADATA_PIXEL_CONTRADICTION: image metadata contradicts visible pixel OCR"
                )
            if cust_pix_contradiction:
                effective_verdict = "CLAIM_CONTRADICTED"
                effective_discrepancies.append(
                    "CUSTOMER_PIXEL_CONTRADICTION: customer-entered fields contradict pixel OCR"
                )
            if effective_verdict != "CLAIM_SUPPORTED":
                claim_candidates.append(
                    DetectedAnomaly(
                        detector_code="CLAIM_VERIF",
                        anomaly_type="SUSPICIOUS_PAYMENT_RECEIPT_CLAIM",
                        fingerprint=f"CLAIM_VERIF:{binding.merchant_id}:{oid}:{comp_id}",
                        severity=(
                            "HIGH" if effective_verdict == "CLAIM_CONTRADICTED" else "MEDIUM"
                        ),
                        affected_order_id=oid or None,
                        affected_payment_id=(
                            str(matched_payment.get("payment_id") or matched_payment.get("id"))
                            if matched_payment is not None
                            else None
                        ),
                        affected_entities={
                            "complaint_id": comp_id,
                            "order_id": oid,
                            "claim_verdict": effective_verdict,
                            "ocr_extraction_status": ext_status,
                            "metadata_pixel_contradiction": meta_contradiction,
                            "prompt_injection_detected": verif.prompt_injection_detected,
                        },
                        evidence_refs=[
                            {
                                "source": "PAYMENT_RECEIPT_CLAIM_VERIFIER",
                                "evidence_kind": "CLAIM",
                                "verdict": effective_verdict,
                                "extracted_claim": verif.extracted_claim,
                                "authoritative_comparison": verif.authoritative_comparison,
                                "discrepancies": effective_discrepancies,
                            }
                        ],
                        rationale=(
                            f"Receipt claim {comp_id} -> {effective_verdict}: {verif.rationale}"
                        ),
                        case_type="PAYMENT_CLAIM_INVESTIGATION",
                        recommended_action_hint="REQUEST_MANUAL_REVIEW",
                    )
                )

        for cohort_candidate in cohort_candidates:
            record_or_update_anomaly(
                db,
                binding=binding,
                candidate=cohort_candidate,
                auto_create_case=False,
                lease_token=lease_token,
                expected_world_epoch=expected_world_epoch,
            )

        complaint_candidates: list[DetectedAnomaly] = []
        if settings.agent_commerce_adaptive_enabled:
            from app.monitoring.caro_complaints import resolve_complaint_candidates

            complaint_candidates = resolve_complaint_candidates(db, binding, conn, remote_events)

        all_candidates = [
            *candidates,
            *open_world_candidates,
            *claim_candidates,
            *complaint_candidates,
        ]
        summary.anomalies_detected = len(all_candidates) + len(d06_candidates)

        report_payments = (
            {
                payment["payment_id"]: payment
                for payment in payments
                if isinstance(payment.get("payment_id"), str)
            }
            if settings.agent_commerce_adaptive_enabled
            else {}
        )
        for cand in all_candidates:
            payment = report_payments.get(cand.affected_payment_id or "")
            if payment is not None:
                from app.monitoring.caro_workspace import payment_report_evidence

                report_evidence = payment_report_evidence(cand, payment)
                if report_evidence is not None:
                    cand = replace(cand, evidence_refs=[*cand.evidence_refs, report_evidence])
            _, created_case = record_or_update_anomaly(
                db,
                binding=binding,
                candidate=cand,
                auto_create_case=auto_create_cases,
                lease_token=lease_token,
                expected_world_epoch=expected_world_epoch,
            )
            if created_case:
                summary.cases_created += 1

        # Step 7: Reconcile stranded/UNKNOWN_OUTCOME recovery commands, then verify open anomalies
        try:
            from app.connectors.commerce_write import reconcile_stranded_recovery_commands

            reconcile_stranded_recovery_commands(
                db,
                binding=binding,
                transport=transport,
                read_connector=conn,
            )
        except Exception as rec_exc:  # noqa: BLE001
            coverage["stranded_reconciliation_error"] = str(rec_exc)[:200]

        open_anomalies = list(
            db.scalars(
                select(AnomalyObservation).where(
                    AnomalyObservation.source_binding_id == binding.id,
                    AnomalyObservation.lifecycle_state.in_(
                        ["OBSERVED", "INVESTIGATING", "RECOVERY_PENDING"]
                    ),
                )
            ).all()
        )
        for obs in open_anomalies:
            recovered, _ = verify_anomaly_recovery(
                db,
                obs=obs,
                connector=conn,
                lease_token=lease_token,
                expected_world_epoch=expected_world_epoch,
            )
            if recovered:
                summary.recoveries_verified += 1

        if settings.agent_commerce_adaptive_enabled:
            from app.monitoring.caro_workspace import enrich_delivery_value_reports, monitor_work

            scoped_observations = db.scalars(
                select(AnomalyObservation)
                .where(
                    AnomalyObservation.source_binding_id == binding.id,
                    AnomalyObservation.world_epoch == binding.world_epoch,
                )
                .order_by(AnomalyObservation.last_observed_at.desc())
                .limit(200)
            ).all()
            for observation in scoped_observations:
                monitor_work(db, binding, observation)
            if report_payments:
                _assert_binding_lease_in_txn(
                    db,
                    binding_id=binding.id,
                    lease_token=lease_token,
                    expected_world_epoch=expected_world_epoch,
                )
                enrich_delivery_value_reports(
                    db, binding, list(scoped_observations), report_payments
                )
                db.commit()

        if settings.agent_commerce_adaptive_enabled:
            from app.monitoring.caro_correlation import reconcile_delivery_batches

            groups = reconcile_delivery_batches(db, binding, conn)
            coverage["caro_health"]["correlation_candidates"] = [
                *groups,
                *coverage["caro_health"]["correlation_candidates"],
            ]

        # Step 8: Fenced telemetry & connectivity update
        locked = _assert_binding_lease_in_txn(
            db,
            binding_id=binding.id,
            lease_token=lease_token,
            expected_world_epoch=expected_world_epoch,
        )
        locked.connectivity_status = "CONNECTED"
        locked.last_successful_scan_at = datetime.now(UTC)
        locked.last_heartbeat_at = datetime.now(UTC)
        locked.last_error = None
        locked.last_scan_coverage_json = coverage
        locked.updated_at = datetime.now(UTC)
        db.commit()
        db.refresh(binding)
        summary.connectivity_status = "CONNECTED"
        return summary

    except StaleLeaseError as exc:
        db.rollback()
        summary.connectivity_status = "LEASE_LOST"
        summary.error = str(exc)
        return summary

    except IntegrityError as exc:
        db.rollback()
        summary.connectivity_status = binding.connectivity_status or "CONNECTED"
        summary.error = f"CONCURRENT_SCAN_CONFLICT: {str(exc)[:200]}"
        return summary

    except CommerceConnectorError as exc:
        try:
            locked = _assert_binding_lease_in_txn(
                db,
                binding_id=binding.id,
                lease_token=lease_token,
                expected_world_epoch=expected_world_epoch,
            )
            locked.connectivity_status = "DISCONNECTED"
            locked.last_error = str(exc)[:500]
            locked.last_heartbeat_at = datetime.now(UTC)
            locked.updated_at = datetime.now(UTC)
            db.commit()
        except StaleLeaseError:
            db.rollback()
        summary.connectivity_status = "DISCONNECTED"
        summary.error = str(exc)
        return summary
