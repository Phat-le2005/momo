# Test results

- 25 focused PostgreSQL 16.16 tests passed. They cover the adaptive base, product recovery, shadow guards and coordinator. Explicit Ruff lint and format checks passed for all 13 changed Python files. Mypy passed for 158 app sources.
- 47 offline MiniStore provider tests passed, including hosted, ZaloPay Shared and VNPAY. The first full local attempt stopped at collection because the shared runner image lacks Pillow. The GitHub job installs the actual project dependencies.
- Three V2 B1 public protocol tests passed with networking disabled. See [V3 public smoke](BENCHMARK_ADAPTER.md) for the separate schema probe.
- Empty database and 0021 upgrades reached a single 0024 head with no Alembic drift.
- A full intermediate FinResolve regression had 556 passes. The final source and exact workflow checks are identified by the reviewed commit and its branch runs. The GitHub Compose workflows exercise B1 off/on at the default Coordinator setting. The separate local Coordinator-on worker, browser and connector proofs are in [EXECUTION_PROOFS.md](EXECUTION_PROOFS.md).

[FinResolve CI](https://github.com/Phat-le2005/momo/actions/workflows/ci.yml?query=branch%3Aresearch%2Fadaptive-agent-g7-base) and [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/workflows/runtime-acceptance.yml?query=branch%3Aresearch%2Fadaptive-agent-g7-base)
