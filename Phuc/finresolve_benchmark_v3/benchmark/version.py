"""Unified Version & Provenance Contract for FinResolve Benchmark V3.4.1."""

from __future__ import annotations

BENCHMARK_VERSION = "v3.4.1"
ORACLE_VERSION = "oracle_v3.4.1"
METRICS_VERSION = "v3.4.1"
TELEMETRY_SCHEMA_VERSION = "span_v1.1.0"
DATASET_VERSION = "finresolve_benchmark_v3.2.0"
PRODUCT_TARGET_COMMIT = "2807aeca8aa0449a6cf4c153bf86fffe432f9932"
PRICEBOOK_VERSION = "gemini-ref-2026-12-01"

VERSION_HISTORY = (
    "v2.0 (core_v4 / 600 tasks)",
    "v3.1.0 (128 source-backed tasks)",
    "v3.3.1 (unified engine + ministore E2)",
    "v3.2.0-foundation (3-track AI metrics draft)",
    "v3.4.0 (runtime correctness + component profiling + ablation + load eval)",
    "v3.4.1 (per-request budget admission, physical attempt ledger, structured findings, real component spans, 5-gate ablation, Oracle-graded load eval, artifact consistency & live-pilot readiness)",
)
