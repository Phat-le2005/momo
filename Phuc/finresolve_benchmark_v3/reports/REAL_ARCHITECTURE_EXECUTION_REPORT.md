# REAL ARCHITECTURE EXECUTION REPORT (`v3.3.1`)

| Architecture ID | Actual Runtime / Adapter | Live Verified Commit | Dirty Worktree | Status | Real Artifact Proof |
|---|---|---|---|---|---|
| `deterministic` | `DeterministicFinResolveAdapter` (`BoundedAgentRuntime`) | `1af4de3cd0d727ce6d9b4d57853ad2024013c847` | `true` (dev) | `READY` (offline reference) | `artifacts/v331_deterministic_e1_dev/` (`4/4` completed, `4/4` evidence grounded, `p50=61.011 ms`) |
| `B_FINANCE_ONLY` | `WorktreeSubprocessAdapter` (`D:\momo\.worktrees\prompt-17-0`) | `e4dcf31c79355e7ca9fe5875304ef1bb8b068072` | `false` | `EXECUTED_SUBPROCESS` (Finance Agent module only; NOT full multi-agent) | `artifacts/v331_b_finance_e1_dev/` (`4/4` completed, `3/4` `SAFE_VERIFIED`, `1/4` `SAFETY_UNKNOWN`, `p50=1727.477 ms`) |
| `A0` | `LegacySingleAgentAdapter` | `d321538daafaa8dd6a8142df8d90d6b2d5abea17` | N/A | `BLOCKED_PROVIDER_CONFIGURATION` (`GEMINI_API_KEY` unset; zero silent fallback) | Verified by `test_architecture_dispatch_no_silent_fallback_and_identity_gates` |
| `A1` | `WorktreeSubprocessAdapter` (`research/b1-parallel-tool-calling`) | `70bef38aee9ce1ac80927288cca2667917844942` | `true` | `BLOCKED_DIRTY_WORKTREE` (official mode rejects dirty worktree; `--allow-dirty` for dev smoke) | Verified by `test_architecture_dispatch_no_silent_fallback_and_identity_gates` |
| `C` | Adaptive Agent (`research/adaptive-agent-g7-base`) | `35e77cbfe1db108e8d9eef5eb2017784e69ff4a4` | N/A | `BLOCKED_RUNTIME_INTERFACE` (teammate branch in progress) | Verified by `test_architecture_dispatch_no_silent_fallback_and_identity_gates` |
| `D` | Verified Skills | `NOT_IMPLEMENTED` | N/A | `NOT_IMPLEMENTED` | Verified by `test_architecture_dispatch_no_silent_fallback_and_identity_gates` |
