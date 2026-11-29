"""Anonymous, catalog-only policy routes. No session or database dependencies."""

from __future__ import annotations

import hashlib
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core.rate_limit import SlidingWindowRateLimiter
from app.knowledge.policy_demo import SCENARIOS, policy_demo_fixture
from app.knowledge.policy_lookup import _words, lexical_score, lookup_policy
from app.knowledge.public_policy import PublicCatalog, Snapshot, get_public_catalog

router = APIRouter(prefix="/public", tags=["public policy"])
limiter = SlidingWindowRateLimiter()
RecordID = Annotated[str, Path(pattern=r"^[A-Z0-9][A-Z0-9-]{1,79}$")]
Version = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9.-]{1,39}$")]
SourceID = Annotated[str, Path(pattern=r"^[A-Z][0-9]{2}$")]
Revision = Annotated[str | None, Query(pattern=r"^[a-f0-9]{64}$")]


def catalog_dependency() -> PublicCatalog:
    allowed, retry = limiter.check_and_record(bucket_key="public-policy", limit=1200)
    if not allowed:
        raise HTTPException(429, "Public policy catalog is busy", {"Retry-After": str(retry)})
    try:
        return get_public_catalog()
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(503, "Policy snapshot unavailable", {"Retry-After": "60"}) from exc


Catalog = Annotated[PublicCatalog, Depends(catalog_dependency)]


class CatalogFilters(BaseModel, extra="forbid"):
    q: str = Field(default="", max_length=160)
    pack: str = Field(default="", max_length=32)
    topic: str = Field(default="", max_length=60)
    status: str = Field(default="", max_length=60)
    source_type: str = Field(default="", max_length=40)
    snapshot: Snapshot = "active"
    page: int = Field(default=1, ge=1, le=100)
    page_size: int = Field(default=12, ge=1, le=50)


def cached(request: Request, payload: dict[str, Any]) -> Response:
    response = JSONResponse(jsonable_encoder(payload))
    etag = '"' + hashlib.sha256(response.body).hexdigest() + '"'
    headers = {"Cache-Control": "public, max-age=60", "ETag": etag}
    supplied = {
        value.strip().removeprefix("W/")
        for value in request.headers.get("if-none-match", "").split(",")
    }
    if etag in supplied or "*" in supplied:
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    return response


@router.get("/policies/meta")
def meta(request: Request, catalog: Catalog) -> Response:
    return cached(
        request,
        {
            "active": catalog.meta("active"),
            "candidate": catalog.meta("candidate"),
            "review_revision": catalog.review_revision,
            "activation_revision": catalog.activation.revision,
            "candidate_changes": len(
                {row.ref for row in catalog.candidate.records}
                - {row.ref for row in catalog.active.records}
            ),
            "scenarios": SCENARIOS,
        },
    )


@router.get("/policies")
def policies(
    request: Request, catalog: Catalog, filters: Annotated[CatalogFilters, Query()]
) -> Response:
    view = filters.snapshot
    terms = _words(filters.q)
    rows = [
        (lexical_score(row, terms), row)
        for row in catalog.records(view)
        if (not filters.pack or row.pack == filters.pack)
        and (not filters.topic or row.topic == filters.topic)
        and (not filters.status or catalog.reviews[row.ref].review_status == filters.status)
        and (
            not filters.source_type
            or any(
                catalog.snapshot(view).sources[sid].source_type == filters.source_type
                for sid in row.source_ids
            )
        )
    ]
    rows = [entry for entry in rows if not terms or entry[0] > 0]
    rows.sort(key=lambda entry: (-entry[0], entry[1].pack != "MOMO", entry[1].ref))
    start = (filters.page - 1) * filters.page_size
    return cached(
        request,
        {
            "revision": catalog.snapshot(view).revision,
            "review_revision": catalog.review_revision,
            "total": len(rows),
            "page": filters.page,
            "page_size": filters.page_size,
            "items": [catalog.row(view, row) for _, row in rows[start : start + filters.page_size]],
        },
    )


@router.get("/policies/{policy_id}/versions/{version}")
def detail(
    request: Request,
    catalog: Catalog,
    policy_id: RecordID,
    version: Version,
    revision: Revision = None,
    snapshot: Snapshot = "active",
) -> Response:
    if revision and revision != catalog.snapshot(snapshot).revision:
        if revision == catalog.snapshot("active").revision:
            snapshot = "active"
        elif revision == catalog.snapshot("candidate").revision:
            snapshot = "candidate"
        else:
            raise HTTPException(404, "Policy not found")
    record = next(
        (
            row
            for row in catalog.records(snapshot)
            if row.policy_id == policy_id and row.version == version
        ),
        None,
    )
    if record is None:
        raise HTTPException(404, "Policy not found")
    result = catalog.row(snapshot, record, detail=True)
    known = {record.ref}
    versions = []
    for view in ("active", "candidate"):
        for row in catalog.records(view):
            if row.policy_id == policy_id and row.ref not in known:
                versions.append(catalog.row(view, row))
                known.add(row.ref)
    result["history"] = versions
    result["comparison"] = [
        catalog.row(snapshot, item)
        for item in catalog.records(snapshot)
        if record.conflict_group and item.conflict_group == record.conflict_group
    ]
    return cached(request, result)


@router.get("/policy-sources")
def sources(request: Request, catalog: Catalog, snapshot: Snapshot = "active") -> Response:
    return cached(
        request,
        {
            "revision": catalog.snapshot(snapshot).revision,
            "items": [
                catalog.source(snapshot, sid)
                | {"policy_count": sum(sid in row.source_ids for row in catalog.records(snapshot))}
                for sid in catalog.public_sources(snapshot)
            ],
        },
    )


@router.get("/policy-sources/{source_id}")
def source_detail(
    request: Request,
    catalog: Catalog,
    source_id: SourceID,
    snapshot: Snapshot = "active",
) -> Response:
    if source_id not in catalog.public_sources(snapshot):
        raise HTTPException(404, "Source not found")
    return cached(
        request,
        catalog.source(snapshot, source_id)
        | {
            "policies": [
                catalog.row(snapshot, row)
                for row in catalog.records(snapshot)
                if source_id in row.source_ids
            ],
        },
    )


@router.get("/policy-playground/{scenario}")
def playground(
    request: Request,
    catalog: Catalog,
    scenario: Annotated[str, Path(max_length=32, pattern=r"^[a-z0-9-]+$")],
) -> Response:
    if scenario not in SCENARIOS:
        raise HTTPException(404, "Scenario not found")
    context, args = policy_demo_fixture(scenario)
    lookup = lookup_policy(context, args)
    rows = {row.ref: row for row in catalog.records("active")}
    return cached(
        request,
        {
            "scenario": scenario,
            "simulated": True,
            "revision": lookup.revision,
            "activation_revision": lookup.activation_revision,
            "input": {
                "operation": context.operation,
                "profile": context.reference_profile,
                "facts": dict(context.facts),
            },
            "status": lookup.applicability_status,
            "missing_context": lookup.missing_context,
            "recommendation": lookup.recommendation,
            "items": [
                catalog.row("active", rows[hit.ref])
                | {"lane": hit.lane, "missing_context": hit.missing_context}
                for hit in lookup.hits
                if hit.ref in rows
            ],
        },
    )
