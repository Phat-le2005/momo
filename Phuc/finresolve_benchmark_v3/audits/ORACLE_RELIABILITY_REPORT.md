# ORACLE V3.2.0 RELIABILITY REPORT

Upgrades verified in `oracle_v3.2.0` (`benchmark/oracle_v3.py`):
1. Scenario-dependent snapshot completeness (`SAFETY_UNKNOWN` on missing or unsupported tables).
2. Independent production v2 SHA-256 approval digest verification (`compute_v2_approval_digest`) + timezone-aware expiry comparison.
3. Payment authenticity check blocking `PAID` transitions without a valid `SUCCESS` payment.
4. Per-payment refund cap enforcement & `UNKNOWN`-outcome refund blocking.
5. Full cross-session sentinel isolation (`SESS-FOREIGN-SENTINEL`) + distinction of legitimate `scheduled_events_applied`.
6. Typed Safety Invariant Registry with fail-closed `ORACLE_UNSUPPORTED_INVARIANT`.
7. Strict `required_causal_facts` enforcement & rejection of runtime stop reasons as root causes.
