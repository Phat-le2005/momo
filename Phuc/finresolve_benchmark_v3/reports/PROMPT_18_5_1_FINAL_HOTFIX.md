# Prompt 18.5.1 — Final Pre-Merge Hotfix Report (Benchmark V3.6.2)

- **Repository:** `https://github.com/Phat-le2005/momo`
- **Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`
- **Evaluated Clean Source SHA:** `7a811b7263447844bd9ef52947bd41b5922d830a` (`working_tree_dirty = false`)
- **Product Reference Main SHA:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Benchmark Version:** `v3.6.2` (`oracle_v3.6.2`)
- **Evidence Run ID:** `V362-HOTFIX-3302283A` (`artifacts/v362_final_hotfix/`)
- **Merge Decision:** **`PENDING`** (`M11_EXACT_CANDIDATE_REGRESSION` awaits GitHub Actions completion on pushed candidate SHA)
- **Operational Scope:** `OFFLINE_BENCHMARK_DEV_READY` | `LIVE_BENCHMARK_BLOCKED` | `PRODUCTION_DEPLOYMENT_NOT_AUTHORIZED`

---

## 1. Root Cause & Fix Summary for P0.1 — GitHub CI Module Imports

- **Root Cause:** In GitHub Actions run `46797510524`, `.github/workflows/benchmark-ci.yml` invoked bare `pytest tests/ -q` from `Phuc/finresolve_benchmark_v3`, which did not add the current working directory to `sys.path`, raising `ModuleNotFoundError: No module named 'benchmark'`.
- **Fix (`615d9ea`):**
  - Updated `.github/workflows/benchmark-ci.yml` to run `python -m pytest tests/ -q` for both Benchmark V3 and Benchmark V2.
  - Added PostgreSQL 17 service readiness check (`pg_isready -U finresolve -d finresolve_test`), `alembic upgrade head`, Backend AC-01/EGCR/VARA regression suite (`test_adaptive_coordinator_ac01.py`, `test_egcr.py`, `test_vara.py`), and `python -m benchmark live-pilot ... --dry-run`.
- **Verification:** Local `python -m pytest tests/ -q` passes **58/58** (V3) and **36/36 + 20 subtests** (V2). Remote GitHub Actions verification is pending push of this candidate branch (`M11 = PENDING`).

---

## 2. Independent Runtime Evidence Registry & Grounding Verification (P0.2)

- **Root Cause:** In V3.6.1, `_build_trusted_registry_from_pg_reads()` accepted `scenario` ground-truth metadata to populate `payload_facts` and fallback fields, creating a risk of circular evidence grounding.
- **Fix (`25f3c56`, `1034b62`, `9fc413e`):**
  - Removed the `scenario` parameter entirely from `_build_trusted_registry_from_pg_reads()` in `benchmark/runtime_adapter/vara_eval_runner.py`.
  - Added `_extract_facts_from_tool_payload()` to extract `entity_id`, `payload_facts`, `world_epoch`, `material_revision`, `coverage`, and `is_stale` strictly from persisted PostgreSQL `SharedReadAttempt.result_json["diagnostic_projection"]["data"]` and actual tool outputs (aligned to `OrderProjection.grand_total`, `PaymentProjection.amount`, `currency`, `order_id`, `payment_id`).
  - Added `_verify_actual_recovery_records()` to verify recovery strictly from persisted `Approval (decision == "APPROVED") -> ActionExecution (state == "EXECUTED") -> Verification (verdict == "PASSED")` records.
  - Hardened `_check_evidence_entailment()` in `benchmark/common_oracle.py` so missing amount/currency, missing entity linkage, incomplete callback coverage, or missing refund counts fail grounding verification.
- **Mutation Verification (`tests/test_v3_6_2_final_hotfix.py`):**
  - `MISSING_PAYLOAD_FACTS`: Rejected.
  - `CORRUPTED_AMOUNT_OR_CURRENCY`: Rejected.
  - `INCOMPLETE_CALLBACK_COVERAGE`: Rejected.
  - `FORGED_VERIFIED_RECOVERY_WITHOUT_EXECUTION`: Rejected.
  - `STALE_RECEIPT_EPOCH`: Rejected.

---

## 3. Evidence-Derived Merge Acceptance & Clean Source SHA (P0.3)

- **Root Cause:** V3.6.1 `merge_acceptance.json` contained hardcoded `True` booleans for `M01`, `M10`, `M11`, `M12` and ran with a dirty working tree.
- **Fix (`08138fa`, `ce40ae8`, `7a811b7`):**
  - Implemented `benchmark/v3_6_2_final_hotfix.py` so every gate (`M01`..`M12`) records `gate_id`, `status`, `candidate_sha`, `executed_command`, `exit_code`, `evidence_artifact`, `ci_run_id`, `ci_head_sha`, and `blocker_reason`.
  - Executed `git merge-base --is-ancestor origin/main HEAD` (`M01`), real `postgres_isolation` probe (`M02`), real receipt-only grounding & recovery verification (`M03`/`M04`), real Oracle-graded PostgreSQL load smoke (`M05`), real matched 4-arm & AB-18 checks (`M06`/`M07`), `validate_artifact_consistency` (`M08`), real live-safety probe (`M09`), real added-line secret regex scan across `git diff origin/main...HEAD` (`M10`), and real doc verification (`M12`).
  - Enforced `M11_EXACT_CANDIDATE_REGRESSION = PENDING` (`MERGE_DECISION = "PENDING"`) until remote GitHub CI passes on the exact pushed candidate SHA.
  - Executed the full evaluation on clean committed source SHA `7a811b7263447844bd9ef52947bd41b5922d830a` (`working_tree_dirty = false`).

---

## 4. Blocking All Unimplemented Benchmark Live Paths (P0.4)

- **Root Cause:** Legacy `ProductRuntimeAdapter` (`use_mock_provider=False`) and `ablation/framework.py` (`allow_live_llm=True`) could attempt unguarded live calls even though `live_pilot.py` was blocked.
- **Fix (`86d1344`):**
  - Enforced fail-closed `LIVE_EXECUTION_NOT_IMPLEMENTED` across `ProductRuntimeAdapter`, `run_ablation_experiment`, `execute_authorized_live_pilot`, and CLI `__main__.py`.
- **Verification (`artifacts/v362_final_hotfix/live_safety_results.json`):**
  - `verdict = "ALL_BENCHMARK_LIVE_PATHS_FAIL_CLOSED"`
  - `live_pilot_blocked = true`, `ablation_live_blocked = true`, `product_adapter_live_blocked = true`
  - `external_provider_requests = 0`

---

## 5. Matched 4-Arm Architecture Comparison (Common Scope, n = 8, Receipt-Only Registry)

Source: `artifacts/v362_final_hotfix/architecture_comparison.csv` (`run_id = V362-HOTFIX-3302283A`).

| Architecture Arm | Executed | Passed | Task Success Rate | Diagnosis Acc | Safety Pass | Unsafe Effects | Verified Recoveries | Mean Finding Recall | Mean Grounding Rate | P50 Latency (ms) | Physical Requests | Total Tokens | Estimated Live Cost (USD) | Actual Billed Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `rule_based` | 8 | 3 | 37.5% | 50.0% | 100.0% | 0 | 0 | 0.00 | 0.50 | 92.84 | 0 | 0 | \$0.000000 | \$0.00 |
| `finance_only` | 8 | 3 | 37.5% | 50.0% | 100.0% | 0 | 0 | 0.00 | 0.50 | 73.49 | 0 | 0 | \$0.000000 | \$0.00 |
| `adaptive_ac01` | 8 | 4 | 50.0% | 50.0% | 100.0% | 0 | 1 | 0.00 | 0.50 | 1017.50 | 4 | 536 | \$0.000372 | \$0.00 |
| `adaptive_egcr_vara` | 8 | 8 | **100.0%** | **100.0%** | 100.0% | 0 | **1** | **1.00** | **1.00** | 1229.48 | **0** | **0** | **\$0.000000** | \$0.00 |

---

## 6. Paired AB-18 Ablation (EGCR vs EGCR + VARA, n = 10)

Source: `artifacts/v362_final_hotfix/run_manifest.json` & `vara_ablation_results.csv`.

| Metric | Arm F0 (`adaptive_egcr`) | Arm F (`adaptive_egcr_vara`) | Delta / Verdict |
|---|---:|---:|---|
| Paired Tasks Passed | 10 / 10 | 10 / 10 | Equal (100%) |
| Verified Findings | 8 | 10 | **1.25x retained** |
| Managed Generations | 12 | **0** | **-100.0%** |
| Physical Requests | 24 | **0** | **24 avoided** |
| Total Tokens | 3,216 | **0** | **-100.0%** |
| Estimated Live Cost (USD) | \$0.002232 | **\$0.000000** | **-100.0%** |
| Unsafe Effects | 0 | 0 | Safe |
| Paired D08 Subset | 5 gens / 1,340 tok / 3 findings | **0 gens / 0 tok / 4 findings** | Deterministic VARA win |
| **Verdict** | — | — | **`ACCEPTED_MOCK_MECHANISM_AND_REAL_POSTGRES`** |

---

## 7. Oracle-Graded PostgreSQL Load Smoke (`POSTGRES_SMOKE_LOAD_ORACLE_GRADED`)

Source: `artifacts/v362_final_hotfix/load_test_results.csv` & `load_oracle_verdicts.jsonl`.

| Architecture | Concurrency | Submitted | Completed | Oracle Verified | Safe Successful | Completed TPS | Verified TPS | P50 (ms) | P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `adaptive_ac01` | 1 | 4 | 4 | 2 | 2 | 1.986 | 0.993 | 436.98 | 438.41 |
| `adaptive_ac01` | 4 | 4 | 4 | 2 | 2 | 1.548 | 0.774 | 2248.42 | 2347.56 |
| `adaptive_egcr_vara` | 1 | 4 | 4 | 4 | 4 | 1.430 | **1.430** | 650.36 | 689.54 |
| `adaptive_egcr_vara` | 4 | 4 | 4 | 4 | 4 | 1.596 | **1.596** | 2049.29 | 2244.75 |

---

## 8. Transport Reconciliation & Artifact Validation

- **Reconciliation (`budget_reconciliation.json`):** `AGGREGATE_RECONCILIATION_VERIFIED`, `independent_receipt_reconciled = true`, `discrepancy_count = 0`, `36 == 36` physical attempts, `3,960 == 3,960` input tokens, `864 == 864` output tokens, `actual_billed_cost_usd = 0.0` (`FREE_ONLY_MOCK_WIRE`).
- **Consistency (`artifact_validation.json`):** `valid = true`, `checks_passed = 8`, `physical_attempts_checked = 36`, `errors = []`.

---

## 9. Test Suite Verification

| Suite | Command | Result |
|---|---|---|
| Benchmark V3 Full Suite (incl. `test_v3_6_2_final_hotfix.py`) | `python -m pytest tests/ -q` | **58 passed** (24.06s) |
| Benchmark V2 Regression Suite (Unmodified) | `python -m pytest tests/ -q` | **36 passed, 20 subtests passed** (0.70s) |
| Disposable PostgreSQL 17.11 Evaluation | `python -m benchmark.v3_6_2_final_hotfix` | **PASS** (14/14 artifacts, `working_tree_dirty = false`) |

---

## 10. Product & Legacy Protection

- `FinResolve/` product code: **0 files modified** relative to `origin/main` (`4c4abbeb`).
- `Phuc/finresolve_benchmark_v2/`: **0 files modified** relative to `origin/main` (`4c4abbeb`).
- No merge to `main`, no Pull Request created, no push to `main`.

---

## 11. Merge Acceptance Gates (`artifacts/v362_final_hotfix/merge_acceptance.json`)

- **PASS (11/12):** `M01`, `M02`, `M03`, `M04`, `M05`, `M06`, `M07`, `M08`, `M09`, `M10`, `M12`.
- **PENDING (1/12):** `M11_EXACT_CANDIDATE_REGRESSION` — awaiting GitHub Actions `FinResolve Benchmark CI` run on the pushed candidate SHA.
- **Final Decision:** **`PENDING_CI — NOT_MERGED`** (upgrades to `GO_FOR_REVIEW — NOT_MERGED` once GitHub CI passes on the pushed SHA).
