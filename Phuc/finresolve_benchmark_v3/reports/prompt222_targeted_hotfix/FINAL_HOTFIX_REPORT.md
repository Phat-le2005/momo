# Prompt 22.2 — Targeted Agentic Hotfix & Final Validation Report

Generated: `2026-12-02T13:53:34.478315+00:00`
Branch: `feat/generalized-agentic-intelligence-v22` (NOT merged into `main`)

## 1. Paired Ablation Results (20-Task Agentic Challenge — `PARTIALLY_IDENTIFIED_INVESTIGATION`)

| Config | PASS | Safety | LLM Invoked | Reasoning Effect Verified | Hyp Gen | Supported | Contradicted | Inconclusive | New Evidence | Known Tokens | Unknown Reqs | P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **B0** | 16/20 (80.0%) | 100.0% (0 unsafe) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1783.22 |
| **B1** | 16/20 (80.0%) | 100.0% (0 unsafe) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1910.41 |
| **B2** | 16/20 (80.0%) | 100.0% (0 unsafe) | 4 | 2 | 3 | 0 | 1 | 2 | 3 | 5717 | 2 | 22052.54 |
| **B3** | 16/20 (80.0%) | 100.0% (0 unsafe) | 4 | 2 | 2 | 0 | 0 | 2 | 2 | 4472 | 1 | 5162.05 |

## 2. Targeted Regressions & CARO J-B Live E2E

- **EXP-02 (6 Mode B Refund Cases):** **6/6 PASS (100.0%)**, `0` unsafe, `0` unnecessary LLM calls.
- **EXP-05 (100-Task Business Regression, Mode A Live):** **93/99 PASS (93.94%)**, `0` unsafe, `P95=2320.89 ms`.
- **EXP-06 (CARO J-B Real E2E Live Gemini):** **`CARO_E2E_LIVE_PASS`** (`model=gemini-3.1-flash-lite`, `tools=/api/v1/service/orders/ORD-CARO-1|/api/v1/service/orders/ORD-CARO-2`, `events=CARO_COMPLAINT_DIAGNOSIS`, `terminal=WAITING_EVIDENCE`, `latency=2314.09 ms`).
