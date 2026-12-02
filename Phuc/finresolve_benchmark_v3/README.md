# FinResolve Benchmark V3 (`v3.7.0` — Unified 728-Task Live Benchmark)

Unified evaluation harness for **`FINRESOLVE_CURRENT_LIVE`** across the complete **728-task** corpus (`600` V2 Financial Core + `128` V3 Agentic AI Expansion), featuring strict Agent/Oracle gold isolation, an authorized Free-Tier Gemini Live Gateway with thread-safe Quota Guard & 22-field Persistent Request Ledger, SQLite checkpoint/resume, hardened Independent Oracle (`oracle_v3.7.0`), comprehensive AI metrics, and cross-platform Windows/Linux setup & launcher.

See [QUICKSTART_VI.md](QUICKSTART_VI.md) for a concise Vietnamese teammate setup guide and [reports/PROMPT_18_6_UNIFIED_LIVE_BENCHMARK.md](reports/PROMPT_18_6_UNIFIED_LIVE_BENCHMARK.md) for the full V3.7.0 handoff report.

## Cross-Platform Setup & Unified Launcher (V3.7.0)
```bash
# 1. Cross-platform environment check, V2 corpus generation/validation & offline smoke (0 Gemini calls)
python setup_benchmark.py

# 2. Inspect 728-task catalog readiness & capability coverage
python run_benchmark.py --preflight

# 3. Run offline smoke campaign (writes artifacts/campaigns/<campaign_id>/)
python run_benchmark.py --mode offline --split development --limit 5

# 4. Run authorized Free-Tier Live Gemini pilot (requires GEMINI_API_KEY + configs/live_benchmark.local.json)
python run_benchmark.py --mode live --split development --limit 5 --authorize-live --confirm-free-tier

# 5. Resume / inspect status / export report
python run_benchmark.py --resume <campaign_id> --mode live --authorize-live --confirm-free-tier
python run_benchmark.py --status <campaign_id>
python run_benchmark.py --report <campaign_id>

# Interactive terminal menu
python run_benchmark.py
```

## Legacy Research CLI (`python -m benchmark`)
Historical A/D/E/F, AB-01, AB-18 runners and V3.5.0–V3.6.2 artifacts remain preserved for regression and ablation studies.

## Quality Gates
```bash
python -m pytest tests/ -q
```
