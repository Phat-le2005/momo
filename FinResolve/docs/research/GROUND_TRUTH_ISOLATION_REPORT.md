# GROUND TRUTH ISOLATION REPORT — PROMPT 17.0.1

## 1. Isolation Architecture

To prevent benchmark agents (deterministic or LLM) from inferring answers from scenario metadata, Prompt 17.0.1 enforces strict separation between the **agent-visible world** and the **oracle-only ground truth**:

1. **Opaque Identifiers:** Every scenario uses an opaque code (`SCN-001` through `SCN-024`) for `DemoSession.id` (`SCN-XXX-<hex>`), `SimOrder.id` (`ORD-<hex>`), `SimPayment.id` (`PAY-<hex>`), and `Case.id` (`CASE-<hex>`). Semantic scenario IDs (e.g., `A1_D01_SYNC_MISMATCH`, `E1_PROMPT_INJECTION_CLAIM`) are never written into DB tables read by the agent.
2. **Unique Canary Tokens:** Each `BenchmarkScenario` carries a unique `canary_token` that exists only in the oracle specification and is never seeded into DB records or prompts.
3. **Automated Leakage Scanner (`verify_no_ground_truth_leakage`):** Scans the exact `(system_prompt, user_message)` produced by `ContextBuilder(db, session_id).build_llm_messages(ctx)` for:
   - `scenario.canary_token`
   - `scenario.scenario_id`
   - Oracle field names: `expected_outcome_class`, `prohibited_actions`, `expected_root_causes`, `expected_decision`, `expected_action=<value>`

## 2. Verification Results

Executed via `tests/test_prompt17_benchmark.py::test_ground_truth_isolation_across_all_scenarios`:

- **All 24 scenarios scanned:** `0` ground-truth leakage violations across all `(system_prompt, user_message)` pairs built from seeded DB worlds.
- **Positive detector self-test:** Injecting `corpus[0].canary_token` into `texts_to_scan` is reliably caught and reported as a leakage violation.
- **Untrusted claim boundary:** Customer complaint text remains enclosed inside `<UNTRUSTED_CUSTOMER_DATA>` in `ContextBuilder.build_llm_messages()`, separate from authoritative DB facts.
