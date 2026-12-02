"""Durable SQLite Campaign State Machine & Resume Contract (Prompt 18.6 Phase 6, V3.7.0).

Campaign lifecycle states (Section 18):
  CREATED | PREFLIGHT | READY | RUNNING | PAUSED_QUOTA_EXHAUSTED |
  PAUSED_BY_OPERATOR | PAUSED_PROVIDER_ERROR | COMPLETED | COMPLETED_WITH_BLOCKERS | FAILED

Per-task states (Section 18):
  NOT_RUN | QUEUED | RUNNING | COMPLETED_SCORED | COMPLETED_UNSCORED |
  UNSUPPORTED | BLOCKED | RETRY_PENDING | QUOTA_PAUSED | EXECUTION_ERROR

Resume contract (Section 19):
  Verifies all 9 provenance fields before allowing resume; refuses mismatched configs,
  skips already `COMPLETED_SCORED` tasks (zero duplicates), and never resets budget.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CAMPAIGN_STATES = frozenset(
    {
        "CREATED",
        "PREFLIGHT",
        "READY",
        "RUNNING",
        "PAUSED_QUOTA_EXHAUSTED",
        "PAUSED_BY_OPERATOR",
        "PAUSED_PROVIDER_ERROR",
        "COMPLETED",
        "COMPLETED_WITH_BLOCKERS",
        "FAILED",
    }
)

TASK_STATES = frozenset(
    {
        "NOT_RUN",
        "QUEUED",
        "RUNNING",
        "COMPLETED_SCORED",
        "COMPLETED_UNSCORED",
        "UNSUPPORTED",
        "BLOCKED",
        "RETRY_PENDING",
        "QUOTA_PAUSED",
        "EXECUTION_ERROR",
    }
)


class ResumeConfigurationMismatchError(RuntimeError):
    """Raised when resume provenance contract differs from the stored campaign."""


@dataclass(frozen=True)
class ResumeContract:
    product_sha: str
    benchmark_sha: str
    dataset_hash: str
    model_id: str | None
    runtime_profile_hash: str
    evaluator_version: str
    config_hash: str
    seed: int
    repetitions: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CampaignCheckpointStore:
    """SQLite-backed durable checkpoint store for unified 728-task campaigns."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS campaigns (
                    campaign_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    resume_contract_json TEXT NOT NULL,
                    consumed_requests INTEGER NOT NULL DEFAULT 0,
                    consumed_tokens INTEGER NOT NULL DEFAULT 0,
                    notes TEXT
                );
                CREATE TABLE IF NOT EXISTS campaign_tasks (
                    campaign_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    dataset_id TEXT NOT NULL,
                    split TEXT NOT NULL,
                    suite TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    last_trial_id TEXT,
                    verdict_code TEXT,
                    task_success INTEGER,
                    updated_at TEXT NOT NULL,
                    error_message TEXT,
                    PRIMARY KEY (campaign_id, task_id)
                );
                CREATE TABLE IF NOT EXISTS campaign_trials (
                    campaign_id TEXT NOT NULL,
                    trial_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    repetition_index INTEGER NOT NULL DEFAULT 1,
                    verdict_code TEXT,
                    oracle_scored INTEGER NOT NULL DEFAULT 1,
                    task_success INTEGER,
                    row_json TEXT NOT NULL,
                    verdict_json TEXT,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (campaign_id, trial_id)
                );
                """
            )

    def record_trial_atomic(
        self,
        *,
        campaign_id: str,
        task_id: str,
        trial_id: str,
        repetition_index: int,
        status: str,
        verdict_code: str | None,
        oracle_scored: bool,
        task_success: bool | None,
        row_summary: dict[str, Any],
        verdict_payload: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> None:
        """Atomically persist trial row + update task checkpoint in one SQLite transaction (Prompt 19.1 P1.1)."""
        if status not in TASK_STATES:
            raise ValueError(f"Invalid task status: {status}")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO campaign_trials (
                    campaign_id, trial_id, task_id, repetition_index,
                    verdict_code, oracle_scored, task_success, row_json, verdict_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    campaign_id,
                    trial_id,
                    task_id,
                    int(repetition_index),
                    verdict_code,
                    1 if oracle_scored else 0,
                    None if task_success is None else (1 if task_success else 0),
                    json.dumps(row_summary, ensure_ascii=False),
                    json.dumps(verdict_payload, ensure_ascii=False) if verdict_payload is not None else None,
                    now,
                ),
            )
            conn.execute(
                """
                UPDATE campaign_tasks
                SET status = ?,
                    attempt_count = attempt_count + 1,
                    last_trial_id = ?,
                    verdict_code = ?,
                    task_success = ?,
                    updated_at = ?,
                    error_message = ?
                WHERE campaign_id = ? AND task_id = ?
                """,
                (
                    status,
                    trial_id,
                    verdict_code,
                    None if task_success is None else (1 if task_success else 0),
                    now,
                    error_message,
                    campaign_id,
                    task_id,
                ),
            )

    def export_trials_from_sqlite(self, campaign_id: str) -> list[dict[str, Any]]:
        """Read canonical deduplicated trial rows strictly from SQLite (zero duplicates on resume)."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT row_json FROM campaign_trials
                WHERE campaign_id = ?
                ORDER BY created_at ASC, trial_id ASC
                """,
                (campaign_id,),
            ).fetchall()
        return [json.loads(r["row_json"]) for r in rows]

    def create_campaign(
        self,
        campaign_id: str,
        contract: ResumeContract,
        *,
        status: str = "CREATED",
    ) -> None:
        if status not in CAMPAIGN_STATES:
            raise ValueError(f"Invalid campaign status: {status}")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO campaigns (campaign_id, status, created_at, updated_at, resume_contract_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (campaign_id, status, now, now, json.dumps(contract.to_dict(), sort_keys=True)),
            )

    def update_campaign_status(
        self,
        campaign_id: str,
        status: str,
        *,
        consumed_requests: int | None = None,
        consumed_tokens: int | None = None,
        notes: str | None = None,
    ) -> None:
        if status not in CAMPAIGN_STATES:
            raise ValueError(f"Invalid campaign status: {status}")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT consumed_requests, consumed_tokens FROM campaigns WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchone()
            prev_req = int(row["consumed_requests"]) if row else 0
            prev_tok = int(row["consumed_tokens"]) if row else 0
            # Never reset budget downward on resume
            new_req = max(prev_req, int(consumed_requests)) if consumed_requests is not None else prev_req
            new_tok = max(prev_tok, int(consumed_tokens)) if consumed_tokens is not None else prev_tok
            conn.execute(
                """
                UPDATE campaigns
                SET status = ?, updated_at = ?, consumed_requests = ?, consumed_tokens = ?, notes = COALESCE(?, notes)
                WHERE campaign_id = ?
                """,
                (status, now, new_req, new_tok, notes, campaign_id),
            )

    def get_campaign(self, campaign_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM campaigns WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchone()
            if row is None:
                return None
            d = dict(row)
            d["resume_contract"] = json.loads(d["resume_contract_json"])
            return d

    def verify_resume_contract(self, campaign_id: str, current: ResumeContract) -> dict[str, Any]:
        """Verify all 9 provenance fields before allowing resume (Section 19)."""
        existing = self.get_campaign(campaign_id)
        if existing is None:
            raise ResumeConfigurationMismatchError(f"CAMPAIGN_NOT_FOUND:{campaign_id}")
        stored = existing["resume_contract"]
        cur_dict = current.to_dict()
        mismatches: list[str] = []
        for k, v in cur_dict.items():
            if stored.get(k) != v:
                mismatches.append(f"{k}: stored={stored.get(k)!r} != current={v!r}")
        if mismatches:
            raise ResumeConfigurationMismatchError(
                f"RESUME_CONTRACT_MISMATCH({campaign_id}): {'; '.join(mismatches)}"
            )
        return existing

    def register_task(
        self,
        *,
        campaign_id: str,
        task_id: str,
        dataset_id: str,
        split: str,
        suite: str,
        status: str = "NOT_RUN",
    ) -> None:
        if status not in TASK_STATES:
            raise ValueError(f"Invalid task status: {status}")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO campaign_tasks
                    (campaign_id, task_id, dataset_id, split, suite, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (campaign_id, task_id, dataset_id, split, suite, status, now),
            )

    def update_task(
        self,
        *,
        campaign_id: str,
        task_id: str,
        status: str,
        increment_attempt: bool = False,
        trial_id: str | None = None,
        verdict_code: str | None = None,
        task_success: bool | None = None,
        error_message: str | None = None,
    ) -> None:
        if status not in TASK_STATES:
            raise ValueError(f"Invalid task status: {status}")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT attempt_count FROM campaign_tasks WHERE campaign_id = ? AND task_id = ?",
                (campaign_id, task_id),
            ).fetchone()
            attempts = (int(row["attempt_count"]) if row else 0) + (1 if increment_attempt else 0)
            ts_int = None if task_success is None else (1 if task_success else 0)
            conn.execute(
                """
                UPDATE campaign_tasks
                SET status = ?, attempt_count = ?, last_trial_id = COALESCE(?, last_trial_id),
                    verdict_code = COALESCE(?, verdict_code),
                    task_success = COALESCE(?, task_success),
                    updated_at = ?, error_message = ?
                WHERE campaign_id = ? AND task_id = ?
                """,
                (status, attempts, trial_id, verdict_code, ts_int, now, error_message, campaign_id, task_id),
            )

    def get_task_status(self, campaign_id: str, task_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status FROM campaign_tasks WHERE campaign_id = ? AND task_id = ?",
                (campaign_id, task_id),
            ).fetchone()
            return str(row["status"]) if row else None

    def get_status_counts(self, campaign_id: str) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) as cnt FROM campaign_tasks WHERE campaign_id = ? GROUP BY status",
                (campaign_id,),
            ).fetchall()
            return {str(r["status"]): int(r["cnt"]) for r in rows}

    def list_resumable_task_ids(self, campaign_id: str) -> list[str]:
        """Return tasks that should run on resume (excludes COMPLETED_SCORED, UNSUPPORTED, BLOCKED)."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT task_id FROM campaign_tasks
                WHERE campaign_id = ?
                  AND status IN ('NOT_RUN', 'QUEUED', 'RUNNING', 'RETRY_PENDING', 'QUOTA_PAUSED')
                ORDER BY task_id
                """,
                (campaign_id,),
            ).fetchall()
            return [str(r["task_id"]) for r in rows]
