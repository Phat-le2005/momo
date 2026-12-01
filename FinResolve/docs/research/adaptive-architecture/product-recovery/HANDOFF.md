# Adaptive Coordinator product research candidate

This branch starts at accepted offline-shadow commit `598799c811a10326db85ff97db3d19de1060d92c`. The integration is behind `ADAPTIVE_COORDINATOR_ENABLED=false` by default. It handles scoped simulator Cases in the existing Supervisor Worker and shows their run and task traces in Agent Console. Commerce-bound Cases retain their existing path.

## Product integration

The worker requires one persisted Incident link with exact order/payment identity. Incomplete intake stops with a Support trace. Reported refund uncertainty is handled by deterministic Risk using the scoped refund read. D01 uses the deterministic path. For cross-domain delivery investigations with a configured planner, Finance can choose between checking refund exposure and refreshing the payment record. Only those backend-issued aliases can trigger a read. Operations reads delivery evidence when that obligation remains. The entire model request is built from typed literals and opaque task-local aliases. The path reuses the G1 planner adapter, B1 task DAG, Finance reconciliation and fresh-only Shared Read Admission. Case events persist task outcomes, obligations, stop reason and durable usage.

## Recovery skill

`LOCAL_MOCK_ORDER_SYNC_V1` uses the existing recovery plan type, registered `ORDER_SYNC` action, fresh case-scoped physical evidence, Case and order revisions, payment verification timestamp and Incident scope. Policy rechecks the versioned binding, simulator source, empty refund exposure and any required delivery event. Reproduction used explicit demo approval through the existing API, normal Executor dispatch and independent read-back. The standalone worker persisted a passed verification; the PostgreSQL integration test also asserts `VERIFIED_RECOVERY`, `RESOLVED` and the actual order state. Unknown refunds and drift after approval stop with no verified outcome. Refund execution is outside this skill.

## Measured comparison

The first three arms use the same cross-domain D08 fixture, admission cap and source rows. The single-agent arm intentionally omits Operations delegation. The fourth arm exercises the other valid model decision. Timings are local sample observations. Estimated reference cost is based on scripted tokens and the existing G1 pricebook. No usage was billed.

| Profile | Stop | Logical/physical reads | Mock LLM | Full payload bytes/local token bound | Reference USD | Wall ms |
|---|---|---:|---:|---:|---:|---:|
| deterministic | WAITING_APPROVAL | 4/4 | 0 | 0/0 | 0.00000 | 590.5 |
| single_agent | WAITING_EVIDENCE | 3/3 | 1 | 672/928 | 0.00006 | 537.8 |
| adaptive | WAITING_APPROVAL | 4/4 | 1 | 672/928 | 0.00006 | 614.1 |
| adaptive_reread | REVIEW_REQUIRED | 3/3 | 1 | 672/928 | 0.00006 | 518.2 |

For this fixture, deterministic processing reaches the advisory proposal with zero model requests. The adaptive model path establishes no general latency, quality or cost benefit. Keep the feature off by default and use the no-model profile when the deterministic route suffices. Caching is disabled in this lane.

## Verification and remaining scope

The isolated standalone worker and Chromium rendered actual adaptive events from Agent Console. The browser fixture used the unchanged frontend image with a loopback-only API-origin relay. The paired worker tests use PostgreSQL and HTTPX MockTransport. Seven product tests and the full 549-test FinResolve backend regression passed. Targeted Ruff and mypy checks passed. The exact-SHA GitHub runs are attached to the final candidate. [Sanitized evidence](SCENARIOS.json)

Support currently flags missing scoped intake and Risk supplies a deterministic refund stop. General-purpose specialist reasoning, multi-Incident resume and wakeup, broader sources and live-provider evaluation remain G7 scope. The original 40 G2 acceptance IDs and 14 deferred gates are unchanged. [G7 backlog](../vertical-slice/G7_BACKLOG.md)

**STOP_FOR_G7_REVIEW**
