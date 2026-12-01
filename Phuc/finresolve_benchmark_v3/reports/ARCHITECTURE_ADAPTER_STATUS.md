# ARCHITECTURE ADAPTER STATUS REPORT (`v3.3.0`)

| ID | Architecture | Branch | Verified Commit SHA | Isolation Mode | Live Probe Status |
|---|---|---|---|---|---|
| `deterministic` | Offline Reference (`BoundedAgentRuntime + DeterministicDemoAdapter`) | `origin/main` | `d321538daafaa8dd6a8142df8d90d6b2d5abea17` | Isolated SQLite per trial | `READY` (10/10 E1 smoke, 3/3 E2 MiniStore) |
| `A0` | Original Sequential Single-Agent | `origin/main` | `d321538daafaa8dd6a8142df8d90d6b2d5abea17` | Subprocess / worktree | `IMPLEMENTED` (`BLOCKED_DEPENDENCY`: requires live LLM budget for real A0) |
| `A1` | Single-Agent + B1 Parallel Read DAG | `origin/research/b1-parallel-tool-calling` | `70bef38aee9ce1ac80927288cca2667917844942` | Isolated subprocess (`D:\momo`) | `SMOKE_VERIFIED` (`import_ok=true`, `dirty_worktree=true`) |
| `B` | Independent Specialized Agents (Finance Agent) | `origin/research/prompt17-2-finance-agent` | `e4dcf31c79355e7ca9fe5875304ef1bb8b068072` | Isolated subprocess (`D:\momo\.worktrees\prompt-17-0`) | `SMOKE_VERIFIED` (`import_ok=true`, `dirty_worktree=false`) |
| `C` | Evidence/Obligation-Driven Adaptive Agent | `origin/research/adaptive-agent-g7-base` | `35e77cbfe1db108e8d9eef5eb2017784e69ff4a4` | Subprocess / worktree | `BLOCKED_RUNTIME_INTERFACE` (teammate active dev; needs finalized public entrypoint) |
| `D` | Deterministic + Verified Skills | `N/A` | `NOT_IMPLEMENTED` | `N/A` | `NOT_IMPLEMENTED` |

## Integration Contract for Teammates (Adaptive Agent `C`)
To promote `C` from `BLOCKED_RUNTIME_INTERFACE` to `READY` without touching `UnifiedBenchmarkRunner`, expose a stable Python callable accepting public `BenchmarkTaskInput` + DB/session handle and returning structured `findings`, `diagnosed_root_causes`, `causal_facts`, `cited_evidence_refs`, and `proposed_actions`.
