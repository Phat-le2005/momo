# CARO — Handoff

**CARO_PARTIAL**. Nhánh review `research/caro-commerce-operations-v1`, dựa trên main `4c4abbeb53b308aa594e925a18de1c66316a344e`. SHA triển khai `ce6ecad5b35bf683ce91be01b92888d5534005d8`. [CI](https://github.com/Phat-le2005/momo/actions/runs/46705831117) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46705832138).

| Phạm vi | Kết quả |
|---|---|
| C00 Baseline | Xác minh commit, workflow baseline, worktree và ranh giới dữ liệu. |
| C01 Commerce Adaptive | Supervisor xử lý D01 LOCAL_MOCK từ MiniStore HTTP thật. Root v4, B1/G2 canonical lineage, EGCR và VARA vận hành qua database độc lập. |
| C02 Diagnosis | Hộp việc có yêu cầu bổ sung chứng từ. Còn thiếu lượt G1 mock tạo hành động đọc mới có ích trên complaint nhiều ứng viên và proof re-evaluation. |
| C03 Resolution | Đã kiểm chứng order sync qua policy, receiver và read-back. Redelivery chưa được nối thành skill CARO thứ hai với nghiệm thu nguồn thực. |
| C04 Workspace | Có hộp công việc, tiếp nhận theo phiên bản, audit và chứng nhận nghiệp vụ riêng. D03 chạy qua Merchant Center API và Guardian đọc lại. |
| C05 Correlation | Có ứng viên theo shared trace có nguồn. Chưa có phép kiểm tra service-level dùng chung qua B1/G2 cho nhóm đã xác minh và toàn bộ lookalike fixture. |
| C06 Reconciliation | Nhập report và credit riêng, đọc exact payment, sai lệch, thay thế có lịch sử. Phạm vi cohort VND/LOCAL_MOCK và chứng từ được khai báo. |
| C07 Monitoring | Có độ phủ, tỷ lệ cohort terminal, tuổi backlog và regime từ nguồn. Chưa đủ nghiệm thu cửa sổ LIVE/NORMAL và toàn bộ biến thể tải. |
| C08 Acceptance | Có stack CARO-on và bằng chứng worker. Các journey chưa đủ để chốt master task. |

Flag mặc định tắt. Phần deployment chỉ chạy trong Compose nội bộ. Không merge main, không bật Refund, không gọi Gemini hoặc provider thanh toán live. Các kết luận G7, AC-01, EGCR và VARA giữ nguyên trạng thái lịch sử.

- [Ma trận](ACCEPTANCE.json)
- [Hợp đồng](ARCHITECTURE_AND_CONTRACTS.md)
- [Runbook người bán](MERCHANT_RUNBOOK.md)
- [Bằng chứng](TEST_RESULTS.md)
