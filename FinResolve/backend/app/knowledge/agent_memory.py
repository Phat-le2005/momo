"""Scoped, typed shared memory and metadata-only correlated JSON logs."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.cases import Case
from app.models.open_world import AgentMemoryRun

logger = logging.getLogger("finresolve.agent_memory")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())


@dataclass(frozen=True)
class MemoryScope:
    session_id: str
    case_id: str
    run_id: str
    world_epoch: int
    execution_mode: str
    agent_id: str = "COORDINATOR"


current_memory_scope: ContextVar[MemoryScope | None] = ContextVar(
    "finresolve_agent_memory_scope", default=None
)


@contextmanager
def memory_trace(scope: MemoryScope, agent_id: str | None = None) -> Iterator[None]:
    token = current_memory_scope.set(replace(scope, agent_id=agent_id) if agent_id else scope)
    try:
        yield
    finally:
        current_memory_scope.reset(token)


def safe_ref(value: object) -> str | None:
    """Allow generated identifiers. Drop arbitrary URLs, free text and user-entered refs."""
    if isinstance(value, str) and re.fullmatch(
        r"(?:CASE|EVD|ORD|PAY|EXP|VER|ANOM|RC|INC|TASK|PROP|RUN|JOB)-[A-Za-z0-9_-]{1,52}",
        value,
    ):
        return value
    return None


def safe_refs(values: list[Any], limit: int = 20) -> list[str]:
    return list(dict.fromkeys(ref for value in values if (ref := safe_ref(value))))[:limit]


_LOG_FIELDS = frozenset(
    (
        "execution_status duration_ms retry_count error_code model_name input_tokens output_tokens "
        "total_tokens memory_operation memory_source memory_version retrieved_count "
        "retrieved_case_ids similarity_scores evidence_refs decision verification_status"
    ).split()
)


def emit_memory_log(
    event: str, *, scope: MemoryScope | None = None, level: int = logging.INFO, **values: Any
) -> None:
    context = scope or current_memory_scope.get()
    if not context:
        return
    fields: dict[str, Any] = dict.fromkeys(_LOG_FIELDS)
    for key, value in values.items():
        if key not in fields:
            continue
        if key in ("evidence_refs", "retrieved_case_ids"):
            value = safe_refs(value) if isinstance(value, list) else []
        elif key == "similarity_scores":
            value = [float(v) for v in value[:10] if isinstance(v, (int, float))]
        elif isinstance(value, str) and not re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,80}", value):
            continue
        elif not isinstance(value, (str, int, float, bool, type(None))):
            continue
        fields[key] = value
    logger.log(
        level,
        "%s",
        json.dumps(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "level": logging.getLevelName(level),
                "event": event,
                "service": "finresolve",
                "trace_id": context.run_id,
                "run_id": context.run_id,
                "case_id": context.case_id,
                "agent_id": context.agent_id,
                "execution_mode": context.execution_mode,
                **fields,
            },
            separators=(",", ":"),
        ),
    )


class RoleCheckpoint(BaseModel):
    """Facts for handoff. Free-form LLM outputs never become shared evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["FINANCE", "OPERATIONS", "RISK", "SUPPORT", "PLANNER"]
    step_number: int = Field(default=0, ge=0, le=300)
    status: Literal["COMPLETED", "FAILED"]
    case_ids: list[str] = Field(default_factory=list, max_length=20)
    evidence_refs: list[str] = Field(default_factory=list, max_length=20)
    read_checks: dict[str, int] = Field(default_factory=dict, max_length=10)
    risk_assessment: Literal["REVIEW", "HOLD", "OBSERVE", "UNKNOWN"] = "UNKNOWN"
    decision: Literal["REVIEW_PER_CASE", "COLLECT_EVIDENCE", "NO_ACTION"] = "REVIEW_PER_CASE"
    explanation_code: Literal["SCOPED_READS_ONLY", "ROLE_FAILED", "PLANNER_STOPPED"]
    duration_ms: float = Field(default=0, ge=0)

    def safe_dict(self) -> dict[str, Any]:
        data = self.model_dump(mode="json")
        data["case_ids"] = safe_refs(self.case_ids)
        data["evidence_refs"] = safe_refs(self.evidence_refs)
        data["read_checks"] = {
            key: n
            for key, n in self.read_checks.items()
            if key in {"OK", "ERROR", "UNKNOWN", "NOT_FOUND", "TIMEOUT", "FORBIDDEN"}
        }
        return data


