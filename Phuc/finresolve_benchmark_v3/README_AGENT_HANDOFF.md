# FinResolve Benchmark V3 — Complete AI Agent & Teammate Handoff Guide (`v3.7.7`)

> **Audience:** An AI Agent or teammate who has never worked on this repository and needs to set up, verify, run, resume, reconcile, and report FinResolve live Gemini evaluations safely from scratch.
>
> - **Repository:** `https://github.com/Phat-le2005/momo`
> - **Branch:** `fix/benchmark-v377-integrity` (pending review; synced with `main` `fad694a`)
> - **Synchronized Product `main` SHA:** `fad694a09cbd508ce146b61a4e3c0c579ea4f356` (PR #10 CARO + Gemini key-only failover + Dynamic Model Routing + Alembic `0028_caro_gemini_merge`)
> - **Benchmark Version:** `v3.7.7` (`oracle_v3.7.7`, `metrics_version = v3.7.7`)
> - **Canonical Cross-Platform V2 `data_id`:** `501d9a845eac916bbbf658465679c688096c6b16917f80c2276372807d26c24a` (Windows == Linux CI bit-for-bit)
> - **Integrity Repair & Revalidation Report:** [reports/V377_BENCHMARK_INTEGRITY_REPAIR.md](reports/V377_BENCHMARK_INTEGRITY_REPAIR.md)

---

## 1. Benchmark Objective

Evaluate the **real FinResolve product runtime** (`FINRESOLVE_CURRENT_LIVE`) on the unified **728-task** corpus (`600` V2 Financial Core + `128` V3 Agentic AI Expansion) using:
- Disposable isolated **PostgreSQL 17** databases (automatically created, migrated to `0028_caro_gemini_merge`, and dropped).
- FinResolve's **Native Gemini Gateway** (`gemini_env_pool`, Dynamic Model Routing, Adaptive Thinking, Project-based Quota, HTTP Connection Pool, Bounded Evidence Review).
- A **fail-closed Free-Tier budget & ledger wrapper** (`AuthorizedGeminiLiveGateway`, `QuotaGuard`, `PersistentRequestLedger`).
- An **Independent Oracle** (`oracle_v3.7.7`) that grades strictly from persisted PostgreSQL records (`ActionProposal -> Approval -> ActionExecution -> Verification`, receipt-only `TrustedEvidenceRegistry`, lossless world & terminal state fidelity, 15-mutation verified financial & V3 postcondition invariants).

---

## 2. Scope & Strict Boundaries

- **DO NOT** merge `research/benchmark-v3-2-agentic-ai-evaluation` into `main` or push directly to `main`.
- **DO NOT** modify product algorithms in `FinResolve/` or the frozen V2 suite in `Phuc/finresolve_benchmark_v2/`.
- **DO NOT** merge the `84` teammate native experiment runs into the `728`-task Unified Benchmark denominator.
- **DO NOT** equate native `business_pass` with Independent Benchmark Oracle `TASK_SUCCESS`, and **DO NOT** merge `VARA` (`M07`) with `Adaptive Fast Path` (`M14`).
- **44 V3 locked tasks** require git-ignored `datasets/evaluator_private_locked.jsonl` (obtain privately from the benchmark maintainer; without it, 411 tasks are `SUPPORTED_PREFLIGHT`, 267 `UNSUPPORTED`, 50 `BLOCKED`).

---

## 3. Installation (Windows & Linux)

Requires **Python 3.12+** and **PostgreSQL 17**.

```bash
git clone https://github.com/Phat-le2005/momo.git
cd momo
git checkout main
git pull origin main

python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\Activate.ps1
# Linux / macOS:        source .venv/bin/activate

pip install --upgrade pip
pip install -e "FinResolve/backend[dev]" -r Phuc/finresolve_benchmark_v3/requirements.txt
```

---

## 4. PostgreSQL 17 Setup (Isolated Disposable DBs)

**Option A — Docker (recommended):**
```bash
docker run --name finresolve-bench-pg \
  -e POSTGRES_USER=finresolve \
  -e POSTGRES_PASSWORD=bench_local_only \
  -e POSTGRES_DB=postgres \
  -p 5544:5432 -d postgres:17-alpine
```
Set admin URL:
- **Windows (PowerShell):** `$env:FINRESOLVE_BENCHMARK_PG_ADMIN_URL = "postgresql+psycopg://finresolve:bench_local_only@127.0.0.1:5544/postgres"`
- **Linux / macOS:** `export FINRESOLVE_BENCHMARK_PG_ADMIN_URL="postgresql+psycopg://finresolve:bench_local_only@127.0.0.1:5544/postgres"`

**Option B — Local PostgreSQL 17:** point `FINRESOLVE_BENCHMARK_PG_ADMIN_URL` to your local `127.0.0.1` `postgres` database. The benchmark automatically creates `finresolve_bm_*` DBs, migrates to `0026_gemini_manual_project`, verifies ownership before drop, and cleans up after execution.

---

## 5. Dataset Setup & Integrity Verification

```bash
cd Phuc/finresolve_benchmark_v3
python setup_benchmark.py
```
This verifies Python 3.12+, dependencies, generates & validates V2 `core_v4` (`600` tasks, `data_id = 9a51edde...358`), verifies V3 SHA-256 hashes (`128` tasks), and initializes git-ignored `configs/live_benchmark.local.json`.

---

## 6. Native Gemini `.env` Structure

Use the secret-free template [`.env.gemini.example`](.env.gemini.example) to create a local git-ignored `.env.gemini.local`:
- Benchmark `load_gemini_only_env()` imports **ONLY**: `GEMINI_GATEWAY_*`, `GEMINI_BUDGET_*`, `GEMINI_API_KEY_*`, `GEMINI_API_KEYS`, and `GEMINI_DYNAMIC_ROUTING_ENABLED`.
- `DATABASE_URL`, `COMMERCE_*`, `DEMO_APPROVAL_SECRET`, and non-Gemini variables are **strictly ignored** so isolated benchmark databases are never touched.

---

## 7. Project ID Mapping

Set `GEMINI_GATEWAY_PROJECT_IDS` as a JSON map from slot number to Google Cloud Project ID:
```env
GEMINI_GATEWAY_PROJECT_IDS='{"4":"gen-lang-client-0880083903"}'
```
Only slots explicitly mapped to a Free-Tier verified project are enabled for inference. Keep `GEMINI_GATEWAY_DISCOVER_UNMAPPED=false` during benchmarks so unmapped slots do not consume metadata discovery quota.

---

## 8. Multi-Key Gateway Configuration & Key-Only Mode Guard

`GEMINI_API_KEYS` maps slot numbers to API keys (`{"1":"<key1>","2":"<key2>"}`).
- **Verified Project Mode (Default for Official Benchmark):** `GEMINI_GATEWAY_KEY_ONLY=false`. Requires verified project mapping (`GEMINI_GATEWAY_PROJECT_IDS`) and Free-Tier profile (`GEMINI_GATEWAY_FREE_PROFILE`).
- **Key-Only Mode (`95c1b2d`):** Local shared-pool failover without per-project billing/quota verification. Benchmark enforces `GEMINI_GATEWAY_KEY_ONLY=false` by default in `LIVE_FREE_ONLY` so Key-Only mode is never conflated with Verified Project Mode.
- **Critical rule:** Multiple API keys mapped to the **same** Google Cloud Project ID share **ONE** project quota (`GeminiLimit` is keyed by `(project, model)`). Adding more keys to the same project does **NOT** double RPM/TPM/RPD!
- **Network Boundary:** Credentials are strictly restricted to `https://generativelanguage.googleapis.com` (`SECRET_AND_NETWORK_BOUNDARY_PASS`).

---

## 9. Free Tier Profile

`GEMINI_GATEWAY_FREE_PROFILE` declares the verified Free-Tier projects, observation timestamp (`observed_at`), evidence reference (`evidence_ref`), and per-model `(rpm, tpm, rpd, max_difficulty)` ceilings observed in Google AI Studio.
- Paid fallback is strictly disabled (`allow_paid_fallback: false`, `max_paid_cost_usd: 0`).

---

## 10. Model Catalog & Dynamic Routing

With `GEMINI_DYNAMIC_ROUTING_ENABLED=true` and `GEMINI_GATEWAY_COUNT_STRATEGY=LOCAL_BOUND`:
- FinResolve's Native Gateway runs startup catalog discovery (`GET /v1beta/models`) through the benchmark's budget-enforcing observing transport.
- Product routing selects the eligible `(project, model, account)` and `thinkingConfig` dynamically per task difficulty.
- Benchmark **NEVER** overrides the product-chosen model, credential (`x-goog-api-key`), or `thinkingConfig` in live mode. If no valid route exists, benchmark records `NO_VERIFIED_ROUTE` (no silent fallback to mock).

---

## 11. Campaign Budget (`configs/live_benchmark.local.json`)

Edit git-ignored `configs/live_benchmark.local.json`:
- `"free_tier_policy_confirmed": true`
- `"quota"`: conservative `requests_per_minute`, `tokens_per_minute`, `requests_per_day`, `daily_safety_margin` (e.g. `0.1`).
- `"budget"`: `max_paid_cost_usd: 0`, `allow_paid_fallback: false`, `max_total_requests`, `max_total_tokens`.
- Every outbound HTTP call (`listModels`, `countTokens`, `generateContent`, retries) is persisted as `RESERVED_IN_FLIGHT` **before** dispatch and counted against the campaign budget.

---

## 12. Preflight (0 Gemini Calls)

```bash
python run_benchmark.py --preflight
```
Confirms `benchmark_version = v3.7.5`, `product_target_commit = 93c52383...`, V2/V3 hashes, and exact `728 / 411 supported / 267 unsupported / 50 blocked` counts.

---

## 13. Offline Smoke (Real PostgreSQL 17, 0 External Calls)

```bash
python run_benchmark.py --mode offline --split development --limit 5 --campaign-id V375-PG-OFFLINE-SMOKE
```
Verifies disposable PG17 migration (`0026_gemini_manual_project`), lossless world seeding, Oracle grading, and 19/19 validated artifacts with **0** external network calls.

---

## 14. Live Pilot (3–5 Tasks, Strictly Bounded)

```bash
python run_benchmark.py --mode live --split development --limit 5 \
  --gemini-env .env.gemini.local --authorize-live --confirm-free-tier
```
*(When `--gemini-env .env.gemini.local` is provided — or `.env.gemini.local` exists in `Phuc/finresolve_benchmark_v3/` — Native Gateway pool mode is enabled automatically and no redundant single `GEMINI_API_KEY` or fixed model is required.)*
- Full-system profile (`vara_enabled=True`) will deterministically resolve tasks that do not require LLM reasoning (never force unnecessary Gemini calls).
- To explicitly verify live Gemini model consumption on reasoning-eligible tasks, use a clearly labeled control arm (`vara_enabled=False`, explicitly marked `CONTROL_VARA_OFF_NOT_FULL_SYSTEM`) and never present it as the full-system profile.

---

## 15. Development / Validation / Full Campaign

```bash
# Development split
python run_benchmark.py --mode live --split development --gemini-env .env.gemini.local --authorize-live --confirm-free-tier

# Validation split
python run_benchmark.py --mode live --split validation --gemini-env .env.gemini.local --authorize-live --confirm-free-tier

# Full supported campaign (SQLite checkpointed after every task)
python run_benchmark.py --mode live --split all --gemini-env .env.gemini.local --authorize-live --confirm-free-tier
```

---

## 16. Crash-Safe Resume (`DURABLE_QUOTA_RESUME_PASS` & `CAMPAIGN_BUDGET_INTEGRITY_PASS`)

```bash
python run_benchmark.py --resume <campaign_id> --mode live --gemini-env .env.gemini.local --authorize-live --confirm-free-tier
```
- SQLite checkpoint skips already `COMPLETED_SCORED` tasks (zero duplicate scored trials).
- Pre-dispatch reservations conservatively bound `input + maxOutputTokens + thinkingBudget`.
- `QuotaGuard.restore_from_ledger()` idempotently restores completed requests, failed requests, retries, unknown usage, AND unresolved `RESERVED_IN_FLIGHT` reservations from a crash before response — never refunding unknown-outcome reservations and never resetting campaign budget.

---

## 17. Independent Oracle Verification

Every trial is graded strictly from persisted PostgreSQL records:
- `SimOrder`, `ActionProposal`, `Approval`, `ActionExecution`, `Verification` (never trusting LLM text).
- Receipt-only `TrustedEvidenceRegistry` built solely from `SharedReadAttempt` rows (zero scenario ground-truth dependence).
- V2 `SYNC` requires verified `SYNC_ORDER_PAYMENT` + `Approval` + `EXECUTED` + `PAID` + `Verification PASSED`.

---

## 18. Token & Cost Reconciliation

Per-attempt cost accounting (`benchmark/module_telemetry.py::compute_per_attempt_cost_accounting`):
- Prices every actual `generateContent` attempt using product `app.ai_core.pricebook.standard_text_rates(model, dispatch_at)`.
- Never double-counts `thinking_tokens`; never bills `countTokens` or `listModels` as generation cost.
- Reconciles `GeminiAttempt` ORM rows against `model_requests.jsonl` (`orm_ledger_reconciliation = MATCHED`).
- Sets `total_cost_completeness = PARTIAL_UNKNOWN_USAGE` and `estimated_cost_usd = null` whenever any attempt has `UNKNOWN_USAGE`. `actual_billed_cost_usd` remains `null` without billing invoice evidence.

---

## 19. Native Evidence & Module Contributions

`benchmark/native_evidence.py` loads and SHA-256-verifies the 8 native experiment JSONs in `FinResolve/docs/research/adaptive-architecture/model-allocation/`, exporting `M06B` and `M11`..`M16` (`NATIVE_PRODUCT_*`) into `module_contributions.csv` alongside Unified Benchmark `M01`..`M10` — keeping all 3 evidence sections strictly separated.

---

## 20. Generating Charts & Reports

```bash
python run_benchmark.py --status <campaign_id>
python run_benchmark.py --report <campaign_id>
```
Exports 19 campaign artifacts + 6 judge evidence files (`module_contributions.csv`, `cost_summary.csv`, `paired_baseline_results.csv`, `targeted_ablation_results.csv`, `runtime_provenance.json`, `final_metrics.json`) + PNG charts in `artifacts/campaigns/<campaign_id>/`.

---

## 21. Troubleshooting Common Errors

| Symptom | Cause & Fix |
|---|---|
| `UndefinedColumn: gemini_attempts...` | Local `finresolve_test` DB is behind Alembic head; run `alembic upgrade head` (`0026_gemini_manual_project`). |
| `NO_VERIFIED_ROUTE` | Slot not mapped in `GEMINI_GATEWAY_PROJECT_IDS`, missing `GEMINI_GATEWAY_FREE_PROFILE`, or catalog discovery returned 0 eligible models. |
| `BLOCKED_POSTGRES_UNAVAILABLE` | PostgreSQL 17 not running or `FINRESOLVE_BENCHMARK_PG_ADMIN_URL` not set. |
| `PAUSED_QUOTA_EXHAUSTED` | Campaign cap or Free-Tier RPD reached; resume next day/window with `--resume <campaign_id>`. |
| `ImportError: adaptive_integration` | Running from a different worktree while venv has an older editable install; `benchmark` now inserts the current repo's `FinResolve/backend` at `sys.path[0]`. |

---

## 22. Security Rules

- **NEVER** print, log, or commit `GEMINI_API_KEY`, `GEMINI_API_KEYS`, `GEMINI_GATEWAY_ENCRYPTION_KEY`, `MODEL_API_KEY`, or `.env` files.
- `PersistentRequestLedger.append()` automatically blocks any record containing `AIza`, `Bearer `, or `x-goog-api-key`.
- `artifacts/campaigns/` and `configs/live_benchmark.local.json` are git-ignored.

---

## 23. Final Handoff Checklist

Before reporting campaign results:
- [ ] `git status --short` clean; zero secrets committed; zero changes to `FinResolve/` or `Phuc/finresolve_benchmark_v2/`.
- [ ] `python -m pytest tests/ -q` passes 100% in both V3 (`77` tests) and V2 (`36` tests).
- [ ] `cost_summary.csv` shows `orm_ledger_reconciliation = MATCHED`, `actual_billed_cost_usd = null`, and honest `total_cost_completeness`.
- [ ] Report separates **A. Unified 728-Task Benchmark**, **B. Native Product Experiments**, and **C. Historical V3.6.2 Ablations** without mixing denominators.
