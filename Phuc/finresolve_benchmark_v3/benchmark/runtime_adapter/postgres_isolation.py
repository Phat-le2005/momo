"""Fail-Closed Disposable PostgreSQL Isolation Guard for Benchmark V3.6.0 (Prompt 18.4 Phase 3).

Hard Safety Invariants:
1. NEVER fallback to the product `DATABASE_URL` environment variable.
2. NEVER permit destructive `TRUNCATE` merely because a database name contains `test`.
3. Require loopback host (`127.0.0.1` / `localhost`), explicit `finresolve_bm_` disposable DB
   name prefix, and a verified `_benchmark_db_ownership` table row matching BOTH
   `owner_tag == "FINRESOLVE_BENCHMARK_DISPOSABLE"` AND the active `run_id`.
4. Fail closed (`UnsafeDatabaseTargetError`) on any production-like database, missing marker,
   or mismatched `run_id`.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import psycopg
from sqlalchemy import text

from ..version import BENCHMARK_VERSION, PRODUCT_TARGET_COMMIT

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_DIR = REPO_ROOT / "FinResolve" / "backend"
OWNERSHIP_TABLE = "_benchmark_db_ownership"
OWNERSHIP_TAG = "FINRESOLVE_BENCHMARK_DISPOSABLE"
BENCHMARK_DB_PREFIX = "finresolve_bm_"
EXPECTED_ALEMBIC_HEAD = "0025_incident_routing"
DEFAULT_ADMIN_PG_URL = "postgresql+psycopg://finresolve@127.0.0.1:5544/postgres"

FORBIDDEN_DB_NAMES = frozenset(
    {
        "",
        "postgres",
        "template0",
        "template1",
        "finresolve",
        "finresolve_prod",
        "finresolve_production",
        "finresolve_staging",
        "finresolve_dev",
        "finresolve_test",
        "prod",
        "production",
        "staging",
        "main",
    }
)

ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

SAFE_TRUNCATE_TABLES = (
    "demo_sessions, cases, evidence, case_events, "
    "action_proposals, approvals, action_executions, verifications, "
    "risk_signals, sim_orders, sim_payments, sim_refunds, "
    "products, warehouses, inventory_levels, order_items, "
    "inventory_reservations, inventory_movements, sim_payment_events, "
    "supervisor_states, supervisor_jobs, challenges, "
    "supervisor_activities, supervisor_workers, "
    "normalized_events, llm_concurrency_leases, "
    "commerce_source_bindings, anomaly_observations, "
    "blind_challenge_runs, recovery_commands, business_observations, "
    "behavioral_baselines, incident_experiences, agent_memory_runs, "
    "gemini_accounts, gemini_limits, gemini_attempts, gemini_billing, "
    "shared_read_attempts, shared_read_consumers, incidents, incident_cases, "
    "agent_tasks"
)


class UnsafeDatabaseTargetError(RuntimeError):
    """Raised when a benchmark operation targets an unverified or non-disposable database."""


def sanitize_db_identifier(run_id: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]", "_", run_id.lower()).strip("_")
    if not cleaned:
        raise UnsafeDatabaseTargetError("EMPTY_RUN_ID_FOR_DISPOSABLE_DB")
    return f"{BENCHMARK_DB_PREFIX}{cleaned}"[:58]


def validate_benchmark_db_url(
    db_url: str | None,
    *,
    expected_run_id: str,
    forbid_env_database_url: bool = True,
) -> dict[str, Any]:
    """Fail-closed static validation of a benchmark PostgreSQL URL before connecting."""
    if not db_url or not str(db_url).strip():
        raise UnsafeDatabaseTargetError(
            "MISSING_BENCHMARK_PG_URL: Refusing to fallback to product DATABASE_URL."
        )
    if forbid_env_database_url:
        prod_env = os.environ.get("FINRESOLVE_PRODUCT_DATABASE_URL")
        if prod_env and prod_env.strip() == db_url.strip():
            raise UnsafeDatabaseTargetError("DATABASE_URL_MATCHES_PRODUCT_ENV")

    parsed = urlparse(db_url)
    if not parsed.scheme.startswith("postgresql"):
        raise UnsafeDatabaseTargetError(f"UNSUPPORTED_DB_SCHEME:{parsed.scheme}")

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_LOOPBACK_HOSTS:
        raise UnsafeDatabaseTargetError(f"NON_LOOPBACK_HOST_FORBIDDEN:{host}")

    dbname = parsed.path.lstrip("/").lower()
    if dbname in FORBIDDEN_DB_NAMES:
        raise UnsafeDatabaseTargetError(
            f"FORBIDDEN_NON_DISPOSABLE_DATABASE:{dbname}"
        )
    if not dbname.startswith(BENCHMARK_DB_PREFIX):
        raise UnsafeDatabaseTargetError(
            f"MISSING_BENCHMARK_DB_PREFIX:{dbname} (must start with {BENCHMARK_DB_PREFIX})"
        )

    expected_db = sanitize_db_identifier(expected_run_id)
    if dbname != expected_db:
        raise UnsafeDatabaseTargetError(
            f"DB_NAME_RUN_ID_MISMATCH:got={dbname},expected={expected_db}"
        )

    return {
        "host": host,
        "port": parsed.port or 5432,
        "user": parsed.username or "finresolve",
        "password": parsed.password,
        "dbname": dbname,
        "redacted_url": f"{host}:{parsed.port or 5432}/{dbname}",
    }


def verify_ownership_marker(engine: Any, *, expected_run_id: str) -> dict[str, Any]:
    """Verify live `_benchmark_db_ownership` table and exact `run_id` + `owner_tag` match."""
    with engine.connect() as conn:
        exists = conn.execute(
            text(
                "SELECT EXISTS ("
                "  SELECT 1 FROM information_schema.tables "
                f"  WHERE table_schema = 'public' AND table_name = '{OWNERSHIP_TABLE}'"
                ");"
            )
        ).scalar_one()
        if not exists:
            raise UnsafeDatabaseTargetError(
                f"MISSING_OWNERSHIP_MARKER_TABLE:{OWNERSHIP_TABLE}"
            )
        rows = conn.execute(
            text(
                f"SELECT run_id, owner_tag, benchmark_version, product_commit "
                f"FROM {OWNERSHIP_TABLE};"
            )
        ).fetchall()
        if len(rows) != 1:
            raise UnsafeDatabaseTargetError(
                f"INVALID_OWNERSHIP_MARKER_ROW_COUNT:{len(rows)}"
            )
        row_run_id, row_tag, row_bm_ver, row_prod_sha = rows[0]
        if row_tag != OWNERSHIP_TAG:
            raise UnsafeDatabaseTargetError(f"OWNERSHIP_TAG_MISMATCH:{row_tag}")
        if row_run_id != expected_run_id:
            raise UnsafeDatabaseTargetError(
                f"OWNERSHIP_RUN_ID_MISMATCH:db={row_run_id},expected={expected_run_id}"
            )
        return {
            "verified": True,
            "run_id": str(row_run_id),
            "owner_tag": str(row_tag),
            "benchmark_version": str(row_bm_ver),
            "product_commit": str(row_prod_sha),
        }


def safe_truncate_benchmark_tables(
    engine: Any,
    *,
    db_url: str,
    expected_run_id: str,
) -> None:
    """Execute TRUNCATE ONLY after verifying static URL rules AND live DB ownership marker."""
    validate_benchmark_db_url(db_url, expected_run_id=expected_run_id)
    verify_ownership_marker(engine, expected_run_id=expected_run_id)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {SAFE_TRUNCATE_TABLES} CASCADE"))


@dataclass
class DisposablePostgresDB:
    run_id: str
    dbname: str
    db_url: str
    admin_url: str
    alembic_revision: str
    postgres_version: str
    redacted_url: str

    def safe_truncate(self, engine: Any) -> None:
        safe_truncate_benchmark_tables(
            engine,
            db_url=self.db_url,
            expected_run_id=self.run_id,
        )

    def drop(self) -> None:
        """Terminate connections and drop ONLY this verified disposable benchmark DB."""
        meta = validate_benchmark_db_url(self.db_url, expected_run_id=self.run_id)
        admin_parsed = urlparse(self.admin_url)
        conn = psycopg.connect(
            host=admin_parsed.hostname or "127.0.0.1",
            port=admin_parsed.port or 5544,
            user=admin_parsed.username or "finresolve",
            password=admin_parsed.password,
            dbname=admin_parsed.path.lstrip("/") or "postgres",
            autocommit=True,
            connect_timeout=5,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = %s AND pid <> pg_backend_pid();",
                    (meta["dbname"],),
                )
                cur.execute(f'DROP DATABASE IF EXISTS "{meta["dbname"]}";')
        finally:
            conn.close()


def create_disposable_benchmark_db(
    *,
    run_id: str,
    admin_url: str | None = None,
) -> DisposablePostgresDB:
    """Create a fresh disposable PostgreSQL database, migrate to Alembic head, and stamp ownership."""
    adm = admin_url or os.environ.get("FINRESOLVE_BENCHMARK_PG_ADMIN_URL") or DEFAULT_ADMIN_PG_URL
    admin_parsed = urlparse(adm)
    host = (admin_parsed.hostname or "127.0.0.1").lower()
    if host not in ALLOWED_LOOPBACK_HOSTS:
        raise UnsafeDatabaseTargetError(f"NON_LOOPBACK_ADMIN_HOST_FORBIDDEN:{host}")
    port = admin_parsed.port or 5544
    user = admin_parsed.username or "finresolve"
    password = admin_parsed.password
    admin_db = admin_parsed.path.lstrip("/") or "postgres"

    dbname = sanitize_db_identifier(run_id)
    auth_part = f"{user}:{password}@" if password else f"{user}@"
    db_url = f"postgresql+psycopg://{auth_part}{host}:{port}/{dbname}"
    meta = validate_benchmark_db_url(db_url, expected_run_id=run_id)

    conn = psycopg.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        dbname=admin_db,
        autocommit=True,
        connect_timeout=5,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT version();")
            pg_ver = str(cur.fetchone()[0])
            cur.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid();",
                (dbname,),
            )
            cur.execute(f'DROP DATABASE IF EXISTS "{dbname}";')
            cur.execute(f'CREATE DATABASE "{dbname}" WITH ENCODING \'UTF8\';')
    finally:
        conn.close()

    # Run Alembic upgrade head against the disposable DB only
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Alembic upgrade head failed on {dbname}: {proc.stderr or proc.stdout}")

    # Stamp ownership marker & verify alembic revision
    bconn = psycopg.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        dbname=dbname,
        autocommit=True,
        connect_timeout=5,
    )
    try:
        with bconn.cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version LIMIT 1;")
            rev = str(cur.fetchone()[0])
            if rev != EXPECTED_ALEMBIC_HEAD:
                raise RuntimeError(
                    f"Unexpected Alembic head on {dbname}: {rev} != {EXPECTED_ALEMBIC_HEAD}"
                )
            cur.execute(
                f"CREATE TABLE {OWNERSHIP_TABLE} ("
                "  run_id TEXT PRIMARY KEY, "
                "  owner_tag TEXT NOT NULL, "
                "  benchmark_version TEXT NOT NULL, "
                "  product_commit TEXT NOT NULL, "
                "  created_at TIMESTAMPTZ NOT NULL"
                ");"
            )
            cur.execute(
                f"INSERT INTO {OWNERSHIP_TABLE} "
                "(run_id, owner_tag, benchmark_version, product_commit, created_at) "
                "VALUES (%s, %s, %s, %s, %s);",
                (run_id, OWNERSHIP_TAG, BENCHMARK_VERSION, PRODUCT_TARGET_COMMIT, datetime.now(UTC)),
            )
    finally:
        bconn.close()

    return DisposablePostgresDB(
        run_id=run_id,
        dbname=dbname,
        db_url=db_url,
        admin_url=adm,
        alembic_revision=rev,
        postgres_version=pg_ver,
        redacted_url=meta["redacted_url"],
    )
