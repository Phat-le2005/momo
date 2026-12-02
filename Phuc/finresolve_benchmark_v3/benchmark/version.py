"""Unified Version & Provenance Contract for FinResolve Benchmark V3.7.4."""

from __future__ import annotations

BENCHMARK_VERSION = "v3.7.6"
ORACLE_VERSION = "oracle_v3.7.6"
METRICS_VERSION = "v3.7.6"
TELEMETRY_SCHEMA_VERSION = "span_v1.4.4"
DATASET_VERSION = "finresolve_benchmark_v3.2.0"
PRODUCT_TARGET_COMMIT = "95c1b2d2ea6f0ecf013c38600367ddeaab94d623"
PRICEBOOK_VERSION = "product-pricebook-2026-12-02"

VERSION_HISTORY = (
    "v2.0 (core_v4 / 600 tasks)",
    "v3.1.0 (128 source-backed tasks)",
    "v3.3.1 (unified engine + ministore E2)",
    "v3.2.0-foundation (3-track AI metrics draft)",
    "v3.4.0 (runtime correctness + component profiling + ablation + load eval)",
    "v3.4.1 (per-request budget admission, physical attempt ledger, structured findings, consistency)",
    "v3.5.0 (AC-01 & EGCR main 5868399 sync; historical Arm A row invalidated in v3.6.0)",
    "v3.6.0 (VARA main 4c4abbe sync; historical evidence grounding & load verified TPS corrected in v3.6.1)",
    "v3.6.1 (pre-merge hardening; superseded by v3.6.2 hotfix for CI python -m pytest, independent runtime receipt extraction, zero hardcoded merge gates, and all live paths fail-closed)",
    "v3.6.2 (final pre-merge hotfix: GitHub CI python -m pytest + PG17, strict receipt-only TrustedEvidenceRegistry + actual Approval/ActionExecution verification, zero hardcoded M01..M12 gates, all benchmark live paths disabled fail-closed)",
    "v3.7.0 (unified 728-task FINRESOLVE_CURRENT_LIVE benchmark: actual V2+V3 task registry, capability matrix, authorized Gemini Free-Tier Live Gateway, quota-aware persistent ledger, SQLite checkpoint/resume, hardened Oracle, comprehensive AI metrics, cross-platform setup & launcher)",
    "v3.7.1 (real PostgreSQL product runtime replacing synthetic adapter, real Gemini response consumed by product reasoning loop, ledger-restored QuotaGuard + model-specific pricebook, M01-M10 telemetry & targeted paired evaluations, CI jsonschema fix)",
    "v3.7.2 (clean-checkout CI temp git fixture, direct lossless PG world seeding + fidelity verification, full pass-through Gemini Live Transport, honest NOT_APPLICABLE diagnosis accuracy, verified model dispatch/consumption, final teammate handoff)",
    "v3.7.3 (final critical hotfix: P0.1 V2/V3 Oracle semantic alignment for verified SYNC & terminal lifecycle, P0.2 DailyQuotaExhaustedError propagation + pre-dispatch reservation + separate countTokens accounting, P0.3 fail-closed dataset fidelity abort before Supervisor/Gemini dispatch)",
    "v3.7.4 (main 93c5238 sync: Alembic head 0026_gemini_manual_project, unified product pricebook, native Dynamic Model Routing & Gemini Gateway integration, verified native lightweight-performance/reliability/shared-reads evidence integration)",
)
