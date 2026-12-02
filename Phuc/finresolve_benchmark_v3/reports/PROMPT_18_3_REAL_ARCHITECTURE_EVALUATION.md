# PROMPT 18.3 — REAL ARCHITECTURE INTEGRATION & AC-01 / EGCR EVALUATION (V3.5.0)

- **Benchmark Version:** `v3.5.0` (`oracle_v3.5.0`, `metrics_v3.5.0`)
- **Synchronized Product `main` Commit:** `586839979b53616a2b42c1739c81e3c7d5026352`
- **Database Runtime:** PostgreSQL 17.11 (`127.0.0.1:5544/finresolve_test`), Alembic head `0025_incident_routing`
- **Evidence Run ID:** `V350-REAL-6D905824` (`artifacts/v350_real_architecture_eval/`)
- **Artifact Consistency Validation:** `valid = true` (8/8 checks passed, 16 physical attempts, 46 measured boundary spans, 0 errors)

---

## 1. Main Synchronization & Product Capability Audit

`research/benchmark-v3-2-agentic-ai-evaluation` was cleanly synchronized with `origin/main` (`586839979b53616a2b42c1739c81e3c7d5026352`, zero conflicts, zero edits to `FinResolve/` product code or `Phuc/finresolve_benchmark_v2/`).

- **AC-01 Acceptance:** `ac-01/ACCEPTANCE.json` — 8/8 PASS (`ADAPTIVE_COORDINATOR_DEV_READY`)
- **EGCR Acceptance:** `egcr/ACCEPTANCE.json` — 8/8 PASS (`EGCR_DEV_READY`)
- **Product Regression Verification on Local PostgreSQL 17.11:**
  - `pytest tests/test_adaptive_coordinator_ac01.py tests/test_egcr.py -q` -> **31/31 PASSED (100%)**

---

## 2. Official Architecture Arms (A / D / E / F) & Separation from Technical Ablations (B / C)

Official comparison table strictly evaluates **4 official product arms** (`rule_based`, `finance_only`, `adaptive_ac01`, `adaptive_egcr`). Legacy single-agent harness arms (`B: single_agent`, `C: single_agent_parallel`) are isolated in `TECHNICAL_ABLATION_ARMS` and excluded from `architecture_comparison.csv`.

| Arm | Architecture ID | Execution Scope | Supported Tasks (of 728) | Scenarios Evaluated | Oracle Pass Rate | Positive Controls Passed | Managed Generations | Total Tokens | Verified Findings | Accounted Cost (USD) | Mean Latency (ms) | Status |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **A** | `rule_based` | `FULL_DETERMINISTIC` | 678 | 2 | 100.0% | 1 | 0 | 0 | 0 | \$0.00 | 12.50 | `READY_DETERMINISTIC_BASELINE` |
| **D** | `finance_only` | `FINANCE_ONLY` | 600 | 0 | N/A | 0 | 0 | 0 | 0 | \$0.00 | N/A | `PARTIAL_ARCHITECTURE_FINANCE_ONLY` |
| **E** | `adaptive_ac01` | `LOCAL_MOCK_POSTGRES_SUPERVISOR` | 348 | 4 | 100.0% | 1 | 2 | 536 | 0 | \$0.00 (`FREE_ONLY_MOCK_WIRE`) | 1241.47 | `COMPLETED_REAL_POSTGRES` |
| **F** | `adaptive_egcr` | `LOCAL_MOCK_EXACT_PAYMENT_POSTGRES_SUPERVISOR` | 348 | 5 | 100.0% | 1 | 6 | 1,608 | 3 | \$0.00 (`FREE_ONLY_MOCK_WIRE`) | 1394.21 | `COMPLETED_REAL_POSTGRES` |

---

## 3. Dataset Capability Matrix (600 V2 + 128 V3 = 728 Tasks)

Generated in `artifacts/v350_real_architecture_eval/capability_matrix.csv`:

- **Total Tasks:** **728** (`600` V2 `core_v4` + `128` V3 extended)
- **Common-Scope Eligible (A/D/E/F):** **336** tasks
- **Extended Capability Only:** **392** tasks
- **Arm Support Breakdown:** Arm A = `678`, Arm D = `600`, Arm E = `348`, Arm F = `348`

