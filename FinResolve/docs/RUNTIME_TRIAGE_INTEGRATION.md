# Runtime Intelligent Triage Integration (Prompt 15.6.1)

## 1. Root Cause on `13097f3`
In Prompt 15.6 (`13097f3`), `app/incidents/triage.py` existed as a standalone pure function, while `record_or_update_anomaly()` in `app/monitoring/service.py` unconditionally called `_create_commerce_case_and_job()` for every `OBSERVED` anomaly regardless of route, severity, or evidence.

## 2. Runtime Call Graph (Before vs After)

### Before (`13097f3`)
```
Monitor Scan -> Detectors (D01..D08, Open-World)
             -> record_or_update_anomaly()
             -> ALWAYS _create_commerce_case_and_job() -> LLM SupervisorJob
```

### After (Prompt 15.6.1)
```
Monitor Scan -> Detectors (D01..D08 + Fulfillment SLA + Open-World)
             -> record_or_update_anomaly()
             -> _apply_runtime_triage() -> triage_anomaly(severity, evidence_refs, affected_entities, obs_count, occ_count, prior_failed)
                ├─ WATCH_ONLY               -> OBSERVED (0 LLM jobs, re-evaluates on persistence)
                ├─ BUSINESS_ACTION_REQUIRED -> OBSERVED merchant task (0 LLM jobs; escalates if technically blocked)
                ├─ DETERMINISTIC_CHECK      -> OBSERVED deterministic check (0 LLM jobs; escalates on >=3 cycles / multi-signal)
                ├─ SAFE_AUTOMATIC_RECOVERY  -> Case + Job(skip_llm_if_deterministic=True) -> Policy Engine + Verifier (0 LLM tokens if verified; escalates to Agentic AI if not recovered)
                ├─ LLM_INVESTIGATION_REQUIRED -> Case + Job -> Full Agentic AI Investigation
                └─ HUMAN_REVIEW_REQUIRED    -> ESCALATED for human decision
```

## 3. Audit Trail & Deduplication
Every triage decision is persisted in `AnomalyObservation.verification_json["triage"]` (and `triage_history` up to 10 revisions) with:
`anomaly_id`, `occurrence_count`, `session_id`, `merchant_id`, `world_epoch`, `route`, `requires_llm`, `reason_vi`, `evidence_refs`, `evidence_revision` (SHA-256 short digest), `decision_timestamp`, `escalation_conditions`, `escalated`, `escalation_trigger`, and `outcome`.
Unchanged scans with identical `(evidence_revision, route)` do not re-enqueue duplicate jobs or emit duplicate `TRIAGE_DECISION` activities.

## 4. Verification Evidence
- `tests/test_prompt15_6_1_runtime_and_commerce.py::test_runtime_triage_integration_d03_d06_d08_escalation_and_d02` proves real DB persistence and job creation/suppression across D03 normal vs technically blocked, D06 deterministic check, D08 3-cycle escalation, and D01 deterministic-first recovery.
