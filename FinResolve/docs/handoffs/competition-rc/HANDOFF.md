# FinResolve Competition RC

Nhánh review `feat/public-policy-center` tiếp tục từ `81597655b58a85364f8c0989467866d975ee2d8f`. Main đối chiếu `e89a728d1652192c14013291e9e4663b899a1c48`. Commit mã nguồn RC `9997a3e1154d2217b8d3e7d06db09bed8a07bc1b`. Kết quả tích hợp xem theo SHA của workflow. [GitHub Actions](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fpublic-policy-center)

- Playwright nhận diện đúng heading giao dịch kể cả khi bảng trống. Workflow bật `pipefail` để lỗi trình duyệt trả về CI.
- Agent và Playground dùng 57 bản ghi tư vấn của P0. Ba ref cần hiệu chỉnh còn trong lịch sử, V2 vẫn chờ owner review.
- Cấu hình RC có cổng loopback kiểm tra hai website cùng origin và phạm vi guest. Cấu hình trình diễn chạy `LOCAL_MOCK`; VNPAY Limited Sandbox tiếp tục là project riêng.
- Gemini live và triển khai Internet chưa nghiệm thu. Bằng chứng `DEMO_RULES`, địa chỉ local và phần cần owner quyết định được ghi riêng.

[Nghiệm thu release](RELEASE_ACCEPTANCE.md) · [Policy activation](POLICY_ACTIVATION_REVIEW.md) · [Live AI](LIVE_AI_EVIDENCE.md) · [Runbook public](PUBLIC_DEPLOYMENT_RUNBOOK.md) · [Blocker còn lại](REMAINING_BLOCKERS.md)
