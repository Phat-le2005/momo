# FinResolve Benchmark V3.7.5 — Final Acceptance Report

- **Date:** 2026-12-02
- **Repository:** `https://github.com/Phat-le2005/momo`
- **Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`
- **Product Target Commit (`main`):** `93c52383dc953aee9f8a1d480626a580f6f628b9`
- **Alembic Head:** `0026_gemini_manual_project`
- **Benchmark Version:** `v3.7.5` (`oracle_v3.7.5`, `metrics_version = v3.7.5`)
- **Prior Reviewed Benchmark Commit:** `7dd2219464f60e692563c69f4d29ce13a0226733`
- **GitHub CI Workflow:** `https://github.com/Phat-le2005/momo/actions/workflows/benchmark-ci.yml`
- **Handoff Documentation:** [README_AGENT_HANDOFF.md](../README_AGENT_HANDOFF.md) | [README.md](../README.md) | [QUICKSTART_VI.md](../QUICKSTART_VI.md)
- **Merge Status:** **`NOT_MERGED`** (ready for teammate review & campaign execution)

---

## 1. Final Classification

### **`TEAM_CAMPAIGN_READY`**

All 19 mandatory Section 11 acceptance gates are verified on `main` `93c5238` + PostgreSQL 17 (`0026_gemini_manual_project`), including:
- Real **live** native Gemini catalog sync (`slot 4 -> gen-lang-client-0880083903`, `47` discovered models, `5/5` Free-Tier profile matches) and **live** Dynamic Model Routing generation (`gemini-3.1-flash-lite`, `HTTP 200`, `JSON_VALID`) on an explicitly labeled control arm (`CONTROL_VARA_OFF_NOT_FULL_SYSTEM`) with exact `GeminiAttempt` ↔ `PersistentRequestLedger` ↔ `app.ai_core.pricebook` reconciliation (`MATCHED`, `\$0.0007385` paid-equivalent, `\$0` actual paid).
- Full-system `VARA=ON` live verification showing deterministic dev tasks complete without unnecessary LLM calls (`0` generation calls).
- Multi-project / multi-key / multi-model Dynamic Routing integration test on real PostgreSQL 17 (`MockTransport`, 0 real quota).
- Crash-after-reservation durable quota resume (`DURABLE_QUOTA_RESUME_PASS`).

---

## 2. P0 & P1 Defects Fixed in V3.7.5

1. **P0 — Native Gateway Integration (`benchmark/runtime_adapter/current_product_adapter.py`, `benchmark/live_gateway.py`):**
   - Removed unconditional patching of `gp.project_for_key` and `gp.check_models` in `LIVE_FREE_ONLY` mode; removed synthetic `300001` (`GEMINI_GATEWAY_PROJECT_POLICIES`) and `gemini-test-fast` injection in live mode.
   - Wired `gemini_env_pool.pooled_client` and `gemini_gateway.pooled_client` **before** `create_app()` so even startup catalog discovery (`sync_if_due` -> `GET /v1beta/models`) routes 100% through the benchmark's budget-enforcing observing transport (`_AuthorizedGatewayHttpTransport`).
   - Updated `forward_raw_request()` to parse actual `(model_id, request_kind)` from the product's HTTP URL/method and preserve the product's exact `x-goog-api-key` header and `thinkingConfig` payload (never overwriting with fixed benchmark model/key).
   - Added `load_gemini_only_env()` importing strictly `GEMINI_GATEWAY_*`, `GEMINI_BUDGET_*`, `GEMINI_API_KEY_*`, `GEMINI_API_KEYS`, `GEMINI_DYNAMIC_ROUTING_ENABLED` (never touching `DATABASE_URL` or non-Gemini secrets, defaulting `GEMINI_GATEWAY_DISCOVER_UNMAPPED=false`).
   - Added explicit `NO_VERIFIED_ROUTE` recording when product sync finds no valid route (zero silent mock fallback).
2. **P0 — Per-Actual-Provider-Attempt Cost Accounting (`benchmark/module_telemetry.py`):**
   - Replaced single-model summary and hardcoded `retry_requests = 0` with `compute_per_attempt_cost_accounting()`, pricing every actual attempt by its routed model and dispatch timestamp via product `app.ai_core.pricebook.standard_text_rates`.
   - Never double-counts thinking tokens, never bills `countTokens`/`listModels` as generation cost, counts retries/timeouts/failures/unknown usage, separates `known_estimated_cost_usd` / `unknown_usage_attempts` / `total_cost_completeness` (`estimated_cost_usd = null` when unknown usage exists) / `actual_billed_cost_usd = null`, and reconciles ORM `GeminiAttempt` vs `PersistentRequestLedger` (`orm_ledger_reconciliation`).
