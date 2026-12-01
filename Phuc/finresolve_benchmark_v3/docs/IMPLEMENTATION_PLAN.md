# Implementation Plan — FinResolve Benchmark V3.2 (Agentic AI Evaluation Foundation)

**Branch:** `research/benchmark-v3-2-agentic-ai-evaluation` (branched from `origin/main` @ `2807aec`)  
**Scope:** Strictly inside `Phuc/finresolve_benchmark_v3/`. Zero edits to `FinResolve/`, `MiniStore/`, or `Phuc/finresolve_benchmark_v2/`.

## Ordered Phases

1. **Phase 0 — Source Code Audit (Done):** Audit `FinResolve/backend/app/` and `g7-base/ACCEPTANCE.json`; publish `AI_ARCHITECTURE_AUDIT.md`, `AI_CAPABILITY_INVENTORY.json`, `BENCHMARK_GAP_ANALYSIS.md`, and this plan.
2. **Phase 1 — Benchmark Migration (Done):** Migrate hardened Benchmark V3.3.1 (`fa2fb04`) onto `main` (`2807aec`), fix cross-platform LF SHA-256 normalization and `UnifiedDatasetRegistry` public/private count handling, verify V3 & V2 test suites pass.
3. **Phase 2 — Independent Oracle V3.2 Hardening:** Extend `benchmark/oracle_v3.py` with optional G7 snapshot tables (`agent_tasks`, `supervisor_jobs`, `model_attempts`, `shared_read_receipts`, `verifications`, `evidence`) and typed evidence classification (`missing`, `stale`, `conflicting`, `fabricated`, `unauthorized`). Add mutation & positive-control tests.
4. **Phase 3 — Product Runtime Adapter (`benchmark/runtime_adapter/`):** Implement `ProductRuntimeAdapter` targeting real `main` (`2807aec`) code (`BoundedAgentRuntime`, `IndependentAgentRuntime` for `finance_agent`, `AdaptiveShadowCoordinator` in isolated simulator mode) outputting the standardized 19-field Runtime Result Contract.
5. **Phase 4 & 7 — 3-Track AI Evaluation Metrics (`benchmark/ai_metrics/` + `METRICS_V3_2.md`):** Implement exact formulas for all 27 metrics across Track A (AI Intelligence), Track B (End-to-End System Outcome), and Track C (AI Efficiency), plus `Pass^k` and non-compensatory AI Intelligence Score with weight sensitivity analysis.
6. **Phase 5 — 5 Architecture Baselines (`benchmark/architecture_arms/`):** Implement Arms A–E (`rule_based`, `single_agent`, `single_agent_parallel`, `specialized_multi_agent`, `adaptive_multi_agent_g7`) with fairness enforcement and honest live-model/G7 gating.
7. **Phase 6 & 8 — Coverage Matrix & Reporting Exporter (`benchmark/reporting/`):** Generate `reports/AI_CAPABILITY_COVERAGE_MATRIX.csv` across all 128 V3 tasks and build JSON/CSV/Markdown report exporters.
8. **Phase 9 & 10 — Verification, Stage 2 Dev Smoke & Final Reports:** Run Stage 1 (`pytest` V3 + V2, `ruff`), Stage 2 dev smoke on `main` (`2807aec`) persisting raw artifacts under `artifacts/v32_stage2_dev_smoke/`, report Stage 3 Live AI honestly as `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`, emit all Phase 10 reports, commit cleanly, and push branch.
