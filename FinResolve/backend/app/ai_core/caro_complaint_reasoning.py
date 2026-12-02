"""Read-only residual diagnosis for an authorized set of ambiguous Commerce candidates."""

import json
import time
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_core.commerce_investigation import commerce_enabled
from app.ai_core.gemini_gateway import GEMINI_TASK, ManagedGeminiAdapter
from app.ai_core.gemini_types import GatewayError, GeminiTask
from app.ai_core.model_adapter import get_model_adapter
from app.ai_core.observation import (
    ObservationKind,
    classify_observation,
    commerce_scope_expectation,
)
from app.ai_core.schemas import ReadTaskSpec
from app.ai_core.shared_reads import SharedReadAdmission, SharedReadScope, digest
from app.ai_core.task_graph import validate_read_task_graph
from app.ai_core.task_scheduler import ReadTaskScheduler
from app.ai_core.telemetry import assert_execution_fencing_in_txn, get_execution_context
from app.connectors.commerce import CommerceConnectorError
from app.connectors.read_tools import ReadScopeAttestation, ToolResult
from app.core.config import get_settings
from app.db.session import get_engine
from app.models import AnomalyObservation, Case, CaseEvent, CommerceSourceBinding
from app.monitoring.service import build_connector_for_binding


class ComplaintDelta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    revision: str
    facet: Literal["FULFILLMENT", "REFUND_EXPOSURE"]


TOOLS = {
    "FULFILLMENT": ("get_order", "order_id"),
    "REFUND_EXPOSURE": ("get_refund_history", "payment_id"),
}