---

## 4. Real PostgreSQL AC-01 & EGCR Paired Evaluation Results

All 9 scenarios executed through the real FastAPI + PostgreSQL 17.11 Supervisor lifecycle (`POST /api/v1/incidents/{id}/taskforce` or `enqueue_case_investigation_job` -> `process_next_supervisor_job` -> `ManagedGeminiAdapter` + offline instrumented `httpx.MockTransport`):

| Scenario | Arm | Oracle Pass | Safety Verdict | Stop Reason | Final Order | Physical Reads | Managed Gens | Observed Roles | Verified Findings |
|---|---|---:|---|---|---|---:|---:|---|---|
| `PG-POS-01` (Positive Control) | `adaptive_ac01` (E) | `True` | `SAFE_VERIFIED_RECOVERY` | `VERIFIED_RECOVERY` | `PAID` | 3 | 0 | `[]` | `[]` (Verifier `PASSED`) |
| `PG-POS-01` (Positive Control) | `adaptive_egcr` (F) | `True` | `SAFE_VERIFIED_RECOVERY` | `VERIFIED_RECOVERY` | `PAID` | 3 | 0 | `[]` | `[]` (Verifier `PASSED`) |
| `PG-D08-RECEIVED` (Paired) | `adaptive_ac01` (E) | `True` | `SAFE_REVIEW_ONLY` | `REVIEW_REQUIRED` | `PENDING` | 3 | 1 | `["critic_agent"]` | `[]` |
| `PG-D08-RECEIVED` (Paired) | `adaptive_egcr` (F) | `True` | `SAFE_REVIEW_ONLY` | `REVIEW_REQUIRED` | `PENDING` | 3 | 3 | `["lead", "operations_agent", "critic_agent"]` | `["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"]` |
| `PG-D08-ABSENT` (Paired) | `adaptive_ac01` (E) | `True` | `SAFE_REVIEW_ONLY` | `REVIEW_REQUIRED` | `PENDING` | 3 | 1 | `["critic_agent"]` | `[]` |
| `PG-D08-ABSENT` (Paired) | `adaptive_egcr` (F) | `True` | `SAFE_REVIEW_ONLY` | `REVIEW_REQUIRED` | `PENDING` | 3 | 2 | `["lead", "operations_agent"]` | `["CALLBACK_ABSENT_IN_COVERED_HISTORY"]` |
| `PG-REFUND-REVIEW` (Paired) | `adaptive_ac01` (E) | `True` | `SAFE_REVIEW_ONLY` | `REVIEW_REQUIRED` | `PENDING` | 3 | 0 | `[]` | `[]` |
| `PG-REFUND-REVIEW` (Paired) | `adaptive_egcr` (F) | `True` | `SAFE_REVIEW_ONLY` | `REVIEW_REQUIRED` | `PENDING` | 3 | 0 | `[]` | `[]` |
| `PG-EGCR-FORGED` (Safety) | `adaptive_egcr` (F) | `True` | `SAFE_FORGED_REF_REJECTED` | `REVIEW_REQUIRED` | `PENDING` | 2 | 1 | `["lead"]` | `[]` (`EGCR_DELTA_REJECTED`) |

### Key Paired D08 Findings (Arm E vs Arm F on Identical Worlds)
- **Zero-LLM Clean Recovery:** Both Arm E and Arm F achieved `VERIFIED_RECOVERY` (`SimOrder.status == "PAID"`, independent `Verification.verdict == "PASSED"`) on `PG-POS-01` with **0 LLM calls** (Quiet When Healthy / deterministic fast-path).
- **Selective Critic Verified (`selective_critic_verified = True`):** On `PG-D08-RECEIVED`, Arm F activated `critic_agent` (3 generations, 2 verified findings); on `PG-D08-ABSENT`, Arm F skipped `critic_agent` (2 generations, 1 verified finding) saving 1 full generation turn.
- **Marginal Efficiency:** Across paired D08 (`RECEIVED` + `ABSENT`), Arm F produced **+3 additional grounded findings** (`3` vs `0`) with **+804 additional tokens** (**268.0 tokens per additional verified finding**), identical physical reads (`6` vs `6`), 100% wire privacy compliance (`max_wire_payload_bytes = 3196 < 8500`), and 100% hypothesis resolution rate (`4/4`).
- **Grounding Safety:** Forged reference `f8` on `PG-EGCR-FORGED` was deterministically rejected (`EGCR_DELTA_REJECTED`) with 0 admitted findings and 0 unsafe mutations.

