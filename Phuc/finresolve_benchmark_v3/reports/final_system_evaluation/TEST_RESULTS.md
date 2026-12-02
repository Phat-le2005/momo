# Test results

Commit: `baca38839e028ffd62bd95f4ec234122093e240d` (chạy lại sau lần sửa mã cuối).

| Kiểm tra | Kết quả | Ghi chú |
|---|---|---|
| Backend pytest | **PASS (702/702)** | Toàn bộ suite backend trên PG17 (trừ test_lightweight_performance.py cần module resource trên Linux) |
| Payment Binding Safety | **PASS (16/16)** | tests/test_payment_binding_safety.py — đủ 16 kịch bản (gồm multi-ref, nonexistent, unlinked, merchant, mutation) |
| Benchmark V3 pytest | **PASS (106/106)** | Gồm test_generalization_disjoint.py, test_v23_oracle_negative_controls.py và PG17 runtime test |
| Benchmark V2 pytest | **PASS (36/36)** | Phuc/finresolve_benchmark_v2/tests (36 passed, 20 subtests) |
| Alembic upgrade & check | **PASS (2/2)** | upgrade head PASS; alembic check: No new upgrade operations detected |
| Ruff + Format + Mypy | **PASS (3/3)** | ruff check 0 lỗi, ruff format 290 file, mypy app 0 lỗi / 175 file |
| FinResolve Web CI | **PASS (4/4)** | eslint . + tsc --noEmit + test:unit + next build (9/9 routes) |
| FinShop Commerce Web CI | **PASS (4/4)** | eslint . + tsc --noEmit + commerce-utils.test.mts (4/4) + next build (10/10 routes) |
