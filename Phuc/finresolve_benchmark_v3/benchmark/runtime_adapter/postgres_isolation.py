"""Fail-Closed Disposable PostgreSQL Isolation Guard for Benchmark V3.6.1 (Prompt 18.5 Phase 1).

Hard Safety Invariants:
1. NEVER fallback to product `DATABASE_URL`.
2. NEVER `DROP DATABASE` or `pg_terminate_backend` on an existing database before verifying
   live ownership (`_benchmark_db_ownership`: `owner_tag`, `run_id`, `ownership_token`, `dbname`).
   In `create_disposable_benchmark_db()`, if the target database already exists -> FAIL CLOSED!
3. Every disposable DB gets a unique collision-resistant name (`finresolve_bm_<run>_<nonce>`)
   and a 32-byte CSPRNG `ownership_token`.
4. `safe_truncate_benchmark_tables()` checks `SELECT current_database()` AND `_benchmark_db_ownership`
   (`run_id`, `ownership_token`, `owner_tag`, `dbname`) on the EXACT SAME connection that executes
   `TRUNCATE` — preventing engine/URL mismatch bypasses!
5. `DisposablePostgresDB.drop()` connects directly to the target database first to verify live
   ownership (`current_database()`, `run_id`, `ownership_token`, `owner_tag`) before terminating
   connections or dropping. If verification fails, database is left untouched and raises
   `UnsafeDatabaseTargetError`.
"""

from __future__ import annotations

import os
import re
import secrets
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
EXPECTED_ALEMBIC_HEAD = "0029_product_workspace"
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
    """Raised when a benchmark operation targets an unverified, existing, or non-disposable DB."""


def sanitize_db_identifier(run_id: str, *, nonce: str | None = None) -> str:
    cleaned = re.sub(r"[^a-z0-9_]", "_", run_id.lower()).strip("_")
    if not cleaned:
        raise UnsafeDatabaseTargetError("EMPTY_RUN_ID_FOR_DISPOSABLE_DB")
    suffix = f"_{nonce.lower()}" if nonce else ""
    base_max = 58 - len(BENCHMARK_DB_PREFIX) - len(suffix)
    return f"{BENCHMARK_DB_PREFIX}{cleaned[:max(1, base_max)]}{suffix}"


def validate_benchmark_db_url(
    db_url: str | None,
    *,
    expected_run_id: str,
    expected_dbname: str | None = None,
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
        raise UnsafeDatabaseTargetError(f"FORBIDDEN_NON_DISPOSABLE_DATABASE:{dbname}")
    if not dbname.startswith(BENCHMARK_DB_PREFIX):
        raise UnsafeDatabaseTargetError(
            f"MISSING_BENCHMARK_DB_PREFIX:{dbname} (must start with {BENCHMARK_DB_PREFIX})"
        )

    if expected_dbname is not None:
        if dbname != expected_dbname.lower():
            raise UnsafeDatabaseTargetError(
                f"DB_NAME_MISMATCH:got={dbname},expected={expected_dbname.lower()}"
            )
    else:
        base_prefix = sanitize_db_identifier(expected_run_id)
        if not (dbname == base_prefix or dbname.startswith(f"{base_prefix}_")):
            raise UnsafeDatabaseTargetError(
                f"DB_NAME_RUN_ID_MISMATCH:got={dbname},expected_prefix={base_prefix}"
            )

    return {
        "host": host,
        "port": parsed.port or 5432,
        "user": parsed.username or "finresolve",
        "password": parsed.password,
        "dbname": dbname,
        "redacted_url": f"{host}:{parsed.port or 5432}/{dbname}",
    }


def _verify_ownership_on_connection(
    conn: Any,
    *,
    expected_dbname: str,
    expected_run_id: str,
    expected_ownership_token: str,
) -> dict[str, Any]:
    """Verify current_database() AND _benchmark_db_ownership on the EXACT live connection."""
    actual_db = str(conn.execute(text("SELECT current_database();")).scalar_one()).lower()
    if actual_db != expected_dbname.lower():
        raise UnsafeDatabaseTargetError(
            f"ENGINE_DB_IDENTITY_MISMATCH:actual={actual_db},expected={expected_dbname.lower()}"
        )
    if actual_db in FORBIDDEN_DB_NAMES or not actual_db.startswith(BENCHMARK_DB_PREFIX):
        raise UnsafeDatabaseTargetError(f"ACTUAL_DB_FORBIDDEN:{actual_db}")

    exists = conn.execute(
        text(
            "SELECT EXISTS ("
            "  SELECT 1 FROM information_schema.tables "
            f"  WHERE table_schema = 'public' AND table_name = '{OWNERSHIP_TABLE}'"
            ");"
        )
    ).scalar_one()
    if not exists:
        raise UnsafeDatabaseTargetError(f"MISSING_OWNERSHIP_MARKER_TABLE:{OWNERSHIP_TABLE}")

    rows = conn.execute(
        text(
            f"SELECT run_id, owner_tag, ownership_token, dbname, benchmark_version, product_commit "
            f"FROM {OWNERSHIP_TABLE};"
        )
    ).fetchall()
    if len(rows) != 1:
        raise UnsafeDatabaseTargetError(f"INVALID_OWNERSHIP_MARKER_ROW_COUNT:{len(rows)}")

    row_run_id, row_tag, row_tok, row_dbname, row_bm_ver, row_prod_sha = rows[0]
    if row_tag != OWNERSHIP_TAG:
        raise UnsafeDatabaseTargetError(f"OWNERSHIP_TAG_MISMATCH:{row_tag}")
    if row_run_id != expected_run_id:
        raise UnsafeDatabaseTargetError(
            f"OWNERSHIP_RUN_ID_MISMATCH:db={row_run_id},expected={expected_run_id}"
        )
    if not secrets.compare_digest(str(row_tok), str(expected_ownership_token)):
        raise UnsafeDatabaseTargetError("OWNERSHIP_TOKEN_MISMATCH")
    if str(row_dbname).lower() != actual_db:
        raise UnsafeDatabaseTargetError(
            f"OWNERSHIP_DBNAME_MISMATCH:marker={row_dbname},actual={actual_db}"
        )

    return {
        "verified": True,
        "dbname": actual_db,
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
    expected_dbname: str,
    expected_ownership_token: str,
    preserve_gateway: bool = False,
) -> None:
    """Execute TRUNCATE ONLY after verifying static URL AND live DB identity/ownership on the SAME connection."""
    validate_benchmark_db_url(
        db_url, expected_run_id=expected_run_id, expected_dbname=expected_dbname
    )
    with engine.begin() as conn:
        _verify_ownership_on_connection(
            conn,
            expected_dbname=expected_dbname,
            expected_run_id=expected_run_id,
            expected_ownership_token=expected_ownership_token,
        )
        tables = SAFE_TRUNCATE_TABLES
        if preserve_gateway:
            preserved = {"gemini_accounts", "gemini_limits", "gemini_attempts", "gemini_billing"}
            tables = ", ".join(name for name in tables.split(", ") if name not in preserved)
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))


