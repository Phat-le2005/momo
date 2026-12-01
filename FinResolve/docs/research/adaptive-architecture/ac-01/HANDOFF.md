# AC-01 Adaptive Coordinator

This research candidate runs Obligation ? Capability ? Task ? Evidence ? Obligation on the existing Supervisor and AgentTask lifecycle. Incident ownership is decided in a PostgreSQL transaction. Eligible simulator Incidents use Adaptive, while unsupported and mixed Incidents retain Taskforce. Once Adaptive owns an Incident, disabled flags or loss of eligibility hold that Incident for review.

- Base main: 2807aeca8aa0449a6cf4c153bf86fffe432f9932
- Branch: research/adaptive-coordinator-obligation-v1
- Decision: ADAPTIVE_COORDINATOR_DEV_READY for isolated simulator development.
- Tested candidate: [e110416](https://github.com/Phat-le2005/momo/commit/e11041602e783abdcfc7d5846ec3b975c231ccde). This follow-up handoff contains documentation changes only.
- Database: apply migration 0025_incident_routing before running the new API/worker together.
- Isolated simulator: set ADAPTIVE_COORDINATOR_ENABLED=true and AGENT_SPECIALIST_B1_ENABLED=true on API and Supervisor Worker. Managed reasoning additionally requires the existing Gateway configuration and registered profiles. Use mock HTTP transport for acceptance.
- See [Coordinator contract](COORDINATOR_CONTRACT.md), [test evidence](TEST_RESULTS.md) and [acceptance matrix](ACCEPTANCE.json).
- For exact candidate checks, compare the commit under review with the head SHA in the [CI runs](https://github.com/Phat-le2005/momo/actions/workflows/ci.yml?query=branch%3Aresearch%2Fadaptive-coordinator-obligation-v1) and [Runtime Acceptance runs](https://github.com/Phat-le2005/momo/actions/workflows/runtime-acceptance.yml?query=branch%3Aresearch%2Fadaptive-coordinator-obligation-v1).

Existing G7 acceptance history remains authoritative for the previous architecture campaign.
