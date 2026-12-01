"""Unified Version & Provenance Contract for FinResolve Benchmark V3.4.0.

Reconciles historical versions cleanly:
- Benchmark V2 Financial Core: `core_v4 / protocol2.2` (600 tasks, preserved intact)
- Benchmark V3.1 -> V3.3.1: Source-backed expansion (128 tasks) + Unified Engine + MiniStore E2
- Benchmark V3.2 (Prompt 18.0): Agentic AI 3-track foundation on `origin/main` (2807aec)
- Benchmark V3.4.0 (Prompt 18.1): Runtime correctness, component profiling, cost/latency attribution,
  ablation framework, G7 lifecycle integration, and load evaluation.
"""

from __future__ import annotations

BENCHMARK_VERSION = "v3.4.0"
ORACLE_VERSION = "oracle_v3.4.0"
METRICS_VERSION = "v3.4.0"
TELEMETRY_SCHEMA_VERSION = "span_v1.0.0"
DATASET_VERSION = "finresolve_benchmark_v3.2.0"
PRODUCT_TARGET_COMMIT = "2807aeca8aa0449a6cf4c153bf86fffe432f9932"
PRICEBOOK_VERSION = "gemini-ref-2026-12-01"

VERSION_HISTORY = (
    "v2.0 (core_v4 / 600 tasks)",
    "v3.1.0 (128 source-backed tasks)",
    "v3.3.1 (unified engine + ministore E2)",
    "v3.2.0-foundation (3-track AI metrics draft)",
    "v3.4.0 (runtime correctness + component profiling + ablation + load eval)",
)
