# FinResolve Benchmark V3.7.6 — Final Handoff & Merge Report

- **Date:** 2026-12-02
- **Repository:** `https://github.com/Phat-le2005/momo`
- **Source Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`
- **Product Target Commit (`main` before merge):** `95c1b2d2ea6f0ecf013c38600367ddeaab94d623` (`feat(finresolve): add Gemini key-only failover`)
- **Alembic Head:** `0026_gemini_manual_project`
- **Benchmark Version:** `v3.7.6` (`oracle_v3.7.6`, `metrics_version = v3.7.6`)
- **GitHub CI Workflow:** `https://github.com/Phat-le2005/momo/actions/workflows/benchmark-ci.yml`
- **Handoff Documentation:** [README_AGENT_HANDOFF.md](../README_AGENT_HANDOFF.md) | [README.md](../README.md) | [QUICKSTART_VI.md](../QUICKSTART_VI.md) | [.env.gemini.example](../.env.gemini.example)

---

## 1. Final Acceptance Status

### **`TEAM_CAMPAIGN_READY`**

All mandatory pre-merge acceptance gates have passed:
- `NATIVE_GATEWAY_CLI_END_TO_END_PASS`
- `PER_ATTEMPT_RECONCILIATION_PASS`
- `CAMPAIGN_BUDGET_INTEGRITY_PASS`
- `SECRET_AND_NETWORK_BOUNDARY_PASS`
- `DURABLE_QUOTA_RESUME_PASS`

---

## 2. Final Hotfix Summary (`v3.7.5` → `v3.7.6`)

1. **Synchronized Latest `main` (`95c1b2d` — Gemini Key-Only Failover):**
   - Merged `origin/main` cleanly with 0 conflicts and 0 edits to `FinResolve/` or `Phuc/finresolve_benchmark_v2/`.
   - Enforced `GEMINI_GATEWAY_KEY_ONLY=false` by default in `LIVE_FREE_ONLY` (Verified Project Mode) so key-only local shared pools are never conflated with Verified Project Mode; recorded `gemini_gateway_key_only` and `gemini_key_only_active` in `actual_runtime_flags`.
   - Added `tests/test_gemini_gateway.py` (59 tests covering Key-Only Failover) and `push: branches: ["main", ...]` to `.github/workflows/benchmark-ci.yml`.
2. **End-to-End Native Gateway CLI (`run_benchmark.py --gemini-env`):**
   - Added `--gemini-env <path>` (plus auto-detection of `.env.gemini.local`) wired through `run_benchmark.py` → `live_campaign.py` → `CurrentProductRuntimeAdapter` for both new campaigns and `--resume`.
   - Enabled `native_env_pool_mode=True` in `LiveAuthorizationContext` so multi-project/multi-model Native Gateway runs do not require a redundant single `GEMINI_API_KEY` or fixed model ID.
3. **True Per-Attempt Field-Level Reconciliation (`benchmark/module_telemetry.py`):**
   - Implemented `reconcile_orm_and_ledger_attempts()` checking duplicate `request_id`, missing attempts, `model`, `project`, `input`/`output`/`thinking`/`total` tokens, HTTP status, and timeouts/unknown usage (`MATCHED`, `PARTIAL_MATCH`, `MISMATCH`, `NOT_APPLICABLE`, `UNKNOWN_USAGE`), verified against all 6 negative discrepancy controls.
4. **Conservative Pre-Dispatch Token Exposure Guard (`benchmark/live_gateway.py`):**
   - Implemented `estimate_request_token_exposure()` bounding `input_bound + maxOutputTokens + thinkingBudget` (or model upper bound) before dispatch, with `0` generation exposure for `listModels` and `countTokens`.
5. **Secret & Network Boundary Hardening (`.gitignore`, `benchmark/live_gateway.py`):**
   - Added `.env.gemini.local` and `.env.*.local` to `Phuc/finresolve_benchmark_v3/.gitignore` (verified via `git check-ignore`).
   - Enforced strict HTTPS Google API host allowlist (`generativelanguage.googleapis.com`) via `validate_provider_endpoint()`.

