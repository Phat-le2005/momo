# Prompt 22.0 — Architecture Changes Summary

1. **Generalized Evidence-Driven Reasoning Admission (`5a2eab3`):**
   - Added `AGENT_GENERALIZED_REASONING_ENABLED`, `AGENT_DYNAMIC_REPLANNING_ENABLED`, `AGENT_MAX_REASONING_ROUNDS` in `app/core/config.py`.
   - Removed the artificial ban combining `recovery_skill` + `residual_question` in `ObjectiveRegistry` while keeping read-only reasoning and `PolicyEngine` execution strictly separated.
   - Extended `reasoning_admission.assess_resolution()` to admit `ResolutionMode.REASON` based on actual knowledge state (resolvable conflict + unexplored authorized read capabilities + remaining budget + non-duplicate state digest), while keeping simple/proven cases strictly deterministic (`NOT_ADMITTED`, 0 LLM calls).
2. **Dynamic Hypothesis Generation & Investigation Planning (`9b3a20f`):**
   - Extended `egcr_contracts.py` with `GeneralizedHypothesis` and structured planning fields (`investigation_objective`, `reason_to_continue`, `stop_condition`).
   - Hardened `egcr_reasoning.validate_delta()` with trusted `Knowledge` ref verification, capability registry allow-list enforcement, and prompt-injection blocking (`ORDER_SYNC`, `REFUND_EXECUTE`, `APPROVE_ACTION`, `BYPASS_POLICY`).
3. **Bounded Evidence-Driven Replanning & 8-State Reasoning Lifecycle (`8bc23ba`):**
   - Added state-digest deduplication, bounded `max_reasoning_rounds`, and explicit 8-state `reasoning_lifecycle` telemetry (`NOT_ADMITTED` -> `ADMITTED` -> `DISPATCHED` -> `PROVIDER_FAILED` / `RESPONSE_CONSUMED` -> `REASONING_EFFECT_VERIFIED`) in `adaptive_integration.py`.
4. **End-to-End Mode B Benchmark Adapter & Conflict-vs-Violation Separation (`62624f3`, `bbc14f2`):**
   - Added `end_to_end_mode` (Mode B) and explicit `gemini_enabled` (for true B1 Gemini OFF control) to `CurrentProductRuntimeAdapter`.
   - Distinguished resolvable conflicts from already-proven business violations (`NO_VERIFIED_SUCCESS`, `MERCHANT_MISMATCH`, refund cap/pending/conflict).
