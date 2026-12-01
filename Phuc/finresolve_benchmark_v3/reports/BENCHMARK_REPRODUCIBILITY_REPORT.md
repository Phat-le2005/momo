# BENCHMARK REPRODUCIBILITY & MANIFEST INTEGRITY REPORT (`v3.3.0`)

- **Raw Artifact Runs Persisted:**
  - `artifacts/smoke_e1_investigation/` (`10` E1 dev tasks, full 12-file artifact bundle + `snapshots/`)
  - `artifacts/smoke_e2_ministore_monitoring/` (`3` E2 MiniStore dev outbox tasks)
  - `artifacts/smoke_e2_ministore_recovery/` (`3` E2 MiniStore dev recovery tasks)
- **Manifest Integrity (`run_manifest.json` + `environment_manifest.json`):** Records `dataset_version`, `dataset_hash`, `architecture_commit_sha`, `git_fingerprint` (`commit_sha`, `tree_hash`, `dirty_worktree`), and SHA-256 hashes of `oracle_v3.py`, `sources_registry.json`, `public_tasks_v3.jsonl`, `run_config.json`, `task_results.jsonl`, `oracle_verdicts.jsonl`, and `summary.json`.
- **Historical Preservation:** `600` V2 Financial Core tasks (`33 passed, 20 subtests passed`), `128` V3.2 tasks, and `reports/raw_runtime_artifacts.jsonl` preserved intact.
- **Known Fixtures Disclosure:** All 128 V3 tasks remain **known fixtures**; blind hidden evaluation set is `NOT_AVAILABLE`.
