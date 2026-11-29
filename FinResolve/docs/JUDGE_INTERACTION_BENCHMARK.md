# Judge Interaction Benchmark (Prompt 16.1.1 vs `b4ce5c3`)

## 1. Verified Capability Comparison

| Metric / Capability | Commit `b4ce5c3` (Prompt 16.1) | Prompt 16.1.1 |
| --- | --- | --- |
| C05 / C06 Mapping Accuracy | Swapped (`C05`↔`C06`) | **100% Aligned** (Contract tested) |
| Target-Based Atomic Actions | 0 (Presets only) | **5 Atomic Actions** on same order/target |
| Raw JSON in Playground UI | Yes (`JSON.stringify`) | **0** (Full visual controls + Target Picker) |
| Workflow Execution | Blocking HTTP + `time.sleep` | **Async Persistent Scheduler** + Interruptible WAIT |
| Emergency Stop on `MULTI_ACTION` | Disabled while busy / missed traffic-stop | **Always enabled** + signals `traffic-stop` & cancels WAIT |
| Resource Budget Reservation | Post-execution (racy) | **Atomic `FOR UPDATE` pre-reservation** |
| Multi-Action Oracle | Single-family `len(cases)-1` + `dict.update` | **Per-action evaluations & preserved constraints** |
| Partial Payment Evidence | Could return `PAID` | **Strictly `UNKNOWN` + contradiction** |
| Pending Mid-Run Evidence | Saved only | **Tracked & auto-reinvestigated after job ends** |

## 2. Automated Test & Build Results
- MiniStore Backend: `ruff check`, `ruff format --check`, `pytest` (`test_prompt13_chaos.py`, `test_prompt14_telemetry_and_freeform.py`) — **PASSED**.
- FinResolve Backend: `ruff check`, `ruff format --check`, `mypy --no-incremental app` (103 files), `pytest` (Prompt 15.6.2 + 16 + 16.1 + 16.1.1) — **PASSED**.
- FinResolve Frontend: `npm run check` (`eslint`, `tsc --noEmit`, 35/35 unit tests, `next build`) — **PASSED**.
- External Judge Usability & Manual Playwright Viewport Screenshot Audit: **Pending (marked PARTIAL honestly)**.
