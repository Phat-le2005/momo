# FinResolve Benchmark V3 (`v3.7.7` — Unified 728-Task Live Benchmark)

Unified evaluation harness for **`FINRESOLVE_CURRENT_LIVE`** synchronized with latest `main` (`fad694a09cbd508ce146b61a4e3c0c579ea4f356`, Alembic head `0028_caro_gemini_merge`) across the **728-task** corpus (`600` V2 Financial Core `data_id=501d9a84...24a` LF-canonical cross-platform + `128` V3 Agentic AI Expansion), executing on **disposable PostgreSQL 17** with lossless multi-order/multi-payment world seeding, 7-state terminal outcome fidelity, 15-mutation hardened Independent Oracle (`oracle_v3.7.7`), Native Gemini Gateway CLI (`--gemini-env .env.gemini.local`), strict Google API network boundary, per-attempt ORM↔Ledger reconciliation, conservative input+output+thinking token exposure guard, durable crash-safe quota resume, and SQLite checkpointing.

- **Vietnamese Quickstart:** [QUICKSTART_VI.md](QUICKSTART_VI.md)
- **Complete 23-Section Agent / Teammate Handoff:** [README_AGENT_HANDOFF.md](README_AGENT_HANDOFF.md)
- **Secret-Free Native Gemini Config Template:** [.env.gemini.example](.env.gemini.example)
- **V3.7.7 Integrity Repair & Revalidation Report:** [reports/V377_BENCHMARK_INTEGRITY_REPAIR.md](reports/V377_BENCHMARK_INTEGRITY_REPAIR.md)
- **20-Case Revalidation (EXP-A & EXP-B):** [reports/20_case_revalidation/REPORT_20_CASE_REVALIDATION.md](reports/20_case_revalidation/REPORT_20_CASE_REVALIDATION.md)
- **Judge-Ready Evaluation Report:** [reports/FINRESOLVE_FINAL_EVALUATION.md](reports/FINRESOLVE_FINAL_EVALUATION.md)

---

## 1. Prerequisites & Environment Setup (Windows & Linux)

- **Python:** **3.12+** (required for FinResolve backend compatibility; aligned across local setup, README, and GitHub CI).
- **PostgreSQL:** PostgreSQL 17 (isolated local instance or Docker `postgres:17-alpine`). Benchmark automatically creates and drops disposable `finresolve_bm_*` databases with verified ownership.

```bash
# 1. Clone and checkout the benchmark branch
git clone https://github.com/Phat-le2005/momo.git
cd momo
git checkout research/benchmark-v3-2-agentic-ai-evaluation

# 2. Create and activate a Python 3.12+ virtual environment
python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\Activate.ps1
# Linux / macOS:        source .venv/bin/activate

# 3. Install backend + official managed benchmark dependencies
pip install --upgrade pip
pip install -e "FinResolve/backend[dev]" -r Phuc/finresolve_benchmark_v3/requirements.txt
```

## 2. Start Isolated PostgreSQL 17

**Option A — Docker (recommended for teammates):**
```bash
docker run --name finresolve-bench-pg -e POSTGRES_USER=finresolve -e POSTGRES_PASSWORD=bench_local_only -e POSTGRES_DB=postgres -p 5544:5432 -d postgres:17-alpine
```
Set admin URL environment variable:
- **Windows (PowerShell):** `$env:FINRESOLVE_BENCHMARK_PG_ADMIN_URL = "postgresql+psycopg://finresolve:bench_local_only@127.0.0.1:5544/postgres"`
- **Linux / macOS:** `export FINRESOLVE_BENCHMARK_PG_ADMIN_URL="postgresql+psycopg://finresolve:bench_local_only@127.0.0.1:5544/postgres"`

**Option B — Local PostgreSQL 17:** point `FINRESOLVE_BENCHMARK_PG_ADMIN_URL` to your local superuser/admin `postgres` database on `127.0.0.1`.

