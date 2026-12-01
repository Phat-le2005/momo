"""Deterministic, bounded projection of scoped investigation observations."""

import re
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
    state: Literal[
        "SATISFIED", "MISSING", "AMBIGUOUS", "UNAVAILABLE", "CONFLICT", "STALE", "NOT_APPLICABLE"
    ]
    support_refs: tuple[str, ...] = ()
    required_for: Literal["DIAGNOSIS", "ACTION", "BOTH"] = "BOTH"
    blocking: bool = True
    reason_code: str | None = None
    conflict_refs: tuple[str, ...] = ()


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
        "authoritative_success",
        "authority_verified",
        "credential_scope",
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


_IDENTIFIERS = frozenset({"id", "order_id", "payment_id", "refund_id", "product_id", "variant_id"})
_NUMERIC = frozenset(
    {
        "version",
        "amount",
        "amount_vnd",
        "amount_minor",
        "grand_total",
        "total_vnd",
        "subtotal",
        "discount",
        "tax",
        "shipping",
        "completed_amount",
        "candidate_count",
        "remaining_refundable_amount",
        "total_pending_or_unknown",
        "total_completed_refunds",
    }
)
_FLAGS = frozenset(
    {
        "found",
        "requires_identifier",
        "is_ambiguous",
        "truncated",
        "authoritative_success",
        "authority_verified",
    }
)


def _valid_value(key: str, value: object) -> bool:
    if value is None:
        return True
    if key in _NUMERIC:
        return type(value) is int and value >= 0
    if key in _FLAGS:
        return type(value) is bool
    if not isinstance(value, str):
        return False
    if key == "currency":
        return re.fullmatch(r"[A-Z]{3}", value) is not None
    if key == "verified_at":
        return re.fullmatch(r"[0-9T:.+Z-]{10,40}", value) is not None
    if key in _IDENTIFIERS:
        return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value) is not None
    if key == "credential_scope":
        return value in {"OWNED_SANDBOX", "SHARED_SANDBOX"}
    return re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", value) is not None


def _project(raw: dict[str, Any], *, depth: int = 0, attested: bool = False) -> dict[str, Any]:
    payload = {
        key: value for key, value in raw.items() if key in _FIELDS and _valid_value(key, value)
    }
    attested = attested and payload.get("credential_scope") != "SHARED_SANDBOX"
    if not attested:
        for flag in ("authoritative_success", "authority_verified"):
            if flag in payload:
                payload[flag] = False
    if depth > 0:
        return payload
    for key in sorted(_CONTAINERS & raw.keys()):
        value = raw[key]
        if isinstance(value, dict):
            payload[key] = _project(value, depth=1, attested=attested)
        if isinstance(value, list) and all(isinstance(row, dict) for row in value):
            payload[key] = [_project(row, depth=1, attested=attested) for row in value]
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
    scope_attested: bool = False,
) -> dict[str, Any]:
    fresh_authority = (
        kind == "OBSERVED_FACT"
        and scope_attested
        and read_use not in {"CACHE_HIT", "FLIGHT_FOLLOWER"}
    )
    projected = {} if kind in _ADVISORY else _project(payload, attested=fresh_authority)
    return {
        "evidence_id": evidence_id,
        "kind": kind,
        "tool": tool,
        "source": source,
        "observed_at": observed_at,
        "version": version,
        "read_use": read_use,
        "data": projected,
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
        optional = {"TOOL_ERROR", "TIMEOUT", "SKIPPED"}
        required = [row for row in factual if row["kind"] not in optional]
        packet["facts_and_gaps"] = required
        packet["optional_diagnostics_omitted"] = len(factual) - len(required)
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
                scope_attested=obs.scope_attested,
            )
            for obs in observations
        ),
        obligations=obligations,
    )
