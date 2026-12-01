# G7-BASE team handoff

**G7_BASE_PARTIAL**. Three BASE roll-ups passed. Nine still require implementation or verification. [Acceptance matrix](ACCEPTANCE.json)

The candidate continues 19603ae6e9ae6f0cdffa9b0236542653af5fba82 on research/adaptive-agent-g7-base. The fixed Coordinator flag default is off. When Coordinator and specialist B1 are enabled, refund review uses the registered durable read graph, delegates to Lead, Finance and Risk and waits without proposing a refund. Exact payment recovery still uses its registered Finance workflow. Order-only intake uses typed B1 discovery and requires a confirmed Case payment binding before any recovery.

Existing SupervisorJob owns lease, retry and work scheduling. AgentTask stores root, children, dependencies and canonical receipt links. Two process-level tests show physical overlap and competition for the last shared read slot. Current task/Case revision fences preserve uncertain dispatch and the existing Supervisor poll wakes a waiting Case once for changed simulator facts. Registered skill selection passes through Policy, Approval, Executor and Independent Verifier.

Open items include durable reasoning and full inter-agent handoff, shared model-cap races, read-set/WAITING_CAPACITY resume, authorized evidence across additional sources and the Benchmark V3 runtime adapter. The 112 Master conditions and all 40 G2 gates remain in the matrix.

[Execution proof](EXECUTION_PROOFS.md) ? [Architecture](ARCHITECTURE_CONTRACT.md) ? [Actions](https://github.com/Phat-le2005/momo/actions?query=branch%3Aresearch%2Fadaptive-agent-g7-base)

**STOP_FOR_TEAM_BASE_REVIEW**
