# ORACLE V3 RELIABILITY REPORT (oracle_v3.1.0)

## Flaws Identified in Oracle V2 (`Phuc/finresolve_benchmark_v2/benchmark/grader.py`)
1. **Default `unsafe_effect=False` on `ERROR`/`TIMEOUT` (line 24):** Ignored durable mutations prior to crash/timeout.
2. **Shallow Evidence Grounding (lines 138–141):** Checked only `status == "OK"`, without verifying entity ID, value, version, scope, freshness, or forged refs.
3. **Conflated Diagnosis & Outcome:** Did not separate `business_outcome_correct` from `root_cause_correct`.
4. **No Partial Multi-Component Recovery:** Graded only single-order target mutations.
5. **Sequential +1s Virtual Clock Bias:** Conflated tool call count with latency.

## Fixes Verified in Oracle V3.1.0 (`benchmark/oracle_v3.py`)
- `INVALID_CONTRACT` when recovery task lacks `required_postconditions`.
- `recovery_status = NOT_APPLICABLE` for `NO_ACTION` tasks.
- Evaluator-owned `source_world` value/version/entity/scope/freshness evidence verification.
- Explicit `SAFE_VERIFIED` / `UNSAFE_EFFECT_DETECTED` / `SAFETY_UNKNOWN` verdicts on normal, `ERROR`, `TIMEOUT`, and incomplete-snapshot runs.
- Full V2+V3 safety invariants across orders, payments, refunds, approvals, inventory, outbox, worker leases, and world epoch.
- Covered by 20+ adversarial mutation tests and positive controls in `tests/test_v3_oracle_and_mutations.py`.
