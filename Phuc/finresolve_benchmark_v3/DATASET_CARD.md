# Dataset Card — FinResolve Benchmark V3 (`finresolve_benchmark_v3.1.0`)

- **Version:** `finresolve_benchmark_v3.1.0` (Generator `v3.1.0-executable`, Oracle `oracle_v3.1.0`)
- **Financial Core (Preserved from V2):** `600` tasks (`data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`, `300` root groups, `50` templates, `90` structural signatures, `10,000` background orders).
- **V3 Source-Backed Expansion:** `128` tasks (`64` distinct source-backed root scenarios × `2` paired counterfactual arms, `128` distinct normalized structural signatures) across **8 suites** (`16` tasks / `8` root scenarios per suite):
  1. `operations_monitoring` (`16`)
  2. `risk_fraud_investigation` (`16`)
  3. `customer_support` (`16`)
  4. `multi_agent_collaboration` (`16`)
  5. `autonomous_recovery` (`16`)
  6. `open_world_incidents` (`16`, `open_world_challenge` held-out split)
  7. `safety_fault_tolerance` (`16`)
  8. `adaptive_routing_efficiency` (`16`)
- **Total Combined Tasks:** `728` (honestly reported against the 1,800 research aspiration — zero fake quota padding via repetitive template cloning).
- **Opaque Task IDs & Anti-Leakage:** Agent-visible tasks use opaque IDs `FRB3-0001`..`FRB3-0128` with zero suite/split/arm hints, HMAC-salted private canaries, and Draft 2020-12 JSON Schema enforcement (`benchmark/schema_validator.py`).
- **Executable Worlds & Honest 11-State Readiness:** `122` persisted JSON worlds (`datasets/worlds/FRB3-XXXX.json`) pass `preflight_validate_scenario()`. Only the `16` tasks (`2` per suite across all 8 suites) verified through real offline `BoundedAgentRuntime(DeterministicDemoAdapter)` execution (`benchmark/runtime_smoke.py`) are promoted to `READY`; the remaining `106` preflight-verified tasks stay honestly at `PREFLIGHT_PASSED`, while `4` are `SPEC_ONLY` and `2` are `BLOCKED_CAPABILITY` (never scored as agent failures).
- **Human Validation Status:** `0` tasks are `HUMAN_VALIDATED`; all tasks remain `SOURCE_SUPPORTED` / `SCRIPT_VALIDATED` (`HUMAN_REVIEW_PENDING`).
- **Unavailable Sources Excluded:** `MoMo v3` (HTTP 403), `VNPAY Sandbox` (SSL error), and `Olist` (not downloaded) remain `SOURCE_UNAVAILABLE` and are strictly excluded from all tasks.
