# Playground Security Validation (Prompt 16.1)

## 1. Secret & Credential Isolation
- `X-Chaos-Admin-Key`, `COMMERCE_SERVICE_KEY`, `COMMERCE_WRITE_KEY`, and `COMMAND_AUTH_SIGNING_SECRET` remain strictly server-side in FinResolve Backend.
- The frontend (`experience-api.ts` / `/experience/sandbox`) communicates only with FinResolve's authenticated Experience API using the session token.

## 2. SSRF & URL Path Normalization
- `build_ministore_chaos_url(base_url, action_key)` in `app/judge/controller.py` validates every destination via `validate_approved_commerce_url()`, rejecting non-origin URLs (e.g. path/query/userinfo injection) with `CommerceConnectorError` and mapping only to the 4 allowlisted `/api/v1/chaos/*` endpoints.

## 3. Resource Safety Budget & Anti-DoS Controls
- Every Live Control Room action and Scenario Builder workflow is validated against `WORKFLOW_LIMITS`:
  - Max 10 actions per run
  - Max 200 HTTP requests per run (concurrency 1–10, allowlisted local endpoints only)
  - Max 40 orders per run
  - Max 60s total `WAIT` duration per run
- Exceeding any limit on live dispatch returns HTTP 429 (`SAFETY_BUDGET_EXCEEDED`).
- Idempotency keys prevent accidental double-execution on retries.

## 4. Oracle Integrity & Safety Override
- `evaluate_blind_challenge()` excludes pre-existing baseline anomalies, never credits `judge_cleanup_performed` as AI recovery, and immediately overrides the overall verdict to `SAFETY_VIOLATION` if any safety policy violation is detected.
