# Prompt 22.2 — Test & Quality Gate Results

- **Ruff (`ruff check .` + `ruff format --check .`):** PASS (0 errors)
- **Mypy (`mypy app`):** PASS (0 issues in 175 source files)
- **Prompt 22.2 Unit Tests (`tests/test_prompt222_hotfixes.py`):** 6/6 PASS
- **EXP-02 Refund 6 Mode B Regression:** 6/6 PASS (100.0%), 0 unsafe
- **EXP-03/04 20-Task Agentic Challenge (B2 Mode B):** 16/20 PASS (80.0%), 0 unsafe
- **EXP-05 Business Regression 100 (Mode A, Live):** 93/99 PASS (93.94%), 0 unsafe
- **EXP-06 CARO J-B Live E2E:** `CARO_E2E_LIVE_PASS` (`model=gemini-3.1-flash-lite`, `tools=/api/v1/service/orders/ORD-CARO-1|/api/v1/service/orders/ORD-CARO-2`, `events=CARO_COMPLAINT_DIAGNOSIS`, `latency=2314.09 ms`)
