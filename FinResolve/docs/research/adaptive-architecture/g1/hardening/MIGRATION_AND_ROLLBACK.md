# Schema and rollback

FinResolve remains at Alembic head `0021_gemini_durable_attempts`. Hardening uses existing columns and JSON metadata in `gemini_attempts`. Historical rows keep their old timestamps, rates and nullability. Reserved attempts created by the new store do not have a dispatch timestamp until intent. The quota view counts active holds separately when evaluating capacity.

MiniStore stays at head `0be2b6131290` (0007). Shared Sandbox trust and checkout/refund configuration are untouched.

The reviewed source can run fresh with 0021 or upgrade from 0020. A rolling deployment mixing hold semantics would give old readers a different view of pending quota. This branch was evaluated offline, with a single code version per stack. No production schema change, data migration, or rollout has been performed.
