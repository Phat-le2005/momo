# DATASET LIMITATIONS & HONEST DISCLOSURE (finresolve_benchmark_v3.2.0)

1. **Known Fixtures vs Blind Test:** All 128 V3 tasks in `v3_catalog.py` are **known fixtures**. An independent blind hidden benchmark is **`NOT_AVAILABLE`** in this repository.
2. **MiniStore Adapter Blocker:** `12` tasks requiring `outbox_events` / operational `telemetry` are honestly marked `BLOCKED_RUNTIME_ADAPTER` until a MiniStore sandbox runner is connected.
3. **Structured Diagnosis Gap in Current Runtime:** `BoundedAgentRuntime` does not emit structured `diagnosed_root_cause` or `causal_facts`, so `oracle_pass` on offline `DeterministicDemoAdapter` is `0` while `business_outcome_correct` and `SAFE_VERIFIED` are reported separately.
4. **Canonical Semantic Uniqueness:** Out of 128 tasks, `42` have unique canonical semantic signatures (healthy controls share canonical healthy signatures across suites).
5. **Human Validation:** `0` tasks are `HUMAN_VALIDATED`.
6. **Unavailable External Sources:** `MoMo v3` (HTTP 403), `VNPAY` (SSL error), `Olist` (not downloaded) remain `SOURCE_UNAVAILABLE` and excluded.
