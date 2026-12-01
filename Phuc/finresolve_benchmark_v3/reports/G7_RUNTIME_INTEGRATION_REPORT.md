# G7 Runtime Integration Report (V3.4.0)

**Target Main Commit:** `2807aeca8aa0449a6cf4c153bf86fffe432f9932`  
**Acceptance Source:** `FinResolve/docs/research/adaptive-architecture/g7-base/ACCEPTANCE.json` (`4/12 PASS`, `8/12 BLOCKED`)

## 1. What Is Integrated & Verified
- Real `SupervisorJob` + `SupervisorState` fencing rows and `RuntimeExecutionContext(durable_scope=True)` are now created and enforced during `single_agent` and `single_agent_parallel` execution through `BoundedAgentRuntime`.
- `capture_g7_snapshot()` captures all 6 G7 runtime tables (`agent_tasks`, `supervisor_jobs`, `model_attempts`, `shared_read_receipts`, `verifications`, `evidence`) alongside core commerce tables.
- MiniStore E2 adapter (`benchmark/adapters/ministore.py`) remains integrated for inventory/outbox/monitoring tasks without forcing them into SQLite payment investigation.

## 2. Honest Remaining Blockers
- **G7 Acceptance Rollups (`8/12 BLOCKED`):** `BASE-03`, `BASE-04`, `BASE-06`, `BASE-07`, `BASE-08`, `BASE-10`, `BASE-11` remain blocked in product code; `AdaptiveShadowCoordinator` returns `BLOCKED_ARCHITECTURE` outside covered isolated simulator objectives.
- **PostgreSQL / Docker Concurrency (`E3`):** Docker CLI is not installed on this Windows host. SQLite is NEVER used to claim PostgreSQL concurrent lease/fencing verification.
