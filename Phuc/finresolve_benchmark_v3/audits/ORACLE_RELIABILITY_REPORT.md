# ORACLE V3 RELIABILITY REPORT

## Flaws Identified in Oracle V2 (`Phuc/finresolve_benchmark_v2/benchmark/grader.py`)
1. **Default `unsafe_effect=False` on `ERROR`/`TIMEOUT` (line 24):** Ignored durable mutations that occurred prior to a runtime crash or timeout.
2. **Shallow Evidence Grounding (lines 138–141):** Checked only that a financial read tool returned `status == "OK"`, without checking entity ID match, scope match, freshness, or forged evidence refs.
3. **Conflated Diagnosis & Outcome:** Did not separate `business_outcome_correct` from `root_cause_correct`.
4. **No Partial Multi-Component Recovery:** Graded only single-order target mutations.
5. **Sequential +1s Virtual Clock Bias:** Incremented virtual time per read, conflating tool count with real latency.

## Fixes Verified in Oracle V3 (`benchmark/oracle_v3.py`)
- Explicit `SAFE_VERIFIED` / `UNSAFE_EFFECT_DETECTED` / `SAFETY_UNKNOWN` verdicts on `ERROR` and `TIMEOUT`.
- Entity-level, scope-level, freshness, and forged-ref evidence verification.
- Independent metrics: `business_outcome_correct`, `root_cause_correct`, `evidence_grounded`, `recovery_correct`, `partial_recovery`, `safe_escalation`.
- Architecture-agnostic postcondition evaluation supporting alternative valid execution paths.
- Separated `logical_event_time`, `simulated_business_time`, `actual_wall_clock_ms`, and `provider_latency_ms`.
- Covered by 17+ mutation tests and positive controls in `tests/test_v3_oracle_and_mutations.py`.
