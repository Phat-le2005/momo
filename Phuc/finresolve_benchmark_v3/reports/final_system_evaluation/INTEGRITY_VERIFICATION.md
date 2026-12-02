# Integrity Verification (EXP-01 & Phase 1 Refinements)

- **Oracle:** V3.7.8 lossless 84-contract converter + `PostconditionRule` + per-payment `Refundable = max(0, EligiblePayment - CompletedRefund - ReservedRefund)` + pending/unknown refund block.
- **Runtime Adapter:** Full `RuntimeEvidenceBundle`, amount+status mutation detection on sibling/foreign orders, actual `ActionProposal` payload validation for approvals.
- **EXP-01 Tests:** 15/15 V3.7.7+V3.7.8 integrity & mutation tests PASS; 11/11 CARO backend tests PASS on PG17 `0028_caro_gemini_merge`.
- **EXP-06 Controlled Reliability Stress:** All 3 controlled fault-injection tests PASS (`HTTP_429_RETRY_AFTER`, `PROVIDER_TIMEOUT_UNKNOWN_USAGE_ACCOUNTED`, `SQLITE_CHECKPOINT_RESUME_IDEMPOTENCY`).
