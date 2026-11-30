# Current AI Architecture Audit (Prompt 17.0)

## 1. Baseline Identification

| Reference | Exact Value |
|---|---|
| Repository | `https://github.com/Phat-le2005/momo` |
| **`BASELINE_CURRENT`** (`origin/main`) | `bc40d7e6ee516131639e7c29c3caedbc9727d227` (*Merge dual-provider sandbox integration and Stripe live acceptance*) |
| **`BASELINE_PARALLEL_PENDING`** (B1 isolated) | `research/b1-parallel-tool-calling` @ `70bef38aee9ce1ac80927288cca2667917844942` |
| **`BASELINE_PARALLEL_PENDING`** (B1+main integration) | `research/b1-main-integration` @ `78be43c8afbb40274cdcd025bf7faa33dc483750` (based on `d2ffc560001e7fa2a9a1bab2650451b0c275034a`) |
| **Prompt 17.0 Worktree Branch** | `research/prompt-17-0-baseline-audit` (branched cleanly from `BASELINE_CURRENT` `bc40d7e`) |

**Parallel Tool Calling Status on `BASELINE_CURRENT` (`bc40d7e`):** **NOT INTEGRATED.** `BoundedAgentRuntime` on `origin/main` executes strictly **sequential, 1-tool-per-step** `READ_TOOL` calls. All Parallel Tool Calling (`READ_TOOL_BATCH`, `task_graph.py`, `task_scheduler.py`, `GlobalReadGovernor`) remains on the pending research branches above and is **not** merged into `main`.

---

## 2. End-to-End Architecture Map

```
MiniStore Commerce (/api/v1/service/*)
  │
  ▼ (5s poll, pg_advisory_lock + MLEASE)
Continuous Monitor Worker (monitoring/worker.py -> monitoring/service.py)
  ├─ Layer 1 Known-World Detectors (D01..D08)          [monitoring/detectors.py]
  ├─ Layer 2/3 Open-World Detectors (OPEN_STAT/OPEN_MV) [observability/open_world_detector.py]
  ├─ Intelligent Triage (7 routes)                      [incidents/triage.py]
  └─ Enqueues SupervisorJob (INVESTIGATE_CASE / CORRELATE_INCIDENT)
        │
        ▼ (claim_token + _JobHeartbeatThread + session_budget_context)
Autonomous Supervisor (supervisor/service.py -> supervisor/worker.py)
  ├─ Optional SAFE_AUTOMATIC_RECOVERY fast-path (D01 only)
  ├─ BoundedAgentRuntime (ai_core/runtime.py) ──► ContextBuilder + LLMModelAdapter / DeterministicDemoAdapter
  │     └─ Sequential ReadToolRegistry (9 read tools) -> Evidence (OBSERVED_FACT)
  ├─ IncidentCorrelator (incidents/correlator.py) ──► TaskforceManager (incidents/taskforce.py)
  └─ Recovery & Verification
        ├─ MOCK Sandbox: ActionProposal -> PolicyEngine -> ApprovalGateway -> ActionExecutor -> PostActionVerifier
        └─ COMMERCE_HTTP: recovery_planner -> CommerceWriteConnector -> evaluate_recovery_postconditions
```

---

## 3. Component-by-Component Audit

