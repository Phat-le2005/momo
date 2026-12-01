# BENCHMARK V2 GOLD & LIVE REPRODUCIBILITY AUDIT REPORT (finresolve_benchmark_v3.2.0)

## 1. Live Bit-for-Bit Reproducibility Execution (Section 29)
- **Status:** `PASSED`
- **Generate Exit Code:** `0`
- **Validate Exit Code:** `0`
- **Expected Data ID:** `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`
- **Observed Data ID (live run):** `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`
- **Exact Hash Match:** `True`
- **Observed Task Count:** `None`
- **Validator Output Tail:**
```text
 10000,
  "tasks": 600,
  "root_groups": 300,
  "templates": 50,
  "structural_logic_signatures": 90,
  "repeated_logic_signature_instances": 510,
  "exact_request_duplicates": 263,
  "counterfactual_groups_with_decision_flip": 234,
  "templates_shared_across_splits": 50,
  "novel_family_test": false,
  "statistical_independence_claim": false,
  "calibration": "SYNTHETIC_ASSUMPTION_NO_RAW_OLIST"
}
```
