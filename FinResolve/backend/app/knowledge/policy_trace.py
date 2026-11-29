"""Project persisted, validated policy observations for an authorized Case."""

from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from app.knowledge.policy_lookup import PolicyLookup
from app.models.cases import CaseEvent


def incident_policy_trace(
    events: Sequence[CaseEvent], *, session_id: str, case_id: str, epoch: int
) -> dict[str, Any] | None:
    scoped = [
        event
        for event in events
        if event.session_id == session_id
        and event.case_id == case_id
        and event.payload_json.get("world_epoch") == epoch
    ]
    plan = next((event for event in scoped if event.type == "AI_PLAN_GENERATED"), None)
    run = plan.payload_json.get("run_id") if plan else None
    if not isinstance(run, str) or not run:
        return None
    rows = [event for event in scoped if event.payload_json.get("run_id") == run]
    read = next(
        (
            event
            for event in rows
            if event.type == "TOOL_READ_COMPLETED"
            and event.payload_json.get("tool_name") == "get_policy"
            and event.payload_json.get("status") == "OK"
        ),
        None,
    )
    if read is None:
        return None
    try:
        lookup = PolicyLookup.model_validate(read.payload_json.get("policy_lookup"))
    except ValidationError:
        return None
    retrieved = {hit.ref for hit in lookup.hits}
    cited: set[str] = set()
    for event in rows:
        refs = event.payload_json.get("cited_policy_refs")
        if event.type == "AI_PLAN_GENERATED" and isinstance(refs, list):
            cited.update(ref for ref in refs if isinstance(ref, str) and ref in retrieved)
    return {"run_id": run, "lookup": lookup.model_dump(mode="json"), "cited": sorted(cited)}
