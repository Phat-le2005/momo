# Corpus và provenance

| Snapshot | Bản ghi | ID riêng | Nguồn | MoMo | Revision |
|---|---:|---:|---:|---:|---|
| P0 đang phục vụ Agent và Playground | 60 | 59 | 40 | 33 | `f5f2f3f095a380bfd2b89e139e5095a253e204ce55acd6a7d13735cf695e6987` |
| V2 ứng viên | 72 | 71 | 44 | 39 | `c5c6fb870d34eb632bafbb62540b149e9accdb6f45e0f4e14ca9897cc2086d95` |

Review revision `9c0bcb2c977b58f575ab84e696fb1ff7d00da38cde9eafdb1e049a7208bd4223`. Mọi bản ghi đều có trạng thái owner `PENDING`. Không có sign-off owner, legal review hoặc quyền thực thi phát sinh từ các bản nghiên cứu.

- So sánh seed và manifest của P0 với bộ bàn giao cho kết quả trùng khớp sau chuẩn hóa xuống dòng. Validator của bộ bàn giao qua schema, digest, 75 dòng review, 44 nguồn, tính bất biến phiên bản và 48 fixture P0. Loader của ứng dụng kiểm lại digest, nguồn tham chiếu, lineage và từng citation khi dựng bản chiếu web.
- Ba bản hiệu chỉnh giữ ref cũ trong P0. V2 ghi riêng sự khác nhau giữa thuật ngữ thanh toán tự động và tokenization, phân biệt mã 1080 với 1081/1088 và bổ sung trạng thái pending cho bản diễn giải về giữ giao dịch. Tài liệu được xét theo trạng thái review, phạm vi và hiệu lực riêng. Quyền engine giữ theo hợp đồng hiện tại.
- Đối chiếu lại trang Lazada cho thấy hai câu hỏi riêng ghi 24 và 48 giờ làm việc. Hai bản ghi giữ câu hỏi và mốc bắt đầu tính riêng. Tài liệu MoMo Developers về refund VI/EN và result codes trả HTTP 403 trong lần mở này. Trang giữ provenance của bản đã thu thập và giới hạn ghi nhận cũ. [FAQ Lazada](https://www.momo.vn/thanh-toan-momo-lazada) · [Refund VI](https://developers.momo.vn/v3/vi/docs/payment/api/payment-api/refund/) · [Refund EN](https://developers.momo.vn/v3/docs/payment/api/payment-api/refund/) · [Result codes](https://developers.momo.vn/v3/docs/payment/api/result-handling/resultcode/)
- Nguồn luật được phép xuất hiện dưới dạng chỉ mục. Nguồn nội bộ và fixture dùng tóm tắt trong ứng dụng, không đưa URL nội bộ vào public DTO. FINSHOP-QUERYDR-BLOCKER là ghi nhận lịch sử hẹp. Giữ trạng thái QueryDR và Refund của P0.

[Review từng bản ghi](../../../../backend/app/knowledge/policy_data/record_reviews.jsonl) · [Review từng nguồn](../../../../backend/app/knowledge/policy_data/source_reviews.json) · [Các bản hiệu chỉnh](../../../../backend/app/knowledge/policy_data/corrections.json)
