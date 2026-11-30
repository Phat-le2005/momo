# B1 bridge and read accounting

`AgentStepDecision.read_tasks` accepts the existing `ReadTaskSpec`, with either typed tasks or flat `tool_calls`. A flat batch becomes a no-edge graph. The role intersection and the existing DAG validator apply before I/O, and the scheduler resolves typed references. Bank/provider mutation tools remain outside the read allowlist.

The shared simulator ledger measures accepted logical consumers and physical attempts separately. A cache hit or follower provides its original ID and does not start another connector read. The process-local governor still owns B1 thread limits. Shared PostgreSQL permits additionally cap six physical operations globally and four per simulator source session. The default subject budget is twelve logical requests per epoch. The B1 workflow also retains its existing per-batch limits.

`test_legacy_runtime_uses_durable_admission` exercises a legacy single tool and a B1 batch through the runtime. `test_finance_runtime_executes_real_registry_dag` uses a scripted planner and the actual registry. `test_postgres_single_flight_retains_physical_observation` records one read and two linked consumers in separate processes. Full cancellation and crash saturation tests remain open.

The [PostgreSQL process probe](pg-process-results.json) exercised eight concurrent processes per arm. Four reads acquired slots for one source and six for two sources. After terminating a running owner, the successor quarantined the old result as UNKNOWN and persisted one replacement attempt. The pre-start crash and full abandoned-key reconciliation remain open.
