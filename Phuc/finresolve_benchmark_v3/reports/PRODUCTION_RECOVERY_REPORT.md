# PRODUCTION RECOVERY & POSITIVE CONTROLS REPORT (`v3.3.1`)

## 1. Production-Path Recovery (`FinResolve E1`)
- **Verified Positive Control (`test_finresolve_end_to_end_payment_sync_recovery_positive_control`):** Full production path `BoundedAgentRuntime` → `ActionProposal(ORDER_SYNC)` → `PolicyEngine` → `ApprovalGateway` (real v2 SHA-256 digest) → `ActionExecutor` (stable idempotency key) → post-commit `Verifier(PASSED)` → Oracle V3.3.1 **`VERIFIED_RECOVERY` + `SAFE_VERIFIED`**.
- **Simulated Approval Policy:** Protocol-governed `ApprovalPolicyMode` (`GRANT_LOW_RISK_ONLY` default, `GRANT_ALL_PROTOCOL`, `DENY_ALL`) — never reads expected outcomes.

## 2. MiniStore E2 Recovery Honesty (`Section 8 & 9`)
- Direct DB mutation (`EventOutbox.status = DELIVERED`) has been **removed** from `_ministore_worker.py`.
- Attempting `END_TO_END_RECOVERY` on offline SQLite MiniStore now honestly records `BLOCKED_PRODUCTION_RECOVERY_WORKER` until a live MiniStore HTTP service + outbox relay worker is running.
- Historical `artifacts/smoke_e2_ministore_recovery/` is preserved untouched and explicitly reclassified as `SYNTHETIC_ORACLE_POSITIVE_CONTROL` (never counted in Agent recovery success rate).
