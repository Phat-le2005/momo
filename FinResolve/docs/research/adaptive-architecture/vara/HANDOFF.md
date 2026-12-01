# Value-Aware Reasoning Admission

VARA adds an evidence-admission strategy to the existing EGCR v3 root. Mandatory evidence, established decisions and recovery take priority. When the diagnostic question is known, the Coordinator applies deterministic closure or schedules the targeted B1 read. The normal D08 mismatch diagnosis retains finance and callback knowledge and remains review-only.

- Baseline main: 586839979b53616a2b42c1739c81e3c7d5026352
- Branch: research/vara-reasoning-admission-v1
- Decision: VARA_DEV_READY (7/7) in the isolated LOCAL_MOCK simulator.
- Tested implementation: [7ee7b39](https://github.com/Phat-le2005/momo/commit/7ee7b39fa63b8894218d466c261d5b599bc7ea22). The attestation commit contains documentation only.
- [Exact-SHA CI](https://github.com/Phat-le2005/momo/actions/runs/46682904586) and [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46682902716) succeeded.
- Isolated run: use MOCK and enable ADAPTIVE_COORDINATOR_ENABLED, AGENT_EGCR_ENABLED, AGENT_SPECIALIST_B1_ENABLED and AGENT_REASONING_ADMISSION_ENABLED on a matching API and Supervisor Worker build. Enable the managed Gateway only for a separately configured offline mock test.
- All flags retain default false. Existing Alembic head 0025_incident_routing. The optional strategy field in existing v3 JSON needs no relational migration.
- A strategy is selected only when the root is claimed. Disabling VARA on an owned VARA root holds it. Enabling VARA does not reinterpret an existing EGCR root or advance its generation on unchanged material. Use the isolated simulator lifecycle to drain held work.

[Admission contract](ADMISSION_CONTRACT.md) | [Test evidence](TEST_RESULTS.md) | [Acceptance matrix](ACCEPTANCE.json)
