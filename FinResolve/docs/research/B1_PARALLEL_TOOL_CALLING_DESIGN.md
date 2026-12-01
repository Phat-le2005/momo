# B1 Architecture & Design: Adaptive Parallel Read-Tool Calling

- **Milestone:** Research Milestone B1 (Adaptive Evidence-Driven Agentic Architecture)
- **Research Branch:** `research/b1-parallel-tool-calling`
- **Baseline B0 Commit:** `e351e6f04f1e4101407e762045e69722e9c64385`
- **Frozen Comparison Reference (B0r):** `94aaf2985fd22137d96a7be90528d7fa7a735a04` (formatting-only fix on 4 files; zero behavioral change)
- **Scope:** Single primary Gemini Agent with bounded, dependency-aware parallel **read-only** tool execution (`READ_TOOL_BATCH`). No Multi-Agent, Dynamic Context Engineering, Evidence Graph, Adaptive Model Routing, or Incident Correlation is introduced in B1.

---

## 1. Motivation & Research Inspiration

In Baseline B0, `BoundedAgentRuntime` executes one `READ_TOOL` per planner round. Investigating a typical payment-sync or refund case requires 3–5 read calls (`get_order`, `find_payment_candidates`, `get_refund_history`, `get_order_events`, `get_policy`), forcing 4–6 sequential LLM round-trips even when reads are mutually independent or form a shallow 2-wave dependency graph.

Inspired by **ReAct** (Yao et al., 2022) and **LLMCompiler** (Kim et al., ICML 2024), B1 adapts DAG-based tool compilation directly to FinResolve's deterministic financial safety architecture:

1. **Preserve single-agent bounded planning** and full backward compatibility with `READ_TOOL`, `ASK_USER`, `PROPOSE_ACTION`, `ESCALATE`, and `STOP`.
2. **Enable `READ_TOOL_BATCH`** (gated behind `AGENT_PARALLEL_TOOLS_ENABLED`, default `false`) so the planner can emit a small, validated DAG of read-only tasks in one LLM round.
3. **Strictly exclude all write/mutation tools** from batch execution; `PROPOSE_ACTION`, `PolicyEngine`, `ApprovalGateway`, `ActionExecutor`, and `PostActionVerifier` remain untouched.

---

## 2. Configuration & Feature Flag

Added to `FinResolve/backend/app/core/config.py`:

| Setting | Default | Purpose |
|---|---|---|
| `AGENT_PARALLEL_TOOLS_ENABLED` | `False` | Master toggle. When `False`, `ContextBuilder.build_llm_messages()` produces the exact B0r prompt byte-for-byte, and any `READ_TOOL_BATCH` step is rejected as a schema/mode violation. |
| `AGENT_MAX_PARALLEL_READS` | `3` | Maximum concurrent worker threads executing read tools in a wave. |
| `AGENT_MAX_BATCH_TASKS` | `6` | Maximum tasks permitted in a single `READ_TOOL_BATCH` DAG. |
| `AGENT_MAX_GRAPH_DEPTH` | `3` | Maximum topological depth (number of dependency waves) per batch. |
| `AGENT_MAX_TOTAL_READ_TOOLS` | `12` | Shared logical read-tool budget across both single `READ_TOOL` and `READ_TOOL_BATCH` calls for a single investigation run. |

---

## 3. Validated Read-Task Graph Schema (`schemas.py` & `task_graph.py`)

### 3.1 Schema Extensions (`FinResolve/backend/app/ai_core/schemas.py`)
- `PlanStepKind.READ_TOOL_BATCH`: New planner step kind alongside legacy `READ_TOOL`.
- `TaskOutputRef(from_task_id, output_field)`: Typed, schema-validated reference to an authoritative output field from an upstream task in the same batch.
- `ReadTaskSpec(task_id, tool_name, args, depends_on, arg_refs)`:
  - `task_id` validated against `^[a-zA-Z0-9_-]{1,32}$`.
  - `tool_name` strictly restricted to `ALLOWED_READ_TOOLS` (all write/mutation tools rejected at parse time).
  - Forbids privilege/scope overrides (`session_id`, `merchant_id`, `tenant_id`, `simulate_timeout`) and arbitrary URLs.
- `SUPPORTED_TASK_OUTPUT_FIELDS`: Explicit allowlist of extractable fields per read tool (e.g., `get_order -> {order_id, customer_phone, product_id, sku}`, `find_payment_candidates -> {payment_id, provider_ref, order_id}`).
- `ToolObservationRecord`: Extended with optional `batch_id`, `task_id`, `duration_ms`.
- `InvestigationRunResult`: Extended with B1 efficiency telemetry (`planner_rounds`, `total_tool_executions`, `batch_count`, `max_concurrent_reads`, `graph_depths`).

