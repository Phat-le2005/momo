# Local verification

The test host was Windows with WSL 2 and Docker Compose v2.40.3. Both the disposable PostgreSQL 16 fixture and the Shared live PostgreSQL project were isolated from existing stacks. No live provider transport was used by pytest.

| Check | Actual result |
|---|---|
| `python -m pytest -p no:cacheprovider tests/test_zalopay_shared_sandbox.py tests/test_hosted_sandbox.py tests/test_vnpay_limited_release.py tests/test_commerce_acceptance.py` from `MiniStore/backend` with a disposable `COMMERCE_TEST_DATABASE_URL` | 40 passed. Covers shared protocol, durable attempt, concurrent merchant/worker claim, inventory, legacy providers and LOCAL_MOCK lifecycle. |
| `python -m pytest -p no:cacheprovider tests/test_zalopay_shared_sandbox.py` after adding rollback, service write, shipment, refund and dashboard checks | 25 passed. One dependency deprecation warning from Starlette TestClient. |
| Alembic smoke on a separate disposable PostgreSQL database | Upgraded to `a1d4b032ea09`, inserted recognizable legacy Stripe and ambiguous public-app fixtures, then upgraded to `0be2b6131290`. Stripe binding, reference and authority survived. The public-app fixture did not gain authority. Downgrade with an explicit Shared row was refused. |
| PostgreSQL uniqueness check in the same disposable migration DB | A different order and payment using the same Shared binding and transaction ID were rejected by `uq_payment_hosted_transaction`. The fixture write was rolled back. |
| Ruff format and lint of changed MiniStore Python | Passed. |
| `python -m mypy app` in the Commerce image | 42 files passed after fixing a fixed-length tuple inference error in the new binding helper. The type-only correction preserved the runtime binding values. [Initial CI](https://github.com/Phat-le2005/momo/actions/runs/46429714300) |
| MiniStore `npm run lint`, `npm run typecheck`; FinResolve view ESLint and `npm run typecheck` | Passed. Both isolated frontend Docker production builds completed. |
| Compose `config --quiet`, `up --build --wait`, Commerce `/readyz` and host port inspection | Passed. Postgres, Commerce web/API and FinResolve view healthy locally. The Commerce worker ran only for the scheduled reconciliation and sync proof. |
| Browser checkout and read-back | Playwright Core with Chrome through the actual isolated services. See [provider and browser results](./LIVE_EVIDENCE.md) for outcome per scenario. |

The PostgreSQL fixture truncates its configured test database. Supply a disposable database, never the Shared live DB or the baseline DB. The live checkout used the normal product lifecycle and server scheduling with the actual wall clock. Test-only mocked time was limited to the PostgreSQL fixture suite. No live database mutation was used to accelerate eligibility.

The first Playwright checkout saw HTTP 201, then lost access to the response body when the browser began navigating away. The already committed payment was recovered through a read-only lookup and its original Gateway URL was opened. No replacement Create was sent. Subsequent browser probes captured the real HTTP response before allowing navigation.
