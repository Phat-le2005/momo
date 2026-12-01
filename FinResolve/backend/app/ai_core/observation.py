"""Semantic classification shared by the legacy and specialist read paths."""

from enum import StrEnum

from app.ai_core.task_graph import ScopeExpectation, normalize_tool_output
from app.connectors.read_tools import ToolResult


class ObservationKind(StrEnum):
    OBSERVED_FACT = "OBSERVED_FACT"
    OBSERVED_ABSENCE = "OBSERVED_ABSENCE"
    POLICY_REFERENCE = "POLICY_REFERENCE"
    EXPERIENCE_REFERENCE = "EXPERIENCE_REFERENCE"
    UNKNOWN = "UNKNOWN"
    TOOL_ERROR = "TOOL_ERROR"
    TIMEOUT = "TIMEOUT"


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
        scope = scope or ScopeExpectation(
            merchant_id=attestation.merchant_id,
            commerce_session_id=attestation.commerce_session_id,
            world_epoch=attestation.commerce_world_epoch,
            source_binding_id=attestation.source_binding_id,
        )
    refs = normalize_tool_output(tool_name, result, scope=scope)
    if (
        refs.scope_mismatch
        or refs.is_ambiguous
        or refs.requires_identifier
        or refs.truncated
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
