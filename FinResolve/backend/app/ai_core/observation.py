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
    tool_name: str, result: ToolResult, *, scope: ScopeExpectation | None = None
) -> ObservationKind:
    if result.status == "TIMEOUT":
        return ObservationKind.TIMEOUT
    if result.status == "ERROR" or result.tool_name != tool_name:
        return ObservationKind.TOOL_ERROR
    if tool_name == "get_policy":
        return ObservationKind.POLICY_REFERENCE
    if tool_name == "get_incident_experience":
        return ObservationKind.EXPERIENCE_REFERENCE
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
    if result.data.get("found") is False:
        return ObservationKind.UNKNOWN
    return ObservationKind.OBSERVED_FACT
