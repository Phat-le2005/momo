# Khả năng theo provider

| Khả năng | Stripe Sandbox | ZaloPay Sandbox |
|---|---|---|
| Đăng ký G0 | Sandbox claimable riêng được tạo. Account API xác minh binding | Chưa có app Sandbox riêng được cấp quyền |
| Checkout offline | `OFFLINE_PASS` · Form Checkout, VND nguyên, replay cùng idempotency | `OFFLINE_PASS` · Gateway v2 JSON, Key1 HMAC, giữ nguyên app_trans_id khi kết quả chưa rõ |
| Query offline | `OFFLINE_PASS` · Session và PaymentIntent cùng binding | `OFFLINE_PASS` · Key1, kết quả pending và success, thời điểm đối soát và ngân sách |
| Callback offline | `OFFLINE_PASS` · Chữ ký trên raw body, version, TTL, replay và transaction identity | `OFFLINE_PASS` · Key2 trên chuỗi data, type order, ACK và replay |
| FinResolve offline | Đọc bằng chứng API và Guardian review theo scope | Đọc bằng chứng API và Guardian review theo scope v2 |
| Checkout, truy vấn cùng đối tượng, callback và E2E live | `BLOCKED` | `BLOCKED` |
| Internet callback | `NOT_VERIFIED` | `NOT_VERIFIED` |
| Refund | `DISABLED` | `DISABLED` |

Khả năng do server công bố phân biệt cấu hình, cờ từng chức năng và nguồn đã xuất hiện trong ledger của session. Các nguồn trong fixture chỉ là bằng chứng kiểm thử. FinResolve sử dụng kết quả đã lưu. Chức năng Agent tự yêu cầu truy vấn provider chưa được triển khai.
