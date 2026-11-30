# Nghiệm thu

[evidence.json](./evidence.json) liệt kê từng ca DP001–DP063. PASS ở chế độ `OFFLINE_FIXTURE` áp dụng cho phép thử đã quan sát. Các ca gồm nhiều điều kiện ghi rõ phần chưa kiểm tra.

| Phạm vi | Bằng chứng |
|---|---|
| MiniStore | 27 test PostgreSQL với Alembic, `test_hosted_sandbox.py`, các bộ VNPAY, gateway, payment safety và Commerce acceptance |
| FinResolve | 25 test PostgreSQL gồm read tools, policy scope, Guardian planner, monitor, Policy Center và P0 registry |
| Chromium | Fixture network trên Next local: khả năng checkout, hai trang Return, URL báo success giả, resume Stripe và provider không khớp |
| Commerce → FinResolve | HTTP loopback và PostgreSQL thật, provider transport giả lập. Cả hai query đi qua API Merchant, lưu ledger, đến Agent read tool, scoped policy và Guardian review. Commerce Worker cập nhật kho đúng một lượt, event giữ provenance theo provider |
| Tĩnh / Compose | Ruff trên file Python thay đổi, mypy ở cả hai backend, ESLint các file thay đổi và tsc cả hai frontend, Compose v2.40.3 config quiet |
| Cơ sở dữ liệu | Upgrade đến revision mới, downgrade trên DB sạch và upgrade lại. Chưa chạy migration trên dữ liệu của Competition |
| Sandbox trực tiếp | Hai giao dịch Stripe 274.000 VND đã xác minh riêng đường signed webhook và Merchant Query khi listener tắt. ZaloPay có 0 request. [Stripe live](./STRIPE_LIVE_ACCEPTANCE.md) |
| CI | [CI và Runtime Acceptance của nhánh](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fdual-provider-sandbox) |
