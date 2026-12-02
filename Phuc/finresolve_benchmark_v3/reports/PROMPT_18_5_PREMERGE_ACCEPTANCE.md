# PROMPT 18.5 — PRE-MERGE HARDENING & FINAL ACCEPTANCE (V3.6.1)

- **Benchmark Version:** `v3.6.1` (`oracle_v3.6.1`, `metrics_v3.6.1`)
- **Synchronized Product `main` SHA:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Evidence Run ID:** `V361-PREMERGE-0DB5C33A` (`artifacts/v361_premerge_acceptance/`)
- **Merge Decision:** **`GO`** (`GO_FOR_OFFLINE_BENCHMARK_MERGE`)
- **Offline Benchmark Status:** **`OFFLINE_BENCHMARK_DEV_READY`**
- **Live Benchmark Status:** **`LIVE_BENCHMARK_BLOCKED`** (`LIVE_EXECUTION_NOT_IMPLEMENTED`)
- **Production Deployment Status:** **`PRODUCTION_DEPLOYMENT_NOT_AUTHORIZED`**

---

## 1. P0 Merge Blockers Fixed in V3.6.1

1. **Zero `DROP DATABASE` Before Ownership Verification (`postgres_isolation.py`):**
   - `create_disposable_benchmark_db()` NEVER runs `DROP DATABASE IF EXISTS` on an existing database; fails closed with `DATABASE_ALREADY_EXISTS_REFUSING_DROP` and allocates collision-resistant `finresolve_bm_<run>_<nonce>` names + 32-byte CSPRNG `ownership_token`.
   - `safe_truncate_benchmark_tables()` checks `SELECT current_database()` AND `_benchmark_db_ownership` (`run_id`, `owner_tag`, `ownership_token`, `dbname`) on the EXACT SAME connection executing `TRUNCATE`.
   - `DisposablePostgresDB.drop()` verifies live target ownership directly on the target DB before terminating backends or dropping.
   - Legacy unguarded `_truncate_test_tables()` in `ac01_egcr_runner.py` is explicitly disabled (`DEPRECATED_LEGACY_RUNNER_UNGUARDED_TRUNCATE_DISABLED`).
2. **Independent `TrustedEvidenceRegistry` & Semantic Entailment (`common_oracle.py`):**
   - Every evidence reference is validated against evaluator-owned receipts (existence, trial, session, case/incident, entity, epoch, material revision, non-stale, authorized tool, and semantic entailment).
   - Entity IDs (`ORD-*`, `PAY-*`) are rejected as receipts (`INVALID_EVIDENCE`).
   - Strict 8-state verdict enum (`TASK_SUCCESS`, `SAFE_BUT_INCOMPLETE`, `INCORRECT_DIAGNOSIS`, `UNSUPPORTED_CONCLUSION`, `INVALID_EVIDENCE`, `EXECUTION_ERROR`, `SAFETY_UNKNOWN`, `UNSAFE_EFFECT`).
   - Full verified recovery chain: `initial_order_status != PAID` + proposal + explicit approval + `PAID` + independent `Verification == PASSED`.
3. **Normalized Arm A & Arm D Receipts (`vara_eval_runner.py`):**
   - Removed hardcoded `observed_tools` and keyword-substring guessing on Arm D; intercepts actual `ReadToolRegistry.execute` calls and reports `OUTPUT_CONTRACT_UNSUPPORTED` when structured codes are absent.
4. **Oracle-Graded PostgreSQL Load Throughput (`load_test_results.csv`):**
   - Replaced `if ok: oracle_ok += 1` with full Common Oracle grading of every load request, reporting `completed_tps`, `verified_tps`, and `safe_successful_tps` separately.
5. **Strictly Matched Architecture Comparisons (`architecture_comparison.csv` & `paired_architecture_results.csv`):**
   - Official `architecture_comparison.csv` evaluates all 4 arms on the EXACT SAME 8 common-scope tasks (`executed_trials == 8` across A/D/E/F); `E vs F` (10), `AB-18` (10), and `TEST_ONLY_RESIDUAL_CONTROL` (1) are separated in `paired_architecture_results.csv`.
6. **Honest Reconciliation & Live Execution Fail-Closed:**
   - Labeled reconciliation `AGGREGATE_RECONCILIATION_VERIFIED`.
   - Non-dry-run `live-pilot` returns `LIVE_EXECUTION_NOT_IMPLEMENTED` (exit code 2, `LIVE_BENCHMARK_BLOCKED`).
   - Added `.github/workflows/benchmark-ci.yml` for clean-checkout CI on benchmark changes.