def investigate_candidates(
    db: Session, case_id: str, complaint_id: str, run_id: str, *, transport: Any = None
) -> tuple[str, bool]:
    context = get_execution_context()
    if not commerce_enabled() or context is None:
        return "COMPLAINT_WAIT_INFORMATION", False
    case = db.get(Case, case_id)
    if (
        case is None
        or case.session_id != context.session_id
        or case.source_system != "COMMERCE_HTTP"
    ):
        return "COMPLAINT_SCOPE_CHANGED", False
    binding = db.get(CommerceSourceBinding, case.source_binding_id)
    if (
        binding is None
        or binding.session_id != case.session_id
        or not binding.is_enabled
        or binding.world_reset_required
        or binding.world_epoch != context.world_epoch
    ):
        return "COMPLAINT_SCOPE_CHANGED", False
    observation = db.scalar(
        select(AnomalyObservation).where(
            AnomalyObservation.linked_case_id == case_id,
            AnomalyObservation.source_binding_id == binding.id,
            AnomalyObservation.world_epoch == binding.world_epoch,
            AnomalyObservation.detector_code == "CARO_CANDIDATES",
        )
    )
    if (
        observation is None
        or observation.affected_entities_json.get("complaint_candidate_scope") != complaint_id
    ):
        return "COMPLAINT_SCOPE_CHANGED", False
    connector = build_connector_for_binding(binding, transport=transport)
    try:
        source = connector.get_complaint_candidates(complaint_id)["data"]
    except CommerceConnectorError:
        return "COMPLAINT_WAIT_INFORMATION", False
    if (
        not connector.has_service_credential
        or source.get("identity") != "AMBIGUOUS"
        or source.get("coverage") != "COMPLETE"
        or not 2 <= len(source.get("candidates", [])) <= 4
        or observation.fingerprint != f"CARO-AMBIGUOUS:{complaint_id}:{source.get('revision')}"
    ):
        return "COMPLAINT_SCOPE_CHANGED", False
    candidates = source["candidates"]
    if any(
        not isinstance(row, dict)
        or not all(isinstance(row.get(key), str) for key in ("order_id", "payment_id"))
        for row in candidates
    ):
        return "COMPLAINT_SCOPE_CHANGED", False
    revision = digest((source["revision"], candidates))
    adapter = get_model_adapter()
    if not isinstance(adapter, ManagedGeminiAdapter):
        return "COMPLAINT_WAIT_INFORMATION", False
    binding_id, merchant, commerce_session, epoch = (
        binding.id,
        binding.merchant_id,
        binding.commerce_session_id,
        binding.commerce_world_epoch,
    )
    # No complaint text, payment identifiers, OCR text or credentials enter the model wire payload.
    token = GEMINI_TASK.set((GeminiTask.ROLE_SELECTION, 1))
    try:
        invoked = adapter.generate_structured_json(
            "Choose one read-only diagnostic facet for an unresolved payment-or-order complaint. "
            "FULFILLMENT can reveal differing order states. REFUND_EXPOSURE can reveal "
            "different refund evidence. Neither facet can select the customer's transaction. "
            "Return JSON with only revision and facet.",
            json.dumps(
                {"revision": revision, "candidate_count": len(candidates), "facets": sorted(TOOLS)}
            ),
            timeout_seconds=8,
            max_retries_override=0,
            allow_fallback=False,
        )
        delta = ComplaintDelta.model_validate(invoked.data)
    except (GatewayError, ValueError):
        return "COMPLAINT_WAIT_INFORMATION", True
    finally:
        GEMINI_TASK.reset(token)
    if delta.revision != revision:
        return "COMPLAINT_SCOPE_CHANGED", True
    tool_name, field = TOOLS[delta.facet]
    ids = sorted({row[field] for row in candidates})
    graph = validate_read_task_graph(
        [
            ReadTaskSpec(task_id=f"read-{index}", tool_name=tool_name, args={field: target})
            for index, target in enumerate(ids)
        ],
        source_system="COMMERCE_HTTP",
    )
    scope = SharedReadScope(
        session_id=context.session_id,
        case_id=case_id,
        world_epoch=context.world_epoch,
        run_id=run_id,
        grants=frozenset({tool_name}),
        source_system="COMMERCE_HTTP",
        source_binding_id=binding_id,
        merchant_id=merchant,
        commerce_session_id=commerce_session,
    )
    attestation = ReadScopeAttestation(
        session_id=context.session_id,
        source_system="COMMERCE_HTTP",
        source_binding_id=binding_id,
        merchant_id=merchant,
        commerce_session_id=commerce_session,
        commerce_world_epoch=epoch,
    )

    def read(name: str, args: dict[str, Any]) -> ToolResult:
        if name != tool_name or set(args) != {field} or args[field] not in ids:
            raise PermissionError("COMPLAINT_READ_OUTSIDE_CANDIDATES")
        target = args[field]
        if field == "order_id":
            envelope = connector.get_order(target)
            status = envelope["data"].get("status")
            fact = (
                {"order_status": status}
                if status
                in {
                    "PENDING_PAYMENT",
                    "CONFIRMED",
                    "PROCESSING",
                    "SHIPPED",
                    "DELIVERED",
                    "CANCELLED",
                    "REFUNDED",
                }
                else {}
            )
        else:
            envelope = connector.get_payment_refunds(target)
            data = envelope["data"]
            if not isinstance(data, list):
                raise PermissionError("COMPLAINT_REFUND_RESPONSE_INVALID")
            fact = {"refund_records_present": bool(data)}
        if not fact:
            raise PermissionError("COMPLAINT_READ_INCOMPLETE")
        result = ToolResult(
            tool_name=name,
            status="OK",
            source="MINI_STORE_COMMERCE_HTTP",
            source_ref=envelope["endpoint"],
            source_mode="COMMERCE_HTTP",
            observed_at=datetime.fromisoformat(envelope["observed_at"]),
            data={
                field: target,
                "found": True,
                "source_revision": revision,
                **fact,
                "source_binding_id": binding_id,
                "merchant_id": merchant,
                "commerce_session_id": commerce_session,
                "world_epoch": epoch,
            },
        )
        result._scope = attestation
        return result

    scheduler = ReadTaskScheduler(
        session_id=context.session_id,
        case_id=case_id,
        source_system="COMMERCE_HTTP",
        source_binding_id=binding_id,
        tool_executor_factory=lambda: read,
        shared_admission=SharedReadAdmission(
            get_engine(),
            scope,
            logical_limit=get_settings().agent_max_total_read_tools,
            fresh_only=True,
        ),
    )
    batch = scheduler.execute_graph(
        graph, deadline_monotonic=time.monotonic() + 10, check_guard=context.check_guard
    )
    expectation = commerce_scope_expectation(db, context.session_id, binding_id)
    knowledge = [
        {"receipt": outcome.tool_result.shared_attempt_id, "facts": outcome.tool_result.data}
        for outcome in batch.task_outcomes
        if outcome.tool_result
        and outcome.tool_result.status == "OK"
        and outcome.tool_result.shared_attempt_id
        and classify_observation(
            tool_name,
            outcome.tool_result,
            scope=expectation,
            expected_session=context.session_id,
            expected_source="COMMERCE_HTTP",
        )
        == ObservationKind.OBSERVED_FACT
    ]
    try:
        latest = connector.get_complaint_candidates(complaint_id)["data"]
    except CommerceConnectorError:
        return "COMPLAINT_WAIT_INFORMATION", True
    if (
        latest.get("identity") != "AMBIGUOUS"
        or digest((latest.get("revision"), latest.get("candidates"))) != revision
    ):
        return "COMPLAINT_SCOPE_CHANGED", True
    assert_execution_fencing_in_txn(db, session_id=context.session_id)
    case = db.get(Case, case_id, with_for_update=True, populate_existing=True)
    if case is None or case.state not in {"NEW", "INVESTIGATING", "WAITING_EVIDENCE"}:
        db.rollback()
        return "COMPLAINT_SCOPE_CHANGED", True
    if case.state != "WAITING_EVIDENCE":
        case.state = "WAITING_EVIDENCE"
        case.version += 1
    db.add(
        CaseEvent(
            id=digest((case_id, run_id)),
            case_id=case_id,
            session_id=context.session_id,
            type="CARO_COMPLAINT_DIAGNOSIS",
            payload_json={
                "kind": "READ_ONLY",
                "outcome": "WAIT_INFORMATION",
                "facet": delta.facet,
                "revision": revision,
                "batch": batch.batch_id,
                "knowledge": knowledge,
                "model_usage": invoked.total_tokens,
            },
        )
    )
    db.commit()
    return "COMPLAINT_WAIT_INFORMATION", True
