# CARO — Handoff

**CARO_PARTIAL (5/9)**. Candidate triển khai `1ad2046f458bd8cbdf9c002641c49803f1f38515` trên `research/caro-commerce-operations-v1`, tiếp nối baseline review `d918d5de495c3fef3ae4c5fa119ef4261a83c7bd`. [CI đúng SHA](https://github.com/Phat-le2005/momo/actions/runs/46785372413) · [Runtime Acceptance đúng SHA](https://github.com/Phat-le2005/momo/actions/runs/46785377278).

| Gate | Trạng thái và bằng chứng |
|---|---|
| C00, C01, C04, C06 | PASS. J-A, J-C và J-E chạy lại trên Compose CARO-on. |
| C02 | PASS trong phạm vi offline. Complaint MiniStore đa ứng viên được điều tra qua Supervisor, G1 HTTP mock và B1. Khách bổ sung mã, backend mở đường exact v4 theo revision, giữ REVIEW_REQUIRED khi payment chưa xác nhận. |
| C03 | PARTIAL. Redelivery ký số và independent inbox read-back đạt. Pull phục hồi trước thì không sinh lệnh. UNKNOWN do gián đoạn transport và refund drift chưa được nghiệm thu trên toàn đường CARO-on. |
| C05 | PARTIAL. MiniStore ghi nhận cùng signature lỗi giao sự kiện, Monitor hiển thị đúng 3 đơn và loại 2 đối chứng. Còn thiếu B1/G2 dùng chung theo material revision, lineage từng consumer và recovery riêng mỗi member. |
| C07 | PARTIAL. Cửa sổ hoàn tất, LIVE khỏe/suy giảm, refund pagination, việc vận hành và impact dedup đã có bằng chứng. Báo cáo master còn thiếu resource, độ trễ first decision và phơi nhiễm tài chính. |
| C08 | PARTIAL. Còn thiếu nghiệm thu đầy đủ J-D, J-F, J-G. Kết quả Actions mặc định chỉ chứng minh CARO-off. |

Hai migration bổ sung giữ độ chính xác của revision lệnh redelivery. CARO mặc định tắt. Các phép thử dùng dữ liệu LOCAL_MOCK/synthetic và Docker nội bộ. Quyền thực hiện nghiệp vụ tài chính giữ ở đường policy/receiver hiện có.

- [Ma trận và trạng thái workflow](ACCEPTANCE.json)
- [Bằng chứng kiểm thử](TEST_RESULTS.md)
- [Hợp đồng](ARCHITECTURE_AND_CONTRACTS.md)
- [Runbook người bán](MERCHANT_RUNBOOK.md)
