"""Unified Version & Provenance Contract for FinResolve Benchmark V3.6.1."""

from __future__ import annotations

BENCHMARK_VERSION = "v3.6.1"
ORACLE_VERSION = "oracle_v3.6.1"
METRICS_VERSION = "v3.6.1"
TELEMETRY_SCHEMA_VERSION = "span_v1.3.1"
DATASET_VERSION = "finresolve_benchmark_v3.2.0"
PRODUCT_TARGET_COMMIT = "4c4abbeb53b308aa594e925a18de1c66316a344e"
PRICEBOOK_VERSION = "gemini-ref-2026-12-02"

VERSION_HISTORY = (
    "v2.0 (core_v4 / 600 tasks)",
    "v3.1.0 (128 source-backed tasks)",
    "v3.3.1 (unified engine + ministore E2)",
    "v3.2.0-foundation (3-track AI metrics draft)",
    "v3.4.0 (runtime correctness + component profiling + ablation + load eval)",
    "v3.4.1 (per-request budget admission, physical attempt ledger, structured findings, consistency)",
    "v3.5.0 (AC-01 & EGCR main 5868399 sync; historical Arm A row invalidated in v3.6.0)",
    "v3.6.0 (VARA main 4c4abbe sync; historical evidence grounding & load verified TPS corrected in v3.6.1)",
    "v3.6.1 (pre-merge hardening: zero DROP-before-ownership, per-connection TRUNCATE identity check, disabled legacy unguarded TRUNCATE, independent TrustedEvidenceRegistry + entailment Oracle, normalized Arm A/D receipts, Oracle-graded load TPS, matched A/D/E/F comparisons, fail-closed LIVE_EXECUTION_NOT_IMPLEMENTED)",
)
