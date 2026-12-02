# TEMPORAL EXECUTION & CLOCK SEPARATION REPORT (`v3.3.0`)

- **Boundary-Aware Scheduler (`benchmark/engine/scheduler.py`):** Fires events at `BEFORE_INVESTIGATION`, `AFTER_SOURCE_READ`, `BEFORE_PROPOSAL`, `AFTER_APPROVAL`, `BEFORE_EXECUTION`, `AFTER_SOURCE_EFFECT`, `DURING_VERIFICATION`, `AT_LOGICAL_TIME` (never dumps all events blindly before investigation).
- **Source Event Attribution Ledger:** Every triggered event records `event_id`, `event_type`, `boundary`, `origin="SCHEDULED_EXTERNAL_EVENT"`, `table`, `entity_id`, and `mutated_fields`; untriggered events are reported via `unreached_events()`.
- **Separated Clocks:** `logical_event_time`, `simulated_business_time`, `monotonic_execution_ms`, `provider_latency_ms`, and `queue_latency_ms` (zero +1s-per-read virtual clock distortion).
