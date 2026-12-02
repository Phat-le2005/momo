# Test results

Commit: `baca38839e028ffd62bd95f4ec234122093e240d` (chạy lại sau lần sửa mã cuối).

| Kiểm tra | Kết quả | Ghi chú |
|---|---|---|
| Backend pytest | **PASS (697/697)** | Toàn bộ suite backend trên PG17 (trừ test_lightweight_performance.py cần module resource trên Linux); test_gemini_gateway 59/59 PASS |
| Payment Binding Safety | **PASS (11/11)** | tests/test_payment_binding_safety.py — đủ 11 kịch bản Phase 3.2 |
| Benchmark V3 pytest | **PASS (105/105)** | Bao gồm test_v23_oracle_negative_controls.py bản Prompt 23.1 và PG17 runtime test |
| Alembic upgrade & check | **PASS (2/2)** | upgrade head PASS; alembic check: No new upgrade operations detected |
| Ruff + Format + Mypy | **PASS (3/3)** | ruff check 0 lỗi, ruff format 290 file, mypy app 0 lỗi / 175 file |
| Frontend CI | **PASS (3/3)** | eslint . + tsc --noEmit + next build (9/9 routes) |
