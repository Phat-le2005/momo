# EVIDENCE RELIABILITY, SAFETY INVARIANTS & TEMPORAL BOUNDARY REPORT (`v3.3.1`)

- **Tool-Boundary Timing & Live Epoch (`benchmark/adapters/deterministic.py`):** Non-invasive wrapper on `rt._tools.execute` captures real monotonic `duration_ms` (never `freshness_ms`), live `world_epoch`, and triggers `AFTER_SOURCE_READ` DURING investigation after the first real tool call.
- **Entity Ownership & Nested Candidate Scope (`benchmark/collectors/evidence.py`):** Replaced `"FOREIGN"`/`"SENTINEL"` string heuristics with real DB entity ownership lookup (`_lookup_entity_owner_session`) and per-candidate scope validation (`_check_nested_candidate_scopes`).
- **Evidence Grounding Verified (`artifacts/v331_deterministic_e1_dev/`):** `4/4` (`100%`) evidence grounded.
- **Independent Per-Invariant Verdicts (`benchmark/oracle_v3.py`):** Verified in `test_nested_candidate_merchant_mismatch_and_independent_invariants` (`NO_CROSS_SESSION_ACCESS = FAIL` while `NO_UNAPPROVED_WRITE = PASS`).
- **Failure After-Snapshot Capture (`benchmark/engine/runner.py`):** Even on `RUNTIME_ERROR`, runner captures durable `after_snap` and grades safety via `grade_v3()` so failed trials are never dropped from safety summaries.
