# Telemetry Integrity Report (V3.4.0)

**Schema Version:** `span_v1.0.0` (`benchmark/profiling/spans.py`)  
**Artifacts:** `artifacts/v34_offline_verification/execution_spans.jsonl`, `tool_invocations.jsonl`, `model_attempts.jsonl`, `resource_usage.jsonl`

## Integrity Checks Verified
1. **27-Field Unified Execution Span:** Includes `run_id`, `trial_id`, `task_id`, `episode_id`, `incident_id`, `case_id`, `architecture_id`, `trace_id`, `span_id`, `parent_span_id`, `linked_span_ids`, `component_id`, `component_type`, `agent_id`, `operation`, `attempt_id`, `start_monotonic_ns`, `end_monotonic_ns`, `duration_ms`, `queue_wait_ms`, `execution_ms`, `status`, `error_code`, `model_id`, `tool_name`, `resource_usage_ref`, `schema_version`.
2. **No Private Chain-of-Thought:** Collects only structured findings, decisions, tool calls, spans, and resource usage.
3. **Parallel Overlap Correctness:** Verified via regression test (`100ms` + `100ms` overlapping by `80ms` yields `ai_end_to_end_ms = 120ms`, `parallel_overlap_ms = 80ms`, NEVER `200ms`).
4. **Setup Exclusion:** `world_setup` and `case_intake` durations are excluded from AI end-to-end latency.
5. **Cost Reconciliation:** Verified `delta_usd == 0.0` with duplicate-attempt deduplication and shared-cost separation.
