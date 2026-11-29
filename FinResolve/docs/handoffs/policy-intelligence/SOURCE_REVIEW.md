# Kiểm tra nguồn Policy Intelligence

Corpus giữ nguyên 60 bản diễn giải từ seed và 40 mục nguồn từ handoff. SHA-256 mỗi record bảo vệ tính toàn vẹn của bản diễn giải trong repo. Bản toàn văn gốc chưa được lưu hoặc băm. Revision corpus bao gồm manifest và digest của các record.

| Nguồn | Phạm vi đã xác nhận |
|---|---|
| M04, M07 | Chỉ mục chính thức phân biệt 7002 đang xử lý và 9000 đã authorize trong luồng hai bước. Một số lượt mở trực tiếp tài liệu developer trả 403. Giữ mức snapshot của nguồn và ghi nhận giới hạn truy cập lại. |
| M14, M15 | FAQ MoMo về Lazada vẫn hiển thị cả mốc 24 và 48 giờ làm việc ở hai câu trả lời. Giữ cả hai trong conflict group và yêu cầu xác nhận phạm vi. |
| M01, C02 | Bản crawl và kết quả chỉ mục trong handoff có phiên bản khác nhau. Giữ `VERSION_UNCERTAIN`, không gán ngày hiệu lực từ ngày khảo sát. |
| V01, V02, V03 | V01 và V02 là tài liệu API, còn V03 là ghi nhận riêng của FinShop. Quyền sử dụng QueryDR lấy từ capability của binding hiện hành. App runtime chưa có định danh attested cho selector mang tính lịch sử của V03, nên giữ quan sát này ngoài lookup áp dụng trừ fixture rõ scope. |
| L01–L07 | Giữ metadata trong catalog. Loader từ chối record quyết định tham chiếu nguồn pháp luật chỉ có metadata. |
| D01 | Hai phiên bản đổi trả là fixture tổng hợp của FinShop, dùng giờ Việt Nam và khoảng hiệu lực nửa mở theo ngày đặt hàng. |

[Mã kết quả MoMo](https://developers.momo.vn/v3/docs/payment/api/result-handling/resultcode/) · [Xác nhận thanh toán](https://developers.momo.vn/v3/vi/docs/payment/api/payment-api/confirm/) · [FAQ Lazada](https://www.momo.vn/thanh-toan-momo-lazada) · [Điều tra QueryDR của FinShop](https://github.com/Phat-le2005/momo/blob/b6f1c7c256e7d8fd35d1ffafc562713654ef8229/FinResolve/docs/handoffs/vnpay/2026-11-29/FINAL_QUERYDR_INVESTIGATION.md)

Điều khoản hợp đồng merchant, quyền API từng Terminal, phạm vi pháp luật, phiên bản lịch sử và lịch ngày làm việc vẫn cần nguồn được phê duyệt. Runtime chỉ đọc snapshot, không tải URL hay tài liệu từ người dùng.