## 3. Dataset Preparation & Preflight (0 Gemini Calls)

```bash
cd Phuc/finresolve_benchmark_v3

# Auto-checks Python 3.12+, dependencies, generates & validates V2 core_v4 (600 tasks),
# verifies V3 hashes (128 tasks), copies configs/live_benchmark.local.json from template
python setup_benchmark.py

# Inspect 728-task catalog coverage and missing locked contracts
python run_benchmark.py --preflight
```

> **Note on Locked Test / Open-World (44 V3 tasks):** `datasets/evaluator_private_locked.jsonl` is git-ignored. Obtain it privately from the benchmark maintainer and place it at `Phuc/finresolve_benchmark_v3/datasets/evaluator_private_locked.jsonl` to unlock scoring for those 44 tasks.

## 4. Configure Local Gemini Free Tier (Never Committed)

For synthetic key-only campaigns, provide the Free Tier keys in `FinResolve/infra/.env`
as `GEMINI_API_KEYS` or numbered `GEMINI_API_KEY_N` entries. The Gateway discovers
models for each key and uses one shared quota pool. Use the operator's conservative
`GEMINI_GATEWAY_ENV_RPM`, `GEMINI_GATEWAY_ENV_TPM` and `GEMINI_GATEWAY_ENV_RPD`
ceilings when needed. A single campaign can share quota across tasks and workers.
Run only one active key-only campaign per key pool.

From this benchmark directory:

```powershell
python run_benchmark.py --mode live --key-only --gemini-env ../../FinResolve/infra/.env --split development --limit 5 --authorize-live --confirm-free-tier
```

See the [CARO comparison and replay](reports/caro_keyonly_comparison/README.md)
for the matched six-arm protocol, results, and execution traces.

For a controlled run with a verified Project and explicit model:

1. Export `GEMINI_API_KEY` (or place it in git-ignored `.env`, copied from `.env.example`):
   - **Windows (PowerShell):** `$env:GEMINI_API_KEY = "YOUR_FREE_TIER_KEY"`
   - **Linux / macOS:** `export GEMINI_API_KEY="YOUR_FREE_TIER_KEY"`
2. Edit git-ignored `configs/live_benchmark.local.json` and fill in your Google AI Studio Free-Tier limits:
   - `"model"`: exact Gemini model ID (e.g., `"gemini-2.5-flash"`)
   - `"free_tier_policy_confirmed": true`
   - `"quota.requests_per_minute"`, `"quota.tokens_per_minute"`, `"quota.requests_per_day"`
   - `"budget.max_total_requests"`, `"budget.max_total_tokens"`
   - Keep `"max_paid_cost_usd": 0` and `"allow_paid_fallback": false`.

## 5. Official Execution Commands

```bash
cd Phuc/finresolve_benchmark_v3

# Offline smoke on real disposable PostgreSQL 17 (0 live Gemini calls)
python run_benchmark.py --mode offline --split development --limit 5

# Live Gemini pilot (5 development tasks, requires explicit operator authorization)
python run_benchmark.py --mode live --split development --limit 5 --authorize-live --confirm-free-tier

# Full benchmark campaign (checkpointed to SQLite after every task)
python run_benchmark.py --mode live --split all --authorize-live --confirm-free-tier

# Resume an interrupted or PAUSED_QUOTA_EXHAUSTED campaign (zero duplicate scored trials)
python run_benchmark.py --resume <campaign_id> --mode live --authorize-live --confirm-free-tier

# Check campaign status & export/view report
python run_benchmark.py --status <campaign_id>
python run_benchmark.py --report <campaign_id>

# Inspect historical V3.6.2 offline matched baseline & targeted ablations (AB-01 / AB-18)
python run_benchmark.py --experiment paired-baseline
python run_benchmark.py --experiment targeted-ablation
```

## 6. Quality Gates (Clean-Checkout CI)
```bash
cd Phuc/finresolve_benchmark_v3
python -m pytest tests/ -q
```
