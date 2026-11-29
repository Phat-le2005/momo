# Nghiệm thu Policy Intelligence

Kiểm thử đích chạy với PostgreSQL 17 local có database riêng và mode `DEMO_RULES`. Không cần rebuild stack hoặc gọi API thanh toán. Test fixture đánh giá lookup và các rào chắn cụ thể. Chưa đánh giá chất lượng quyết định trên tập hold-out.

| Gate | Kết quả | Bằng chứng |
|---|---|---|
| Corpus | PASS | 60 records, 59 IDs, 33 MoMo, 40 nguồn. Loader từ chối bản ghi đổi authority và giữ snapshot đã nạp. |
| Scoped retrieval | PASS trong phạm vi fixture | Nguồn, provider, product, method, actor, môi trường, thời gian và conflict có phép thử. Scope case xuyên session bị từ chối ở API. |
| Agent grounding | PASS với `DEMO_RULES` | Cùng case VNPAY và HTTP transport giả lập. Khi planner có policy, chọn kiểm IPN qua đối soát. Khi planner thiếu phần lookup, quay về nhánh yêu cầu chứng cứ chung. Không có ActionProposal và citation giả bị loại. |
| Recovery compatibility | PASS trong regression | Prompt 14 planner, chu trình recovery LOCAL_MOCK, kiểm approval/digest và luật refund hiện hữu. Phiên bản authority do backend quyết định. |
| Case trace | PASS trên feature branch | Lookup và citation lưu trong chính run, endpoint Case truy xuất được. Smoke Chromium dùng Next.js với API fixture sinh bằng resolver thật và xác minh hai nguồn Lazada, citation và link. Workspace nhánh Signature Experience cần nghiệm thu lại khi tích hợp. |
| Live model | NOT_VERIFIED | Không gọi dịch vụ LLM trong lượt này. |
| Legal review | NOT_READY | Catalog metadata, ngoài luồng quyết định thực thi. |
| Provider live | Ngoài phạm vi | Không gọi lại PAY, IPN, QueryDR hay Refund. Các demo MoMo và ngoại lệ VNPAY trong lượt này là fixture. |

Lượt regression mục tiêu gồm `test_policy_intelligence.py`, `test_ai_core_prompt02.py`, `test_policy_execution_prompt03.py` và `test_prompt14_open_world_guardian.py`: **44 passed**. Đã đổi assertion cũ từ ba observed facts thành hai observed facts và một policy observation trong nhóm `HYPOTHESIS`. Đường chạy vẫn đề xuất đồng bộ LOCAL_MOCK qua approval, không xác nhận đơn trực tiếp trong Agent. Sau khi bỏ query khỏi trace lưu lại, chạy lại sáu test policy và ca đồng bộ LOCAL_MOCK, **7 passed**. Ruff, mypy và frontend ESLint/typecheck đạt.

## Đo truy xuất offline

| Variant | Tham chiếu đúng tìm được | Ca đưa tài liệu bị cấm vào kết quả áp dụng | p95 lookup |
|---|---:|---:|---:|
| B0 legacy IDs | 0/48 | 0/47 | 0,325 ms |
| B1 lexical cùng corpus | 32/48 | 11/47 | 4,189 ms |
| B2 có scope | 48/48 | 0/47 | 1,095 ms |

Mẫu gồm 47 lookup trong tập 48 ca. Ca truy cập khác merchant được xử lý ở lớp authorization và được kiểm qua API, ngoài mẫu retrieval. B0 chỉ đối chiếu literal ID mới với ID cũ. Chỉ số 0 không đánh giá tư vấn hoặc rào chắn hiện hữu. B1 giả định kết quả lexical dùng trực tiếp để đo nguy cơ. B2 chỉ tính sai ở lane áp dụng. Đây là kết quả đo một lần trên Windows, registry đã nạp, có cache token của corpus. Xem [benchmark.json](benchmark.json). Lượt so sánh chưa đo token của live model hay chất lượng trên dữ liệu ngoài fixture.

**Kết luận** P0 đủ để review bằng demo giới hạn trên feature branch. Merge vào main hiện tại cần giải ba conflict đã liệt kê trong [handoff](HANDOFF.md) và chạy lại kiểm thử tích hợp. Policy Library, kiểm thử nhánh Signature Experience và đánh giá live model vẫn mở.