---

## 3. Verification Results (Real PostgreSQL 17, `0026_gemini_manual_project`)

| Suite / Gate | Result |
|---|---|
| `test_v3_7_6_final_handoff_gates.py` (5 acceptance gates + 6 reconciliation negative tests) | **5 passed, 0 failed** (2.15s) |
| FinResolve `test_gemini_gateway.py` (Key-Only Failover & Quota) | **59 passed, 0 failed** |
| FinResolve Core Regression (`ac01`, `egcr`, `vara`, `gemini_routing`, `g2_shared_reads`) | **105 passed, 0 failed** |
| Benchmark V3 Full Suite (`python -m pytest tests/ -q`) | **82 passed, 0 failed, 0 skipped** (91.69s) |
| Benchmark V2 Regression Suite (`python -m pytest tests/ -q`) | **36 passed, 20 subtests passed** (1.41s) |
| 5-Task PG17 Offline Smoke (`V376-PG-OFFLINE-SMOKE`) | **PASS** (`3/5 = 60.0%` conditional success, `100%` safety, `0` external calls, `19/19` validated artifacts) |

---

## 4. Dataset Coverage & Preserved 3-Part Evidence

- **A. Unified 728-Task Benchmark (Independent Oracle `oracle_v3.7.6`):** `728` total (`600` V2 `data_id=9a51edde...358` + `128` V3 SHA-256 verified) → `411` supported (`56.46%`), `267` unsupported (`36.68%`), `50` blocked (`6.87%`, incl. `44` missing private locked contracts).
  - Live Native Pilot (`LIVE-PILOT-V375-NATIVE`, slot 4 `gen-lang-client-0880083903` on `93c5238`): live catalog `47` models / `5/5` Free-Tier matches; full-system `VARA=ON` resolved 2 dev tasks with `0` LLM calls; labeled control arm (`CONTROL_VARA_OFF_NOT_FULL_SYSTEM`) verified Dynamic Model Routing (`gemini-3.1-flash-lite`, `HTTP 200`, `JSON_VALID`, `734/232/138/1104` tokens, `\$0.0007385`, `orm_ledger_reconciliation = MATCHED`, `5/30` requests, `\$0` paid).
- **B. Verified Native Product Experiments (`main` `93c5238`, 8 JSONs via `benchmark/native_evidence.py`):** 84 live runs (`12 × 7`, `business_pass = 84/84`, `0` safety violations, `COMPLETE_WITH_PROVIDER_ERRORS`), Shared Reads SQL SELECT `-29.41%` (`612 → 432`), HTTP Connection Pool P50 `-55.63%` (`272.2 → 120.8 ms`), Reliability turbulence P95 `36,336.5 → 4,118.0 ms`, Case HTTP load `216/216` HTTP 200, Inference Smoke `13/13` slots HTTP 200. **Strictly separated from 728 catalog denominator.**
- **C. Historical Module Ablations (`V3.6.2` `FREE_ONLY_MOCK_WIRE`):** Matched PG `rule_based` `37.5%` → `adaptive_egcr_vara` `100.0%` (`+62.5 pp`), `AB-01` parallel speedup `2.6395x`, `AB-18` VARA `-100.0%` tokens (`3,216 → 0`, `1.25x` findings retained).

---

## 5. Remaining Limitations

1. **44 V3 locked tasks** require git-ignored `datasets/evaluator_private_locked.jsonl` from the benchmark maintainer.
2. **Full 728-task live campaign** is ready to execute by teammates from `main` using `run_benchmark.py --mode live --split all --gemini-env .env.gemini.local --authorize-live --confirm-free-tier`.
3. `actual_billed_cost_usd` remains `null` without Google Cloud billing export evidence (`FREE_TIER_STATUS_OPERATOR_DECLARED`).
