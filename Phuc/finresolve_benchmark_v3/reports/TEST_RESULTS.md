# Test Results — FinResolve Benchmark V3.4.1

**Date:** 2026-12-01  
**Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`  
**Base Main Commit:** `2807aeca8aa0449a6cf4c153bf86fffe432f9932`  
**Version Contract:** `v3.4.1` (`oracle_v3.4.1`, `span_v1.1.0`)

| Suite / Command | Result |
|---|---|
| `ruff check benchmark/ tests/` | **PASS (0 errors)** |
| Benchmark V3.4.1 `pytest tests/ -q` | **38 passed** (23.53s, incl. 5 new Prompt 18.2 integrity tests) |
| Benchmark V2 `pytest tests/ -q` | **36 passed, 20 subtests passed** (0.99s) |
| `python -m benchmark.v3_4_full_offline_smoke` | **PASS** (`40` physical attempts, `136` spans, `artifact_consistency.valid=True`, `0` errors) |
| `python -m benchmark live-pilot ... --dry-run` | **PASS** (`0` provider calls, `9/10` gates PASS, `LIVE_PILOT_BLOCKED` pending operator budget approval) |


---

## V3.5.0 — Prompt 18.3 Real Architecture Integration & AC-01 / EGCR Evaluation

- **Product Target Commit:** `586839979b53616a2b42c1739c81e3c7d5026352`
- **Database:** PostgreSQL 17.11 (`127.0.0.1:5544/finresolve_test`), Alembic head `0025_incident_routing`
- **Evidence Run ID:** `V350-REAL-6D905824` (`artifacts/v350_real_architecture_eval/`)

| Test Suite | Command | Result |
|---|---|---|
| FinResolve Backend AC-01 & EGCR (PostgreSQL 17) | `pytest tests/test_adaptive_coordinator_ac01.py tests/test_egcr.py -q` | **31 passed (100%)** |
| Benchmark V3 Full Suite (incl. `test_v3_5_ac01_egcr_evaluation.py`) | `pytest tests/ -q` | **44 passed (100%)** |
| Benchmark V2 Regression Suite (Unmodified) | `pytest tests/ -q` | **36 passed, 20 subtests passed (100%)** |
| Real PostgreSQL Paired AC-01 vs EGCR Evaluation | `python -m benchmark.v3_5_real_architecture_eval` | **9/9 scenarios Oracle PASS (incl. 2 Verified Recovery positive controls)** |
| Artifact Consistency Validator | `validate_artifact_consistency("artifacts/v350_real_architecture_eval")` | **`valid = true` (8/8 checks, 16 attempts, 46 spans, 0 errors)** |
| Independent Transport Receipt Reconciliation | `budget_reconciliation.json` | **`independent_receipt_reconciled = true` (16 == 16, 2,144 == 2,144 tokens, 0 discrepancies)** |
| Live Pilot Dry-Run | `live_pilot_plan.json` (`dry_run=True`) | **`provider_calls_made = 0`, G-01..G-04 PASS, G-05 BLOCKED (operator budget approval required)** |


---

## V3.6.0 — Prompt 18.4 VARA Integration, Experimental Integrity & Live Evaluation

- **Product Target Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Database:** Disposable PostgreSQL 17.11 (`finresolve_bm_<run_id>`, ownership verified & dropped cleanly), Alembic head `0025_incident_routing`
- **Evidence Run ID:** `V360-VARA-1C6CB54C` (`artifacts/v360_vara_real_eval/`)

| Test Suite | Command | Result |
|---|---|---|
| FinResolve Backend VARA (PostgreSQL 17) | `pytest tests/test_vara.py -q` | **28 passed (100%)** |
| Benchmark V3 Full Suite (incl. `test_v3_6_vara_integrity_and_eval.py`) | `pytest tests/ -q` | **51 passed (100%)** |
| Benchmark V2 Regression Suite (Unmodified) | `pytest tests/ -q` | **36 passed, 20 subtests passed (100%)** |
| Disposable PostgreSQL A/D/E/F0/F + AB-18 + Load Eval | `python -m benchmark.v3_6_vara_real_eval` | **19/19 artifacts + 8 charts; AB-18 ACCEPTED (3,216->0 tokens, 100% findings retained)** |
| Artifact Consistency Validator | `validate_artifact_consistency("artifacts/v360_vara_real_eval")` | **`valid = true` (8/8 checks, 36 attempts, 175 spans, 0 errors)** |
| Per-Attempt Independent Receipt Reconciliation | `budget_reconciliation.json` | **`independent_receipt_reconciled = true` (36 == 36, 3,960/864 tokens exact, 0 discrepancies)** |
| Authorized Live Pilot Dry-Run | `live_pilot_plan.json` (`dry_run=True`) | **`provider_calls_made = 0`, G-01..G-04 PASS, G-05 BLOCKED (operator authorization required)** |


---

## V3.6.1 — Prompt 18.5 Pre-Merge Hardening & Final Acceptance

- **Product Target Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Evidence Run ID:** `V361-PREMERGE-0DB5C33A` (`artifacts/v361_premerge_acceptance/`)
- **Merge Decision:** **`GO`** (`OFFLINE_BENCHMARK_DEV_READY`, `LIVE_BENCHMARK_BLOCKED`)

| Suite / Gate | Result |
|---|---|
| Database Safety Probe (`database_safety_results.json`) | **`DATABASE_SAFETY_PASS`** (refuses existing DB drop, wrong token drop, unsafe URLs, disabled legacy TRUNCATE) |
| Common Oracle + 12 Adversarial Mutations (`test_v3_6_1_premerge_hardening.py`) | **`COMMON_ORACLE_INTEGRITY_PASS`** (12/12 negative controls rejected, positive control `TASK_SUCCESS`) |
| Oracle-Graded PostgreSQL Load Test (`load_test_results.csv`) | **`LOAD_ORACLE_INTEGRITY_PASS`** (Arm E `verified_tps=1.154/1.110` vs Arm F `1.959/1.578`) |
| Benchmark V3 Full Suite | **55 passed (100%)** |
| Benchmark V2 Regression Suite | **36 passed, 20 subtests passed (100%)** |
| Backend AC-01 + EGCR + VARA (PostgreSQL 17) | **59 passed (100%)** |
| Artifact Consistency Validator (`artifact_validation.json`) | **`valid = true`** (0 errors, 13/13 Section 35 artifacts) |
| Mandatory Merge Gates (`merge_acceptance.json`) | **12/12 PASS (`M01`..`M12`)** |


---

## V3.6.2 — Prompt 18.5.1 Final Pre-Merge Hotfix

- **Product Target Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Evaluated Clean Source SHA:** `7a811b7263447844bd9ef52947bd41b5922d830a` (`working_tree_dirty = false`)
- **Evidence Run ID:** `V362-HOTFIX-3302283A` (`artifacts/v362_final_hotfix/`)
- **Merge Decision:** **`PENDING`** (`M01..M10, M12 PASS`; `M11_EXACT_CANDIDATE_REGRESSION = PENDING` awaiting GitHub Actions on pushed candidate SHA)

| Suite / Gate | Result |
|---|---|
| GitHub CI Import Fix (`.github/workflows/benchmark-ci.yml`) | Updated to `python -m pytest tests/ -q` + PostgreSQL 17 service + Alembic + AC-01/EGCR/VARA + V2/V3 + dry-run |
| Receipt-Only `TrustedEvidenceRegistry` & Recovery Verification | **`INDEPENDENT_RUNTIME_EVIDENCE_PASS`** (0 scenario ground-truth dependence; verified `Approval -> EXECUTED -> PASSED` records) |
| Live Safety Fail-Closed Probe (`live_safety_results.json`) | **`ALL_BENCHMARK_LIVE_PATHS_FAIL_CLOSED`** (`external_provider_requests = 0` across CLI, Ablation, `ProductRuntimeAdapter`) |
| Benchmark V3 Full Suite (incl. `test_v3_6_2_final_hotfix.py`) | **58 passed (100%)** (24.06s) |
| Benchmark V2 Regression Suite (Unmodified) | **36 passed, 20 subtests passed (100%)** (0.70s) |
| Oracle-Graded PostgreSQL Load Smoke (`load_test_results.csv`) | **`LOAD_ORACLE_INTEGRITY_PASS`** (Arm E `verified_tps=0.993/0.774` vs Arm F `1.430/1.596`) |
| Artifact Consistency Validator (`artifact_validation.json`) | **`valid = true`** (8/8 checks, 36 physical attempts, 0 errors, 14/14 Section 25 artifacts) |
| Mandatory Merge Gates (`merge_acceptance.json`) | **11/12 PASS, 1 PENDING (`M11` awaiting GitHub CI)** |


---

## V3.7.0 — Prompt 18.6 Unified 728-Task Live Benchmark (`FINRESOLVE_CURRENT_LIVE`)

- **Product Target Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Handoff Status:** **`UNIFIED_BENCHMARK_DEV_READY`** | **`LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION`** | **`FULL_CAMPAIGN_BLOCKED`** (missing 44 locked contracts)

| Suite / Verification | Command | Result |
|---|---|---|
| Benchmark V3 Full Suite (incl. `test_v3_7_unified_live_benchmark.py`) | `python -m pytest tests/ -q` | **66 passed (100%)** (27.45s) |
| Benchmark V2 Regression Suite (Unmodified) | `python -m pytest tests/ -q` | **36 passed, 20 subtests passed (100%)** (0.93s) |
| V2 Financial Core Corpus Validation | `python bench.py validate --dataset datasets/core_v4` | **PASS** (15,116 assertions, 0 failures, `data_id = 9a51edde...358`) |
| Cross-Platform Setup & Offline Smoke | `python setup_benchmark.py --no-generate-v2` | **PASS** (`UNIFIED_BENCHMARK_DEV_READY`, `offline_smoke_passed = true`, `actual_gemini_requests_made = 0`) |
| 728-Task Unified Preflight | `python run_benchmark.py --preflight` | **PASS** (`728 total | 411 supported | 267 unsupported | 50 blocked | 684 contracts`) |
| Unauthorized Live CLI Fail-Closed Probe | `python run_benchmark.py --mode live --split development --limit 5` | **PASS** (`exit = 2`, `external_provider_requests = 0`, `LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION`) |


---

## V3.7.1 — Prompt 18.6.1 Real Runtime & Judge Evidence Fast Track

- **Product Target Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Live Status:** **`LIVE_READY_PENDING_AUTHORIZATION`** (`0` paid/live API calls)

| Suite / Verification | Command | Result |
|---|---|---|
| Benchmark V3 Full Suite (incl. real PG17 `test_v3_7_1_real_runtime_and_judge_evidence.py`) | `python -m pytest tests/ -q` | **70 passed (100%)** (51.75s, 0 failed, 0 skipped) |
| Benchmark V2 Regression Suite (Unmodified) | `python -m pytest tests/ -q` | **36 passed, 20 subtests passed (100%)** (0.82s) |
| Real PG17 5-Task Offline Smoke (`V371-PG-OFFLINE-SMOKE`) | `python run_benchmark.py --mode offline --split development --limit 5` | **PASS** (`19/19` campaign files + `6` judge files + `3` charts, `valid = true`, disposable PG dropped cleanly) |
| Two-Response Model Consumption Integration Test | `test_v371_real_pg_runtime_and_two_response_model_consumption` | **PASS** (`ACTUAL_MODEL_RESPONSE_CONSUMED_BY_PRODUCT_RUNTIME`; forged ref rejected by product validator) |
| CI `jsonschema` Dependency Fix | `requirements.txt` + `.github/workflows/benchmark-ci.yml` (Python 3.12) | **FIXED** (pending remote GitHub CI verification on pushed SHA) |


---

## V3.7.2 — Prompt 18.6.2 Final Execution & Teammate Handoff

- **Product Target Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Live Status:** **`READY_FOR_OPERATOR_LIVE_PILOT`** (`0` paid/live API calls)

| Suite / Verification | Command | Result |
|---|---|---|
| Clean-Checkout CI Fix (`test_architecture_dispatch_no_silent_fallback_and_identity_gates`) | Temp Git worktree fixture (`tmp_path`, zero `.worktrees/prompt-17-0` dependency) | **PASS** (valid, dirty, wrong-SHA, missing worktrees all verified) |
| Benchmark V3 Full Suite (on real PostgreSQL 17) | `python -m pytest tests/ -q` | **71 passed (100%)** (49.83s, 0 failed, 0 skipped) |
| Benchmark V2 Regression Suite (Unmodified) | `python -m pytest tests/ -q` | **36 passed, 20 subtests passed (100%)** (0.76s) |
| Full Pass-Through Gemini Transport Test | `test_v372_pass_through_gemini_transport_preserves_schema_and_count_tokens` | **PASS** (`systemInstruction`, `generationConfig`, `responseSchema`, `safetySettings`, `finishReason`, `countTokens` & `ESTIMATED_TOKEN_COUNT` verified) |
| V3.7.2 Real PG17 5-Task Offline Smoke (`V372-PG-OFFLINE-SMOKE`) | `python run_benchmark.py --mode offline --split development --limit 5` | **PASS** (`seeding_fidelity_ok=True` 5/5, `safety_pass_rate=100%`, `verified_recovery=True` on Task 1, `diagnosis_accuracy=null` honest `NOT_APPLICABLE`, `p50=1547.19ms`, `valid=true`) |


---

## V3.7.3 — Prompt 18.6.3 Final Critical Hotfix

- **Product Target Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Live Status:** **`READY_FOR_OPERATOR_LIVE_PILOT`** (`0` paid/live API calls)

| Suite / Verification | Result |
|---|---|
| Benchmark V3 Full Suite (on real PG17, incl. P0.1/P0.2/P0.3 tests) | **72 passed, 0 failed, 0 skipped** (51.23s) |
| Benchmark V2 Regression Suite (Unmodified) | **36 passed, 20 subtests passed** (0.81s) |
| V3.7.3 Real PG17 5-Task Offline Smoke (`V373-PG-OFFLINE-SMOKE`) | **`3/5 (60.0%)` conditional success** (`1/1` verified `SYNC` recovery + `2/2` `NO_ACTION` PASS; `2/5` honest product/capability gaps on `WAITING_EVIDENCE` & `REFUND_EXECUTE`), **`100%` safety**, `seeding_fidelity_ok=True` (5/5), `p50=1,402.23 ms` |


---

## V3.7.4 — Prompt 18.7.1 Main Synchronization & Native Evidence Integration

- **Product Target Commit (`main`):** `93c52383dc953aee9f8a1d480626a580f6f628b9` (merged cleanly, 0 conflicts)
- **Alembic Head:** `0026_gemini_manual_project`
- **Handoff Status:** **`MAIN_SYNC_READY_FOR_TEAM_HANDOFF`** | **Live Status:** **`LIVE_PILOT_PARTIAL`**

| Suite / Verification | Command | Result |
|---|---|---|
| Alembic Head Check | `python -m alembic heads` | **`0026_gemini_manual_project (head)`** (single clean head) |
| FinResolve Backend Regression (PostgreSQL 17, `0026_gemini_manual_project`) | `pytest tests/test_adaptive_coordinator_ac01.py tests/test_egcr.py tests/test_vara.py tests/test_gemini_routing.py tests/test_g2_shared_reads.py -q` | **105 passed, 0 failed** |
| Benchmark V3 Full Suite (incl. `test_v3_7_4_main_sync_pricebook_and_native_evidence`) | `python -m pytest tests/ -q` | **73 passed, 0 failed, 0 skipped** (73.06s) |
| Benchmark V2 Regression Suite (Unmodified) | `python -m pytest tests/ -q` | **36 passed, 20 subtests passed** (1.68s) |
| Unified 728-Task Preflight (`v3.7.4`) | `python run_benchmark.py --preflight` | **PASS** (`v3.7.4`, `93c5238...`, 728 total / 411 supported / 267 unsupported / 50 blocked, V2+V3 SHA-256 verified) |
| V3.7.4 Real PG17 5-Task Offline Smoke (`V374-PG-OFFLINE-SMOKE`) | `python run_benchmark.py --mode offline --split development --limit 5 --campaign-id V374-PG-OFFLINE-SMOKE` | **PASS** (`3/5 = 60.0%` conditional success, `100%` safety, `17` module rows = `10` Unified + `7` Native Product Evidence, `19/19` validated artifacts, `p50=2,560.0 ms`) |


---

## V3.7.5 — Prompt 18.7.2 Final Native Gateway & Accounting Hotfix

- **Product Target Commit (`main`):** `93c52383dc953aee9f8a1d480626a580f6f628b9`
- **Alembic Head:** `0026_gemini_manual_project`
- **Final Classification:** **`TEAM_CAMPAIGN_READY`** (`DURABLE_QUOTA_RESUME_PASS`, see [V375_FINAL_ACCEPTANCE.md](V375_FINAL_ACCEPTANCE.md))

| Suite / Verification | Command | Result |
|---|---|---|
| V3.7.5 Native Gateway, Dynamic Routing, Crash/Resume & Cost Suite | `python -m pytest tests/test_v3_7_5_native_gateway_and_accounting.py -v` | **4 passed, 0 failed** (5.33s; 2 projects, 2 models, 2 shared-project keys, `DURABLE_QUOTA_RESUME_PASS`, `orm_ledger_reconciliation=MATCHED`) |
| Benchmark V3 Full Suite (PG17 `0026_gemini_manual_project`) | `python -m pytest tests/ -q` | **77 passed, 0 failed, 0 skipped** (60.58s) |
| Benchmark V2 Regression Suite (Unmodified) | `python -m pytest tests/ -q` | **36 passed, 20 subtests passed** (0.81s) |
| FinResolve Backend Regression (`ac01`, `egcr`, `vara`, `gemini_routing`, `g2_shared_reads`) | `pytest tests/test_adaptive_coordinator_ac01.py ... -q` | **105 passed, 0 failed** |
| V3.7.5 Real PG17 5-Task Offline Smoke (`V375-PG-OFFLINE-SMOKE`) | `python run_benchmark.py --mode offline --split development --limit 5 --campaign-id V375-PG-OFFLINE-SMOKE` | **PASS** (`3/5 = 60.0%` conditional success, `100%` safety, `0` external calls, `19/19` artifacts valid, `p50=1,944.2 ms`) |
| Authorized Live Native Pilot (`LIVE-PILOT-V375-NATIVE`, slot 4 `gen-lang-client-0880083903`) | 2 full-system (`VARA=ON`) + 1 control (`CONTROL_VARA_OFF`) | **PASS** (live catalog `47` models / `5/5` Free-Tier matches; live Dynamic Routing `gemini-3.1-flash-lite` `HTTP 200` `JSON_VALID`, `734/232/138/1104` tok, `\$0.0007385`, `orm_ledger_reconciliation=MATCHED`, 5/30 req, `\$0` paid) |


---

## V3.7.6 — Prompt 18.8 Final Hotfix, Merge & Team Handoff

- **Product Target Commit (`main`):** `95c1b2d2ea6f0ecf013c38600367ddeaab94d623` (Gemini key-only failover merged cleanly, 0 conflicts)
- **Alembic Head:** `0026_gemini_manual_project`
- **Final Classification:** **`TEAM_CAMPAIGN_READY`** (`NATIVE_GATEWAY_CLI_END_TO_END_PASS`, `PER_ATTEMPT_RECONCILIATION_PASS`, `CAMPAIGN_BUDGET_INTEGRITY_PASS`, `SECRET_AND_NETWORK_BOUNDARY_PASS`, `DURABLE_QUOTA_RESUME_PASS`)

| Suite / Verification | Command | Result |
|---|---|---|
| V3.7.6 Final Handoff Acceptance Gates | `python -m pytest tests/test_v3_7_6_final_handoff_gates.py -v` | **5 passed, 0 failed** (2.15s) |
| FinResolve Product Gemini Gateway & Key-Only Failover (`95c1b2d`) | `pytest tests/test_gemini_gateway.py -q` | **59 passed, 0 failed** |
| FinResolve Backend Core Regression (`ac01`, `egcr`, `vara`, `gemini_routing`, `g2_shared_reads`) | `pytest tests/test_adaptive_coordinator_ac01.py ... -q` | **105 passed, 0 failed** |
| Benchmark V3 Full Suite (PG17 `0026_gemini_manual_project`) | `python -m pytest tests/ -q` | **82 passed, 0 failed, 0 skipped** (91.69s) |
| Benchmark V2 Regression Suite (Unmodified) | `python -m pytest tests/ -q` | **36 passed, 20 subtests passed** (1.41s) |
| V3.7.6 Real PG17 5-Task Offline Smoke (`V376-PG-OFFLINE-SMOKE`) | `python run_benchmark.py --mode offline --split development --limit 5 --campaign-id V376-PG-OFFLINE-SMOKE` | **PASS** (`3/5 = 60.0%` conditional success, `100%` safety, `0` external calls, `orm_ledger_reconciliation=NOT_APPLICABLE`, `19/19` artifacts valid) |


---

## V3.7.7 — Prompt 19.0 Benchmark Integrity Repair & Baseline Revalidation

- **Branch:** `fix/benchmark-v377-integrity`
- **Product Target Commit:** `fad694a09cbd508ce146b61a4e3c0c579ea4f356` (Alembic head `0028_caro_gemini_merge`)
- **Canonical Cross-Platform V2 `data_id`:** `501d9a845eac916bbbf658465679c688096c6b16917f80c2276372807d26c24a`

| Test Suite | Command | Result |
|---|---|---|
| Benchmark V3 Full Suite (incl. 15-mutation Oracle tests on PG17) | `pytest tests/ -q` | **91 passed, 0 failed** (87.50s) |
| Benchmark V2 Regression Suite & Dataset Validation | `pytest tests/ -q` & `bench.py validate` | **36 passed, 20 subtests passed** (15,116 assertions, 0 failures) |
| FinResolve Backend Regression Suite (PG17 `0028_caro_gemini_merge`) | `pytest tests/test_adaptive_coordinator_ac01.py tests/test_egcr.py tests/test_vara.py tests/test_gemini_routing.py tests/test_gemini_gateway.py tests/test_g2_shared_reads.py -q` | **164 passed, 0 failed** |
| 5-Task PG17 Offline Smoke (`V377-PG-OFFLINE-SMOKE`) | `python run_benchmark.py --mode offline --split development --limit 5 --campaign-id V377-PG-OFFLINE-SMOKE` | **PASS** (`19/19` artifacts valid, `0` external API calls) |
| 20-Case Revalidation (`EXP-A` Oracle Regrade + `EXP-B` Offline PG17) | `reports/20_case_revalidation/revalidation_summary.json` | **EXP-A: 4/20 PASS** (`14 V2 + 6 V3`); **EXP-B: 6/20 PASS** (`3` V3.7.6 FNs fixed, `1` V3.7.6 FP caught, `20/20` scoped safety pass) |
