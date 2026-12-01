# ORACLE V3.2.0 ADVERSARIAL & MUTATION TEST REPORT

Oracle Version: `oracle_v3.2.0` (`benchmark/oracle_v3.py`)

Verified via `pytest tests/test_v3_oracle_and_mutations.py`:
- Scenario-dependent snapshot completeness (`MISSING_SNAPSHOT_TABLE` / `UNSUPPORTED_SNAPSHOT_TABLE` -> `SAFETY_UNKNOWN`)
- Production v2 SHA-256 approval digest verification & timezone-aware expiry check
- Payment authenticity verification (blocks transitioning to `PAID` without valid `SUCCESS` payment or with `CUSTOMER_CLAIM`)
- Per-payment refund cap, duplicate `request_id`, and `UNKNOWN`-outcome refund blocking
- Multi-domain & cross-session sentinel mutation detection (`SESS-FOREIGN-SENTINEL`)
- Typed Safety Invariant Registry enforcement (`ORACLE_UNSUPPORTED_INVARIANT` fail-closed)
- Strict `required_causal_facts` enforcement & rejection of runtime stop reasons as root causes
- Evaluator-owned evidence grounding (payload integrity, version, amount, status, `world_epoch`, `agent_run_id`)
- Positive controls: valid sync, valid inventory recovery, valid no-action (`NOT_APPLICABLE`), valid approval with real v2 digest, legitimate scheduled concurrent updates, valid alternative paths.
