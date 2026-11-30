# G0-R reconciliation

The merge `bc0597c6f6699560802bd130ac33d555bc8b6b3e` has accepted G0 `e8de7cd309458e0b6f8dd65508640f0a5aba57c8` and main `d321538daafaa8dd6a8142df8d90d6b2d5abea17` as direct parents. Both task and Master manifests matched (10 and 20 files). B1 and Finance enter through the reviewed G0 ancestry. Main already contains ZaloPay Shared, including MiniStore migration `0be2b6131290` (0007).

The six conflict resolutions retained B1 context fields and bounded reads, Memory advisory context and telemetry, Case Parallel review and read-back, source-aware tool schemas and experience lookup, G0 deadline propagation, and both configuration families. For the legacy reservation projection, main's physical-attempt accounting had already fixed the G0 fallback leak. The corresponding historical characterization became a regression test. The G0 reports and their historical observations remain at their reviewed SHA.

## Original scan failure

Run `46465925005` recorded an HTTP 500 at `runtime_acceptance.py:313` during the autonomous LOCAL_MOCK recovery scan. The failed job log contains the acceptance assertion and request ID, with no backend traceback that identifies the cause. Two fresh isolated nine-service Compose projects at exact `d321538` each passed the unchanged harness. The merged tree also passed the unchanged harness and five six-step rules scenarios. These runs bound the observation to an earlier failure plus three local successes. The historical cause remains unresolved, and the isolated runs do not establish that it was flaky. [Original CI job](https://github.com/Phat-le2005/momo/actions/runs/46465925005/job/142014445906)

Static checks and the full FinResolve PostgreSQL suite passed at the merge checkpoint. Two local setup issues were corrected independently of application code. WSL had stopped the disposable PostgreSQL container between commands, and the private Commerce worker health override required waiting on readiness instead of Compose's strict healthcheck check. No acceptance assertion was removed.
