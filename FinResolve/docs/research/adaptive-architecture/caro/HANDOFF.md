# CARO — Handoff

**CARO_DEV_READY (9/9)** trong phạm vi phát triển LOCAL_MOCK và fixture cô lập. SHA triển khai `d3bb5bd65f87c42675b6ca4b4229d5294ca36efc` trên `research/caro-commerce-operations-v1`. [CI 5/5](https://github.com/Phat-le2005/momo/actions/runs/46819350806) · [Runtime Acceptance 2/2](https://github.com/Phat-le2005/momo/actions/runs/46819355510).

- **C03** — Mất phản hồi sau khi receiver đã xử lý đưa lệnh vào UNKNOWN. Đọc trạng thái và xác minh độc lập khôi phục đúng kết quả. Refund drift bị từ chối có xác nhận.
- **C05** — Một B1/G2 receipt về lỗi giao sự kiện được ba Case có quyền sử dụng. Commerce v4 xác minh phục hồi riêng hai đơn; đơn có refund exposure cần review. Hai đơn đối chứng nằm ngoài nhóm.
- **C07** — Reports hiển thị chi phí đọc, lượt gọi và token có bằng chứng, thời gian đến triage đầu tiên và giá trị giao dịch theo trạng thái xác minh. Dữ liệu thiếu hiển thị Chưa rõ.
- **C08** — J-D, J-F, J-G qua Compose CARO-on với hai PostgreSQL và MiniStore HTTP. Hồi quy có mục tiêu cho J-A, J-B, J-C, J-E. Chromium xác minh Workspace và Reports. Các workflow mặc định CARO-off có kết quả độc lập trên đúng SHA triển khai.

Xem [ma trận](ACCEPTANCE.json) và [bằng chứng cùng cách chạy lại](TEST_RESULTS.md#nghiệm-thu-critical-path).

- [Hợp đồng](ARCHITECTURE_AND_CONTRACTS.md)
- [Runbook người bán](MERCHANT_RUNBOOK.md)
