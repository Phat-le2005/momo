# FinResolve AI Architecture Audit (Commit `2807aeca8aa0449a6cf4c153bf86fffe432f9932`)

**Audit Date:** 2026-12-01  
**Target Branch / Commit:** `origin/main` @ `2807aeca8aa0449a6cf4c153bf86fffe432f9932` (`Merge G7 adaptive architecture development base (#5)`)  
**Scope:** Read-only code audit of `FinResolve/backend/app/` and `FinResolve/docs/research/adaptive-architecture/g7-base/` to ground **Benchmark V3.2 — Agentic AI Evaluation**.

> [!IMPORTANT]
> **Anti-Overclaiming Declaration:** G7 Adaptive Architecture on `main` (`2807aec`) is a **development base**, NOT a complete production rollout. Per `FinResolve/docs/research/adaptive-architecture/g7-base/ACCEPTANCE.json`, **4/12** base rollups are `PASS` (`BASE-01`, `BASE-02`, `BASE-05`, `BASE-09`) and **8/12** are `BLOCKED` (`BASE-03`, `BASE-04`, `BASE-06`, `BASE-07`, `BASE-08`, `BASE-10`, `BASE-11`, `BASE-12`). Every component below is classified honestly as `Implemented`, `Verified`, `Partial`, `Experimental`, or `Unsupported`.

---

## 1. Runtime & Orchestration Inventory

| Component | Source Path | Key Classes / Entrypoints | Feature Flags (`app/core/config.py`) | Status | Evidence & Notes |
|---|---|---|---|---|---|
| **Bounded Single-Agent Runtime** | `app/ai_core/runtime.py` | `BoundedAgentRuntime`, `DeterministicDemoAdapter`, `LLMModelAdapter` | `model_mode` (`DEMO_RULES` default / `GEMINI_LIVE`) | **Verified** | Enforces `max_steps=6`, `max_replans=2`, wall-clock deadline, token budget, DB-backed authoritative payment proof verification, and read-only proposal boundary (`ActionProposal`). |
| **B1 Parallel Read DAG & Scheduler** | `app/ai_core/task_graph.py`, `app/ai_core/task_scheduler.py`, `app/ai_core/case_parallel.py`, `app/ai_core/shared_reads.py` | `validate_read_task_graph`, `ReadTaskScheduler`, `GlobalReadGovernor`, `SharedReadAdmission`, `ParallelCaseReview` | `agent_parallel_tools_enabled` (`False`), `agent_max_parallel_reads=3`, `agent_max_global_parallel_reads=6`, `agent_max_source_parallel_reads=4` | **Verified** | Validated in `ACCEPTANCE.json` (`BASE-05` PASS: two supervisor processes share G1/B1 admission without breaching caps). |
| **Independent Agent Runtime & Registry** | `app/ai_core/agents/runtime.py`, `app/ai_core/agents/registry.py`, `app/ai_core/agents/scoped_tools.py`, `app/ai_core/agents/budget.py` | `IndependentAgentRuntime`, `AgentRegistry`, `build_default_agent_registry`, `BudgetNode`, `DeadlineController` | Per-agent `AgentActivationState` (`ENABLED` / `EXPERIMENTAL` / `DISABLED`) | **Implemented** | 7 foundational roles registered: **`finance_agent` is `ENABLED`** with specialized domain hooks (`app/ai_core/agents/finance/`). `operations_agent`, `risk_agent`, `support_agent` are **`EXPERIMENTAL`**. `supervisor_agent`, `critic_agent`, `recovery_agent` are **`DISABLED`**. |
| **Specialized Finance Agent** | `app/ai_core/agents/finance/` | `FinanceContextBuilder`, `FinanceEvidenceValidator`, `FinanceInvestigationResult` | Registered in `build_default_agent_registry()` (`ENABLED`) | **Verified** | Read-only financial evidence reconciliation, strict payment-order binding, refund cap checks, structured findings. |
| **Adaptive Shadow Coordinator (G7)** | `app/ai_core/adaptive_coordinator.py`, `app/ai_core/adaptive_integration.py`, `app/ai_core/adaptive_tasks.py`, `app/ai_core/adaptive_objectives.py` | `AdaptiveShadowCoordinator`, `ShadowReport`, `RecoveryReceipt`, `enabled_for_case`, `ObjectiveRegistry` | `adaptive_coordinator_enabled` (`False`), requires `source_mode == MOCK` and `case.source_system == "SIMULATOR"` | **Partial** | Works in isolated simulator scenarios (`BASE-01`, `BASE-02`, `BASE-05`, `BASE-09` PASS). **8/12** G7 rollups remain `BLOCKED` (cross-source provenance sharing, fine-grained read-set generations, whole-wire overflow trust matrix, unknown/lost response lifecycle, mixed-worker drain/rollback, V3 adapter acceptance). |
| **Managed Gemini Gateway & Budget** | `app/ai_core/gemini_gateway.py`, `app/ai_core/gemini_budget.py`, `app/ai_core/gemini_provider.py`, `app/ai_core/context_packet.py` | `ManagedGeminiAdapter`, `GeminiAttempt`, `compile_packet`, `DecisionObligation` | `model_mode`, `gemini_api_key` | **Partial** | Unified gateway attempt accounting exists (`GeminiAttempt`), requires `google-auth[requests]>=2.40`. Whole-wire overflow matrix (`BASE-08`) remains `BLOCKED`. |
| **Policy Engine, Approval & Recovery Skills** | `app/policy/engine.py`, `app/policy/approval.py`, `app/policy/executor.py`, `app/policy/recovery_skills.py` | `PolicyEngine`, `ApprovalGateway`, `ActionExecutor`, `RecoverySkill`, `RecoverySkillBinding` | Always active (hard boundary) | **Verified** | Deterministic v2 SHA-256 approval digest verification, strict idempotency keys, optimistic locking, extensible recovery skill registry (`BASE-09` PASS). |
| **Monitoring & Anomaly Detection** | `app/monitoring/detectors.py`, `app/monitoring/service.py`, `app/monitoring/worker.py`, `app/monitoring/recovery_planner.py`, `app/monitoring/fulfillment_sla.py` | `detect_anomalies`, `DetectedAnomaly`, `StructuredRecoveryPlan` | `source_mode` (`MOCK` / `MINISTORE`) | **Implemented** | Production anomaly detectors operate against MiniStore/Commerce schemas; `include_missing_events=True` detects silent webhook drops. |
| **Incidents, Triage & Taskforce** | `app/incidents/triage.py`, `app/incidents/correlator.py`, `app/incidents/grouping.py`, `app/incidents/taskforce.py`, `app/incidents/intelligence.py` | `triage_anomaly`, `IncidentCase` | Coupled with Supervisor/Monitoring | **Implemented** | Deterministic triage & incident grouping; feeds `AdaptiveShadowCoordinator` in simulator mode. |
| **Supervisor & Open-World Challenges** | `app/supervisor/worker.py`, `app/supervisor/service.py`, `app/supervisor/challenges.py`, `app/models/supervisor.py`, `app/models/open_world.py` | `SupervisorJob`, `AgentTask`, `SharedReadConsumer` | `adaptive_coordinator_enabled` | **Partial** | Durable job leasing & fencing implemented; mixed-worker drain/rollback (`BASE-11`) and concurrent `UNKNOWN` action recovery (`BASE-10`) remain `BLOCKED`. |
| **Knowledge, Policy RAG & Memory** | `app/knowledge/policy_rag.py`, `app/knowledge/policy_lookup.py`, `app/knowledge/agent_memory.py`, `app/knowledge/experience_memory.py` | `PolicyLookup`, `AgentMemory`, `ExperienceMemory` | `memory_shared_enabled=False`, `memory_persistent_enabled=False`, `memory_execution_mode="SEQUENTIAL"` | **Experimental** | Policy lookup is active; shared & persistent cross-run memory are feature-flagged off by default. |
| **MiniStore Commerce Target** | `MiniStore/` | FastAPI + SQLAlchemy commerce service (orders, payments, refunds, inventory, outbox) | `COMMERCE_DATABASE_URL` | **Verified** | Runs in isolated SQLite mode (E2) for deterministic monitoring/recovery benchmarks; PostgreSQL/Docker E3 is `BLOCKED` on hosts without Docker. |

