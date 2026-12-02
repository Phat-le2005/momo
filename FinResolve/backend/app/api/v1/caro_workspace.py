"""Controller-scoped merchant work and imported reconciliation endpoints."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.ai_core.shared_reads import digest
from app.api.v1.experience import _require_active_controller_binding
from app.core.config import SourceMode, get_settings
from app.core.session import get_current_session
from app.db.session import get_db
from app.models import CommerceSourceBinding, DemoSession, MerchantWorkItem, SettlementImport
from app.monitoring.caro_finance import ImportRequest, Movement, compare_batch, parse_import
from app.monitoring.caro_workspace import (
    commerce_impact,
    ensure_work,
    list_work,
    transition,
    work_scope,
)
from app.monitoring.service import build_connector_for_binding
from app.supervisor.service import ensure_supervisor_state

router = APIRouter(prefix="/experience/caro", tags=["merchant-operations"])

Db = Annotated[Session, Depends(get_db)]
Current = Annotated[DemoSession, Depends(get_current_session)]


class Ack(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)


def _binding(db: Session, current: DemoSession, *, lock: bool = False) -> CommerceSourceBinding:
    settings = get_settings()
    if not settings.agent_commerce_adaptive_enabled or settings.source_mode is not SourceMode.MOCK:
        raise HTTPException(404, "CARO_DISABLED")
    state = ensure_supervisor_state(db, current.id)
    binding = _require_active_controller_binding(db, current_session=current, sup_state=state)
    if binding is not None and lock:
        binding = db.get(
            CommerceSourceBinding, binding.id, with_for_update=True, populate_existing=True
        )
    if (
        binding is None
        or not binding.is_enabled
        or binding.world_reset_required
        or binding.world_epoch != state.world_epoch
        or binding.session_id != current.id
    ):
        raise HTTPException(403, "CARO_CONTROLLER_REQUIRED")
    return binding


@router.get("/work")
def work_inbox(db: Db, current: Current, offset: int = Query(0, ge=0, le=10000)) -> dict[str, Any]:
    binding = _binding(db, current)
    return list_work(db, binding, 25, offset)


@router.post("/work/{item_id}/acknowledge")
def acknowledge(item_id: str, body: Ack, db: Db, current: Current) -> dict[str, Any]:
    binding = _binding(db, current, lock=True)
    item = db.scalar(
        select(MerchantWorkItem)
        .where(*work_scope(binding), MerchantWorkItem.id == item_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(404, "WORK_NOT_FOUND")
    if item.state == "OPEN" and item.version == body.expected_version:
        transition(db, item, "ACKNOWLEDGED", current.id)
        result = {"state": item.state, "version": item.version}
        db.commit()
        return result
    if item.state == "ACKNOWLEDGED" and item.version == body.expected_version + 1:
        return {"state": item.state, "version": item.version}
    raise HTTPException(409, "WORK_VERSION_CHANGED")


def _imports(binding: CommerceSourceBinding) -> Select[Any]:
    return select(SettlementImport).where(
        SettlementImport.source_binding_id == binding.id,
        SettlementImport.world_epoch == binding.world_epoch,
    )


def _result(row: SettlementImport) -> dict[str, Any]:
    return {
        "ref": row.statement_ref,
        "batch": row.batch_ref,
        "source_kind": row.source_kind,
        "imported_at": row.created_at,
        **row.document,
    }


@router.get("/settlements")
def statements(db: Db, current: Current) -> dict[str, Any]:
    binding = _binding(db, current)
    rows = list(
        db.scalars(
            _imports(binding)
            .order_by(SettlementImport.created_at.desc(), SettlementImport.id)
            .limit(26)
        )
    )
    return {"items": [_result(row) for row in rows[:25]], "has_more": len(rows) > 25}


@router.post("/settlements")
def import_statement(body: ImportRequest, db: Db, current: Current) -> dict[str, Any]:
    binding = _binding(db, current)
    try:
        rows, content_hash = parse_import(body)
    except (ValueError, csv.Error) as error:
        raise HTTPException(422, "INVALID_SETTLEMENT_CSV") from error
    existing = db.scalar(
        _imports(binding).where(SettlementImport.statement_ref == body.statement_ref)
    )
    if existing:
        if existing.content_hash != content_hash:
            raise HTTPException(409, "STATEMENT_REF_ALREADY_USED")
        return _result(existing)
    batch_filter = SettlementImport.batch_ref == body.batch_ref

    def latest() -> tuple[SettlementImport | None, SettlementImport | None]:
        related = list(
            db.scalars(
                _imports(binding)
                .where(batch_filter)
                .order_by(SettlementImport.created_at.desc(), SettlementImport.id)
                .limit(42)
            )
        )
        provider = next(
            (r for r in related if r.source_kind != "MERCHANT_IMPORTED_BANK_STATEMENT"), None
        )
        bank = next(
            (r for r in related if r.source_kind == "MERCHANT_IMPORTED_BANK_STATEMENT"), None
        )
        return provider, bank

    provider, bank = latest()
    source_bank = body.source_kind == "MERCHANT_IMPORTED_BANK_STATEMENT"
    prior = bank if source_bank else provider
    if (prior.statement_ref if prior else None) != body.replaces:
        raise HTTPException(409, "EXPECTED_PRIOR_STATEMENT_REF")
    pair = (provider.id if provider else None, bank.id if bank else None)
    provider_rows = (
        [Movement.model_validate(x) for x in provider.document["lines"]]
        if source_bank and provider
        else rows
        if not source_bank
        else []
    )
    bank_row = (
        rows[0]
        if source_bank
        else Movement.model_validate(bank.document["lines"][0])
        if bank
        else None
    )
    complete = (
        (provider.document["declared_complete"] if provider else False) and body.declared_complete
        if source_bank
        else body.declared_complete and (bank is None or bank.document["declared_complete"])
    )
    reader = build_connector_for_binding(binding)
    scope = (
        binding.id,
        binding.world_epoch,
        binding.commerce_session_id,
        binding.commerce_world_epoch,
    )
    db.commit()
    verified = (
        compare_batch(provider_rows, bank_row, declared_complete=complete, reader=reader)
        if provider_rows
        else {"status": "UNKNOWN"}
    )
    binding = _binding(db, current, lock=True)
    if (
        binding.id,
        binding.world_epoch,
        binding.commerce_session_id,
        binding.commerce_world_epoch,
    ) != scope:
        raise HTTPException(409, "SOURCE_CHANGED")
    existing = db.scalar(
        _imports(binding).where(SettlementImport.statement_ref == body.statement_ref)
    )
    if existing:
        if existing.content_hash != content_hash:
            raise HTTPException(409, "STATEMENT_REF_ALREADY_USED")
        return _result(existing)
    provider, bank = latest()
    if (provider.id if provider else None, bank.id if bank else None) != pair:
        raise HTTPException(409, "BATCH_UPDATED_RETRY")
    work_id = digest((binding.id, binding.world_epoch, ("SETTLEMENT", body.batch_ref)))
    if verified["status"] != "MATCHED_WITHIN_IMPORTED_SCOPE":
        ensure_work(
            db,
            binding,
            origin=("SETTLEMENT", body.batch_ref),
            kind="FINANCE_REVIEW",
            priority=0,
            target=body.batch_ref,
            details={
                "instruction": "Đối chiếu khoản quyết toán và chứng từ nhận tiền",
                "reason": "SETTLEMENT_REVIEW",
                "source": "MERCHANT_IMPORTED",
                "completion": "MATCHED_WITHIN_IMPORTED_SCOPE",
            },
        )
    work = db.get(MerchantWorkItem, work_id, with_for_update=True)
    if work:
        work.details = {
            **work.details,
            "comparison": verified["status"],
            "statement_ref": body.statement_ref,
        }
        if verified["status"] == "MATCHED_WITHIN_IMPORTED_SCOPE":
            transition(db, work, "DONE", current.id)
        elif work.state == "DONE":
            transition(db, work, "OPEN", current.id)
    imported = SettlementImport(
        id=digest((binding.id, binding.world_epoch, body.statement_ref)),
        source_binding_id=binding.id,
        world_epoch=binding.world_epoch,
        statement_ref=body.statement_ref,
        batch_ref=body.batch_ref,
        source_kind=body.source_kind,
        content_hash=content_hash,
        actor_session=current.id,
        document={
            "period_start": body.period_start.isoformat(),
            "period_end": body.period_end.isoformat(),
            "declared_complete": body.declared_complete,
            "replaces": body.replaces,
            "trust": "SYNTHETIC" if body.source_kind == "SYNTHETIC_FIXTURE" else "IMPORTED",
            "lines": [row.model_dump(mode="json") for row in rows],
            "comparison": verified,
            "work_id": work_id if work else None,
        },
    )
    db.add(imported)
    db.flush()
    result = _result(imported)
    db.commit()
    return result


@router.get("/health")
def business_health(db: Db, current: Current) -> dict[str, Any]:
    binding = _binding(db, current)
    coverage = binding.last_scan_coverage_json or {}
    if binding.last_successful_scan_at is None or binding.connectivity_status != "CONNECTED":
        return {"status": "UNKNOWN", "coverage": "SOURCE_UNAVAILABLE"}
    fresh_for = max(60, get_settings().monitor_reconcile_interval_seconds * 3)
    if datetime.now(UTC) - binding.last_successful_scan_at > timedelta(seconds=fresh_for):
        return {"status": "UNKNOWN", "coverage": "STALE_SCAN"}
    health = coverage.get("caro_health")
    if not isinstance(health, dict):
        return {"status": "UNKNOWN", "coverage": "NOT_SCANNED"}
    return {**health, "impact": commerce_impact(db, binding)}
