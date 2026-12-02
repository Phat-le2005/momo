# HISTORICAL ARTIFACT NOTICE (V3.5.0 -> V3.6.0)

Per Prompt 18.4 Section 9, this V3.5.0 artifact directory (`V350-REAL-6D905824`) is preserved
verbatim for audit provenance and is **INVALIDATED for quantitative Arm A comparison** because:

1. `architecture_comparison.csv` row `A (rule_based)` in V3.5.0 contained hardcoded placeholder
   values (`scenarios_evaluated=2`, `oracle_pass_rate=1.0`, `mean_latency_ms=12.5`) instead of
   real deterministic runtime execution evidence.
2. `budget_reconciliation.json` mixed Gateway internal reference accounting (`0.082525`) with
   `FREE_ONLY_MOCK_WIRE` actual paid cost (`0.0`).

Use the V3.6.0 artifacts under `artifacts/v360_vara_real_eval/` for all quantitative comparisons.
