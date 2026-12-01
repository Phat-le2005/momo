# G0 integrated architecture baseline

Baseline update after PR #4. Integration starts at main `617620e036cd7c4f4bc83efbc09e991e29890126`. Main at `bc40d7e6ee516131639e7c29c3caedbc9727d227` is a historical reference and the merge base for Finance. The ZaloPay feature branch was not a merge input.

| Baseline identity | Pin | Entry points |
|---|---|---|
| BASELINE_LEGACY | `617620e036cd7c4f4bc83efbc09e991e29890126` | Legacy BoundedAgentRuntime, Supervisor/Monitor, Taskforce, Policy/Action/Verifier, current hosted and Shared Sandbox |
| BASELINE_B1 | `78be43c8afbb40274cdcd025bf7faa33dc483750` | ReadTaskSpec, TaskOutputRef, validate_task_graph, ReadTaskScheduler and typed Commerce reads |
| BASELINE_17_2 | `e4dcf31c79355e7ca9fe5875304ef1bb8b068072` | Experimental IndependentAgentRuntime, Finance domain validators and nested budgets, Prompt 17.0.1 artifact lineage |
| BASELINE_INTEGRATED_G0 | See [manifest](./baseline_manifest.json) | Both pinned lineages; one shared model adapter. G1 and G2 contracts are proposals in [interface freeze](./INTERFACE_FREEZE.md). |

Main → B1 merge `5f881c0` → Finance merge `ddc4195`. The B1 merge base with main is `d2ffc560001e7fa2a9a1bab2650451b0c275034a`, also the B1/17.2 common ancestor. Finance inherits `119151cd83d7281a03da11b801e9cbc563d35a77` (17.0.1) and `15d40eeed8bfce0b772eb770b7187fcf0c2d083b` (17.1). The spelling alias of the 17.0.1 ref was not integrated separately.

Default runtime stays flag-off with `AGENT_PARALLEL_TOOLS_ENABLED=false` and `ENABLE_INDEPENDENT_AGENT_RUNTIME=false`. The experimental registry requires explicit opt-in. B1 opts in only inside isolated test cases and the isolated Compose verification. Model credentials absent in Compose. Hosted providers and Shared disabled in the G0 project and payments use LOCAL_MOCK. MiniStore migration `0be2b6131290`, Shared credential scope, event fence, dedicated Compose and `SHARED_SANDBOX_PRODUCT_PARTIAL` are inherited from PR #4. Only B1's synthetic seed script is new under MiniStore.

The user's checkout and its existing untracked VNPAY research files were left in place. Integration used an adjacent Git worktree. Runtime ran on the distinct `momo-agent-g0-20261130` Compose project and tests on separate fixture PostgreSQL databases. See [tests](./TEST_RESULTS.md).
