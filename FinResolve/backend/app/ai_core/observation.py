"""Semantic classification shared by the legacy and specialist read paths."""

from enum import StrEnum

from sqlalchemy.orm import Session

from app.ai_core.task_graph import ScopeExpectation, normalize_tool_output
from app.connectors.read_tools import ToolResult
from app.models import CommerceSourceBinding


class ObservationKind(StrEnum):
    OBSERVED_FACT = "OBSERVED_FACT"
    OBSERVED_ABSENCE = "OBSERVED_ABSENCE"
    POLICY_REFERENCE = "POLICY_REFERENCE"
    EXPERIENCE_REFERENCE = "EXPERIENCE_REFERENCE"
    UNKNOWN = "UNKNOWN"
    TOOL_ERROR = "TOOL_ERROR"
    TIMEOUT = "TIMEOUT"


def commerce_scope_expectation(
    db: Session, session_id: str, binding_id: str | None
) -> ScopeExpectation | None:
    if binding_id is None:
        return None
    binding = db.get(CommerceSourceBinding, binding_id, populate_existing=True)
    if (
        binding is None
        or binding.session_id != session_id
        or not binding.is_enabled
        or binding.world_reset_required
        or not binding.merchant_id
        or not binding.commerce_session_id
    ):
        return None
    return ScopeExpectation(
        merchant_id=binding.merchant_id,
        commerce_session_id=binding.commerce_session_id,
        world_epoch=binding.commerce_world_epoch,
        source_binding_id=binding.id,
    )


def classify_observation(
    tool_name: str,
    result: ToolResult,
    *,
    scope: ScopeExpectation | None = None,
    allow_synthetic: bool = False,
    expected_session: str | None = None,
    expected_source: str | None = None,
) -> ObservationKind:
    if result.status == "TIMEOUT":
        return ObservationKind.TIMEOUT
    if result.status == "ERROR" or result.tool_name != tool_name:
        return ObservationKind.TOOL_ERROR
    if tool_name == "get_policy":
        return ObservationKind.POLICY_REFERENCE
    if tool_name == "get_incident_experience":
        return ObservationKind.EXPERIENCE_REFERENCE
    attestation = result.read_scope
    if attestation is None and not allow_synthetic:
        return ObservationKind.UNKNOWN
    if attestation is not None and (
        (expected_session is not None and attestation.session_id != expected_session)
        or (expected_source is not None and attestation.source_system != expected_source)
        or (scope is not None and attestation.source_system != "COMMERCE_HTTP")
    ):
        return ObservationKind.UNKNOWN
    if attestation is not None and attestation.source_system == "COMMERCE_HTTP":
        if (
            expected_session is None
            or scope is None
            or not scope.merchant_id
            or not scope.commerce_session_id
            or scope.world_epoch is None
            or not scope.source_binding_id
            or (
                attestation.merchant_id,
                attestation.commerce_session_id,
                attestation.commerce_world_epoch,
                attestation.source_binding_id,
            )
            != (
                scope.merchant_id,
                scope.commerce_session_id,
                scope.world_epoch,
                scope.source_binding_id,
            )
        ):
            return ObservationKind.UNKNOWN
    refs = normalize_tool_output(tool_name, result, scope=scope)
    # A complete history can include multiple distinct refunds. This blocks
    # resolving one refund ID for a DAG edge, not using the collection as evidence.
    unresolved = refs.field_errors.keys() - (
        {"refund_id"} if tool_name == "get_refund_history" else set()
    )
    if (
        refs.scope_mismatch
        or refs.is_ambiguous
        or refs.requires_identifier
        or refs.truncated
        or unresolved
        or any(
            result.data.get(key) is True
            for key in ("is_ambiguous", "requires_identifier", "truncated", "has_more")
        )
    ):
        return ObservationKind.UNKNOWN
    if result.status == "NOT_FOUND":
        if result.scope_attested and result.data.get("found") is False:
            return ObservationKind.OBSERVED_ABSENCE
        return ObservationKind.UNKNOWN
    if attestation is not None and (
        (tool_name == "get_order" and not refs.order_id)
        or (tool_name == "get_payment_record" and not refs.payment_id)
    ):
        return ObservationKind.UNKNOWN
    if result.data.get("found") is False:
        return ObservationKind.UNKNOWN
    return ObservationKind.OBSERVED_FACT