3. **P0 — Durable Quota & Crash/Resume Integrity (`benchmark/live_gateway.py`):**
   - Upgraded `QuotaGuard.restore_from_ledger()` to read **both** `model_requests.jsonl` and `quota_ledger.jsonl`, idempotently restoring completed requests, failed requests, retries, unknown usage, and unresolved `RESERVED_IN_FLIGHT` reservations from a crash before response (never refunding unknown-outcome reservations, never double-counting on repeated restore, tracking campaign-wide + per-`(project, model)` usage).
4. **P1 — Actual ORM Runtime Telemetry (`benchmark/runtime_adapter/current_product_adapter.py`):**
   - Fixed `provider_project_id` → actual `GeminiAttempt.project` ORM column; collected full `gemini_attempts` records (`attempt_id`, `account_id`, `project`, `model`, `agent_id`, `budget_case_id`, `kind`, `status`, `provider_status`, `input/cached/output/thinking/total_tokens`, `outcome_metadata`), `shared_read_use_kinds`, and `actual_runtime_flags`.
   - Stopped inferring `llm_avoided_by_vara = True` without an actual `reasoning_admission` receipt.
5. **Native Evidence Hardening (`benchmark/native_evidence.py`):**
   - Added schema validation (`finresolve.lightweight-performance/1`), row-group count check, and explicit `integrity_note` clarifying that self-computed SHA-256 proves local file integrity on disk, not external authentication.

---

## 3. Verification & Integration Test Results

| Test Suite / Verification | Environment | Result |
|---|---|---|
| `test_v375_gemini_only_env_import_preserves_isolated_db` | Offline | **PASS** (DATABASE_URL & non-Gemini secrets untouched; `DISCOVER_UNMAPPED=false`) |
| `test_v375_durable_quota_crash_and_idempotent_resume` | Offline | **PASS (`DURABLE_QUOTA_RESUME_PASS`)** (unresolved `RESERVED_IN_FLIGHT` restored conservatively, idempotent, blocks over-budget dispatch) |
| `test_v375_per_attempt_cost_accounting_and_reconciliation` | Offline | **PASS** (multi-model pricing `\$0.0022`, thinking not double-counted, `countTokens`/`listModels` = `\$0`, `PARTIAL_UNKNOWN_USAGE` -> `estimated_cost_usd = null`) |
| `test_v375_dynamic_routing_multi_project_multi_key_and_oracle_chain` | PG17 + MockTransport (0 real quota) | **PASS** (2 projects `proj-alpha`/`proj-beta`, 2 models, 2 keys sharing `proj-alpha` without doubling `rpd=1`, credential & model preserved, `orm_ledger_reconciliation = MATCHED`) |
| Full Benchmark V3 Suite (`python -m pytest tests/ -q`) | Real PG17 (`0026_gemini_manual_project`) | **77 passed, 0 failed, 0 skipped** (60.58s) |
| Full Benchmark V2 Suite (`python -m pytest tests/ -q`) | Unmodified V2 | **36 passed, 20 subtests passed** (0.81s) |
| Backend Regression (`ac01`, `egcr`, `vara`, `gemini_routing`, `g2_shared_reads`) | Real PG17 (`0026_gemini_manual_project`) | **105 passed, 0 failed** |
| 5-Task PG17 Offline Smoke (`V375-PG-OFFLINE-SMOKE`) | Real PG17, 0 external calls | **PASS** (`3/5 = 60.0%` conditional success, `100%` safety, `19/19` validated artifacts, `p50 = 1,944.2 ms`) |

---

## 4. Stage B — Authorized Live Native Pilot & Stage C Reconciliation (Redacted)

Executed using operator-authorized Free-Tier `.env` slot `4` (`project = gen-lang-client-0880083903`, `GEMINI_GATEWAY_DISCOVER_UNMAPPED = false`, pilot cap `15/30` requests, `50k/200k` tokens, `\$0` paid, `allow_paid_fallback = false`):

- **Native Catalog Discovery:** `slot 4` → `state = VERIFIED`, `47` models discovered (`HTTP 200`), `5/5` Free-Tier profile models matched (`gemini-3.1-flash-lite`, `gemini-3.5-flash-lite`, `gemini-3.6-flash`, `gemini-3.8-flash`, `gemini-4-hydrogen`), `native_route_status = VERIFIED_NATIVE_ROUTE`.
- **Full-System Arm (`vara_enabled=True`, 2 V2 dev tasks):**
  - `V2-CB96784C55198775` → `RESOLVED` (`llm_invoked = false`), `V2-F32FC4124267198A` → `NO_ACTION` (`llm_invoked = false`). Zero unnecessary LLM calls.
