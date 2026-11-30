# G2 offline test evidence

Source checkpoint `d1749eb537119cc3578674e397f09c829a0e2068`. PostgreSQL 16 used a disposable internal Docker network. The scripted planner and fake provider transports do not require live keys. MiniStore tests retain the repository-configured isolated database name for the Shared ZaloPay fixture.

- `ruff check .`, `ruff format --check .`, and `mypy app` ran on the backend. The FinResolve full database suite includes the new G2 fixtures, existing B1 concurrency, G1 fences, Policy and Agent Memory.
- `alembic upgrade head` and `alembic check` ran on a fresh isolated PostgreSQL database. The replay from the accepted G1 schema uses synthetic historical Evidence and GeminiAttempt records.
- Benchmark V2 offline ran **36 tests and 20 subtests**. The immutable oracle and benchmark partition were not edited.
- Runtime acceptance with legacy B1 off and G2 flags on passed in the isolated nine-service project. The GitHub matrix independently exercises both legacy B1 modes.
- During characterization, four Mission Control cases surfaced that the prior UNKNOWN projection collapsed evidence gaps into unknown external outcome. The accepted G1 control reproduced none of the four. The G2 classifier marker now keeps those paths distinct, and the six focused Mission Control cases passed after the fix.

See the [40-gate matrix](g2_acceptance.json). Exact-SHA Actions and local regression conclusions are recorded in the post-push attestation to avoid a self-referential Git commit.
