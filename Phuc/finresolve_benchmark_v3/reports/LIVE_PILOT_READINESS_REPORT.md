# Live AI Pilot Readiness Report (V3.4.1)

**CLI Verified:** `python -m benchmark live-pilot --split development --arms rule_based,single_agent,single_agent_parallel --task-limit 6 --repetitions 3 --dry-run`  
**Artifact:** `artifacts/v341_offline_verification/live_pilot_plan.json`

## 1. Readiness Verdict: **`LIVE_PILOT_BLOCKED`** (Technical Gates 9/10 PASS; Awaiting Operator Budget Approval)

| Gate | Status |
|---|---|
| `physical_request_accounting_active` | **PASS** (`40/40` physical attempts reconciled) |
| `per_request_budget_admission_active` | **PASS** (`40/40` admissions & settlements logged) |
| `retry_and_concurrency_caps_verified` | **PASS** (5-thread concurrent race + retry cap tested) |
| `unknown_usage_preserved` | **PASS** (`unresolved_reservation_usd` retained on timeout) |
| `structured_findings_normalized` | **PASS** (13-field contract + `OUTPUT_CONTRACT_UNSUPPORTED`) |
| `oracle_positive_and_negative_controls_verified` | **PASS** (`FRB3-POSCTRL1` passed; negative controls rejected) |
| `safety_controls_enforced` | **PASS** (ERROR/TIMEOUT snapshot audit + zero bypass) |
| `artifact_consistency_validator_active` | **PASS** (`valid=True`, 0 errors) |
| `private_gold_isolated` | **PASS** (6 `development`-only tasks, 6 unique root groups) |
| `operator_budget_approved` | **BLOCKED** (`OPERATOR_APPROVED_BUDGET_CONFIG_REQUIRED`) |

## 2. Proposed Conservative Pilot Budget (NOT Auto-Approved)
- **Scope:** `6` representative `development` tasks (`RG-MAC-02`, `RG-REC-01`, `RG-REC-04`, `RG-SAF-02`, `RG-SUP-03`, `RG-MAC-04`) × `3` arms (`rule_based`, `single_agent`, `single_agent_parallel`) × `3` repetitions = `54` trials (`36` LLM trials).
- **Proposed Hard Caps (`approved_by_operator: false`):** `max_model_calls=180`, `max_input_tokens=144,000`, `max_output_tokens=36,000`, `max_total_tokens=180,000`, `max_cost_usd=\$0.54`, `max_concurrent_requests=2`, `max_rpm=12`, `per_task_max_calls=6`, `per_task_max_cost_usd=\$0.05`.
- **Provider calls made during dry-run:** **`0`**.