@dataclass
class DisposablePostgresDB:
    run_id: str
    dbname: str
    db_url: str
    admin_url: str
    ownership_token: str
    alembic_revision: str
    postgres_version: str
    redacted_url: str

    def safe_truncate(self, engine: Any, *, preserve_gateway: bool = False) -> None:
        safe_truncate_benchmark_tables(
            engine,
            db_url=self.db_url,
            expected_run_id=self.run_id,
            expected_dbname=self.dbname,
            expected_ownership_token=self.ownership_token,
            preserve_gateway=preserve_gateway,
        )

    def _verify_live_target_before_drop(self) -> dict[str, Any]:
        """Connect directly to the target DB to verify live ownership BEFORE terminating/dropping."""
        meta = validate_benchmark_db_url(
            self.db_url, expected_run_id=self.run_id, expected_dbname=self.dbname
        )
        tconn = psycopg.connect(
            host=meta["host"],
            port=meta["port"],
            user=meta["user"],
            password=meta["password"],
            dbname=meta["dbname"],
            autocommit=True,
            connect_timeout=5,
        )
        try:
            with tconn.cursor() as cur:
                cur.execute("SELECT current_database();")
                actual_db = str(cur.fetchone()[0]).lower()
                if actual_db != meta["dbname"]:
                    raise UnsafeDatabaseTargetError(
                        f"DROP_TARGET_DB_MISMATCH:actual={actual_db},expected={meta['dbname']}"
                    )
                cur.execute(
                    "SELECT EXISTS ("
                    "  SELECT 1 FROM information_schema.tables "
                    f"  WHERE table_schema = 'public' AND table_name = '{OWNERSHIP_TABLE}'"
                    ");"
                )
                if not cur.fetchone()[0]:
                    raise UnsafeDatabaseTargetError(
                        f"DROP_REFUSED_MISSING_OWNERSHIP_MARKER:{actual_db}"
                    )
                cur.execute(
                    f"SELECT run_id, owner_tag, ownership_token, dbname FROM {OWNERSHIP_TABLE};"
                )
                rows = cur.fetchall()
                if len(rows) != 1:
                    raise UnsafeDatabaseTargetError(
                        f"DROP_REFUSED_INVALID_MARKER_COUNT:{len(rows)}"
                    )
                r_run, r_tag, r_tok, r_db = rows[0]
                if (
                    r_tag != OWNERSHIP_TAG
                    or r_run != self.run_id
                    or str(r_db).lower() != actual_db
                    or not secrets.compare_digest(str(r_tok), self.ownership_token)
                ):
                    raise UnsafeDatabaseTargetError(
                        f"DROP_REFUSED_OWNERSHIP_MISMATCH:db={actual_db}"
                    )
        finally:
            tconn.close()
        return meta

    def drop(self) -> None:
        """Verify live ownership on target DB FIRST, then terminate connections and drop."""
        meta = self._verify_live_target_before_drop()
        admin_parsed = urlparse(self.admin_url)
        admin_host = (admin_parsed.hostname or "127.0.0.1").lower()
        admin_port = admin_parsed.port or 5544
        if admin_host != meta["host"] or admin_port != meta["port"]:
            raise UnsafeDatabaseTargetError(
                f"ADMIN_TARGET_HOST_PORT_MISMATCH:{admin_host}:{admin_port} != {meta['host']}:{meta['port']}"
            )
        conn = psycopg.connect(
            host=admin_host,
            port=admin_port,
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
                cur.execute(f'DROP DATABASE "{meta["dbname"]}";')
        finally:
            conn.close()


def create_disposable_benchmark_db(
    *,
    run_id: str,
    admin_url: str | None = None,
    explicit_nonce: str | None = None,
    expected_alembic_head: str = EXPECTED_ALEMBIC_HEAD,
    product_commit: str = PRODUCT_TARGET_COMMIT,
) -> DisposablePostgresDB:
    """Create a BRAND-NEW unique disposable PostgreSQL DB; NEVER drops an existing DB!"""
    adm = admin_url or os.environ.get("FINRESOLVE_BENCHMARK_PG_ADMIN_URL") or DEFAULT_ADMIN_PG_URL
    admin_parsed = urlparse(adm)
    host = (admin_parsed.hostname or "127.0.0.1").lower()
    if host not in ALLOWED_LOOPBACK_HOSTS:
        raise UnsafeDatabaseTargetError(f"NON_LOOPBACK_ADMIN_HOST_FORBIDDEN:{host}")
    port = admin_parsed.port or 5544
    user = admin_parsed.username or "finresolve"
    password = admin_parsed.password
    admin_db = admin_parsed.path.lstrip("/") or "postgres"

    nonce = explicit_nonce if explicit_nonce is not None else secrets.token_hex(4)
    dbname = sanitize_db_identifier(run_id, nonce=nonce)
    ownership_token = secrets.token_hex(32)
    auth_part = f"{user}:{password}@" if password else f"{user}@"
    db_url = f"postgresql+psycopg://{auth_part}{host}:{port}/{dbname}"
    meta = validate_benchmark_db_url(db_url, expected_run_id=run_id, expected_dbname=dbname)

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
            # P0 FIX: NEVER DROP DATABASE IF EXISTS! Fail closed if target already exists!
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (dbname,))
            if cur.fetchone() is not None:
                raise UnsafeDatabaseTargetError(
                    f"DATABASE_ALREADY_EXISTS_REFUSING_DROP:{dbname}"
                )
            cur.execute(f'CREATE DATABASE "{dbname}" WITH ENCODING \'UTF8\';')
    finally:
        conn.close()

    # Run Alembic upgrade head against the brand-new disposable DB only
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

    # Stamp ownership marker with CSPRNG ownership_token & verify Alembic head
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
            cur.execute("SELECT version_num FROM alembic_version ORDER BY version_num;")
            revisions = [str(row[0]) for row in cur.fetchall()]
            if revisions != [expected_alembic_head]:
                raise RuntimeError(
                    f"Unexpected Alembic heads on {dbname}: {revisions} != {[expected_alembic_head]}"
                )
            rev = revisions[0]
            cur.execute(
                f"CREATE TABLE {OWNERSHIP_TABLE} ("
                "  run_id TEXT PRIMARY KEY, "
                "  owner_tag TEXT NOT NULL, "
                "  ownership_token TEXT NOT NULL, "
                "  dbname TEXT NOT NULL, "
                "  benchmark_version TEXT NOT NULL, "
                "  product_commit TEXT NOT NULL, "
                "  created_at TIMESTAMPTZ NOT NULL"
                ");"
            )
            cur.execute(
                f"INSERT INTO {OWNERSHIP_TABLE} "
                "(run_id, owner_tag, ownership_token, dbname, benchmark_version, product_commit, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s);",
                (
                    run_id,
                    OWNERSHIP_TAG,
                    ownership_token,
                    dbname,
                    BENCHMARK_VERSION,
                    product_commit,
                    datetime.now(UTC),
                ),
            )
    finally:
        bconn.close()

    return DisposablePostgresDB(
        run_id=run_id,
        dbname=dbname,
        db_url=db_url,
        admin_url=adm,
        ownership_token=ownership_token,
        alembic_revision=expected_alembic_head,
        postgres_version=pg_ver,
        redacted_url=meta["redacted_url"],
    )
