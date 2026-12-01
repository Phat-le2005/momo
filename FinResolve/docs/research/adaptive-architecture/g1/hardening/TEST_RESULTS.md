# Hardening test results

The backend source checkpoint `32dda7b987c71ecbc02fff6f01ab99e1c307a6bd` passed the full offline PostgreSQL run. The handoff commit also includes strengthened race fixtures and a dispatch-time stale entitlement test. Those three targeted cases passed separately. The test counts overlap.

| Check | Actual result |
| --- | --- |
| Backend static | Ruff check, Ruff format check, mypy and compileall passed. |
| FinResolve PostgreSQL | 491 passed at the source checkpoint. Final review adds one test case and strengthens two existing race cases. The focused set passed 3 cases on the handoff tree. |
| MiniStore PostgreSQL | 40 hosted/shared and commerce regressions passed. Existing 0007 head. |
| Benchmark v2 | 36 passed and 20 subtests passed in a network-disabled container. |
| Migration | Disposable PostgreSQL 16 upgraded via 0020 to 0021. Alembic schema comparison reported no new operations. New Compose worlds booted with 0021. |
| Isolated runtime | Fresh nine-service projects passed runtime acceptance with B1 off and on. Five six-step rules workflows passed in each. |
| Managed Compose probe | One mock COUNT, one mock GENERATE, 2 linked attempts under one turn ID. |
| GitHub baseline | Review input `4da790bf` verified against both baseline success runs. |

From `FinResolve/backend`, the PG verification ran `ruff check .`, `ruff format --check .`, `mypy app`, `python -m compileall -q app scripts` and `pytest -q -o addopts= -p no:cacheprovider --tb=short`. The test container joined only an internal network. Model transport fixtures were injected. Live keys were unset. MiniStore used the four existing hosted/shared suites and a disposable database. The local runtime build used an internal network and fresh Compose project names. An earlier repeat against reused fixture volumes hit an existing controller lease. The fresh-world rerun passed without weakening the harness.

The real browser test exercises synthetic admin API requests, password controls, connection denial, enable, disable, probe and credential clearing. The browser gate and R12 take their final status from exact-SHA Actions after this commit is pushed. [Branch Actions](https://github.com/Phat-le2005/momo/actions?query=branch%3Aresearch%2Fadaptive-agent-g1-unified-gateway)

The first review SHA passed CI. Runtime's new browser test matched both the admin error and Next.js's route-announcer alert. The final test scopes the same alert and status assertions to the admin main element. [First Runtime run](https://github.com/Phat-le2005/momo/actions/runs/46492634852)