---

## 2. G7 Acceptance Rollup Summary (`ACCEPTANCE.json` @ `2807aec`)

| Rollup | Status | Summary / Blocker |
|---|---|---|
| `BASE-01` | `PASS` | Flag-off legacy route preservation & isolated simulator scope |
| `BASE-02` | `PASS` | Cooperative task checkpointing & deterministic recovery binding |
| `BASE-03` | `BLOCKED` | Multi-agent handoff & critic verification matrix incomplete |
| `BASE-04` | `BLOCKED` | Full budget/deadline exhaustion recovery across cooperative workers |
| `BASE-05` | `PASS` | Two separate supervisor processes share G1 model and B1 read admission caps |
| `BASE-06` | `BLOCKED` | Cross-source provenance sharing, grant revocation & conflict history matrix |
| `BASE-07` | `BLOCKED` | Fine-grained read-set generations & provider-capacity wakeup |
| `BASE-08` | `BLOCKED` | Complete whole-wire overflow & active scope trust matrix |
| `BASE-09` | `PASS` | Extensible recovery skill registry without escalating action authority |
| `BASE-10` | `BLOCKED` | Unknown/lost response & depleted model budget across cooperative lifecycle |
| `BASE-11` | `BLOCKED` | Mixed-worker drain/rollback & concurrent action `UNKNOWN` scenarios |
| `BASE-12` | `BLOCKED` | V3 runtime/snapshot adapter and paired development acceptance (**addressed by Benchmark V3.2**) |

---

## 3. Implications for Benchmark V3.2 Architecture Arms

1. **Arm A (`rule_based`)** -> **`READY`** offline (`BoundedAgentRuntime(DeterministicDemoAdapter)`, `model_mode=DEMO_RULES`, 0 LLM calls).
2. **Arm B (`single_agent`)** -> **`NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`** (`BoundedAgentRuntime(LLMModelAdapter)` with `agent_parallel_tools_enabled=False`, `adaptive_coordinator_enabled=False`).
3. **Arm C (`single_agent_parallel`)** -> **`NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`** (`BoundedAgentRuntime(LLMModelAdapter)` with `agent_parallel_tools_enabled=True`).
4. **Arm D (`specialized_multi_agent`)** -> **`PARTIAL_ARCHITECTURE_READY`** (Only `finance_agent` is `ENABLED` on `main`; `operations_agent`/`risk_agent`/`support_agent` are `EXPERIMENTAL`; `supervisor_agent`/`critic_agent`/`recovery_agent` are `DISABLED`. Offline deterministic planner runs for `finance_agent`; live LLM requires authorization).
5. **Arm E (`adaptive_multi_agent_g7`)** -> **`PARTIAL_G7_SIMULATOR_ONLY`** (`AdaptiveShadowCoordinator` with `adaptive_coordinator_enabled=True` is runnable in isolated `SIMULATOR` / `MOCK` scenarios for covered objectives; full cross-source / MiniStore / mixed-worker G7 gates remain **`BLOCKED_ARCHITECTURE`**).
