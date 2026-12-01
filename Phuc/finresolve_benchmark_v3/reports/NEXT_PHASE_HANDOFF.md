# Next Phase Handoff — Benchmark V3.2 -> Live Pilot & G7 Completion

**Current Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`  
**Base Commit (`origin/main`):** `2807aeca8aa0449a6cf4c153bf86fffe432f9932`

## Ready Next Actions (In Priority Order)
1. **Stage 3 Live AI Pilot (Operator-Authorized):**
   - Set `GEMINI_API_KEY` and invoke `ProductRuntimeAdapter(allow_live_llm=True)` on the `development` split (`k=3` trials per task for `Pass^3`) across Arms A, B, C, and D (`finance_agent` with live LLM planner) to measure real Track A AI Intelligence vs Track C efficiency trade-offs.
2. **Unblock G7 Rollups (`Arm E`):**
   - Complete `BASE-03`, `BASE-04`, `BASE-06`, `BASE-07`, `BASE-08`, `BASE-10`, `BASE-11` on `FinResolve/backend`, then wire active `SupervisorJob` leasing into `ProductRuntimeAdapter._run_adaptive_g7_simulator` so Arm E executes end-to-end against identical tasks and worlds.
3. **E2 MiniStore Integration for Arm A–E:**
   - Extend `ProductRuntimeAdapter` to route `MINISTORE_ADAPTER_REQUIRED` tasks to `benchmark/adapters/ministore.py` so inventory/outbox tasks transition from `SAFETY_UNKNOWN` (in SQLite) to `SAFE_VERIFIED` / `VERIFIED_RECOVERY` (in E2 MiniStore).
4. **Human Gold Review & Dataset Expansion:**
   - Conduct human domain review on `development` + `validation` contracts (moving `gold_review_status` from automated draft to `HUMAN_VALIDATED` only after sign-off) before scaling toward 1,800 tasks.
