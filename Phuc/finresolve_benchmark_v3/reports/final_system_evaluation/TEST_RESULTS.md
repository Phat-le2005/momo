# Test Results — Official Prompt 20.0 Verification

| Suite | Result | Details |
|---|---|---|
| EXP-01 V3.7.7 + V3.7.8 Integrity & Mutation Suite | **15 passed, 0 failed** | `test_v3_7_7_integrity_and_oracle_mutations.py`, `test_v3_7_8_integrity_completion.py` |
| EXP-01 CARO Backend Suite (PG17) | **11 passed, 0 failed** | `test_caro.py`, `test_caro_impact.py` |
| EXP-02 Full System Live Benchmark (PG17) | **100 executed, 100 valid scored** | 100% of supported Validation (71/71) + 100% of supported V3 (8/8) + 25 V2 Dev |
| EXP-03 CARO Profile B + Real Gemini Live | **7/7 journeys PASS** | Real Gemini HTTP 200 OK (`gemini-3.1-flash-lite`, `gemini-3.5-flash-lite`), 3 parallel `SharedReadAttempt` rows |
| EXP-04 Paired Baseline (B0 vs B1 vs B2) | **PASS** | 8 paired validation tasks + separated CARO expansion |
| EXP-05 Targeted Ablations | **PASS** | 3 independent repetitions x 4 paired tasks per toggle |
| EXP-06 Controlled Reliability Stress | **3/3 PASS** | Controlled fault injection (429 retry, timeout unknown-usage accounting, SQLite resume) |
