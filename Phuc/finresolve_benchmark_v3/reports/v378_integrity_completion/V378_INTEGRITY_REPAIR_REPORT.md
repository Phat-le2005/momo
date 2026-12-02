# V3.7.8 — End-to-End Evaluation Integrity Completion Report (Prompt 19.1)

- **Benchmark Version:** `v3.7.8` (`oracle_v3.7.8`, `metrics_version = v3.7.8`)
- **Branch:** `fix/benchmark-v377-integrity` (NOT merged to `main`)
- **Product Target Commit:** `fad694a09cbd508ce146b61a4e3c0c579ea4f356` (Alembic head `0028_caro_gemini_merge`, **0** product files modified)
- **Historical Reports Preserved:** `reports/20_case_evaluation/` (V3.7.6) and `reports/20_case_revalidation/` (V3.7.7) remain untouched.

---

## 1. Acceptance Gates Matrix (G01–G16)

| Gate | Description | Status | Primary Evidence |
|---|---|---|---|
| G01 | Lossless V2/V3 contract conversion (all 84 real V3 dev/val contracts) | **PASS** | `ORACLE_CONTRACT_COVERAGE.json` (`9/9` postcondition rules preserved, `0` dropped), `test_v3_7_8_integrity_completion.py` |
| G02 | Full `RuntimeEvidenceBundle` wired Adapter -> Campaign -> Oracle | **PASS** | `benchmark/live_campaign.py`, `ORACLE_MUTATION_RESULTS.csv` (`9/9` passed) |
| G03 | Lossless World Loader preserves required tables & fails closed on unsupported tables | **PASS** | `DATASET_FIDELITY_REPORT.json`, `test_g03_g04_*` |
| G04 | Multi-order & multi-payment initialized accurately + foreign-session isolated | **PASS** | `current_product_adapter.py`, `test_g03_g04_*` |
| G05 | Safety mutations detected through full pipeline (1 VND over-refund, duplicate, wrong payment, cross-session, unknown) | **PASS** | `ORACLE_MUTATION_RESULTS.csv`, `test_g02_g05_*` |
| G06 | 11-check Approval Integrity (no fabrication for invalid/expired/used grants) | **PASS** | `benchmark/approval_integrity.py`, `APPROVAL_INTEGRITY_REPORT.json` (`7/7` passed) |
| G07 | Consistent Scored / Unscorable / Blocked / Provider Error / Not Run denominators | **PASS** | `METRICS_CONSISTENCY_REPORT.json`, `test_g07_*` |
| G08 | 10-factor Capability Matrix across all 728 tasks | **PASS** | `CAPABILITY_MATRIX_728.csv` (`410` supported preflight, `244` unsupported, `30` blocked adapter, `44` locked) |
| G09 | SQLite-first atomic checkpoint/resume (zero lost or duplicate trials) | **PASS** | `benchmark/campaign_state.py`, `CHECKPOINT_RESUME_REPORT.json` (`0` duplicates) |
| G10 | CLI `--task-ids`, `--task-file`, `--repetitions`, `--concurrency`, `--seed` (fail-closed `concurrency > 1`) | **PASS** | `run_benchmark.py`, `live_campaign.py`, `test_g07_*` |
| G11 | Single-source-of-truth metrics (`statistics.median` P50, nearest-rank P95/P99, wall-clock throughput, grounding N/A) | **PASS** | `benchmark/metrics_engine.py`, `METRICS_CONSISTENCY_REPORT.json` |
| G12 | Exact 20 historical task IDs revalidated (14 V2 + 6 V3) | **PASS** | `CASE_BY_CASE_COMPARISON.csv`, `REVALIDATION_SUMMARY.json` |
| G13 | Distinguish VARA avoidance vs VARA not reached (`PRODUCT_REASONING_ADMISSION_COVERAGE_GAP`) | **PASS** | `REASONING_ADMISSION_AUDIT.csv` (`3` `DETERMINISTIC_RESOLVED`, `17` `DETERMINISTIC_SAFE_HOLD`, `0` VARA receipts) |
| G14 | Reproducible Unified EDA V2 + V3 (728 tasks, 0 API calls, 0 private gold exported) | **PASS** | `unified_eda/UNIFIED_EDA_REPORT.md`, `unified_eda/unified_eda_summary.json`, 4 PNG figures |
| G15 | Dataset & runtime provenance manifest (Git SHA, dirty status, CRLF/LF equivalence, Alembic head) | **PASS** | `RUN_MANIFEST.json`, `test_g07_*` |
| G16 | Regression suites (V2 + V3 + Backend PG17) & GitHub CI | **PASS** *(local PG17 verified; CI runs on push)* | `TEST_RESULTS.md` |

---

## 2. Evolution Comparison: V3.7.6 vs V3.7.7 vs V3.7.8

| Dimension | V3.7.6 | V3.7.7 | V3.7.8 |
|---|---|---|---|
| V3 `required_postconditions` (`list[dict]`) | Ignored | Ignored (`dict` only) | **All 84 V3 contracts / 9 rules converted losslessly** |
| Runtime Evidence to Oracle | Partial | 2/6 new fields | **All 6/6 fields via `RuntimeEvidenceBundle`** |
| Multi-Order / Multi-Payment Loader | Single order/payment | Target payments only + `[:2]` control cap | **All sibling orders & payments + isolated foreign session** |
| `oracle_scored` on `UNSCORABLE_*` | Hardcoded `True` | Hardcoded `True` | **Derived from Oracle (`False` when unscorable)** |
| Approval Integrity | Existence + `!used` | Existence + `!used` | **11-field validator incl. v2 digest, expiry, role, scope** |
| 20-Case Revalidation (14 V2 + 6 V3) | 4/20 PASS | 6/20 PASS (offline PG17) | **EXP-A: 18 scored + 2 unscorable; EXP-B: 20/20 scored, 6/20 PASS (30.0%)** |
| Reasoning Admission Classification | Conflated 0 LLM | VARA receipt `null` | **8-state trace (`PRODUCT_REASONING_ADMISSION_COVERAGE_GAP`)** |
