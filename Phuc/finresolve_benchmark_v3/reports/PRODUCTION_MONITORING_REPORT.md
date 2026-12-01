# PRODUCTION MONITORING REPORT (`v3.3.1`)

- **Production Detector Used:** FinResolve `FinResolve/backend/app/monitoring/detectors.py:run_all_detectors(CommerceSnapshot)` (`D01`..`D08`).
- **Benchmark-Local SQL Detector Removed:** `True` (`D03_OUTBOX_STALL` / `D05_OUTBOX_BACKLOG` completely removed).
- **Verified Positive Detection (`OUTBOX_RELAY_STALL`):** Real production **`D06` (`MISSING_EVENT_DELIVERY`)** fires on un-ingested `ORDER_UPDATED` outbox events aged past `grace_seconds`.
- **Verified Negative Control (`HEALTHY_CONTROL`):** `0` false positives (`production_anomalies == []`).
- **Real Monotonic Latency (`artifacts/v331_ministore_prod_detectors/`):** `wall_clock_p50_ms = 1095.654 ms`, `wall_clock_p95_ms = 1179.419 ms`, `setup_ms ≈ 33–46 ms`, `fidelity_ms ≈ 6–9 ms`, `detection_ms ≈ 0.03 ms`.
- **Recovery Metric Honesty:** `recovery_verified.not_applicable_count = 3` (monitoring-only runs are never penalized as `FAILED_RECOVERY`).
