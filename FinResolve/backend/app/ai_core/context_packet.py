"""Deterministic, bounded projection of scoped investigation observations."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any, Literal

from app.ai_core.gemini_provider import local_input_bound
from app.ai_core.shared_reads import digest


class ContextPacketOverflowError(ValueError):
    """Required evidence exceeds the configured local context bound."""


@dataclass(frozen=True)
class DecisionObligation:
    predicate: str
    state: Literal["SATISFIED", "MISSING", "AMBIGUOUS", "UNAVAILABLE", "CONFLICT"]
    support_refs: tuple[str, ...] = ()


# Canonical identifiers needed for scoped read tools stay in the packet.
# Provider references and arbitrary remote strings stay in the retained evidence.
_FIELDS = frozenset(
    {
        "id",
        "order_id",
        "payment_id",
        "refund_id",
        "product_id",
        "variant_id",
        "found",
        "status",
        "payment_status",
        "fulfillment_status",
        "version",
        "amount",
        "amount_vnd",
        "amount_minor",
        "grand_total",
        "total_vnd",
        "currency",
        "subtotal",
        "discount",
        "tax",
        "shipping",
        "completed_amount",
        "verified_at",
        "verification_source",
        "payment_authority",
        "authority_class",
        "candidate_count",
        "requires_identifier",
        "is_ambiguous",
        "truncated",
        "remaining_refundable_amount",
        "total_pending_or_unknown",
        "total_completed_refunds",
    }
)
_CONTAINERS = frozenset({"order", "payment", "orders", "candidates", "refunds"})
_ADVISORY = frozenset({"POLICY_REFERENCE", "EXPERIENCE_REFERENCE"})


def _project(raw: dict[str, Any], *, depth: int = 0) -> dict[str, Any]:
    payload = {
        key: value
        for key, value in raw.items()
        if key in _FIELDS and (value is None or type(value) in (int, str, bool))
    }
    if depth > 0:
        return payload
    for key in sorted(_CONTAINERS & raw.keys()):
        value = raw[key]
        if isinstance(value, dict):
            payload[key] = _project(value, depth=1)
        if isinstance(value, list) and all(isinstance(row, dict) for row in value):
            payload[key] = [_project(row, depth=1) for row in value]
    return payload


def packet_fact(
    *,
    evidence_id: str,
    kind: str,
    tool: str,
    source: str,
    observed_at: str,
    payload: dict[str, Any],
    version: int | None = None,
    read_use: str | None = None,
) -> dict[str, Any]:
    return {
        "evidence_id": evidence_id,
        "kind": kind,
        "tool": tool,
        "source": source,
        "observed_at": observed_at,
        "version": version,
        "read_use": read_use,
        "data": {} if kind in _ADVISORY else _project(payload),
    }


def compile_packet(
    facts: Iterable[dict[str, Any]],
    *,
    obligations: tuple[DecisionObligation, ...] = (),
    input_limit: int = 12000,
) -> dict[str, Any]:
    factual: list[dict[str, Any]] = []
    advisory: list[dict[str, Any]] = []
    seen: set[str] = set()
    omitted = 0
    for row in facts:
        if row["evidence_id"] in seen:
            omitted += 1
            continue
        seen.add(row["evidence_id"])
        if row["kind"] in _ADVISORY:
            advisory.append(row)
        else:
            factual.append(row)
    semantic = {
        digest({key: row[key] for key in ("kind", "tool", "source", "data", "version")})
        for row in factual
    }
    packet = {
        "schema_version": 1,
        "material_digest": digest(sorted(semantic)),
        "mandatory_obligations": [asdict(obligation) for obligation in obligations],
        "facts_and_gaps": factual,
        "advisory_refs": advisory,
        "duplicate_refs_omitted": omitted,
    }
    if local_input_bound(packet) > input_limit:
        raise ContextPacketOverflowError("CONTEXT_PACKET_OVERFLOW")
    return packet


def specialist_packet(
    observations: Iterable[Any],
    *,
    obligations: tuple[DecisionObligation, ...] = (),
) -> dict[str, Any]:
    return compile_packet(
        (
            packet_fact(
                evidence_id=obs.evidence_id,
                kind=obs.evidence_kind.value,
                tool=obs.tool_name,
                source=obs.source,
                observed_at=obs.observed_at_iso,
                payload=obs.payload_copy(),
                version=obs.data_version,
                read_use=obs.read_use,
            )
            for obs in observations
        ),
        obligations=obligations,
    )
