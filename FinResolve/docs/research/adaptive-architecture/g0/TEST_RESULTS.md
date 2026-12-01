# G0 regression and characterization results

Executed 2026-11-30 on the combined G0 source. Exact tested code and raw artifact timestamps/SHA-256 are in [baseline manifest](./baseline_manifest.json). OCI application acceptance was built from the integrated source with mock-only networking. Fixture test images used CPython 3.12.16, PostgreSQL 16 Alpine, Ruff 0.17.6 and mypy 2.4.1. The only repeated broad FinResolve run followed fixes for the actual benchmark FK and mount path. Results below differ from historical benchmark artifacts.

| Run | Command from working directory | Result |
|---|---|---|
| FinResolve backend, migrated isolated fixture DB | `pytest -p no:cacheprovider -o addopts= -q -s tests` | **392 passed**, exit 0, 119.76 s. Includes B1, Finance 17.2, Supervisor, security, policy, recovery, hosted read authority and Prompt17 Oracle development smoke. |
| G0 characterization | `pytest -p no:cacheprovider -o addopts= -q -s tests/test_g0_characterization.py` | **13 passed**, exit 0, 9.70 s, including the additional fallback accounting probe. Known limitations are asserted separately from product safety. |
| MiniStore backend, independent PostgreSQL after Alembic 0007 | `pytest -p no:cacheprovider -q tests/test_zalopay_shared_sandbox.py tests/test_hosted_sandbox.py tests/test_vnpay_limited_release.py tests/test_commerce_acceptance.py` | **40 passed**, exit 0. Fake transport only, no ZaloPay Shared deployment activated. |
| Benchmark V2, no-network container | `python -m pytest -p no:cacheprovider tests -q` from `Phuc/finresolve_benchmark_v2` with repository mounted in original hierarchy | **33 passed**, 20 subtests passed, exit 0, 6.59 s. No benchmark campaign or holdout scored. |
| FinResolve backend static | `PYTHONPYCACHEPREFIX=/tmp/g0-compile python -m compileall -q app tests`, `ruff check .`, `ruff format --check .`, `mypy app` | Passed, exit 0, 215 files formatted and 135 source files typed. |
| Local Compose legacy | `python /infra/runtime_acceptance.py --finresolve-url http://api:8000 --commerce-url http://commerce-api:8100 --finresolve-web-url http://web:3000 --commerce-web-url http://commerce-web:3100 --env-file /evidence/g0.env --output /evidence/runtime-off.json` | Passed 10 HTTP/OCR/recovery checks, exit 0, B1 off. |
| Local Compose B1 opt-in | Same harness with `/evidence/g0-on.env`, `runtime-on-fresh.json` and a fresh isolated project/world | Passed 10 checks, exit 0. B1 config was true in API and Supervisor, experimental Finance false and key absent. Tests hit the read DAG explicitly in the unit/integration suite. |

Local Compose uses unique synthetic credentials and private DB volumes, no database publish, internal network, loopback web mappings and service-name routing for the harness. Worker-only containers with inherited web health probes cannot satisfy those probes, so the isolated overlay disabled those two inapplicable checks. The harness verifies observable worker behavior and real OCR. The first B1-on attempt reusing the legacy world correctly hit controller ownership isolation. Fresh B1-on passed without weakening authorization or resetting user data.

Initial benchmark wrapper rejected B1's `timeout_seconds`. After forwarding it, an inherited Prompt17 Track B fixture failed on PostgreSQL because its new DemoSession was not flushed before inserting CommerceSourceBinding. Explicit flush resolved it. No Oracle assertion changed. The initial broad container mount omitted `FinResolve/infra`, so three fixture file-path failures disappeared when the actual repository hierarchy was mounted. Two Supervisor fixtures needed the updated adapter kwargs before they could exercise cancellation/expiry. A host Ruff version mismatch was resolved by using the isolated toolchain.

## Exact code SHA CI

- [Runtime Acceptance (Docker Compose)](https://github.com/Phat-le2005/momo/actions/runs/46464297811) at `403aa50`: in_progress.
- [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46464289952) at `403aa50`: success.

Inputs, outputs and artifacts for the historical B1 synthetic 30-run and 17.0.1 campaigns remain reported, including historical network failures and partial accounting. The 600-case Phuc corpus is generated from the pinned seed/config and source templates; G0 evaluated development smoke and tests only. No architecture gains, model accuracy, actual cost or locked-test performance are inferred.
