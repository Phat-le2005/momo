# DATASET LIMITATIONS & HONEST DISCLOSURE (finresolve_benchmark_v3.1.0)

1. **Scale vs 1,800-Task Research Aspiration:** Combined dataset currently holds **`728` tasks** (`600` preserved V2 Financial Core + `128` V3 source-backed expansion across `64` distinct root scenarios and `8` suites). We intentionally did NOT pad to 1,800 via repetitive parameter cloning, because duplicate template variants inflate task counts without adding genuine research diversity.
2. **Human Validation Status:** **`0` tasks** are `HUMAN_VALIDATED`. All V2 tasks remain `SCRIPT_VALIDATED` (`HUMAN_REVIEW_PENDING`) and all V3 tasks remain `SOURCE_SUPPORTED` (`HUMAN_REVIEW_PENDING`).
3. **Unavailable External Sources:** `SRC-MOMO-V3` (HTTP 403), `SRC-VNPAY-SANDBOX` (SSL `CERTIFICATE_VERIFY_FAILED`), and `SRC-OLIST-KAGGLE` (not downloaded) remain `SOURCE_UNAVAILABLE` and are strictly excluded from all tasks.
4. **Runtime Smoke Scope:** Offline smoke testing verified `16` representative tasks (`1` dev root group = `2` paired arms per suite) against `BoundedAgentRuntime(DeterministicDemoAdapter)`. Remaining `106` executable tasks are honestly marked `PREFLIGHT_PASSED` until executed in a full harness run.
5. **Non-Executable Future-Capability Tasks:** `6` tasks require capabilities not yet implemented in `FinResolve/backend` (`main` `d321538`) and are segregated as `SPEC_ONLY` / `BLOCKED_CAPABILITY`.
6. **No Live LLM Benchmark Run:** Per scope constraints, no full Gemini/OpenAI live benchmark evaluation was executed in this commit.
