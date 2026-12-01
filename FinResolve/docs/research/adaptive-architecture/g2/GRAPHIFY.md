# Local repository graph

Graphify 0.9.123 ran AST only on the isolated research worktree. It first queried the accepted G1 graph and then updated the G2 graph incrementally under the private evidence directory. The code inspection confirmed the IndependentAgentRuntime → ScopedAgentToolExecutor → ReadTaskScheduler → ReadToolRegistry flow and the legacy runtime's parallel/single read boundaries. SharedReadAdmission owns durable admission while ReadTaskScheduler owns the executor and DAG lifecycle. The Finance, memory, policy and Gateway owners were also checked directly in source.

The graph and its private cache stay outside Git. Graphify reported partial AST extraction in an existing frontend TSX file. AST links are navigation aids; SQL behavior, financial safety, process isolation and deadlines depend on test evidence.
