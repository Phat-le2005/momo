# Benchmark Gap Analysis: V3.1/V3.3.1 vs. V3.2 Agentic AI Evaluation

**Reference Codebase:** `origin/main` @ `2807aeca8aa0449a6cf4c153bf86fffe432f9932`  
**Prior Benchmark Baseline:** `Phuc/finresolve_benchmark_v3` (V3.3.1, commit `fa2fb048ea27e9d3e9440c1f299d80226e05c026`)

## 1. What V3.3.1 Already Solves Well (Preserved Intact)
- 128 source-backed tasks across 64 root groups, 125 executable worlds, 28 verified public sources, zero split leakage, JSON Schema `Draft202012Validator`.
- Hardened Independent Oracle (`benchmark/oracle_v3.py`): v2 SHA-256 approval digest verification, payment authenticity, per-payment refund cap, independent per-invariant safety checks, cross-tenant read audit, and `execution_mode`-aware recovery evaluation.
- Unified V2 (600) + V3 (128) read-only dataset registry (`benchmark/engine/datasets.py`) and comparability guard (`benchmark/engine/comparison.py`).
- Real MiniStore E2 production detector integration (`benchmark/adapters/ministore.py`).

## 2. Critical Gaps Addressed in Benchmark V3.2

| Gap ID | Gap in V3.3.1 | Impact on Evaluating Adaptive Multi-Agent AI | V3.2 Resolution |
|---|---|---|---|
| **GAP-01** | No separation of **AI Intelligence (Track A)** vs **End-to-End Outcome (Track B)** vs **AI Efficiency (Track C)** | Deterministic policy/executor success masks whether the *AI reasoning* actually diagnosed root causes, avoided hallucinated evidence, or routed correctly. | `benchmark/ai_metrics/calculator.py` + `METRICS_V3_2.md` implementing all 27 metrics across Tracks A/B/C + `Pass^k` + non-compensatory AI Intelligence Score with sensitivity analysis. |
| **GAP-02** | Oracle snapshot schema did not declare optional G7 runtime tables (`agent_tasks`, `supervisor_jobs`, `model_attempts`, `shared_read_receipts`, `verifications`, `evidence`) or typed evidence defect classes (`missing`, `stale`, `conflicting`, `fabricated`, `unauthorized`) | Cannot verify G7 coordinator state persistence or diagnose *why* evidence grounding failed. | Extend `benchmark/oracle_v3.py` with optional G7 snapshot completeness & structured evidence classification without breaking V3.3.1 backward compatibility. |
| **GAP-03** | No Product Runtime Adapter targeting `origin/main` (`2807aec`) G7 runtime (`BoundedAgentRuntime` + `AdaptiveShadowCoordinator` + `IndependentAgentRuntime`) with unified 19-field Runtime Result Contract | `BASE-12` in `ACCEPTANCE.json` explicitly flags *"A V3 runtime/snapshot adapter and its paired development acceptance remain open."* | Build `benchmark/runtime_adapter/product_adapter.py` emitting the complete 19-field contract against real `main` (`2807aec`) code. |
| **GAP-04** | Architecture Registry lacked the 5 standardized research arms (`A: rule_based`, `B: single_agent`, `C: single_agent_parallel`, `D: specialized_multi_agent`, `E: adaptive_multi_agent_g7`) with honest capability/live-model gating | Cannot fairly compare Rule-Based vs Single-Agent vs Parallel vs Specialized vs Adaptive G7 on identical tasks/worlds/Oracle. | Build `benchmark/architecture_arms/arms.py` defining Arms A–E with fairness lock (`dataset_sha256`, `oracle_version`, `approval_policy`, `budget_caps`) and honest `READY` / `PARTIAL` / `BLOCKED_ARCHITECTURE` / `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED` statuses. |
| **GAP-05** | No per-task AI capability coverage matrix (`128 x Track A capabilities`) and no paper-ready JSON/CSV/Markdown reporting exporter | Hard to inspect which suites test replanning, delegation, stale evidence rejection, or abstention, or to export ablation tables. | Generate `reports/AI_CAPABILITY_COVERAGE_MATRIX.csv` and build `benchmark/reporting/exporter.py`. |
