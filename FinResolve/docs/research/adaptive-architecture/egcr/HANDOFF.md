# Evidence-Grounded Collaborative Reasoning

EGCR runs on the AC-01 Coordinator, Supervisor and PostgreSQL. It binds exact LOCAL_MOCK tool observations to the existing G2 physical attempt, compiles per-role context, validates typed diagnostic deltas and schedules follow-up tasks through the existing frontier. The supported objectives are payment sync, payment delivery, and review-only refund investigation.

- Base main: f343f0a708ab38e49dbb4c6ed5bde47c85d56f18
- Branch: research/egcr-grounded-reasoning-v1
- Decision: EGCR_DEV_READY in the isolated LOCAL_MOCK simulator scope.
- Tested candidate: [7a6fbec](https://github.com/Phat-le2005/momo/commit/7a6fbece2f4b5e3010458a8811808eca991d10bf). The follow-up handoff is documentation only.
- [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46627528874) and [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46627528841) passed on the tested SHA.
- Isolated Compose: use the existing LOCAL_MOCK configuration, with ADAPTIVE_COORDINATOR_ENABLED=true, AGENT_EGCR_ENABLED=true and AGENT_SPECIALIST_B1_ENABLED=true on API and Supervisor. Keep Gateway disabled for deterministic stack verification. The managed reasoning test uses the existing G1 configuration with a mock HTTP transport.
- The existing Alembic head is 0025_incident_routing. Apply normal migrations. EGCR stores version 3 in the existing JSON fields and requires a matching API and worker build.
- Turning off EGCR holds already-owned version 3 work without handing it over to Taskforce. New unrelated eligible work can use AC-01. Use the isolated simulator lifecycle to drain retained work.

[Contract](KNOWLEDGE_REASONING_CONTRACT.md) | [Tests and trace](TEST_RESULTS.md) | [Acceptance](ACCEPTANCE.json)
