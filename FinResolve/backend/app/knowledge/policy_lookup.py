"""Resolve policy scope before ranking. Results are advice, never execution authority."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.knowledge.policy_registry import (
    Actor,
    Method,
    Operation,
    Platform,
    PolicyRecord,
    Product,
    Provider,
    get_advisory_activation,
    get_registry,
    local_date,
)
from app.knowledge.public_policy import get_public_catalog

Lane = Literal["APPLICABLE", "NEEDS_CONTEXT", "CONFLICT", "REFERENCE_ONLY", "OBSERVATION_ONLY"]

POSITIVE_EVIDENCE = frozenset(
    {
        "signature_valid",
        "amount_match",
        "identity_match",
        "authorized_actor",
        "tokenization_method_confirmed",
        "verified_original_payment",
        "verified_payment",
        "verified_response",
    }
)

SYNONYMS = {
    "tra soat": "truy van query reconciliation",
    "doi soat": "truy van query reconciliation",
    "hoan tien": "refund",
    "doi tra": "return",
    "anh bill": "chung tu receipt",
    "chua xac nhan": "pending ipn",
    "giao dich": "transaction",
    "khuyen mai": "voucher promotion",
    "cashback": "hoan tien voucher promotion",
    "thanh toan": "payment",
    "huy": "cancel",
}


@dataclass(frozen=True)
class PolicyContext:
    """Only constructed from application state or explicitly synthetic fixtures."""

    operation: Operation | None = None
    payment_provider: Provider | None = None
    commerce_platform: Platform | None = None
    product: Product | None = None
    actor: Actor | None = None
    payment_method: Method | None = None
    environment: (
        Literal["LOCAL_MOCK", "VNPAY_SANDBOX", "STRIPE_SANDBOX", "ZALOPAY_SANDBOX"] | None
    ) = None
    reference_profile: Literal["MOMO_SIMULATION", "FINSHOP_DEMO_RETURN"] | None = None
    binding_selector: str | None = None
    query_enabled: bool | None = None
    facts: Mapping[str, Any] = field(default_factory=dict)


class PolicyLookupArgs(BaseModel, extra="forbid"):
    query: str = Field(default="", max_length=320, strict=True)
    topic: str | None = Field(default=None, max_length=40, pattern=r"^[A-Z_]+$")
    top_k: int = Field(default=3, ge=1, le=5, strict=True)
    # Older DEMO_RULES plans sent a category, which is treated as a search hint.
    category: str = Field(default="", max_length=40, strict=True)


class SourceRef(BaseModel):
    source_id: str
    issuer: str
    title: str
    locator: str
    url: str | None
    source_type: str
    verification: str
    supported_claim: str | None = None
    limitations: str | None = None


class PolicyHit(BaseModel):
    ref: str
    policy_id: str
    version: str
    lane: Lane
    pack: str
    validity: str
    observed_as_of: date
    observed_version_labels: tuple[str, ...]
    effective_from: date | None
    effective_to_exclusive: date | None
    temporal_anchor: str
    title: str
    guidance: str
    source_summary: str
    source_refs: list[SourceRef]
    missing_context: list[str]
    conflict_group: str | None
    advisory_only: Literal[True] = True
    public_detail: bool = False


class PolicyLookup(BaseModel):
    revision: str
    activation_revision: str | None = None
    scope: dict[str, str | bool | None]
    applicability_status: str
    hits: list[PolicyHit]
    missing_context: list[str]
    recommendation: str | None = None
    consulted_refs: list[str] = Field(default_factory=list)
    advisory_only: Literal[True] = True


def _words(text: str) -> frozenset[str]:
    normalized = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    normalized = "".join(c for c in normalized if not unicodedata.combining(c))
    terms = re.findall(r"[^\W_]+", normalized)
    phrase = " ".join(terms)
    for key, tags in SYNONYMS.items():
        if f" {key} " in f" {phrase} ":
            terms.extend(tags.split())
    return frozenset(terms)


@lru_cache(maxsize=256)
def _index(ref: str, text: str) -> frozenset[str]:
    return _words(f"{ref} {text}")


def _code_terms(row: PolicyRecord) -> frozenset[str]:
    codes: set[str] = set()
    for key in ("result_codes", "response_codes", "nonfinal_return_code"):
        value = row.parameters.get(key)
        if isinstance(value, tuple):
            codes.update(map(str, value))
        elif value is not None:
            codes.add(str(value))
    return frozenset(codes)


def lexical_score(row: PolicyRecord, query: frozenset[str]) -> int:
    terms = _index(row.ref, " ".join((row.title_vi, *row.keywords_vi_en)))
    exact_code_bonus = 30 if query & _code_terms(row) else 0
    return len(query & terms) * 3 + len(query & _words(row.source_summary_vi)) + exact_code_bonus


def _as_date(value: Any) -> date | None:
    if isinstance(value, (date, datetime)):
        return local_date(value)
    if isinstance(value, str):
        try:
            if len(value) == 10:
                return date.fromisoformat(value)
            return local_date(datetime.fromisoformat(value))
        except ValueError:
            return None
    return None


def _eligible(row: PolicyRecord, context: PolicyContext) -> tuple[Lane, list[str]] | None:
    scope = row.scope
    simulation = (
        context.reference_profile == "MOMO_SIMULATION"
        and context.environment == "LOCAL_MOCK"
        and context.payment_provider == "LOCAL_MOCK"
        and row.pack == "MOMO"
    )
    if context.operation not in scope.operations:
        return None
    if scope.binding_selector and (
        scope.binding_selector != context.binding_selector or context.query_enabled is not False
    ):
        return None
    if scope.reference_profiles and context.reference_profile not in scope.reference_profiles:
        return None
    if scope.environment != "ANY" and scope.environment != context.environment:
        return None
    provider = "MOMO" if simulation else context.payment_provider
    # A known axis must anchor the pack. Names in search text never establish the axis.
    if scope.payment_provider and scope.payment_provider != provider:
        return None
    if scope.commerce_platform and scope.commerce_platform != context.commerce_platform:
        return None
    missing = []
    for axis in ("product", "actor"):
        wanted, actual = getattr(scope, axis), getattr(context, axis)
        if wanted and actual and wanted != actual:
            return None
        if wanted and not actual:
            missing.append(axis)
    if scope.payment_methods and context.payment_method not in scope.payment_methods:
        if context.payment_method is not None:
            return None
        missing.append("payment_method")

    validity = row.validity
    if validity.state == "EXPLICIT_FIXTURE":
        anchor = _as_date(context.facts.get(validity.anchor.lower()))
        if anchor is None:
            missing.append(validity.anchor.lower())
        elif (
            validity.effective_from
            and anchor < validity.effective_from
            or validity.effective_to_exclusive
            and anchor >= validity.effective_to_exclusive
        ):
            return None
    elif validity.state == "VERSION_UNCERTAIN":
        missing.append("verified_policy_version")
    for key in row.required_context:
        value = (
            getattr(context, key, None)
            if key in {"operation", "payment_method"}
            else (context.facts.get(key, getattr(context, key, None)))
        )
        if value is None or isinstance(value, str) and not value.strip():
            missing.append(key)
        elif key in POSITIVE_EVIDENCE and value is not True:
            missing.append(key)
    if row.conflict_group and not set(missing).intersection({"product", "actor", "payment_method"}):
        return "CONFLICT", sorted(set(missing))
    if simulation:
        return "REFERENCE_ONLY", sorted(set(missing))
    if validity.state == "OBSERVATION_ONLY":
        return "OBSERVATION_ONLY", sorted(set(missing))
    if missing:
        return "NEEDS_CONTEXT", sorted(set(missing))
    return "APPLICABLE", []


def lookup_policy(context: PolicyContext, args: PolicyLookupArgs) -> PolicyLookup:
    registry = get_registry()
    activation = get_advisory_activation()
    try:
        public = get_public_catalog()
    except (OSError, ValueError, KeyError):
        # An invalid preview sidecar cannot take the active resolver offline.
        public = None
    query = _words(args.query or args.category)
    # Only a trusted observation supplies a structured code.
    keys = ("result_code", "response_code", "return_code")
    known_codes = {str(context.facts[key]) for key in keys if context.facts.get(key) is not None}
    ranked: list[tuple[int, PolicyRecord, Lane, list[str]]] = []
    for row in registry.records:
        if row.ref in activation.excluded_refs:
            continue
        eligibility = _eligible(row, context)
        if eligibility is None or (
            args.topic and args.topic != row.topic and row.pack != "INTERNAL"
        ):
            continue
        codes = _code_terms(row)
        if codes and known_codes and not codes.intersection(known_codes):
            continue
        score = lexical_score(row, query)
        if codes.intersection(known_codes):
            score += 30
        if row.scope.payment_methods and context.payment_method in row.scope.payment_methods:
            score += 12
        elif row.scope.payment_methods and context.payment_method is None:
            score = max(0, score - 12)
        if row.validity.state == "EXPLICIT_FIXTURE":
            score += 12
        if row.validity.state == "OBSERVATION_ONLY":
            score += 12
        if row.policy_id == "FR-FACT-TRUST" and context.operation == "PAYMENT_VERIFY":
            score += 8
        if row.policy_id == "FR-LATE-PAYMENT" and context.facts.get("order_status") == "CANCELLED":
            score += 12
        if row.conflict_group and eligibility[0] == "CONFLICT":
            score += 12
        if score or not query or row.pack == "INTERNAL":
            ranked.append((score, row, *eligibility))
    ranked.sort(key=lambda entry: (-entry[0], entry[1].policy_id, entry[1].version))
    scoped = [entry for entry in ranked if entry[1].pack != "INTERNAL"][: args.top_k]
    internal = [entry for entry in ranked if entry[1].pack == "INTERNAL"][:2]
    groups = {row.conflict_group for _, row, lane, _ in scoped if lane == "CONFLICT"}
    selected = {row.ref for _, row, _, _ in scoped}
    scoped.extend(
        entry
        for entry in ranked
        if entry[2] == "CONFLICT"
        and entry[1].conflict_group in groups
        and entry[1].ref not in selected
    )
    hits = []
    for _, row, lane, missing in scoped + internal:
        validity = row.validity
        review = (
            public.reviews.get(row.ref)
            if public and public.active.revision == registry.revision
            else None
        )
        citations = {cite.source_id: cite for cite in review.citations} if review else {}
        public_detail = bool(
            review and review.public_visibility_proposed not in {"HIDDEN", "RESTRICTED"}
        )
        hits.append(
            PolicyHit(
                ref=row.ref,
                policy_id=row.policy_id,
                version=row.version,
                lane=lane,
                pack=row.pack,
                validity=validity.state,
                observed_as_of=validity.observed_as_of,
                observed_version_labels=validity.observed_version_labels,
                effective_from=validity.effective_from,
                effective_to_exclusive=validity.effective_to_exclusive,
                temporal_anchor=validity.anchor,
                title=row.title_vi,
                guidance=row.finresolve_guidance_vi,
                source_summary=row.source_summary_vi,
                missing_context=missing,
                conflict_group=row.conflict_group,
                public_detail=public_detail,
                source_refs=[
                    SourceRef(
                        source_id=source.source_id,
                        issuer=source.issuer,
                        title=source.title,
                        locator=citations[source.source_id].locator
                        if source.source_id in citations
                        else source.locator,
                        url=source.public_url,
                        source_type=source.source_type,
                        verification=source.verification,
                        supported_claim=citations[source.source_id].claim_mapping
                        if source.source_id in citations
                        else None,
                        limitations=source.limitations or None,
                    )
                    for source in (registry.sources[ref] for ref in row.source_ids)
                ],
            )
        )

    missing_scope: set[str] = set()
    if context.operation is None:
        missing_scope.add("operation")
    elif context.operation.startswith("PAYMENT") and context.payment_provider is None:
        missing_scope.add("payment_provider")
    # Missing details of lower-ranked comparisons do not invalidate exact guidance.
    lanes = {hit.lane for hit in hits if hit.pack != "INTERNAL"}
    if "CONFLICT" in lanes:
        status = "CONFLICT"
    elif "NEEDS_CONTEXT" in lanes and "APPLICABLE" not in lanes or missing_scope:
        status = "NEEDS_CONTEXT"
    elif "APPLICABLE" in lanes or (not lanes and hits):
        status = "GUIDANCE_ONLY"
    elif lanes:
        status = "REFERENCE_ONLY"
    else:
        status = "NO_MATCH"

    recommendation, consulted, decision_missing = _recommend(context, hits)
    return PolicyLookup(
        revision=registry.revision,
        activation_revision=activation.revision,
        scope={
            "payment_provider": context.payment_provider,
            "commerce_platform": context.commerce_platform,
            "product": context.product,
            "payment_method": context.payment_method,
            "actor": context.actor,
            "operation": context.operation,
            "environment": context.environment,
            "reference_profile": context.reference_profile,
            "query_enabled": context.query_enabled,
        },
        applicability_status=status,
        hits=hits,
        missing_context=sorted(
            missing_scope
            | set(decision_missing)
            | {item for hit in hits for item in hit.missing_context}
        )[:16],
        recommendation=recommendation,
        consulted_refs=consulted,
    )


def _recommend(
    context: PolicyContext, hits: list[PolicyHit]
) -> tuple[str | None, list[str], list[str]]:
    """Small evidence-selection rules. This function has no writer or connector."""
    if conflict := [hit.ref for hit in hits if hit.lane == "CONFLICT"]:
        return "REVIEW_CONFLICT", conflict, ["verified_policy_version"]
    by_id = {hit.policy_id: hit for hit in hits}
    if context.reference_profile == "MOMO_SIMULATION":
        code = context.facts.get("result_code")
        if code == 7002 and (pending := by_id.get("MOMO-PAY-PENDING")):
            return "WAIT_OBSERVATION", [pending.ref], ["final_provider_observation"]
        if code == 9000 and (capture := by_id.get("MOMO-AUTH-CAPTURE")):
            if context.facts.get("auto_capture") is False:
                return "WAIT_CAPTURE_EVIDENCE", [capture.ref], ["capture_confirmation"]
            return "NEEDS_CONTEXT", [capture.ref], ["auto_capture", "flow"]
    if (
        context.payment_provider == "VNPAY"
        and context.query_enabled is False
        and context.facts.get("verified_payment") is not True
        and (ipn := by_id.get("VNPAY-IPN-RETURN") or by_id.get("VNPAY-QUERY-ERROR"))
    ):
        return "REVIEW_SIGNED_IPN", [ipn.ref], ["verified_signed_ipn"]
    versions = [hit for hit in hits if hit.validity == "EXPLICIT_FIXTURE"]
    if versions:
        if len(versions) != 1 or versions[0].lane != "APPLICABLE":
            return "NEEDS_CONTEXT", [], ["order_created_at", "delivered_at", "request_received_at"]
        fixture = versions[0]
        row = next(record for record in get_registry().records if record.ref == fixture.ref)
        order = _as_date(context.facts.get("order_created_at"))
        delivered = _as_date(context.facts.get("delivered_at"))
        requested = _as_date(context.facts.get("request_received_at"))
        if not order or not delivered or not requested or not order <= delivered <= requested:
            return "NEEDS_CONTEXT", [fixture.ref], ["valid_return_chronology"]
        days = row.parameters["return_window_calendar_days"]
        eligible = context.facts.get("eligible_item") is True
        if isinstance(days, int) and eligible and (requested - delivered).days <= days:
            return "WITHIN_SYNTHETIC_WINDOW", [fixture.ref], []
        return "REVIEW_SYNTHETIC_WINDOW", [fixture.ref], []
    return None, [], []
