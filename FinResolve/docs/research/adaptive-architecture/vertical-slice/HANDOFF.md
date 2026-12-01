# Adaptive agent vertical slice

**G2_RESEARCH_READY** applies to isolated simulator shadow mode. G3/G4 scenarios ran through an internal callable and the regression harness. The original 40-gate matrix retains 26 verified passes and 14 open gates. No production caller enables this path.

The reviewed G2 base is 61479d007d2f591f856fad95a1b5a361e1509e48. The G2 research checkpoint is e7bbf98a447585151efd294cd2726d4ea1e6630e. The G3/G4 branch descends directly from that checkpoint.

## Run the scenarios

In FinResolve/backend, set TEST_DATABASE_URL to a disposable PostgreSQL database and run the existing test harness:

```text
python -m pytest -q -s tests/test_shadow_safety.py tests/test_adaptive_coordinator.py
```

The coordinator consumes a typed detector result and an existing supervisor claim for a Case linked to an Incident. The test harness seeds the isolated simulator, passes the claim and uses HTTPX MockTransport when a reasoning turn is required. D01 uses the existing pure detector with a translated simulator fixture. D08 and D05 use typed anomaly fixtures. There is no API endpoint or worker registration in this slice.

## Safety and orchestration

- Shadow scope pins the job claim and expiry, world epoch, Case version, exact IncidentCase link and identity from that link. It is available only in the test environment. All acquisition uses the existing B1 typed scheduler and SharedReadAdmission ledger.
- Shadow has one durable logical-read reservation per admitted operation, no DAG precharge, no cache or followers and the existing Incident cap. The legacy I03 cap is unchanged.
- The entire shadow model request is assembled from fixed literals, a boolean and task-local aliases. Claims, case IDs, raw tool output, memory, error strings and provider references are excluded by construction. The scripted response can stop or select exactly the offered scoped read. Tests inspect the actual fake HTTP request and reject a foreign alias before I/O.
- The coordinator reuses triage, FinancialBundle extraction, Finance reconciliation and DecisionObligations. It chooses a deterministic fast path, at most one bounded Lead or Finance reasoning turn, or a safe stop. Operations is delegated only for the remaining D08 delivery obligation after Finance confirms the transaction.
- Before an advisory sync recommendation, the coordinator confirms the fresh order version, exact simulator payment, empty refund scope and any required webhook observation in a consistent PostgreSQL snapshot. A material change during reasoning stops the run. No executable action or approval is produced.

## Observed runs

| Scenario | Outcome | Logical reads | Physical reads | Scripted model calls | Wall ms |
|---|---|---:|---:|---:|---:|
| d01_fast_path | REVIEW_REQUIRED | 3 | 3 | 0 | 386.2 |
| backlog_finance_only | WAITING_EVIDENCE | 3 | 3 | 1 | 723.3 |
| backlog_finance_ops | REVIEW_REQUIRED | 4 | 4 | 1 | 993.0 |
| budget_stop | BUDGET_EXHAUSTED | 2 | 2 | 0 | 268.3 |
| material_change | FENCED_OR_UNAVAILABLE | 2 | 2 | 1 | 344.1 |
| weak_signal | WATCH_ONLY | 0 | 0 | 0 | 34.6 |
| lead_reread | REVIEW_REQUIRED | 3 | 3 | 1 | 539.0 |

The Finance-only and Finance + Operations arms use the same fixture and scripted provider. Operations adds one physical read and no model call. It supplies the missing delivery observation that permits the advisory recommendation. These single local samples do not establish a general latency advantage. [Call traces and receipt](SCENARIOS.json)

The local PostgreSQL suite passed 542 tests. All 10 shadow tests passed after the test-fixture import cleanup. Explicit Ruff lint and format checks passed, and mypy passed across 154 application files. Full-suite receipt SHA-256 f42f4a3620b4a03ca2022af576995b9dc8882ef23350220c7f0e1f3d95f8f5ee. Graphify incrementally indexed the five changed Python files using local AST. Final graph size is 8,704 nodes and 25,968 links. The private graph is pinned to the final source after commit.

See the [G7 backlog](G7_BACKLOG.md) for the 14 deferred gates and known scope restrictions. **STOP_FOR_VERTICAL_SLICE_REVIEW**.
