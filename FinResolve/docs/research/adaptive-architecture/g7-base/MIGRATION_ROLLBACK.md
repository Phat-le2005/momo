# Migration and rollback

0024_adaptive_task_contract adds two nullable JSON columns to agent_tasks. No new queue or financial-authority backfill. Default application checks filter legacy Taskforce to tasks without the adaptive contract. Fresh and 0021_gemini_durable_attempts upgrades both reached the 0024 head and passed Alembic drift check. Row-by-row historic migration proof remains open.

Apply the migration before running the candidate. Leave ADAPTIVE_COORDINATOR_ENABLED false by default. Rollback begins by disabling the flag and draining isolated workers. Preserve receipts, accounting and UNKNOWN outcomes. The existing authorized action and verification handlers may finish reconciliation. Leave the additive migration in place when reverting applications. Downgrade is guarded when adaptive rows exist.