class MemoryConflictError(RuntimeError):
    """A competing writer or a changed input invalidated this checkpoint."""


def read_memory(db: Session, scope: MemoryScope) -> AgentMemoryRun | None:
    row = db.get(
        AgentMemoryRun, (scope.session_id, scope.case_id, scope.run_id), populate_existing=True
    )
    if row is None or row.world_epoch != scope.world_epoch or row.status == "INVALIDATED":
        return None
    emit_memory_log(
        "MEMORY_READ",
        scope=scope,
        memory_source="SHARED",
        memory_operation="READ",
        memory_version=row.version,
    )
    return row


def initialize_memory(db: Session, scope: MemoryScope, input_revision: str) -> AgentMemoryRun:
    if (
        db.scalar(
            select(Case.id).where(Case.id == scope.case_id, Case.session_id == scope.session_id)
        )
        is None
    ):
        raise MemoryConflictError("CASE_SCOPE_MISMATCH")
    row = read_memory(db, scope)
    if row is None:
        try:
            with db.begin_nested():
                row = AgentMemoryRun(
                    session_id=scope.session_id,
                    case_id=scope.case_id,
                    run_id=scope.run_id,
                    world_epoch=scope.world_epoch,
                    input_revision=input_revision,
                    execution_mode=scope.execution_mode,
                    version=1,
                    status="ACTIVE",
                    entries={},
                )
                db.add(row)
                db.flush()
        except IntegrityError:
            row = read_memory(db, scope)
    if (
        row is None
        or row.input_revision != input_revision
        or row.execution_mode != scope.execution_mode
    ):
        emit_memory_log("MEMORY_CONFLICT", scope=scope, error_code="INPUT_REVISION_CHANGED")
        raise MemoryConflictError("INPUT_REVISION_CHANGED")
    emit_memory_log(
        "CHECKPOINT_RESTORED" if row.entries else "MEMORY_WRITE",
        scope=scope,
        memory_source="SHARED",
        memory_operation="INITIALIZE",
        memory_version=row.version,
    )
    return row


def update_memory(
    db: Session, scope: MemoryScope, expected_version: int, entry: RoleCheckpoint
) -> int:
    row = read_memory(db, scope)
    if row is None or row.version != expected_version or row.status != "ACTIVE":
        emit_memory_log("MEMORY_CONFLICT", scope=scope, memory_version=expected_version)
        raise MemoryConflictError("MEMORY_VERSION_CONFLICT")
    entries = dict(row.entries)
    key = f"{entry.role}:{entry.step_number}" if entry.step_number else entry.role
    if entries.get(key, {}).get("status") == "COMPLETED":
        return row.version
    entries[key] = entry.safe_dict()
    return _write(db, scope, expected_version, entries=entries)


def _write(db: Session, scope: MemoryScope, version: int, **values: Any) -> int:
    new_version = db.scalar(
        update(AgentMemoryRun)
        .where(
            AgentMemoryRun.session_id == scope.session_id,
            AgentMemoryRun.case_id == scope.case_id,
            AgentMemoryRun.run_id == scope.run_id,
            AgentMemoryRun.world_epoch == scope.world_epoch,
            AgentMemoryRun.version == version,
            AgentMemoryRun.status == "ACTIVE",
        )
        .values(**values, version=version + 1, updated_at=datetime.now(UTC))
        .returning(AgentMemoryRun.version)
    )
    if new_version is None:
        emit_memory_log("MEMORY_CONFLICT", scope=scope, memory_version=version)
        raise MemoryConflictError("MEMORY_VERSION_CONFLICT")
    return int(new_version)


def checkpoint_memory(db: Session, scope: MemoryScope, version: int, entry: RoleCheckpoint) -> int:
    updated = update_memory(db, scope, version, entry)
    emit_memory_log(
        "MEMORY_WRITE",
        scope=scope,
        memory_source="SHARED",
        memory_operation="UPDATE",
        memory_version=updated,
        execution_status=entry.status,
    )
    emit_memory_log(
        "CHECKPOINT_SAVED",
        scope=scope,
        memory_source="SHARED",
        memory_operation="UPDATE",
        memory_version=updated,
        execution_status=entry.status,
        evidence_refs=entry.evidence_refs,
    )
    return updated


def finish_memory(db: Session, scope: MemoryScope, version: int) -> int:
    return _write(db, scope, version, status="COMPLETED")


def invalidate_memory(db: Session, scope: MemoryScope, version: int) -> int:
    return _write(db, scope, version, status="INVALIDATED")
