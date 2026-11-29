"""Curated research projection of the active and candidate policy snapshots."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import BaseModel, ConfigDict

from app.knowledge.policy_registry import (
    DATA,
    AdvisoryActivation,
    PolicyRecord,
    PolicyRegistry,
    _canonical,
    get_registry,
    load_advisory_activation,
    load_registry,
)

Snapshot = Literal["active", "candidate"]
LINK_HOSTS = {
    "MOMO": {"www.momo.vn", "developers.momo.vn"},
    "VNPAY": {"sandbox.vnpayment.vn"},
    "ZALOPAY": {"developers.zalopay.vn"},
    "STRIPE": {"docs.stripe.com"},
    "SHOPIFY": {"help.shopify.com"},
    "SHOPEE": {"help.shopee.vn"},
    "TIKTOK_SHOP": {"seller-vn.tiktok.com"},
    "VN_GOV": {"vanban.chinhphu.vn"},
    "SECONDARY": {"vanban.org"},
}
REDIRECT_PARAMETERS = frozenset(
    {"url", "next", "redirect", "redirect_uri", "return", "returnurl", "continue", "destination"}
)


class CitationReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: str
    url: str | None
    locator: str
    claim_mapping: str
    access: str


class RecordReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    policy_ref: str
    record_sha256: str
    review_date: date
    review_status: Literal[
        "SUPPORTED_SNAPSHOT",
        "SUPPORTED_CONDITIONAL",
        "VERSION_OR_SCOPE_UNRESOLVED",
        "CORRECTION_REQUIRED",
        "CORRECTION_CANDIDATE_PENDING",
        "NEW_CANDIDATE_CONDITIONAL",
        "NEW_CANDIDATE_VERSION_UNRESOLVED",
        "HISTORICAL_OBSERVATION",
        "INDEX_ONLY",
        "SYNTHETIC_FIXTURE_REVIEWED",
        "INTERNAL_REFERENCE_REVIEWED",
    ]
    formal_owner_approval: Literal["PENDING"]
    source_validity: str
    effective_date_verified: bool
    public_visibility_proposed: Literal[
        "PUBLIC_CURATED",
        "PUBLIC_SUMMARY_ONLY",
        "PUBLIC_CORRECTION_NOTICE_ONLY_UNTIL_REVIEW",
        "PUBLIC_CURATED_AFTER_OWNER_REVIEW",
        "RESTRICTED",
        "HIDDEN",
    ]
    citations: tuple[CitationReview, ...]
    finding_vi: str
    conditions_and_next_step_vi: str
    execution_authority: Literal["ADVISORY_ONLY"]
    related_source_checks: tuple[dict[str, str], ...] = ()


class SourceReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: str
    url: str
    title: str
    issuer: str
    access_status: str
    review_date: date
    source_kind: str
    locator: str
    limitations: str
    source_content_sha256: None
    public_link_allowed: bool
    legal_clause_review: str


@dataclass(frozen=True)
class PublicCatalog:
    active: PolicyRegistry
    candidate: PolicyRegistry
    reviews: dict[str, RecordReview]
    source_reviews: dict[str, SourceReview]
    review_revision: str
    corrections: dict[str, str]
    activation: AdvisoryActivation

    def snapshot(self, view: Snapshot) -> PolicyRegistry:
        return self.active if view == "active" else self.candidate

    def records(self, view: Snapshot) -> tuple[PolicyRecord, ...]:
        return tuple(
            record
            for record in self.snapshot(view).records
            if self.reviews[record.ref].public_visibility_proposed not in {"RESTRICTED", "HIDDEN"}
        )

    def source(self, view: Snapshot, source_id: str) -> dict[str, Any]:
        source = self.snapshot(view).sources[source_id]
        review = self.source_reviews[source_id]
        return {
            "source_id": source_id,
            "title": source.title,
            "issuer": source.issuer,
            "source_type": source.source_type,
            "locator": review.locator,
            "url": source.url if review.public_link_allowed else None,
            "observed_as_of": source.retrieved_as_of,
            "reported_version": source.published_or_updated,
            "access_status": review.access_status,
            "limitations": review.limitations or source.limitations,
            "legal_clause_review": review.legal_clause_review,
        }

    def public_sources(self, view: Snapshot) -> tuple[str, ...]:
        # Legal metadata is a separate discovery index. Other sources must support a public row.
        return tuple(
            sorted(
                {sid for record in self.records(view) for sid in record.source_ids}
                | {
                    sid
                    for sid, source in self.snapshot(view).sources.items()
                    if source.source_type == "LAW_METADATA"
                    and self.source_reviews[sid].public_link_allowed
                }
            )
        )

    def row(self, view: Snapshot, record: PolicyRecord, *, detail: bool = False) -> dict[str, Any]:
        review = self.reviews[record.ref]
        notice_only = (
            review.public_visibility_proposed == "PUBLIC_CORRECTION_NOTICE_ONLY_UNTIL_REVIEW"
        )
        summary_only = review.public_visibility_proposed == "PUBLIC_SUMMARY_ONLY"
        advisory_state = (
            "CANDIDATE"
            if view == "candidate"
            else (
                "QUARANTINED" if record.ref in self.activation.excluded_refs else "ACTIVE_ADVISORY"
            )
        )
        sources = [
            {
                **self.source(view, cite.source_id),
                "locator": cite.locator,
                "access_status": cite.access,
                **(
                    {"supported_claim": cite.claim_mapping}
                    if detail and not notice_only and not summary_only
                    else {}
                ),
            }
            for cite in review.citations
        ]
        row = {
            "ref": record.ref,
            "policy_id": record.policy_id,
            "version": record.version,
            "pack": record.pack,
            "topic": record.topic,
            "title": record.title_vi,
            "source_summary": review.finding_vi if notice_only else record.source_summary_vi,
            "review_status": review.review_status,
            "owner_review_state": review.formal_owner_approval,
            "validity": record.validity.state,
            "revision": self.snapshot(view).revision,
            "review_revision": self.review_revision,
            "snapshot": view,
            "advisory_only": True,
            "advisory_state": advisory_state,
            "sources": sources,
            "scope": record.scope.model_dump(exclude={"binding_selector", "reference_profiles"})
            if not summary_only
            else None,
        }
        if detail:
            row.update(
                finresolve_guidance=None
                if notice_only or summary_only
                else record.finresolve_guidance_vi,
                required_context=() if notice_only or summary_only else record.required_context,
                parameters={} if notice_only or summary_only else dict(record.parameters),
                conflict_group=record.conflict_group,
                temporal=record.validity.model_dump(),
                review_date=review.review_date,
                review_finding=review.finding_vi,
                review_limits=review.conditions_and_next_step_vi,
                effective_date_verified=review.effective_date_verified,
            )
        return row

    def meta(self, view: Snapshot) -> dict[str, Any]:
        rows = self.records(view)
        reviews = Counter(self.reviews[row.ref].review_status for row in rows)
        return {
            "revision": self.snapshot(view).revision,
            "records": len(rows),
            "unique_ids": len({row.policy_id for row in rows}),
            "sources": len(self.public_sources(view)),
            "packs": dict(sorted(Counter(row.pack for row in rows).items())),
            "topics": sorted({row.topic for row in rows}),
            "source_types": sorted(
                {self.snapshot(view).sources[sid].source_type for sid in self.public_sources(view)}
            ),
            "review_statuses": dict(sorted(reviews.items())),
            "owner_approved": 0,
            "advisory_records": sum(
                view == "active" and row.ref not in self.activation.excluded_refs for row in rows
            ),
        }


def load_public_catalog(directory: Path, active: PolicyRegistry) -> PublicCatalog:
    candidate = load_registry(directory, candidate=True)
    source_rows = json.loads((directory / "source_reviews.json").read_text(encoding="utf-8"))
    review_rows = [
        json.loads(line)
        for line in (directory / "record_reviews.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    correction_rows = json.loads((directory / "corrections.json").read_text(encoding="utf-8"))
    if not isinstance(source_rows, list) or not isinstance(correction_rows, list):
        raise ValueError("Invalid policy review sidecar")
    reviews = {row.policy_ref: row for row in map(RecordReview.model_validate, review_rows)}
    source_reviews = {row.source_id: row for row in map(SourceReview.model_validate, source_rows)}
    old = {row.ref: row for row in active.records}
    new = {row.ref: row for row in candidate.records}
    if (
        len(reviews) != len(review_rows)
        or reviews.keys() != old.keys() | new.keys()
        or len(source_reviews) != len(source_rows)
        or source_reviews.keys() != active.sources.keys() | candidate.sources.keys()
    ):
        raise ValueError("Invalid public policy review coverage")
    for ref in old.keys() & new.keys():
        if old[ref] != new[ref]:
            raise ValueError("Candidate overwrites an active policy version")
    corrections = {}
    correction_targets = set()
    for change in correction_rows:
        if not isinstance(change, dict) or not isinstance(change.get("patch"), dict):
            raise ValueError("Invalid policy correction patch")
        old_ref, new_ref = change["old_ref"], change["new_ref"]
        before, after = old[old_ref], new[new_ref]
        patch = change["patch"]
        comparison = (
            before.model_dump(mode="json")
            | patch
            | {
                "version": after.version,
                "record_sha256": after.record_sha256,
            }
        )
        if (
            old_ref in new
            or new_ref in old
            or old_ref in corrections
            or new_ref in correction_targets
            or before.policy_id != after.policy_id
            or before.record_sha256 != change["old_record_sha256"]
            or comparison != after.model_dump(mode="json")
        ):
            raise ValueError("Invalid policy correction lineage")
        corrections[old_ref] = new_ref
        correction_targets.add(new_ref)
    if old.keys() - new.keys() != corrections.keys():
        raise ValueError("Candidate removed a policy outside the correction lineage")
    for registry in (active, candidate):
        for sid, source in registry.sources.items():
            source_review = source_reviews[sid]
            if (source.url, source.issuer, source.source_type) != (
                source_review.url,
                source_review.issuer,
                source_review.source_kind,
            ):
                raise ValueError("Public policy source review does not match registry")
            if source_review.public_link_allowed:
                url = urlsplit(source.url)
                if url.netloc not in LINK_HOSTS.get(source.issuer, set()) or any(
                    key.casefold() in REDIRECT_PARAMETERS for key, _ in parse_qsl(url.query)
                ):
                    raise ValueError("Unapproved URL for public policy source")
        for ref, record in {row.ref: row for row in registry.records}.items():
            review = reviews[ref]
            if (
                review.record_sha256 != record.record_sha256
                or review.source_validity != record.validity.state
                or {cite.source_id for cite in review.citations} != set(record.source_ids)
                or len(review.citations) != len(record.source_ids)
            ):
                raise ValueError("Public policy review does not match registry record")
            for cite in review.citations:
                source = registry.sources[cite.source_id]
                if (
                    cite.url != (None if source.source_type == "SYNTHETIC_FIXTURE" else source.url)
                    or not cite.locator.strip()
                    or not cite.claim_mapping.strip()
                ):
                    raise ValueError("Invalid public policy citation")
    revision = hashlib.sha256(_canonical([source_rows, review_rows, correction_rows])).hexdigest()
    activation = load_advisory_activation(directory, active)
    if activation.excluded_refs != {
        row.ref for row in active.records if reviews[row.ref].review_status == "CORRECTION_REQUIRED"
    }:
        raise ValueError("Advisory activation is inconsistent with the correction review")
    return PublicCatalog(
        active, candidate, reviews, source_reviews, revision, corrections, activation
    )


@lru_cache(maxsize=1)
def get_public_catalog() -> PublicCatalog:
    return load_public_catalog(DATA, get_registry())
