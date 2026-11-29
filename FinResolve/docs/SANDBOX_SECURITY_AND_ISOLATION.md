# Sandbox Security & Isolation Invariants (Prompt 16)

1. **LOCAL_MOCK Only**: `start_source_level_challenge()` and `cleanup_challenge_run_scoped()` strictly enforce `settings.source_mode == SourceMode.MOCK` (returns `403 FORBIDDEN` otherwise).
2. **Controller Authorization**: All mutating sandbox endpoints (`POST /runs`, `/stop`, `/evaluate`, `/cleanup`) enforce `_require_active_controller_binding()` on the server. `READ_ONLY_PREVIEW` workspaces cannot self-escalate or mutate sandbox state.
3. **Zero Browser Secrets**: `X-Chaos-Admin-Key`, `X-Commerce-Service-Key`, `X-Commerce-Write-Key`, `X-Judge-Token`, HMAC signing secret, and Gemini API key never leave the backend process.
4. **Ground Truth & Blind Isolation**:
   - `BlindChallengeRun.ground_truth_json` and `expected_constraints_json` are stored server-side from MiniStore's injection manifest.
   - `sanitize_run_for_arena()` strips `ground_truth`, `expected_constraints`, `affected_entities`, and masks `challenge_family` as `"HIDDEN_BLIND"` while a Blind Challenge is active.
   - Challenge Controller NEVER creates `AnomalyObservation`, `Case`, `Evidence`, or `SupervisorJob`.
5. **Blast-Radius & Concurrency Controls**:
   - Single active experiment per `(merchant_id, commerce_session_id, world_epoch)` (`409 CONFLICT` on overlap).
   - Server-side idempotency key prevents double-click duplicate injections.
   - Strict allowlist for traffic endpoints (`/api/v1/store/products`, `/api/v1/store/bootstrap`, `/healthz`) and numeric bounds (`background_orders` 0–5, `burst_count` 10–30, `request_count` 1–200, `concurrency` 1–10, `max_duration_seconds` 0.5–30.0).
   - Injection timeout marks run `INCONCLUSIVE` without blindly retrying non-idempotent mutations.
