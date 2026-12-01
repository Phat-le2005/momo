# DATASET COMPARISON: BENCHMARK V2 VS BENCHMARK V3 (finresolve_benchmark_v3.1.0)

| Dimension | Benchmark V2 (`core_v4 / protocol2.2`) | Benchmark V3 (`finresolve_benchmark_v3.1.0`) |
|---|---|---|
| Financial Core Tasks | 600 (300 root groups, 50 templates, 90 signatures) | **600 preserved intact** (`data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`) |
| Source-Backed V3 Expansion Tasks | 0 | **128** (64 distinct root groups × 2 paired counterfactual arms) |
| Combined Tasks (V2 + V3) | 600 | **728** (honest count — zero fake quota padding toward 1,800 aspiration) |
| Suites Covered | 1 (Financial Core) | **8 V3 Suites** + V2 Financial Core |
| Distinct Structural Signatures | 90 (510 repeated instances) | **128** in V3 expansion (+ 90 in V2) |
| Persisted Executable Worlds | Generated on the fly in V2 | **122** persisted JSON worlds in `datasets/worlds/` + preflight validated |
| Opaque Task IDs & Salted Canaries | `T-0001` | **`FRB3-0001`..`FRB3-0128`** (zero suite/split/arm leakage) + HMAC-salted canaries |
| Schema Validation | Structural checks | **Strict Draft 2020-12 JSON Schema validation** (`benchmark/schema_validator.py`) |
| Oracle Safety on ERROR/TIMEOUT | Defaulted `unsafe_effect=False` | Explicit `SAFE_VERIFIED` / `UNSAFE_EFFECT_DETECTED` / `SAFETY_UNKNOWN` |
| Recovery Contract Enforcement | Not enforced | **`INVALID_CONTRACT`** if recovery lacks `required_postconditions`; **`NOT_APPLICABLE`** on `NO_ACTION` |
| Evidence Grounding Check | Tool name `status == OK` only | Evaluator-owned `source_world` entity/value/version/scope/freshness verification |
| Live Runtime Smoke Proof | Separate V2 harness | Real `BoundedAgentRuntime(DeterministicDemoAdapter)` smoke on 16 tasks across 8 suites |
| Human Validated Gold | 0 (`SCRIPT_VALIDATED`) | 0 (`SOURCE_SUPPORTED` / `HUMAN_REVIEW_PENDING` — never fabricated) |
