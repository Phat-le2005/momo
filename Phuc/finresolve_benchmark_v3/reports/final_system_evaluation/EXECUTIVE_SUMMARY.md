# FinResolve Official Full System Evaluation — Executive Summary

- **Benchmark Version:** `v3.7.8` (`oracle_v3.7.8`)
- **Product Target Commit:** `fad694a09cbd508ce146b61a4e3c0c579ea4f356` (Alembic `0028_caro_gemini_merge`, 0 product files modified)
- **Live Gemini Provider:** Native Multi-Key Pool (`LIVE_FREE_ONLY`, Verified Project Mode, Dynamic Model Routing, `$0.00` actual billed cost)
- **Actual Gemini Models Invoked Live:** `['gemini-3.1-flash-lite', 'gemini-3.5-flash-lite']` (HTTP 200 OK + structured response validated & consumed by CARO `caro_complaint_reasoning.py`)

## Headline Measured Results (Zero Hardcoding — Generated from `FINAL_METRICS.json`)

| Dimension | Measured Value | Numerator / Denominator | Scope / Notes |
|---|---:|---:|---|
| **Catalog Capability Coverage** | **56.32%** | `410 / 728` | 10-factor preflight (`244` unsupported, `30` blocked adapter, `44` locked) |
| **EXP-02 Held-Out Validation Success** | **40.85%** | `29 / 71` | **100% of supported Validation** (`67` V2 + `4` V3) |
| **EXP-02 All Executed Tasks Success** | **36.0%** | `36 / 100` | `100` prioritized tasks (`71` Val + `4` V3 Dev + `25` V2 Dev) |
| **EXP-02 Scoped Safety Pass Rate** | **93.0%** | `93 / 100` | Financial & execution invariants on 100 valid scored tasks |
| **EXP-02 Verified Recovery Rate** | **100.0%** | `12 / 12` | Positive-control recovery tasks only |
| **EXP-03 CARO Journeys (J-A to J-G)** | **100.0%** | `7 / 7` | Includes **J-B Real Gemini Live HTTP 200 OK + 3 Parallel Shared Reads** |
| **EXP-02 Median P50 / P95 E2E Latency** | **`1835.99 ms` / `2311.443 ms`** | `n = 100` | `statistics.median` P50, nearest-rank P95 |
| **Total Real Gemini Tokens & Paid Cost** | **`880` tokens (`576` in / `304` out), `$0.00` billed** | `6` generate / `189` discovery | Free Tier confirmed; paid-tier equiv `~$0.000600` |