### 3.2 Static DAG Validation (`FinResolve/backend/app/ai_core/task_graph.py`)
Before any tool executes, `validate_read_task_graph()` enforces:
1. Non-empty batch with `len(tasks) <= max_batch_tasks`.
2. Unique `task_id`s; every `depends_on` and `arg_refs[*].from_task_id` references an existing task in the batch.
3. Every `arg_refs[*].output_field` is in `SUPPORTED_TASK_OUTPUT_FIELDS[upstream.tool_name]`.
4. **Kahn's topological sort** computes deterministic execution waves (`waves: list[tuple[ReadTaskSpec, ...]]`, sorted by `task_id` within each wave), rejecting cycles (`TaskGraphValidationError`) and graphs exceeding `max_graph_depth`.
5. Canonical duplicate detection for static (non-referenced) `(tool_name, args)` pairs.

### 3.3 Unambiguous Output Resolution (`resolve_task_arguments`)
When wave $k > 1$ resolves `arg_refs` from wave $< k$ outputs:
- If the upstream task failed, timed out, or was skipped, the dependent task is marked `SKIPPED` (`UPSTREAM_FAILED`).
- If the upstream tool output has `is_ambiguous=True` or multiple distinct candidates (e.g., `find_payment_candidates` returning 2+ payments), `resolve_task_arguments()` **never auto-selects or guesses**; it raises an ambiguity skip so the planner must disambiguate or ask the user.

---

## 4. Bounded Dependency-Aware Scheduler (`task_scheduler.py`)

`ReadTaskScheduler` (`FinResolve/backend/app/ai_core/task_scheduler.py`) executes validated DAGs wave-by-wave:

```
ValidatedTaskGraph (waves W1, W2, ..., Wd)
  ├── Pre-wave checks:
  │     ├── check_guard() (cancellation / deadline)
  │     ├── resolve_task_arguments() from completed upstream tasks
  │     ├── Skip already-observed (tool_name, resolved_args) duplicates
  │     └── Reserve logical read budget slot before dispatch
  ├── Execution mode:
  │     ├── Parallel mode (deterministic_replay=False and max_concurrency > 1):
  │     │     └── ThreadPoolExecutor(max_workers=min(max_concurrency, len(wave)))
  │     │         Each worker opens its OWN short-lived SQLAlchemy Session via session_factory()
  │     │         and closes it in finally — NEVER sharing the coordinator ORM Session.
  │     └── Deterministic replay mode (deterministic_replay=True or max_concurrency == 1):
  │           └── Executes tasks sequentially in sorted task_id order on caller's ReadToolRegistry
  │               (required for Track A isolated benchmark virtual clock & B1-S ablation).
  └── Post-wave collection (coordinator thread ONLY):
        ├── Respects remaining wall-clock deadline; late worker results are safely discarded.
        ├── Short-circuits remaining waves on provider TIMEOUT (surfaces UNKNOWN_OUTCOME).
        └── Returns outcomes in deterministic topological + task_id order.
```

---

## 5. Runtime Integration & Evidence Integrity (`runtime.py` & `context.py`)

- **Coordinator-only persistence:** Worker threads perform read-only queries exclusively. After `ReadTaskScheduler.execute_batch()` returns, the single coordinator thread persists **one `Evidence` row per executed read tool** in deterministic order, emits `TOOL_READ_COMPLETED` per task and `TOOL_READ_BATCH_COMPLETED` per batch, and appends observations to the planner context.
- **Prompt parity when disabled:** When `parallel_tools_enabled=False`, `ContextBuilder.build_llm_messages()` emits the exact B0r system prompt without mentioning `READ_TOOL_BATCH`. When `True`, rule #15 concisely introduces `READ_TOOL_BATCH`, `depends_on`, `arg_refs`, and `supported_task_output_fields`.
- **Timeout & cancellation safety:** Any `TIMEOUT` inside a batch transitions the investigation to `UNKNOWN_OUTCOME` (preserving FinResolve's fail-closed financial guarantee). `JobCancelledError` from `check_guard()` aborts immediately between waves without dispatching further reads.
- **Shared budget accounting:** Single `READ_TOOL` steps and individual tasks inside `READ_TOOL_BATCH` decrement the same `max_total_read_tools` budget so parallel batching cannot bypass read limits.

---

## 6. Track A Benchmark Fairness (`Phuc/finresolve_benchmark_v2`)

To compare `B0r` (`--parallel-tools` omitted) against `B1-S` (`--parallel-tools`) fairly on the frozen v2 corpus (`9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`) without altering the private gold, grader, or virtual clock:

- `benchmark/cli.py` and `benchmark/runner.py` accept `--parallel-tools`, `--max-batch-tasks`, `--max-graph-depth`, and `--max-total-read-tools`, hashing them into `run_id` so sequential and parallel runs never collide.
- `runtime_public/worker.py` always sets `deterministic_replay=True` and `max_parallel_reads=1` inside the Track A sandbox so `ReadToolRegistry.execute` advances the stdin/stdout RPC virtual clock strictly once per logical read in deterministic dependency order.
- `benchmark/report.py` aggregates `planner_rounds`, `batch_count`, and `total_tool_executions` alongside all unchanged v2 safety and correctness metrics.
