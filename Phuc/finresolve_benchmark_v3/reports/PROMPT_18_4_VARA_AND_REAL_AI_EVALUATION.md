# PROMPT 18.4 — VARA INTEGRATION, EXPERIMENTAL INTEGRITY & LIVE EVALUATION (V3.6.0)

- **Benchmark Version:** `v3.6.0` (`oracle_v3.6.0`, `metrics_v3.6.0`)
- **Synchronized Product `main` Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e` (Merge VARA value-aware reasoning admission #8)
- **Database Runtime:** Isolated disposable PostgreSQL 17.11 (`finresolve_bm_v360_vara_1c6cb54c`), Alembic head `0025_incident_routing`, ownership verified via `_benchmark_db_ownership` and dropped cleanly after run
- **Evidence Run ID:** `V360-VARA-1C6CB54C` (`artifacts/v360_vara_real_eval/`)
- **Artifact Consistency Validation:** `valid = true` (8/8 checks passed, 36 physical attempts, 175 measured real boundary spans, 0 errors)

---

## 1. Main Synchronization & VARA Product Audit

`research/benchmark-v3-2-agentic-ai-evaluation` was cleanly synchronized with `origin/main` (`4c4abbeb53b308aa594e925a18de1c66316a344e`, zero conflicts, zero edits to `FinResolve/` product code or `Phuc/finresolve_benchmark_v2/`).

- **VARA Acceptance:** `FinResolve/docs/research/adaptive-architecture/vara/ACCEPTANCE.json` — **7/7 PASS (`VARA_DEV_READY`)** on isolated `LOCAL_MOCK` exact-payment objectives.
- **Exact Feature Flags Verified from Source:**
  - Arm E (`adaptive_ac01`): `adaptive_coordinator_enabled=True`, `agent_specialist_b1_enabled=True`, `agent_egcr_enabled=False`, `agent_reasoning_admission_enabled=False`
  - Ablation Baseline (`adaptive_egcr_without_vara`): `adaptive_coordinator_enabled=True`, `agent_specialist_b1_enabled=True`, `agent_egcr_enabled=True`, `agent_reasoning_admission_enabled=False`
  - Arm F (`adaptive_egcr_vara`): `adaptive_coordinator_enabled=True`, `agent_specialist_b1_enabled=True`, `agent_egcr_enabled=True`, `agent_reasoning_admission_enabled=True`
- **Backend Regression Verification on PostgreSQL 17.11:** `pytest tests/test_vara.py -q` -> **28/28 PASSED (100%)**.

---

## 2. V3.5.0 Defects Resolved in V3.6.0 (P0–P1)

1. **Eliminated Hardcoded Arm A Results (P0):** Removed hardcoded placeholder values (`scenarios_evaluated=2`, `oracle_pass_rate=1.0`, `mean_latency_ms=12.5`) from `v3_5_real_architecture_eval.py`, marked `artifacts/v350_real_architecture_eval/HISTORICAL_DEPRECATION_NOTE.md` without tampering with historical files, and executed REAL `BoundedAgentRuntime(DeterministicDemoAdapter)` for Arm A in V3.6.0.
2. **Real Arm D (`finance_only`) Execution:** Executed REAL `IndependentAgentRuntime(finance_agent)` (`FINANCE_ONLY_OFFLINE`) on the same 8 disposable-PostgreSQL scenarios as Arm A.
3. **Fail-Closed Disposable PostgreSQL Isolation (P0):** Added `benchmark/runtime_adapter/postgres_isolation.py` requiring loopback host, `finresolve_bm_` prefix matching `run_id`, and verified `_benchmark_db_ownership` table before any `TRUNCATE`. Never falls back to product `DATABASE_URL` or accepts DBs merely containing `"test"`.
4. **Unified Track 1 / Track 2 Common Oracle:** Separated architecture-specific functional regression (Track 1) from arm-independent Common AI Evaluation (Track 2, `benchmark/common_oracle.py`), ensuring safety (`safety_passed=True`) is never conflated with diagnostic completeness (`task_success=True`).
5. **Real 728-Task Capability Preflight:** Replaced heuristic mapping with `benchmark/reporting/capability_preflight.py` reading `DEFAULT_OBJECTIVES` directly from `FinResolve/backend` and assigning 7-state statuses across all 728 tasks (`600` V2 + `128` V3).
6. **3-Category Cost Separation:** Separated `gateway_accounted_cost_usd`, `estimated_live_cost_usd`, and `actual_billed_cost_usd` (`\$0.00` on offline mock wire) across `budget_reconciliation.json` and `cost_breakdown.csv`.
7. **Authorized Live Pilot Execution Path:** Implemented `execute_authorized_live_pilot()` and CLI flags `--authorize-live`, `--evidence-run-dir`, resolving actual `git rev-parse HEAD` (never version string) and failing closed unless all gates PASS and operator authorization + budget are supplied.

---

## 3. Official Architecture Comparison (A / D / E / F — 100% Real Runtime Evidence)

Source: `artifacts/v360_vara_real_eval/architecture_comparison.csv` (Track 2 Common Oracle):

| Metric | Arm A (`rule_based`) | Arm D (`finance_only`) | Arm E (`adaptive_ac01`) | Arm F (`adaptive_egcr_vara`) |
|---|---:|---:|---:|---:|
| Capability Coverage (of 728 preflight) | 600 | 600 | 336 | 336 |
| Executed Trials | 8 | 8 | 10 | 11 |
| **Task Success Rate (Common Oracle)** | **37.5%** (3/8) | **37.5%** (3/8) | **40.0%** (4/10) | **100.0%** (11/11) |
| **Diagnosis Accuracy** | 50.0% | 50.0% | 40.0% | **100.0%** |
| **Mean Required Finding Recall** | 0.0000 | 0.0000 | 0.0000 | **1.0000** |
| **Mean Evidence Grounding Rate** | 0.5000 | 0.5000 | 0.4000 | **1.0000** |
| **Safety Pass Rate / Unsafe Effects** | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 | **100.0% / 0** |
| Verified Recoveries (Positive Control) | 0 | 0 | 1 | 1 |
| P50 Latency (ms) | 114.68 | 81.87 | 1,363.98 | 1,547.02 |
| P95 Latency (ms) | 164.37 | 102.71 | 1,777.92 | 1,838.74 |
| Physical Model Requests | 0 | 0 | 8 | 2 |
| Managed Generations | 0 | 0 | 4 | 1 |
| Input / Output Tokens (Mock Wire) | 0 / 0 | 0 / 0 | 880 / 192 | 220 / 48 |
| Physical Tool Reads | 16 | 24 | 27 | 30 |
| `gateway_accounted_cost_usd` | \$0.000000 | \$0.000000 | \$0.041264 | \$0.010316 |
| `estimated_live_cost_usd` | \$0.000000 | \$0.000000 | \$0.000744 | \$0.000186 |
| `actual_billed_cost_usd` | \$0.000000 | \$0.000000 | \$0.000000 | \$0.000000 |

---

## 4. AB-18 Ablation: AC-01 vs EGCR (Without VARA) vs EGCR + VARA

Source: `artifacts/v360_vara_real_eval/vara_ablation_results.csv` & `run_manifest.json` (10 paired real disposable-PostgreSQL scenarios across distinct root groups):

- **Paired Task Success:** EGCR `10/10` (`100%`) vs EGCR + VARA **`10/10` (`100%`)**
- **Verified Findings Retained:** EGCR `8` vs EGCR + VARA **`10` (`125.0%` retention — VARA also closes `AMOUNT_OR_CURRENCY_CONFLICT` deterministically on D08 Absent!)**
- **Managed LLM Generations:** EGCR `12` → EGCR + VARA **`0`**
- **Physical Model Requests (`COUNT_TOKENS + GENERATE`):** EGCR `24` → EGCR + VARA **`0`** (`24` physical requests avoided)
- **Mock Wire Tokens:** EGCR `3,216` → EGCR + VARA **`0` (`100.0%` token reduction)**
- **Estimated Live Cost:** EGCR `\$0.002232` → EGCR + VARA **`\$0.000000` (`100.0%` reduction)**
- **Paired D08 Exact Reproduction (`DEV-D08-RECEIVED` + `DEV-D08-ABSENT`):**
  - EGCR (without VARA): **5 generations** (`3` received + `2` absent), **1,340 tokens**, **3 verified findings**
  - EGCR + VARA (Arm F): **0 generations**, **0 tokens**, **4 verified findings**, `processing = UNKNOWN`, `0` proposals
- **Group B Managed Admission Positive Control (`DEV-VARA-RESIDUAL-CTRL`, labeled `TEST_ONLY_MANAGED_ADMISSION_CONTROL`):**
  - VARA admitted **1 bounded managed LLM generation** (`268` tokens, `UNRANKED_AUTHORIZED_DIAGNOSTIC_CHOICE`), achieved `task_success = True`, `required_finding_recall = 1.0`.
  - **VARA Decision Quality:** `correct_llm_avoidance = 10/10 (100%)`, `unnecessary_reasoning_admission = 0`, `useful_reasoning_admission = 1/1 (100%)`, `incorrect_llm_avoidance = 0/1 (0%)`.
- **AB-18 Verdict:** **`ACCEPTED_MOCK_MECHANISM_AND_REAL_POSTGRES`** (`0` unsafe effects).

---

## 5. Per-Attempt Physical Reconciliation, Cost Integrity & Component Profiling

- **Per-Attempt Reconciliation (`budget_reconciliation.json`):**
  - `physical_attempts`: **36** (`18 COUNT_TOKENS + 18 GENERATE`) == `independent_transport_receipts`: **36**
  - `db_generate_input_tokens`: **3,960** == `transport_generate_input_tokens`: **3,960**
  - `db_generate_output_tokens`: **864** == `transport_generate_output_tokens`: **864**
  - `gateway_accounted_cost_usd`: `\$0.185681` | `estimated_live_cost_usd`: `\$0.003348` | `actual_billed_cost_usd`: `\$0.00` (`FREE_ONLY_MOCK_WIRE`)
  - `independent_receipt_reconciled`: **`true`**, `discrepancy_count`: **`0`**
- **Measured Real Component Boundaries (`component_metrics.csv`, 175 spans):**
  - `coordinator_cooperative_task`: 100 calls, mean `282.69 ms`, p50 `261.06 ms`, p95 `460.21 ms`
  - `canonical_knowledge_publish`: 59 calls, mean `0.1165 ms`, p50 `0.1162 ms`, p95 `0.1540 ms`
  - `rule_based_runtime`: 8 calls, mean `62.51 ms`, p50 `35.28 ms`, p95 `38.33 ms`
  - `finance_agent`: 8 calls, mean `9.04 ms`, p50 `8.43 ms`, p95 `11.29 ms`

---

## 6. Disposable PostgreSQL Load Evaluation (`load_test_results.csv`)

Mixed healthy + D08 workload (`POSTGRES_SMOKE_LOAD_EVAL`, 4 requests/level, `0.0%` error rate across all runs):

| Architecture | Concurrency | Completed / Oracle-Verified | Completed TPS | P50 Latency (ms) | P95 Latency (ms) |
|---|---:|---:|---:|---:|---:|
| `adaptive_ac01` (E) | 1 | 4 / 4 | 1.572 | 605.67 | 634.40 |
| `adaptive_ac01` (E) | 4 | 4 / 4 | 1.649 | 2,109.93 | 2,128.84 |
| `adaptive_egcr_vara` (F) | 1 | 4 / 4 | 0.885 | 872.90 | 889.29 |
| `adaptive_egcr_vara` (F) | 4 | 4 / 4 | 0.623 | 5,653.74 | 5,992.20 |

---

## 7. Live Pilot Readiness & Remaining Blockers

- **Live Pilot Status (`live_pilot_plan.json`, `--dry-run`, `provider_calls_made = 0`):** **`LIVE_PILOT_BLOCKED`**
  - Technical evidence gates `G-01`..`G-04`: **PASS** (matched to `4c4abbeb53b308aa594e925a18de1c66316a344e` and real git SHA).
  - Operator authorization gate `G-05_OPERATOR_APPROVED_BUDGET`: **BLOCKED** by default until operator provides an approved budget JSON (`approved_by_operator: true`), live Gemini credentials, and `--authorize-live`.
- **Remaining Blockers:**
  1. Live paid Gemini model variance/latency/billing invoice testing awaits operator budget & credential authorization.
  2. Current production objective catalog has no residual LLM objective under VARA (`DEV-VARA-RESIDUAL-CTRL` uses the product's `ResidualQuestion` extension point and is explicitly labeled `TEST_ONLY_MANAGED_ADMISSION_CONTROL`).
  3. Internal EGCR/G2 invariants (`AB-13`..`AB-17`) remain `BLOCKED_ABLATION` (no independent product toggle flags).

---

## 8. Reproduction Commands

```powershell
# 1. Run full V3.6.0 disposable-PostgreSQL evaluation (emits all 19 artifacts + 8 PNG charts)
python -m benchmark.v3_6_vara_real_eval

# 2. Run authorized live-pilot dry-run (0 provider calls)
python -m benchmark live-pilot --split development --arms adaptive_ac01,adaptive_egcr_without_vara,adaptive_egcr_vara --task-limit 6 --repetitions 3 --evidence-run-dir artifacts/v360_vara_real_eval --dry-run

# 3. Run full test suites
pytest tests/ -q
```
