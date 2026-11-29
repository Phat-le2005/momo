# Final AI & Commerce Benchmark (Prompt 15.6.2 vs `aa61b3f`)

## 1. Deterministic Measured Comparison

| Dimension | `aa61b3f` (15.6.1) | Prompt 15.6.2 | Proof Source |
| :--- | :---: | :---: | :--- |
| Reinvestigation on existing Case with new evidence | Blocked (`linked_case_id is None`) | **Reuses Case, enqueues Run #2** | `test_prompt15_6_2_final_correctness.py` |
| Duplicate job on unchanged scan | 0 | **0** | `test_prompt15_6_2_final_correctness.py` |
| Unknown usage charge on 4,000-token timeout | 500 tokens (undercharged) | **3,000 tokens (75% conservative)** | `compute_conservative_unknown_usage` |
| Gemini 3.x thinking control payload | Unsent (256 est. only) | **`thinkingLevel: "LOW"` + `maxOutputTokens: 1536`** | Official Gemini API docs + unit test |
| Underpaid order (500k order / 300k paid) | `PAID` (wrong) | **`UNDERPAID` (`shortfall_vnd=200000`)** | `test_financial_amount_reconciliation_and_incomplete_data_guards` |
| Order Detail payment/refund MiniStore queries | Full store scan (`list_all_*`, up to 100 reqs) | **2 scoped queries (`order_id=...`)** | `experience.py::get_experience_business_order_detail` |
| Notification on `MEDIUM -> HIGH` severity escalation | Silent if lifecycle unchanged | **`SEVERITY_ESCALATED` toast + persistent dedup** | `experience-api.test.mts` |
| Business page refetch on idle poll tick | Every 10s (`overview.updated_at`) | **Only when business KPIs change** | `business/page.tsx` |

## 2. Live Gemini & 60-Minute Soak Benchmark Scope
- **Live Gemini API Benchmark**: `BLOCKED` in automated CI/local runs without dedicated benchmark credentials/quota; all budget & adapter logic is verified via `httpx.MockTransport` and unit tests.
- **60-Minute Continuous Soak Test**: `NOT_RUN` in this interactive session (honestly reported; 24/7 operation is not claimed from short runs).
