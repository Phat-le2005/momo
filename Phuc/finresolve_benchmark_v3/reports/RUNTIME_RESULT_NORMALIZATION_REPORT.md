# RUNTIME RESULT NORMALIZATION REPORT (finresolve_benchmark_v3.2.0)

- **Adapter Version:** `v3.2.0-sqlite-simulator-adapter`
- **Execution Mode:** `INVESTIGATION_ONLY` (clearly separated from `END_TO_END_RECOVERY`)
- **Diagnosis Mapping Fix:** `BoundedAgentRuntime` does NOT emit a structured business root-cause enum; normalizer reports `diagnosed_root_cause = "NOT_REPORTED"` instead of mapping `inv.stop_reason` or `inv.final_state` to `diagnosed_root_cause`.
- **Evidence Extraction Fix:** Preserves raw `obs.data` as `payload`, `obs.args`, `obs.source`, `obs.source_ref`, `obs.observed_at`, and `inv.known_evidence_refs` without fabricating entity IDs or injecting world scope metadata.
- **Status Separation:** Distinguishes `runtime_status`, `termination_reason`, `workflow_state`, `outcome`, `diagnosed_root_cause`, and `oracle_verdict`.