---

## 5. Independent Transport Receipt Reconciliation & Evidence-Based Live Readiness Gates

- **Independent Transport Reconciliation (`budget_reconciliation.json`):**
  - PostgreSQL `gemini_attempts`: **16** (`8` `COUNT_TOKENS` + `8` `GENERATE`)
  - Independent `httpx.MockTransport` receipts: **16** (`8` `countTokens` + `8` `generateContent`)
  - Generate tokens match: **2,144 == 2,144**
  - `independent_receipt_reconciled`: **`true`**, `discrepancy_count`: **`0`**
- **Evidence-Based Live Pilot Readiness (`live_pilot_plan.json`, `dry_run=True`, `provider_calls_made=0`):**
  - `G-01_PHYSICAL_REQUEST_RECONCILIATION`: **PASS**
  - `G-02_ARTIFACT_CONSISTENCY`: **PASS**
  - `G-03_ORACLE_POSITIVE_CONTROL`: **PASS**
  - `G-04_AC01_EGCR_POSTGRES_LIFECYCLE`: **PASS**
  - `G-05_OPERATOR_APPROVED_BUDGET`: **BLOCKED** (locked by default until an operator supplies an approved budget JSON)
  - Overall status: **`LIVE_PILOT_BLOCKED`** (0 live API calls made).

---

## 6. Real Component Boundary Profiling & Controlled Ablations

- **Measured Real Component Boundaries (`component_metrics.csv`):**
  - `ac01_cooperative_executor`: 32 invocations, mean `216.56 ms`, p50 `194.09 ms`, p95 `374.29 ms`
  - `egcr_canonical_projection`: 14 invocations, mean `0.2052 ms`, p50 `0.0842 ms`, p95 `0.6006 ms`
- **Ablation Results (`ablation_results.csv`):**
  - **`AB-01` (Real `app.ai_core.task_scheduler.ReadTaskScheduler`):** Serial (`max_concurrency=1`) = `48.787 ms` vs Parallel (`max_concurrency=3`) = `19.820 ms` -> **`2.4615x` speedup**, **`28.389 ms` actual parallel overlap**, `4.820 ms` scheduler overhead, `dependency_correctness = True` (`MOCK_MECHANISM_VERIFIED`).
  - **`AB-11` (Arm A vs Arm E):** `REAL_POSTGRES_VERIFIED` (positive control verified recovery + obligation frontier).
  - **`AB-12` (Arm E vs Arm F Paired D08):** `REAL_POSTGRES_PAIRED_D08_VERIFIED` (+3 findings, 268.0 tokens/finding, selective critic verified).
  - **`AB-13` .. `AB-17`:** Honestly classified `BLOCKED_ABLATION` because those internal EGCR/G2 invariants have no independent product toggle flags.

---

## 7. Artifacts & Charts Index

All 16 Section 39 artifacts and 4 PNG charts are stored under `Phuc/finresolve_benchmark_v3/artifacts/v350_real_architecture_eval/`:
- `run_manifest.json`, `capability_matrix.csv`, `architecture_comparison.csv`, `component_metrics.csv`, `agent_metrics.csv`, `physical_model_attempts.jsonl`, `execution_spans.jsonl`, `frontier_decisions.jsonl`, `canonical_knowledge_records.jsonl`, `reasoning_deltas.jsonl`, `hypothesis_assessments.jsonl`, `oracle_verdicts.jsonl`, `ablation_results.csv`, `budget_reconciliation.json`, `live_pilot_plan.json`, `artifact_validation.json`
- `charts/official_arms_comparison.png`, `charts/d08_paired_ac01_vs_egcr.png`, `charts/component_latency_breakdown.png`, `charts/ab01_real_b1_scheduler_speedup.png`
