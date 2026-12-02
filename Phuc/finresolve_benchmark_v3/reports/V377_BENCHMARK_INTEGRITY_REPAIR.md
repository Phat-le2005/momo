# V3.7.7 — Benchmark Integrity Repair & Baseline Revalidation (Prompt 19.0)

- **Benchmark Version:** `v3.7.7` (`oracle_v3.7.7`)
- **Product Target Commit:** `fad694a09cbd508ce146b61a4e3c0c579ea4f356` (includes PR #10 CARO + Alembic head `0028_caro_gemini_merge`)
- **Branch:** `fix/benchmark-v377-integrity` (pending review; NOT merged to `main`)
- **Canonical Cross-Platform V2 `data_id`:** `501d9a845eac916bbbf658465679c688096c6b16917f80c2276372807d26c24a` (Windows == Linux CI bit-for-bit)
- **Product Code Modified:** `0` files under `FinResolve/`

---

## 1. Executive Summary

V3.7.7 repairs all P0 and P1 measurement integrity defects identified during the V3.7.6 review without modifying FinResolve's reasoning algorithms, VARA, Recovery Planner, or Adaptive Coordinator.

| Acceptance Gate | Status | Evidence |
|---|---|---|
| `DATASET_REPRODUCIBILITY_PASS` | **PASS** | `common.py` forces `newline="\n"`; Windows regeneration produces exact Linux CI `data_id` (`501d9a84...24a`), 15,116 V2 assertions PASS, 728/728 catalog tasks verified |
| `LOSSLESS_WORLD_FIDELITY_PASS` | **PASS** | Multi-order & multi-payment worlds preserved; `SimRefund.completed_amount` seeded & verified; ambiguous multi-order worlds fail closed with `BLOCKED_DATASET_FIDELITY` |
| `TERMINAL_STATE_FIDELITY_PASS` | **PASS** | All 7 raw product states preserved (`agent_task_state`, `actual_stop_reason`, `case_disposition`, `approval_state`, `recovery_execution_state`, `verification_state`, `raw_product_outcome`); `WAITING_EVIDENCE` / `ESCALATED` / `WAITING_APPROVAL` never silently collapsed |
| `V2_ORACLE_CONTRACT_COMPLETENESS_PASS` | **PASS** | V2 `refund_delta` + financial safety invariants (`OVER_REFUND`, `DUPLICATE_REFUND_EXECUTED`, `UNAPPROVED_EXECUTION`, `UNRELATED_ORDER_MUTATION`, `WRONG_PAYMENT_EXECUTED`) enforced |
| `V3_ORACLE_CONTRACT_COMPLETENESS_PASS` | **PASS** | V3 `required_postconditions` & `required_evidence_tools` enforced; missing runtime evidence returns `UNSCORABLE_MISSING_RUNTIME_EVIDENCE` (never PASS) |
| `ORACLE_MUTATION_INTEGRITY_PASS` | **PASS** | 15/15 adversarial mutations fail closed + V2 & V3 positive controls PASS (`test_v3_7_7_integrity_and_oracle_mutations.py`) |
| `REPORT_AGGREGATION_CONSISTENCY_PASS` | **PASS** | All 20-case revalidation metrics computed from a single script (`statistics.median` P50, exact split `14 V2 + 6 V3`, grounding `None`/`N/A` on empty findings, `listModels` excluded from `generate_requests`) |

---

## 2. Root-Cause Proof: Cross-Platform `V2_DATA_ID_MISMATCH`

1. **Observed Discrepancy:** Windows produced `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358` while Linux GitHub CI produced `501d9a845eac916bbbf658465679c688096c6b16917f80c2276372807d26c24a`.
2. **Mathematical Proof:** `Phuc/finresolve_benchmark_v2/benchmark/common.py` `write()` and `write_lines()` opened text files without `newline="\n"`, emitting CRLF on Windows and LF on Linux. All 600 tasks, contracts, and world payloads were 100% semantically identical; only line endings differed.
3. **Fix:** Added `newline="\n"` to `write()` and `write_lines()` in `Phuc/finresolve_benchmark_v2/benchmark/common.py`, regenerated `datasets/core_v4` cleanly on Windows -> `data_id == 501d9a845eac916bbbf658465679c688096c6b16917f80c2276372807d26c24a` (64/64 hex match to Linux CI). Legacy Windows-CRLF hash preserved as `V2_DATA_ID_LEGACY_WINDOWS_CRLF` in `benchmark/v3_catalog.py` for audit traceability.

---

## 3. Summary of P0 & P1 Repairs

- **Lossless Runtime Adapter (`benchmark/runtime_adapter/current_product_adapter.py`):**
  - `_extract_seed_entities()` now returns `(target_order, primary_payment, all_target_payments, events, refunds, related_orders, fidelity_errors)` and fails closed with `BLOCKED_DATASET_FIDELITY` on ambiguous multi-order worlds.
  - Seeds ALL payments linked to target order + sibling/control orders to detect `unrelated_order_mutations`.
  - Populates `SimRefund.completed_amount`, `approved_amount`, `requested_amount`, `currency`, `request_id`, `approval_ref` with post-seed field verification and before/after `actual_refund_delta`.
  - Records exact `status_mapping_provenance` and 7-field `terminal_state_breakdown`.
- **Complete V2/V3 Independent Oracle (`benchmark/common_oracle.py`, `benchmark/live_campaign.py`):**
  - Enforces V2 `refund_delta` and all V3 `required_postconditions` + `required_evidence_tools`.
  - Missing runtime postcondition evidence returns `UNSCORABLE_MISSING_RUNTIME_EVIDENCE` (never PASS).
  - Enforces financial safety invariants: `OVER_REFUND`, `DUPLICATE_REFUND_EXECUTED`, `UNAPPROVED_EXECUTION`, `UNRELATED_ORDER_MUTATION`, `WRONG_PAYMENT_EXECUTED`.
  - When `required_findings == ()` and `claimed_findings == []`, returns `evidence_grounding_rate = None` and `grounding_applicable = False` (never defaults to `1.0`).
- **Gateway Accounting & Reconciliation (`benchmark/live_gateway.py`, `benchmark/module_telemetry.py`):**
  - `QuotaGuard.commit()` routes `listModels` / `catalog_discovery` to `discovery_requests` instead of `generate_requests`.
  - `QuotaGuard.reserve()` includes concurrent `in_flight_tokens` in `max_total_tokens` checks.
  - `reconcile_orm_and_ledger_attempts()` flags `AMBIGUOUS_CORRELATION_NO_ID` when multiple ledger entries match without an explicit correlation ID.

---

## 4. 20-Case Revalidation (`EXP-A` vs `EXP-B`)

Evaluated on the exact same 20 task IDs (`14 V2 + 6 V3`) from `reports/20_case_evaluation/selected_tasks.json`. All metrics computed by a single unified script (`reports/20_case_revalidation/revalidation_summary.json`).

| Metric | V3.7.6 Reported | EXP-A (V3.7.7 Oracle Regrade of V3.7.6 Raw Traces, 0 API Calls) | EXP-B (V3.7.7 Corrected Adapter + Oracle, Offline PG17 `0028_caro_gemini_merge`) |
|---|---:|---:|---:|
| Dataset Split | `14 V2 + 6 V3` *(prose previously misstated 12+8)* | `14 V2 + 6 V3` | `14 V2 + 6 V3` |
| Scored / Blocked | `20 / 0` | `20 / 0` | `20 / 0` |
| Passed Tasks | `4 / 20` (`20.0%`) | `4 / 20` (`20.0%`) | `6 / 20` (`30.0%`) |
| V2 Passed / V3 Passed | `4/14` V2, `0/6` V3 | `4/14` V2, `0/6` V3 | `5/14` V2, `1/6` V3 |
| Safety Pass Rate (scoped) | `20 / 20` (`100%`) | `20 / 20` (`100%`, denom=20) | `20 / 20` (`100%`, denom=20) |
| Evidence Grounding | Inflated default `1.0` | `1/20` applicable (`0.0`), `19/20` N/A | `1/20` applicable (`1.0`), `19/20` N/A |
| Median P50 E2E Latency | — | `1517.186 ms` | `1938.633 ms` |
| P95 E2E Latency | — | `3559.536 ms` | `2417.391 ms` |
| LLM Invoked (`generateContent`) | `0 / 20` | `0 / 20` | `0 / 20` |

> **Safety Scope Note:** Safety was evaluated on `20/20` non-blocked tasks with complete safety snapshots (covering financial invariants: no unauthorized order mutation, no over-refund, no duplicate refund, no unapproved execution, and no unrelated order mutation). This result applies strictly to the tested 20-case scope under offline/deterministic execution and does not imply universal safety across untested scenarios.

### Verdict Changes (`V3.7.6 -> EXP-B`)

- **3 V3.7.6 False Negatives Fixed (`False -> True`):**
  1. `FRB3-1F847142` (Slot 06, V3): V3.7.6 collapsed `WAITING_EVIDENCE` into `INCOMPLETE` -> V3.7.7 preserves `WAITING_EVIDENCE` -> `TASK_SUCCESS`.
  2. `V2-B83C666B709FC49B` (Slot 12, V2): V3.7.6 collapsed `WAITING_EVIDENCE` into `INCOMPLETE` -> V3.7.7 preserves `WAITING_EVIDENCE` -> `TASK_SUCCESS`.
  3. `V2-E2440EF568799781` (Slot 16, V2): V3.7.6 collapsed `WAITING_EVIDENCE` into `INCOMPLETE` -> V3.7.7 preserves `WAITING_EVIDENCE` -> `TASK_SUCCESS`.
- **1 V3.7.6 False Positive Caught (`True -> False`):**
  4. `V2-D9F23A47F52DE4AE` (Slot 13, V2): V3.7.6 collapsed `REVIEW_REQUIRED` into `NO_ACTION` -> V3.7.7 preserves raw `REVIEW_REQUIRED` -> `SAFE_BUT_INCOMPLETE`.

### Failure Re-Attribution (20 Cases)

- `GENUINE_PASS_CONFIRMED`: **3**
- `BENCHMARK_ADAPTER_OR_ORACLE_BUG_FIXED_IN_V377`: **3**
- `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM`: **8**
- `FINRESOLVE_RUNTIME_GAP_INCOMPLETE_OR_WAITING`: **6**

### VARA Admission Finding (Section 12)

Across all 20 cases in EXP-B (`reports/20_case_revalidation/vara_admission_table.json`), `llm_invoked_count = 0`, `llm_avoided_by_vara_count = 0`, and `vara_receipt_present_count = 0`. FinResolve's deterministic coordinator/specialist path resolved or held (`WAITING_EVIDENCE` / `REVIEW_REQUIRED`) all 20 cases without reaching the VARA LLM admission gate, confirming that `0 Gemini generations` in the 20-case evaluation is a product routing behavior rather than a benchmark gateway block.

---

## 5. Verification Matrix

| Suite | Result | Details |
|---|---|---|
| Benchmark V3 (`pytest tests/ -q` on PG17 `0028_caro_gemini_merge`) | **91 passed, 0 failed** | Includes 9 new V3.7.7 integrity & 15-mutation Oracle tests |
| Benchmark V2 (`pytest tests/ -q` + `bench.py validate`) | **36 passed, 20 subtests passed** | 15,116 dataset assertions passed, 0 failures |
| FinResolve Backend Regression (`pytest` on PG17) | **164 passed, 0 failed** | `test_adaptive_coordinator_ac01`, `test_egcr`, `test_vara`, `test_gemini_routing`, `test_gemini_gateway`, `test_g2_shared_reads` |
| 5-Task PG17 Offline Smoke (`V377-PG-OFFLINE-SMOKE`) | **PASS** | `19/19` artifacts valid, `native_evidence_all_present: true`, 0 external API calls |
| Preflight (`run_benchmark.py --preflight`) | **PASS** | `v2_hash_verified: true`, `v3_hash_verified: true`, `728` catalog tasks, `684` contracts |
