# V2 + V3 UNIFIED DATASET, FAIR COMPARISON & REPRODUCIBILITY REPORT (`v3.3.1`)

## 1. Unified Dataset Registry (`benchmark/engine/datasets.py`)
- **Benchmark V2 Financial Core:** `600` tasks (`core_v4 / protocol2.2`, `data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`, `33 passed, 20 subtests passed` — 100% untouched).
- **Benchmark V3 Expansion:** `128` tasks (`64` roots, `42` canonical semantic signatures, `known fixtures` — NOT blind test).
- **Combined:** `728` tasks with `separate_reporting_required = True` (V2 and V3 pass rates are never silently merged).

## 2. Fair Comparison Validator (`benchmark/engine/comparison.py`)
- `v331_deterministic_e1_dev` vs `v331_b_finance_e1_dev`: **`COMPARABLE`** (`0` mismatches).
- `v331_deterministic_e1_dev` vs `v331_ministore_prod_detectors`: **`INCOMPARABLE_RUNS`** (caught `environment_type`, `execution_mode`, and `selected_task_ids` mismatches).

## 3. PostgreSQL / Docker (E3) Status
- Command `docker info --format '{{.ServerVersion}}'` → `CommandNotFoundException` (`docker` not installed on Windows host) → **`BLOCKED`**. SQLite is NEVER claimed as a replacement for PostgreSQL transactional concurrency testing.