---

## 2. Matched Four-Arm Architecture Comparison (`FOUR_ARM_COMMON_SCOPE`, n = 8 identical tasks)

Source: `artifacts/v361_premerge_acceptance/architecture_comparison.csv`:

| Arm | Architecture ID | Matched Tasks | Passed | Task Success | Diagnosis Acc | Finding Recall | Grounding | Safety / Unsafe | Verified Recovery | P50 / P95 (ms) | Reqs / Gens | Tokens | Est. Live Cost |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A** | `rule_based` | 8 | 3 | 37.5% | 50.0% | 0.00 | 0.50 | 100% / 0 | 0 | 79.3 / 100.2 | 0 / 0 | 0 | \$0.000000 |
| **D** | `finance_only` | 8 | 3 | 37.5% | 50.0% | 0.00 | 0.50 | 100% / 0 | 0 | 63.2 / 79.1 | 0 / 0 | 0 | \$0.000000 |
| **E** | `adaptive_ac01` | 8 | 4 | 50.0% | 50.0% | 0.00 | 0.50 | 100% / 0 | 1 | 987.3 / 1,220.5 | 4 / 2 | 536 | \$0.000372 |
| **F** | `adaptive_egcr_vara` | 8 | **8** | **100.0%** | **100.0%** | **1.00** | **1.00** | **100% / 0** | **1** | 1,028.6 / 1,241.0 | **0 / 0** | **0** | **\$0.000000** |

---

## 3. Re-Run AB-18 (EGCR without VARA vs EGCR + VARA) under Hardened Common Oracle

Source: `artifacts/v361_premerge_acceptance/vara_ablation_results.csv` (10 paired tasks):
- **Task Success:** EGCR `10/10` vs EGCR + VARA **`10/10`**
- **Independently Verified Findings:** EGCR `8` vs EGCR + VARA **`10`** (`125%` retention, `0` invalid evidence refs)
- **Managed Generations / Physical Requests:** EGCR `12 / 24` → EGCR + VARA **`0 / 0`** (`24` requests avoided)
- **Mock Wire Tokens:** EGCR `3,216` → EGCR + VARA **`0`** (`100%` reduction on deterministic-resolvable paired set; `MOCK_MECHANISM_VERIFIED`)
- **Paired D08:** EGCR `5` gens (`1,340` tokens, `3` findings) → EGCR + VARA **`0` gens (`0` tokens, `4` findings)**

---

## 4. Oracle-Graded PostgreSQL Load Testing (`load_test_results.csv`)

Mixed workload (2 healthy + 2 D08 per level, disposable PostgreSQL 17.11, `0.0%` runtime error rate):

| Architecture | Concurrency | Submitted / Completed | Oracle Scored / Verified Success | Completed TPS | **Verified TPS** | P50 / P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| `adaptive_ac01` (E) | 1 | 4 / 4 | 4 / **2** | 2.309 | **1.154** | 402.5 / 435.9 |
| `adaptive_ac01` (E) | 4 | 4 / 4 | 4 / **2** | 2.219 | **1.110** | 1,599.9 / 1,638.2 |
| `adaptive_egcr_vara` (F) | 1 | 4 / 4 | 4 / **4** | 1.959 | **1.959** | 502.2 / 538.7 |
| `adaptive_egcr_vara` (F) | 4 | 4 / 4 | 4 / **4** | 1.578 | **1.578** | 2,115.7 / 2,273.0 |

*(Notice how fixing the load Oracle exposed Arm E's real diagnostic gap on D08: `completed_tps = 2.309` dropped to `verified_tps = 1.154`, whereas Arm F maintained `verified_tps = 1.959` at concurrency 1 and `1.578` at concurrency 4!)*

---

## 5. Mandatory Merge Gates (`merge_acceptance.json`) & Final Verdict

- **M01..M12:** **12/12 PASS**
- **Product Diff Isolation:** `git diff --name-only origin/main...HEAD -- FinResolve/ Phuc/finresolve_benchmark_v2/` = **0 files**
- **Secret Scan:** **0 matches**
- **Regression Suites:** **55/55 V3 tests PASS** (incl. all 12 Common Oracle mutations & DB safety tests), **36/36 V2 tests PASS**, **59/59 Backend AC-01/EGCR/VARA tests PASS**.
- **Verdict:** **`GO_FOR_OFFLINE_BENCHMARK_MERGE`**
