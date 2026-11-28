# QueryDR — Isolated but unresolved

Xem [điều tra cuối vòng client](FINAL_QUERYDR_INVESTIGATION.md) để đối chiếu lịch sử PowerMe, quyền Sandbox/SIT và điều kiện mở lại QueryDR.

Client MiniStore trước đây đã gọi bốn probe cho giao dịch Sandbox có IPN thành công. Trong vòng điều tra riêng, bốn probe chỉ đọc dùng client độc lập, hàm trong ZIP Python chính thức và một biến thể JSON theo mẫu PHP. Tất cả nhận HTTP 200, mã 99, thiếu chữ ký trong các probe mới. Mẫu Python tái hiện trên cả giao dịch thành công và giao dịch đã hủy. Chưa đủ căn cứ để phân biệt lỗi backend, cấu hình merchant và chính sách IP.

| Probe trước RC | Thay đổi được kiểm tra | Kết quả |
|---|---|---|
| E1 | Client độc lập theo đặc tả, ID dạng chuỗi và mô tả MiniStore | HTTP 200, mã 99, thiếu chữ ký |
| E2 | Hàm QueryDR và serialization từ ZIP Python chính thức | HTTP 200, mã 99, thiếu chữ ký |
| E3 | Cùng mẫu Python với giao dịch đã hủy | HTTP 200, mã 99, thiếu chữ ký |
| E4 | Client độc lập với ID JSON dạng số và mô tả theo mẫu PHP | HTTP 200, mã 99, thiếu chữ ký |

Đã đối chiếu PAY gốc với persisted identity, thời điểm tạo giao dịch và JSON cuối của HTTPX. Canonical bytes khớp trên vector độc lập và request đã chuẩn bị. Endpoint thực tế xác minh TLS. Mã 99 đã có ở upstream response trước bước parse hoặc state transition của ứng dụng.

Sửa sai lệch dữ liệu IP ở manual QueryDR bằng cách dùng cấu hình server chung cho API và worker. Chữ ký thiếu và chữ ký sai đều bị từ chối. Limited RC không gửi QueryDR. Các hardening tests của nhánh này dùng fixture và mock transport.

Nguồn protocol là POST 2.1.0. Mẫu Python xác định bằng SHA-256 của ZIP chính thức, hàm được gọi qua [wrapper](../../../../../MiniStore/backend/scripts/querydr_official_sample.py) và [client độc lập](../../../../../MiniStore/backend/scripts/querydr_reference.py). [Đặc tả QueryDR](https://sandbox.vnpayment.vn/apis/docs/truy-van-hoan-tien/querydr%26refund.html) · [ZIP Python](https://sandbox.vnpayment.vn/apis/files/vnpay_python.zip)

## Đối chứng PowerMe ngày 29/11/2026

PowerMe ghi nhận mã `00` và `91` có chữ ký hợp lệ ngày 16/11, cùng các phản hồi `00` có chữ ký ngày 24/11. Nhóm cũng ghi nhận đã gặp `99` và dẫn lại phản hồi VNPAY ngày 18/11 về giới hạn Query/Refund của tài khoản test tự đăng ký. Đây là bằng chứng về khả năng hoạt động ở merchant đối chứng tại thời điểm thử. Nó chưa xác định quyền của merchant FinShop. [Nhật ký thử nghiệm PowerMe](https://github.com/PowerMeApp/powerme/blob/8733574f62e4a35ca8f20bde2f402e9f7e18d1ff/docs/spec/WF-02_decisions.md#L518-L569)

| Thành phần | Diagnostic FinShop trước đó | Đối chứng PowerMe |
|---|---|---|
| Request ID | Chuỗi 12 chữ số hoặc số JSON theo mẫu PHP | Chuỗi 32 hex từ 16 byte ngẫu nhiên |
| JSON | Python `json.dumps`, thứ tự field trong body khác | Node `JSON.stringify` gọn, toàn bộ giá trị là chuỗi, thứ tự field body theo builder PowerMe |
| Signing và PAY identity | HMAC-SHA512 UTF-8, cùng chín trường phân cách bằng pipe, original PAY theo GMT+7 | Giữ nguyên công thức và mô tả của probe numeric, dùng lại identity PAY gốc, bỏ trường tùy chọn `vnp_TransactionNo` |
| Transport | Python, chỉ đặt Content-Type, timeout 12 giây, chặn redirect | Node 22 fetch, đặt cả Content-Type và Accept là `application/json`, timeout 10 giây, chặn redirect cho probe |
| Đích và IP field | Sandbox chính thức, loopback | Cùng đích và loopback, dùng network namespace của Commerce API |

[Builder và chữ ký PowerMe](https://github.com/PowerMeApp/powerme/blob/8733574f62e4a35ca8f20bde2f402e9f7e18d1ff/apps/csms/src/billing/vnpay.adapter.ts#L223-L308) · [Transport](https://github.com/PowerMeApp/powerme/blob/8733574f62e4a35ca8f20bde2f402e9f7e18d1ff/apps/csms/src/billing/vnpay.adapter.ts#L807-L841) · [Endpoint và IP mặc định](https://github.com/PowerMeApp/powerme/blob/8733574f62e4a35ca8f20bde2f402e9f7e18d1ff/apps/csms/src/billing/vnpay.config.ts#L55-L86)

Probe chỉ đọc từ PostgreSQL, xác minh chữ ký PAY gốc và đối chiếu merchant, tham chiếu, ngày tạo và số tiền với giao dịch thành công đã lưu. Dry-run và lượt live đều kiểm tra chữ ký trên JSON cuối. **Một** POST live trả HTTP `200`, mã `99`, chỉ có `vnp_ResponseCode` và `vnp_Message`, chữ ký `MISSING`, trong 337 ms. Không có dữ liệu xác thực để đối chiếu trạng thái giao dịch.

Cấu hình request kiểu PowerMe vẫn chưa hoạt động với merchant FinShop trong lần thử này. Kết quả làm yếu giả thuyết rằng chuyển sang tổ hợp builder và transport PowerMe là đủ. Provisioning, chính sách IP và hành vi Sandbox theo thời điểm vẫn chưa phân biệt được. Kết luận giữ ở **ISOLATED BUT UNRESOLVED**. Các gate RC giữ nguyên. Không phát sinh ghi DB hay lượt gọi lại.