### 3.1 Continuous Monitoring
- **`monitoring/worker.py`** (`run_monitor_tick`, `L31-126`; `run_worker_forever`, `L129-159`): Claims enabled `CommerceSourceBinding` rows with `FOR UPDATE SKIP LOCKED`, verifies `world_epoch` against `SupervisorState`, assigns `MLEASE-<12HEX>`, and runs `run_binding_scan`. *Limitation:* No mid-scan lease renewal thread (unlike Supervisor's `_JobHeartbeatThread`); `time.sleep()` blocks shutdown until the poll interval finishes.
- **`monitoring/service.py`** (`run_binding_scan`, `L1907-2468`): Executes an 8-step scan protected by `pg_advisory_lock(hashtext(...))`. Pulls paginated events (`since` with 5s overlap + `after_id`), orders, and payments (`max_pages`, 200/page), runs Layer 1 + Layer 2/3 + receipt claim verification, reconciles stranded recovery commands, and verifies open anomalies across 2 consecutive non-overlapping `fixed_60s` windows (`evaluate_recovery_postconditions`, `L1207-1752`). *Limitation:* `refunds` (`limit=200`) and `inventory` (`L2043-2044`) are single-page fetches; `CLAIM_VERIF` has no branch in `evaluate_recovery_postconditions` and returns `INSUFFICIENT_EVIDENCE`.
- **`monitoring/detectors.py`** (`run_all_detectors`, `L663-700`): Implements `D01`–`D08` over `CommerceSnapshot`. *Limitation:* `D03` overrides `FulfillmentSlaPolicy` using `stall_seconds` instead of calling `resolve_merchant_fulfillment_policy` (`monitoring/fulfillment_sla.py:L31`).
- **`observability/open_world_detector.py`** (`run_open_world_hybrid_detection`, `L41-199`): Updates `BehavioralBaseline` (`min_samples=5`, `z_threshold=3.5`, `3.0` for `error_rate`) across 7 metrics; emits `OPEN_STAT` (checks only `p95_latency_ms`, `error_rate`, `outbox_lag`, suppressed if `OPEN_MV` fires) and `OPEN_MV`. *Limitation:* `OPEN_STAT` fingerprint keys only on the first deviating metric; Layer 4 contextual AI trigger is not implemented.
- **`incidents/triage.py`** (`triage_anomaly`, `L122-346`): Deterministic router over `TRIAGE_ROUTES` (`WATCH_ONLY`, `DETERMINISTIC_CHECK`, `BUSINESS_ACTION_REQUIRED`, `SAFE_AUTOMATIC_RECOVERY`, `LLM_INVESTIGATION_REQUIRED`). `HUMAN_REVIEW_REQUIRED` and `NORMAL_ACTIVITY` are defined in `TRIAGE_ROUTES` (`L19, L25`) but never returned.
- **`incidents/correlator.py`** (`IncidentCorrelator`, `L249-951`): Clusters Cases within a `1200s` window requiring `(worker_id, batch_id, error_code)` on the **same** `OBSERVED_FACT` Evidence (`MIN_CORRELATED_CASES_FOR_INCIDENT=2`), computes `compute_explainable_evidence_score` in `[0.10, 0.99]`, and runs 1 optional advisory LLM review (`_review_cluster_with_llm`). *Limitation:* Does not correlate `COMMERCE_HTTP` monitor cases lacking that exact 3-field triad.
- **`incidents/grouping.py`** (`group_business_incidents`, `L63-198`): Stateless UI/API grouping by `(session_id, merchant_id, world_epoch, category, reason_code)` when `groupable=True`.

### 3.2 AI Core (`FinResolve/backend/app/ai_core/`)
- **`BoundedAgentRuntime` (`runtime.py`)**: `max_steps=6` (`1..12`), `max_replans=2` (`0..5`), `MAX_INVESTIGATIONS_PER_CASE=5`, `token_budget=20000`.
  - **LLM Calls per Case:** 1 synchronous `generate_plan` call per loop step; parse/validation replans (`L727-757`) do not increment `steps_executed`, so up to `6 + 2 = 8` LLM calls can occur. Inside `LLMModelAdapter._invoke_provider` (`model_adapter.py:L181-345`), retryable HTTP/network errors (`429, 500, 502, 503, 504`) allow `1 + model_max_retries` (3) primary attempts + up to 2 fallback attempts.
  - **Sequential Tool Calling:** Strictly 1 `READ_TOOL` per step (`Plan.next_step`).
  - **Context Bloat (`context.py:L145-300`):** Embeds full `read_tool_input_schemas()` (all 9 JSON schemas) in `user_payload` on **every step**, alongside `authoritative_facts[-10:]`, `known_evidence_refs[-15:]`, `executed_tool_steps[-10:]`, `policy_observations[-1:]`, and `untrusted_claims[-5:]`.
  - **Duplicate Tool Suppression (`runtime.py:L582, 842-872`):** Exact JSON signature match; semantically equivalent calls with optional/null args bypass it.
- **`ModelAdapter` (`model_adapter.py`)**: `LLMModelAdapter` (`ModelMode.LLM_API`) supports Gemini (`1536` output tokens, `thinkingBudget=256` or `thinkingLevel="LOW"`), OpenAI-compatible, and Anthropic (`1024` tokens). Does **not** silently fall back to `DeterministicDemoAdapter` (`DEMO_RULES`) on API errors.

### 3.3 Knowledge & Memory (`FinResolve/backend/app/knowledge/`)
- **`policy_rag.py`**: Static 7-document English `SANDBOX_POLICY_CORPUS` with ASCII-only `_tokenize` (`[a-z0-9_]+`) — Vietnamese diacritics are dropped.
- **`policy_lookup.py`**: Structured `PolicyLookupArgs` + `PolicyContext` hard scope gate (`_eligible`) + diacritic-normalized lexical scoring over `knowledge/policy_data/` (`policy_registry.py`, `@lru_cache(maxsize=1)`).
- **`experience_memory.py`**: Jaccard similarity over last `100` verified `IncidentExperience` rows scoped strictly to `(session_id, merchant_id)` with ASCII-only `_tokens` (no cross-session persistence, poor Vietnamese recall).
