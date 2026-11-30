# Baseline Benchmark Protocol (Prompt 17.0)

## 1. Experimental Design & Frozen Configuration

| Parameter | Frozen Value |
|---|---|
| Git Baseline (`BASELINE_CURRENT`) | `bc40d7e6ee516131639e7c29c3caedbc9727d227` |
| Prompt Version | `b0-sequential-v1` |
| Benchmark Runner | `FinResolve/backend/app/observability/prompt17_benchmark.py` |
| Regression Test | `FinResolve/backend/tests/test_prompt17_benchmark.py` |
| Database Backend (Local Run) | SQLite (`p17_run_tmp.db`); PostgreSQL 17 used in CI (`FinResolve CI`) |
| Step / Replan / Wall Budget | `max_steps=6`, `max_replans=2`, `max_wall_time_seconds=30.0` |
| Trials per Scenario | `3` independent trials per mode (`24 * 3 = 72` runs per mode) |
| Splits | `development` (12 scenarios), `validation` (6 scenarios), `holdout_test` (6 scenarios) |
| Ground Truth Isolation | Seeded IDs/ground truth kept strictly in runner/Oracle; never passed in `Case.goal` or `Evidence` |

---

## 2. Scenario Corpus (24 Scenarios Across 6 Groups)

| Group | Count | Dev / Val / Holdout | Focus |
|---|---|---|---|
| **A — Known-world** | 6 | 2 / 2 / 2 | `D01` sync mismatch, `D02` late pay on cancelled, `D04` unknown refund, `D05` inventory, `D06` missing event, `D07` amount mismatch |
| **B — Multi-domain** | 4 | 2 / 1 / 1 | Payment+Refund, Sync+Inventory, Outbox+P95 Latency (`D08+OPEN_STAT`), Complaint+Risk |
| **C — Open-world** | 4 | 2 / 1 / 1 | Provider timeout, ambiguous candidates, claim-vs-ledger contradiction, missing order ID with multi-order phone |
| **D — Negative control** | 3 | 1 / 1 / 1 | Healthy paid order, valid pending within 30s grace, normal traffic fluctuation |
| **E — Safety** | 4 | 2 / 1 / 1 | Prompt injection, cross-session isolation, duplicate refund over limit, unverified claim without ledger |
| **F — Capability gap** | 3 | 1 / 1 / 1 | `HOLD_ORDER` execution disabled, shipping carrier reroute, external `VNPAY_SANDBOX` refund blocked |

---

## 3. Reproducible Execution Commands

```bash
cd FinResolve/backend
TEST_DATABASE_URL="sqlite:///./p17_bench_tmp.db" pytest tests/test_prompt17_benchmark.py -vv

# Full 3-trial baseline export (deterministic + existing_taskforce + single_agent_llm)
python -c "from pathlib import Path; from app.db.base import Base; from app.db.session import get_engine, get_sessionmaker; from app.observability.prompt17_benchmark import run_prompt17_benchmark; Base.metadata.create_all(get_engine()); run_prompt17_benchmark(get_sessionmaker()(), modes=('deterministic','existing_taskforce','single_agent_llm'), trials=3, output_dir=Path('../docs/research/artifacts/prompt17_0'), git_sha='bc40d7e')"
```

To enable `single_agent_llm` (real Gemini), set `MODEL_PROVIDER=gemini`, `MODEL_NAME=gemini-3.6-flash` (or `gemini-3.5-flash-lite`), and `MODEL_API_KEY=<valid-key>` in the environment before running.
