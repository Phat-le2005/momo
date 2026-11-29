"""Validated, immutable snapshot of advisory policy knowledge."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

DATA = Path(__file__).with_name("policy_data")
VIETNAM = timezone(timedelta(hours=7))
Provider = Literal["LOCAL_MOCK", "MOMO", "VNPAY", "ZALOPAY", "STRIPE"]
Operation = Literal[
    "ACTION_REVIEW",
    "CAPABILITY_REVIEW",
    "COMPLAINT_REVIEW",
    "EVENT_REVIEW",
    "INVENTORY_REVIEW",
    "IPN_ACK",
    "PAYMENT_CANCEL",
    "PAYMENT_CONFIRM",
    "PAYMENT_CREATE",
    "PAYMENT_QUERY",
    "PAYMENT_VERIFY",
    "PRIVACY_REVIEW",
    "PROMOTION_REVIEW",
    "RECONCILIATION",
    "REFUND_QUERY",
    "REFUND_REVIEW",
    "RETRY_DECISION",
    "RETURN_REVIEW",
    "RISK_REVIEW",
]
Platform = Literal["FINSHOP_DEMO", "LAZADA", "SHOPEE", "SHOPIFY", "TIKTOK_SHOP"]
Product = Literal[
    "AIOV2",
    "BNPL",
    "CASHBACK_SHOPPING",
    "DEMO_STANDARD_GOODS",
    "LAZADA_CHECKOUT",
    "PAYMENT_GATEWAY",
    "PAY_2_1_0",
    "V2_CHECKOUT",
    "VN_AFTERSALES",
]
Actor = Literal["SELLER", "WALLET_USER_RELATION"]
Method = Literal["AUTOMATIC_PAYMENT", "DOMESTIC_ATM", "STANDARD_NON_ATM_NON_AUTO"]
Anchor = Literal[
    "AS_OF_REQUEST",
    "COMPLAINT_RECEIVED_AT",
    "FIRST_REQUEST_AT",
    "ORDER_CREATED_AT",
    "REFUND_SUCCESS_NOTICE",
    "RESULT_NOTIFIED_AT",
    "RETURN_REQUEST_RECEIVED_AT",
    "TRANSACTION_AT",
]
SourceType = Literal[
    "API_SPEC",
    "COMMERCE_POLICY",
    "INTERNAL_OBSERVATION",
    "INTERNAL_POLICY",
    "LAW_METADATA",
    "OFFICIAL_FAQ",
    "PUBLIC_USER_TERMS",
    "SYNTHETIC_FIXTURE",
]
Text = Annotated[str, Field(min_length=1, max_length=800)]
HOSTS = frozenset(
    {
        "developers.momo.vn",
        "developers.zalopay.vn",
        "docs.stripe.com",
        "github.com",
        "help.shopee.vn",
        "help.shopify.com",
        "sandbox.vnpayment.vn",
        "seller-vn.tiktok.com",
        "vanban.chinhphu.vn",
        "vanban.org",
        "www.momo.vn",
    }
)


class SnapshotModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PolicyScope(SnapshotModel):
    payment_provider: Provider | None
    commerce_platform: Platform | None
    operations: Annotated[tuple[Operation, ...], Field(min_length=1, max_length=8)]
    actor: Actor | None
    product: Product | None
    payment_methods: tuple[Method, ...]
    reference_profiles: tuple[Literal["FINSHOP_DEMO_RETURN"], ...]
    environment: Literal["ANY", "LOCAL_MOCK", "VNPAY_SANDBOX"]
    binding_selector: Literal["AUTHORIZED_CURRENT_FINSHOP_VNPAY_BINDING_ONLY"] | None = None


class Validity(SnapshotModel):
    state: Literal[
        "DOCUMENTED_SNAPSHOT",
        "VERSION_UNCERTAIN",
        "EXISTING_CONTRACT",
        "EXPLICIT_FIXTURE",
        "OBSERVATION_ONLY",
    ]
    effective_from: date | None
    effective_to_exclusive: date | None
    anchor: Anchor
    observed_as_of: date
    observed_version_labels: tuple[Text, ...] = ()


class PolicyRecord(SnapshotModel):
    policy_id: Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9-]+$", max_length=80)]
    version: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9.-]+$", max_length=40)]
    pack: Literal[
        "MOMO",
        "VNPAY",
        "FINSHOP",
        "ZALOPAY",
        "STRIPE",
        "SHOPIFY",
        "TIKTOK_SHOP",
        "SHOPEE",
        "INTERNAL",
        "FINSHOP_DEMO",
    ]
    topic: Text
    title_vi: Text
    source_ids: Annotated[tuple[Text, ...], Field(min_length=1, max_length=4)]
    source_locator: Text
    scope: PolicyScope
    validity: Validity
    source_summary_vi: Text
    finresolve_guidance_vi: Text
    required_context: Annotated[tuple[Text, ...], Field(max_length=12)]
    parameters: dict[str, bool | int | str | tuple[int | str, ...]]
    conflict_group: Text | None
    keywords_vi_en: Annotated[tuple[Text, ...], Field(max_length=20)]
    enforcement_mode: Literal["ADVISORY"]
    approval_status: Literal["RESEARCH_SEED_NOT_EXECUTION_AUTHORITY"]
    advisory_only: Literal[True]
    language: Literal["vi"]
    record_kind: Literal["RESEARCH_GUIDANCE", "SYNTHETIC_DEMO", "EXISTING_SAFETY_REFERENCE"]
    source_content_sha256: None
    record_sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]

    @property
    def ref(self) -> str:
        return f"{self.policy_id}@{self.version}"


class PolicySource(SnapshotModel):
    source_id: Annotated[str, Field(pattern=r"^[A-Z][0-9]{2}$")]
    title: Text
    url: Text
    issuer: Text
    source_type: SourceType
    locator: Text
    retrieved_as_of: date
    verification: Literal[
        "VERSION_CONFLICT",
        "CONTENT_RETRIEVED",
        "INDEX_CONTENT",
        "REPO_INSPECTED",
        "METADATA_ONLY",
        "DISCOVERY_ONLY",
        "SYNTHETIC",
    ]
    published_or_updated: Text | None
    limitations: Annotated[str, Field(max_length=800)]

    @property
    def public_url(self) -> str | None:
        return self.url if self.url.startswith("https://") else None


class SourceManifest(SnapshotModel):
    as_of: date
    retrieval_method: Text
    source_count: int
    sources: tuple[PolicySource, ...]


@dataclass(frozen=True)
class PolicyRegistry:
    revision: str
    records: tuple[PolicyRecord, ...]
    sources: Mapping[str, PolicySource]


class ActivationManifest(SnapshotModel):
    schema_version: Literal[1]
    snapshot_revision: str
    excluded: dict[str, str]


@dataclass(frozen=True)
class AdvisoryActivation:
    revision: str
    excluded_refs: frozenset[str]


def _canonical(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def load_registry(directory: Path = DATA, *, candidate: bool = False) -> PolicyRegistry:
    manifest_file = "candidate_manifest.json" if candidate else "source_manifest.json"
    seed_file = "candidate_seed.jsonl" if candidate else "policy_seed.jsonl"
    raw_manifest = json.loads((directory / manifest_file).read_text(encoding="utf-8"))
    manifest = SourceManifest.model_validate(raw_manifest)
    sources = {source.source_id: source for source in manifest.sources}
    if len(sources) != len(manifest.sources) or len(sources) != manifest.source_count:
        raise ValueError("Invalid policy source count")
    for source in sources.values():
        url = urlsplit(source.url)
        if source.source_type == "SYNTHETIC_FIXTURE" and source.url == (
            "local:design/DEMO_POLICY_FIXTURES.md"
        ):
            continue
        if (
            url.scheme != "https"
            or url.netloc not in HOSTS
            or url.fragment
            or any(c.isspace() or c == "\\" for c in source.url)
        ):
            raise ValueError(f"Invalid policy source URL for {source.source_id}")

    records: list[PolicyRecord] = []
    keys: set[str] = set()
    lineages: dict[str, list[PolicyRecord]] = defaultdict(list)
    for line in (directory / seed_file).read_text(encoding="utf-8").splitlines():
        raw = json.loads(line)
        record = PolicyRecord.model_validate(raw)
        if raw.get("advisory_only") is not True:
            raise ValueError(f"Policy is not advisory: {record.ref}")
        if record.ref in keys or len(set(record.source_ids)) != len(record.source_ids):
            raise ValueError(f"Duplicate policy or source: {record.ref}")
        if any(
            ref not in sources or sources[ref].source_type == "LAW_METADATA"
            for ref in record.source_ids
        ):
            raise ValueError(f"Invalid decision source for {record.ref}")
        expected = hashlib.sha256(
            _canonical({key: value for key, value in raw.items() if key != "record_sha256"})
        ).hexdigest()
        if expected != record.record_sha256:
            raise ValueError(f"Invalid policy digest for {record.ref}")
        validity = record.validity
        start, end = validity.effective_from, validity.effective_to_exclusive
        fixture = validity.state == "EXPLICIT_FIXTURE"
        if fixture != (start is not None) or end and (not start or start >= end):
            raise ValueError(f"Invalid policy interval for {record.ref}")
        if fixture and (
            record.record_kind != "SYNTHETIC_DEMO"
            or not record.scope.reference_profiles
            or record.scope.environment != "LOCAL_MOCK"
        ):
            raise ValueError(f"Invalid synthetic scope for {record.ref}")
        lineages[record.policy_id].append(record)
        records.append(record)
        keys.add(record.ref)
    if not records:
        raise ValueError("Empty policy registry")
    for versions in lineages.values():
        if len(versions) == 1:
            continue
        ordered = sorted(versions, key=lambda item: item.validity.effective_from or date.min)
        if any(item.validity.state != "EXPLICIT_FIXTURE" for item in ordered):
            raise ValueError(f"Unverified lineage for {ordered[0].policy_id}")
        for previous, current in zip(ordered, ordered[1:], strict=False):
            end = previous.validity.effective_to_exclusive
            if (
                end is None
                or end > (current.validity.effective_from or date.min)
                or previous.scope != current.scope
                or previous.validity.anchor != current.validity.anchor
            ):
                raise ValueError(f"Invalid policy lineage for {current.ref}")
    revision = hashlib.sha256(
        _canonical([raw_manifest, sorted(record.record_sha256 for record in records)])
    ).hexdigest()
    return PolicyRegistry(
        revision=revision, records=tuple(records), sources=MappingProxyType(sources)
    )


@lru_cache(maxsize=1)
def get_registry() -> PolicyRegistry:
    """A process uses one validated snapshot. No dynamic reload or network ingestion."""
    return load_registry()


def load_advisory_activation(directory: Path, registry: PolicyRegistry) -> AdvisoryActivation:
    manifest = ActivationManifest.model_validate_json(
        (directory / "activation_manifest.json").read_text(encoding="utf-8")
    )
    if manifest.snapshot_revision != registry.revision:
        raise ValueError("Advisory activation does not match the policy snapshot")
    corrections = json.loads((directory / "corrections.json").read_text(encoding="utf-8"))
    reviewed_exclusions = {row["old_ref"]: row["old_record_sha256"] for row in corrections}
    if manifest.excluded != reviewed_exclusions:
        raise ValueError("Known corrections must be excluded from advisory retrieval")
    digests = {record.ref: record.record_sha256 for record in registry.records}
    if any(digests.get(ref) != digest for ref, digest in manifest.excluded.items()):
        raise ValueError("Advisory activation contains an unknown or changed record")
    return AdvisoryActivation(
        hashlib.sha256(_canonical(manifest.model_dump())).hexdigest(),
        frozenset(manifest.excluded),
    )


@lru_cache(maxsize=1)
def get_advisory_activation() -> AdvisoryActivation:
    return load_advisory_activation(DATA, get_registry())


def local_date(value: date | datetime | None) -> date | None:
    if isinstance(value, datetime):
        return value.astimezone(VIETNAM).date() if value.tzinfo is not None else None
    return value