- **Control Arm (`CONTROL_VARA_OFF_NOT_FULL_SYSTEM`, `vara_enabled=False`, 1 delivery-conflict task `V3-LIVE-CTRL-DELIVERY-1`):**
  - **Dynamic Model Routing (`allocation = DYNAMIC`, `difficulty = 1`):** routed to `project = gen-lang-client-0880083903`, `model = gemini-3.1-flash-lite`, `agent_id = lead_egcr`, `budget_case_id = CASE-V3-LIVE-CTRL-DELIVERY-1--DELIV`, `attempt_id = de626afc-38cf-4d55-9474-831c7c1775f9`.
  - **Provider Response Consumed:** `HTTP 200`, `finish_reason = STOP`, `structured_result = JSON_VALID`, `latency_ms = 1,813 ms`, `terminal_outcome = REVIEW_REQUIRED`.
  - **Exact Reconciliation (`ORM` ↔ `Ledger REQ-557AD8D2BF66` ↔ `Pricebook`):**
    - Tokens: `input = 734`, `output = 232`, `thinking = 138`, `total = 1,104` (exact match).
    - Paid-equivalent estimate: `734 × \$0.25/1M + (232 + 138) × \$1.50/1M = \$0.0007385` (`total_cost_completeness = COMPLETE`, `orm_ledger_reconciliation = MATCHED`).
    - Actual billed cost: `null` (`FREE_TIER_STATUS_OPERATOR_DECLARED`).
    - Total pilot spend: **5 / 30** physical requests (`4` `listModels` + `1` `generateContent`), **1,104 / 200,000** tokens, **\$0 paid**.

---

## 5. Mandatory Acceptance Checklist (Section 11)

- [x] Latest `main` (`93c5238`) synchronized cleanly (0 conflicts, 0 product edits).
- [x] PostgreSQL 17 migration (`0026_gemini_manual_project`) compatible and verified.
- [x] Offline mode makes 0 external Gemini calls.
- [x] Live mode never fakes project identity (`300001`) or seeds `gemini-test-fast`.
- [x] Dynamic Model Routing selects real route (`allocation = DYNAMIC`).
- [x] Outbound model dispatch and `PersistentRequestLedger` match (`MATCHED`).
- [x] Credential and `GeminiAttempt.project` attribution verified.
- [x] Quota enforced per `(project, model)` + campaign-wide cap.
- [x] Multiple API keys on the same project do NOT double quota (proven in PG17 integration test).
- [x] Zero Paid Tier fallback (`allow_paid_fallback = false`, `max_paid_cost_usd = 0`).
- [x] Cost accounting computed per actual provider attempt via product pricebook.
- [x] Thinking tokens accounted accurately without double-counting (`138` thinking tokens verified).
- [x] Unknown usage never silently ignored (`PARTIAL_UNKNOWN_USAGE` -> `estimated_cost_usd = null`).
- [x] Crash/resume preserves unresolved `RESERVED_IN_FLIGHT` reservations (`DURABLE_QUOTA_RESUME_PASS`).
- [x] Independent Oracle not relaxed.
- [x] Native evidence (84 runs) strictly separated from 728-task Unified Benchmark denominator.
- [x] Complete 23-section `README_AGENT_HANDOFF.md` + secret-free `.env.gemini.example` template added.
- [x] Zero secret leakage verified across git diff, ledger, and artifacts.
- [x] Local CI parity passed (77 V3 + 36 V2 + 105 backend); remote GitHub CI triggered on push.

---

## 6. Remaining Known Limitations

1. **44 V3 locked tasks** require private `datasets/evaluator_private_locked.jsonl` from the benchmark maintainer to unlock full 728/728 scoring (411 supported tasks are ready immediately).
2. **Full 728-task live campaign** has not yet been executed (intentionally deferred to teammates per Prompt 18.7.2 Section 9).
3. **Full-system `VARA=ON`** resolves deterministic development tasks without invoking Gemini; live LLM generation in this hotfix was verified via the clearly labeled `CONTROL_VARA_OFF_NOT_FULL_SYSTEM` arm.
4. `actual_billed_cost_usd` remains `null` until Google Cloud billing export evidence is imported (`FREE_TIER_STATUS_OPERATOR_DECLARED`).
