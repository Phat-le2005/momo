# G2 offline test evidence

Source checkpoint `79407a10c5b327bea2f1d20b540dcb41d5a37fe6`. PostgreSQL 16 used a disposable internal Docker network. The scripted planner and fake provider transports do not require live keys. MiniStore tests retain the repository-configured isolated database name for the Shared ZaloPay fixture.

- `ruff check .`, `ruff format --check .`, and `mypy app` ran on the backend. The initial source checkpoint passed all 506 PostgreSQL tests. The policy-boundary hardening then passed 30 focused PostgreSQL tests, including the 16 G2 cases and the existing policy-execution suite.
- `alembic upgrade head` and `alembic check` ran on a fresh isolated PostgreSQL database. Upgrade from the accepted G1 schema preserved synthetic historical Evidence and an UNKNOWN GeminiAttempt with accounted usage and price snapshot.
- MiniStore passed **84 tests** against its existing migration head, including the Shared ZaloPay fixture. Benchmark V2 offline ran **36 tests and 20 subtests**. The immutable oracle and benchmark partition were not edited.
- Runtime acceptance passed with G2 flags on in two isolated nine-service projects, one for legacy B1 off and one for B1 on. The GitHub matrix independently exercises both legacy B1 modes.
- During characterization, four Mission Control cases surfaced that the prior UNKNOWN projection collapsed evidence gaps into unknown external outcome. The accepted G1 control reproduced none of the four. The G2 classifier marker now keeps those paths distinct, and the six focused Mission Control cases passed after the fix.

See the [40-gate matrix](g2_acceptance.json). Exact-SHA Actions and local regression conclusions are recorded in the post-push attestation to avoid a self-referential Git commit.
