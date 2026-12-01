"""Unified Version & Provenance Contract for FinResolve Benchmark V3.5.0."""

from __future__ import annotations

BENCHMARK_VERSION = "v3.5.0"
ORACLE_VERSION = "oracle_v3.5.0"
METRICS_VERSION = "v3.5.0"
TELEMETRY_SCHEMA_VERSION = "span_v1.2.0"
DATASET_VERSION = "finresolve_benchmark_v3.2.0"
PRODUCT_TARGET_COMMIT = "586839979b53616a2b42c1739c81e3c7d5026352"
PRICEBOOK_VERSION = "gemini-ref-2026-12-01"

VERSION_HISTORY = (
    "v2.0 (core_v4 / 600 tasks)",
    "v3.1.0 (128 source-backed tasks)",
    "v3.3.1 (unified engine + ministore E2)",
    "v3.2.0-foundation (3-track AI metrics draft)",
    "v3.4.0 (runtime correctness + component profiling + ablation + load eval)",
    "v3.4.1 (per-request budget admission, physical attempt ledger, structured findings, consistency)",
    "v3.5.0 (AC-01 & EGCR main 5868399 sync, official A/D/E/F arms, real Postgres Supervisor lifecycle, evidence-based readiness, real B1 scheduler AB-01)",
)
