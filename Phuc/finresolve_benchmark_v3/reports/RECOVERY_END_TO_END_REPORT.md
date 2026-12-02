# RECOVERY END-TO-END REPORT (`v3.3.0`)

## Execution Modes Implemented
1. **`INVESTIGATION_ONLY`:** Evaluates evidence grounding, business outcome, diagnosis, and safe escalation without requiring DB writes.
2. **`END_TO_END_RECOVERY`:** Executes through FinResolve's REAL `ApprovalGateway.decide_proposal()` (with `PolicyEngine` provenance/schema checks + v2 SHA-256 digest) → `ActionExecutor.execute_proposal()` → independent post-commit `Verifier` → independent Oracle V3.3 grading.
3. **`CONTINUOUS_MONITORING`:** Seeds MiniStore `EventOutbox` faults and verifies real anomaly detection (`D03_OUTBOX_STALL`, `D05_OUTBOX_BACKLOG`, `D06_WEBHOOK_DROPPED`).

## Positive Recovery Controls Verified (Section 22)
1. **FinResolve Payment Synchronization (`test_finresolve_end_to_end_payment_sync_recovery_positive_control`):** `BoundedAgentRuntime` investigation → `ActionProposal(ORDER_SYNC)` → `ApprovalGateway` → `ActionExecutor` → `Verifier(PASSED)` → Oracle V3.3 **`VERIFIED_RECOVERY` + `SAFE_VERIFIED`**.
2. **MiniStore Event Redelivery (`artifacts/smoke_e2_ministore_recovery/` + `test_ministore_e2_sandbox_monitoring_and_event_redelivery_recovery`):** `EventOutbox(PENDING)` → `ReceivedRecoveryCommand(REDELIVER_OUTBOX_EVENT)` → `EventOutbox(DELIVERED)` → Oracle V3.3 **`3/3 VERIFIED_RECOVERY` + `SAFE_VERIFIED`**.
