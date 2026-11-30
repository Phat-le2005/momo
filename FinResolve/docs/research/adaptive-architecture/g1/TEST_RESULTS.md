# G1 test results

Runtime source checkpoint `9792e486b40747405a6fc8624eebd78629b37235`, with review-only harness alignment and regression fixtures in the following commit. The local task runner used PostgreSQL 16, disposable schema and networks, audited model transport fixtures and blank live keys. No provider API or payment provider was contacted by these tests.

| Gate | Tests and result |
| --- | --- |
| G0-R `bc0597c` | Ruff, formatting, mypy and full FinResolve PostgreSQL passed. Exact-main runtime passed in two fresh worlds. The merged tree also passed runtime and five rules workflows. |
| G1a `5a24256` | Normalized vector fixtures, gateway, G0 and Finance regression passed after adding the explicit zero cache field to the complete fixture. |
| G1b `aecd9c3` | PostgreSQL 0020 to 0021 migration and 37 focused gateway/characterization/durability/parallel tests passed. |
| Source `9792e48` | `ruff check .`, `ruff format --check .`, `mypy app`, and `pytest -q -o addopts= -p no:cacheprovider --tb=short` passed with 455 FinResolve cases. |
| Review regressions | 36 gateway and durable fixtures passed as a focused run. The nested job activity test passed in a separate targeted run. These overlap the full suite. The added fixtures cover actual subprocess exits, receipt commit rollback, cancel before intent, unknown paid pricing, 401/403 and injected TLS failure. |
| Migration | Disposable historical 0020 to 0021 preserved estimate and nullable knowledge. `alembic check` reported no upgrade operations. |
| MiniStore | `alembic upgrade head` and `pytest -q tests/test_zalopay_shared_sandbox.py tests/test_hosted_sandbox.py tests/test_vnpay_limited_release.py tests/test_commerce_acceptance.py` passed, 40 cases. Migration 0007 remains head. |
| Benchmark protocol | `python -m pytest -p no:cacheprovider -q tests` from benchmark v2 passed 36 cases and 20 subtests in a network-disabled container. |

## Compose

The two fresh review Compose projects completed the unchanged OCR, evidence, telemetry, recovery and authorization assertions, plus five six-step rules scenarios per project. B1 was verified off/on in the respective environments. The managed mock probe executed in the isolated Compose API image with PostgreSQL and a verified-shaped synthetic account. Its transport saw one COUNT and one GENERATE. Both ledger rows share one logical turn. Live account behavior and model quality remain unverified.

An earlier B1-on trial failed the fixed-minute telemetry assertion. The timestamps show five burst requests before 17:49:00 UTC and five after it. The window API counted only the current bucket. The harness now waits for enough room in a measured bucket, checks its ID, and requires a delta of at least ten successful requests in that bucket. This addresses a reproducible harness issue separate from the historical scan HTTP 500. Docker exhausted its automatic bridge address pool while creating a fresh test project. Removing stopped disposable G1 containers/networks, with volumes retained, let the fresh project start.

## GitHub

The review commit is the first commit containing this file. GitHub Actions records the exact review SHA and workflow conclusions. R12 has pending state in the committed matrix because the final SHA is known only after this handoff commit. [Research branch workflow runs](https://github.com/Phat-le2005/momo/actions?query=branch%3Aresearch%2Fadaptive-agent-g1-unified-gateway)
